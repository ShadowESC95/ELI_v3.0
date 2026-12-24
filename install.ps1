# ELI v3 -- Windows PowerShell installer
# Run: powershell -ExecutionPolicy Bypass -File install.ps1 [-CpuOnly] [-Latest] [-InstallCuda] [-CudaVersion cu121]

param(
    [switch]$CpuOnly,
    [switch]$Gpu,           # force the GPU build even if no NVIDIA GPU is detected
    [switch]$Latest,        # use requirements.txt ranges instead of the frozen lock
    [switch]$InstallCuda,   # best-effort install the CUDA toolkit via winget if missing
    [switch]$Yes,           # non-interactive: accept the plan + use detected defaults
    [switch]$AutoModel,     # download a model (sized to VRAM) after install
    [switch]$NoModel,       # never download a model
    [string]$Model = "",    # download a specific model key after install
    [string]$CudaVersion = "cu121"
)

$ErrorActionPreference = "Stop"

function Eli-Progress {
    param([string]$Phase, [int]$Pct, [string]$Msg)
    Write-Host "[ELI-PROGRESS] phase=$Phase pct=$Pct msg=$Msg"
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Venv = Join-Path $ScriptDir ".venv"
$env:ELI_PROJECT_ROOT = $ScriptDir
if (-not $env:ELI_DATA_DIR) { $env:ELI_DATA_DIR = Join-Path $ScriptDir "artifacts" }
if (-not $env:ELI_CONFIG_DIR) { $env:ELI_CONFIG_DIR = Join-Path $ScriptDir "config" }
if (-not $env:ELI_MODELS_DIR) { $env:ELI_MODELS_DIR = Join-Path $ScriptDir "models" }
if (-not $env:ELI_CACHE_DIR) { $env:ELI_CACHE_DIR = Join-Path $ScriptDir "cache" }
if ($env:PYTHONPATH) { $env:PYTHONPATH = "$ScriptDir;$env:PYTHONPATH" } else { $env:PYTHONPATH = $ScriptDir }
# Frozen lock by default (reproducible); -Latest uses the Windows/range profile.
$RequirementCandidates = if ($Latest) {
    @( (Join-Path $ScriptDir "requirements-windows.txt"), (Join-Path $ScriptDir "requirements.txt") )
} else {
    @( (Join-Path $ScriptDir "requirements.lock.txt"),
       (Join-Path $ScriptDir "requirements-windows.txt"),
       (Join-Path $ScriptDir "requirements.txt") )
}
$RequirementsFile = $RequirementCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1

$WheelhouseCandidates = @(
    (Join-Path $ScriptDir "wheelhouse"),
    (Join-Path $ScriptDir "dist\wheelhouse")
)
$Wheelhouse = $WheelhouseCandidates |
    Where-Object { (Test-Path $_) -and (Get-ChildItem $_ -Filter "*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1) } |
    Select-Object -First 1
$PipFindLinksArgs = @("--prefer-binary")
if ($Wheelhouse) {
    $PipFindLinksArgs = @("--find-links", $Wheelhouse, "--prefer-binary")
}

Write-Host ""
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  ELI v3 - Installer (Windows)" -ForegroundColor Cyan
Write-Host "  100% local - private - offline-by-default" -ForegroundColor DarkGray
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host ""

# Check Python: the installed one the most of ELI's packages come ready-made for (scripts\eli_env.py
# pick). Its stderr isn't redirected: Windows PowerShell turns redirected stderr into errors.
$Python = "python"
$BootPython = $null
if (Get-Command python -ErrorAction SilentlyContinue) { $BootPython = "python" }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $BootPython = "py" }
$EnvHelper = Join-Path $ScriptDir "scripts\eli_env.py"
if ($BootPython -and (Test-Path $EnvHelper)) {
    try {
        $Picked = & $BootPython $EnvHelper pick
        if ($LASTEXITCODE -eq 0 -and $Picked) { $Python = ("$Picked").Trim() }
        else {
            # None ELI runs on is installed: one fetched for this user, checked by its SHA-256.
            Write-Host "[..] No Python ELI runs on is installed: fetching one for ELI..." -ForegroundColor Yellow
            $Fetched = & $BootPython $EnvHelper fetch
            if ($LASTEXITCODE -eq 0 -and $Fetched) { $Python = ("$Fetched").Trim() }
        }
    } catch { $Python = "python" }
}
# The floor is what pyproject.toml declares (eli_env.py versions, oldest first).
$Floor = $null
try {
    $pyVer = & $Python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
    $Floor = @(& $Python $EnvHelper versions)[0]
    # The newest ELI runs on (eli_env.py newest): pip will not install ELI on a newer Python.
    $Top = ("$(& $Python $EnvHelper newest)").Trim()
    if (-not $Floor -or [Version]$pyVer -lt [Version]$Floor) {
        throw "Python $Floor or newer required, found $pyVer"
    }
    $Here = [Version]$pyVer
    if ($Top -and [Version]"$($Here.Major).$($Here.Minor)" -gt [Version]$Top) {
        throw "Python $Floor to $Top required, found $pyVer"
    }
} catch {
    Write-Host "[ERROR] Python $(if ($Floor -and $Top) { "$Floor to $Top" } elseif ($Floor) { "$Floor or newer" } else { '3' }) not found." -ForegroundColor Red
    if ($Top) { Write-Host "        winget install Python.Python.$Top, then run this again" -ForegroundColor Yellow }
    Write-Host "        Download from https://python.org/downloads/" -ForegroundColor Yellow
    exit 1
}

# -- System report -- full info before anything runs --
Write-Host "--- Your system ---" -ForegroundColor Magenta
Write-Host "[OK] Python      $pyVer" -ForegroundColor Green
Write-Host "[OK] Platform    Windows ($([System.Environment]::OSVersion.Version))" -ForegroundColor Green
$cpuCores = $env:NUMBER_OF_PROCESSORS
try { $ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem -ErrorAction Stop).TotalPhysicalMemory / 1GB) } catch { $ramGb = "?" }
Write-Host "[OK] CPU         $cpuCores cores      RAM $ramGb GB" -ForegroundColor Green
try {
    $drive = Get-PSDrive -Name ($ScriptDir.Substring(0,1)) -ErrorAction Stop
    $freeGb = [math]::Round($drive.Free / 1GB)
    Write-Host "[OK] Disk free   $freeGb GB   (a model is ~2-5 GB)" -ForegroundColor Green
} catch {}
$HasNvidia = $false
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $gpuNames = @(& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Where-Object { $_ })
    if ($gpuNames.Count -ge 1) {
        $vramTot = (& nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>$null | Measure-Object -Sum).Sum
        if ($gpuNames.Count -gt 1) {
            Write-Host "[OK] GPU         $($gpuNames.Count)x $($gpuNames[0])  ($vramTot MiB total VRAM)" -ForegroundColor Green
        } else {
            Write-Host "[OK] GPU         $($gpuNames[0])  ($vramTot MiB)" -ForegroundColor Green
        }
        $HasNvidia = $true
    }
}
if (-not $HasNvidia) {
    # nvidia-smi was the ONLY detector here, so an AMD or Intel Arc machine was
    # told it had no GPU at all and silently dropped to a CPU-only build with
    # no explanation. Enumerate every adapter and say what is actually present.
    $OtherGpus = @()
    try {
        $OtherGpus = @(Get-CimInstance Win32_VideoController -ErrorAction Stop |
            Where-Object { $_.Name -and $_.Name -notmatch '(?i)nvidia' -and
                           $_.Name -notmatch '(?i)microsoft basic display' } |
            ForEach-Object { $_.Name.Trim() })
    } catch { $OtherGpus = @() }

    if ($OtherGpus.Count -ge 1) {
        Write-Host "[OK] GPU         $($OtherGpus[0])" -ForegroundColor Green
        $isQualcomm = $OtherGpus[0] -match '(?i)qualcomm|adreno|snapdragon'
        $vendor = if ($OtherGpus[0] -match '(?i)amd|radeon') { "AMD" }
                  elseif ($OtherGpus[0] -match '(?i)intel|arc') { "Intel" }
                  elseif ($isQualcomm) { "Qualcomm Snapdragon" }
                  else { "this vendor" }
        if ($isQualcomm) {
            Write-Host "            Snapdragon unified memory - layer fit uses shared RAM budget." -ForegroundColor DarkGray
            Write-Host "            Vulkan offload is experimental on Adreno; keep batch_size <= 32." -ForegroundColor DarkGray
        }
        Write-Host "[WARN] GPU       $vendor GPU found; this installer builds llama-cpp-python for" -ForegroundColor Yellow
        Write-Host "                 NVIDIA (CUDA) or the CPU, so ELI will use the CPU build (slower)." -ForegroundColor Yellow
        Write-Host "                 A Vulkan build, after install: `$env:CMAKE_ARGS = '-DGGML_VULKAN=on'" -ForegroundColor Yellow
        Write-Host "                 then scripts\eli_env.py llama <this folder> --force-reinstall" -ForegroundColor Yellow
    } else {
        Write-Host "[WARN] GPU       none detected - ELI will run on CPU (slower)" -ForegroundColor Yellow
    }
}

# Default the build to the hardware unless forced.
if ((-not $CpuOnly) -and (-not $Gpu) -and (-not $HasNvidia)) { $CpuOnly = $true }
$BuildLabel = if ($CpuOnly) { "CPU-only" } else { "GPU (CUDA)" }

# Low-RAM advisory. install.sh forces CPU here because a Vulkan SOURCE build OOMs
# on <=8 GB laptops; Windows builds no Vulkan engine, but the machine still cannot
# hold a large model plus a CUDA context. Say so up front.
if (($ramGb -is [int]) -and ($ramGb -le 8)) {
    Write-Host "[WARN] RAM         $ramGb GB - choose a small model (3B-class or Q4) and keep" -ForegroundColor Yellow
    Write-Host "                   the context modest; ELI sizes itself to fit but headroom is tight." -ForegroundColor Yellow
}

# -- Plan --
Write-Host ""
Write-Host "--- Plan ---" -ForegroundColor Magenta
Write-Host "  - llama-cpp build : $BuildLabel"
Write-Host ("  - dependencies    : " + $(if ($Latest) { "latest ranges" } else { "frozen lock (reproducible)" }))
Write-Host ("  - a model         : " + $(if ($NoModel) { "skip (add one later)" } else { "offered after install" }))
Write-Host "  - data            : offline-by-default, fresh local databases"
if (-not $Yes) {
    $ans = Read-Host "  Proceed? [Y/n]"
    if ($ans -match '^[Nn]') { Write-Host "Aborted - nothing changed."; exit 0 }
    if ((-not $NoModel) -and (-not $AutoModel) -and (-not $Model)) {
        $m = Read-Host "  Choose model(s) to download now? [Y/n]"
        # --choose opens a multi-select menu (pick any number, or auto/all/none).
        if ($m -match '^[Nn]') { $NoModel = $true } else { $ChooseModel = $true }
    }
}

# Create venv. One whose Python has been removed or replaced exists but cannot start: mend it
# in place when an interpreter of its version is still installed, else rebuild it.
$VenvOk = $false
if (Test-Path "$Venv\Scripts\activate.ps1") {
    try {
        & $Python $EnvHelper status $ScriptDir | Out-Null
        if ($LASTEXITCODE -ne 0) { & $Python $EnvHelper repair $ScriptDir | Out-Null }
        $VenvOk = ($LASTEXITCODE -eq 0)
    } catch { $VenvOk = $true }
    if (-not $VenvOk) {
        Write-Host "[..] Existing .venv no longer matches this system - rebuilding..." -ForegroundColor Yellow
        Remove-Item -Recurse -Force $Venv
    }
}
if ($VenvOk) {
    Write-Host "[OK] Virtual environment already exists." -ForegroundColor Green
} else {
    Write-Host "[..] Creating virtual environment..."
    & $Python -m venv $Venv
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create virtual environment at $Venv"
    }
}

# pip is always run as "python -m pip". pip.exe cannot replace itself: "Upgrading pip" ended
# the installer on every Windows Python that came with a pip older than the newest.
$PythonVenv = "$Venv\Scripts\python.exe"

function Invoke-Pip {
    param([string[]]$Arguments)

    & $PythonVenv -m pip @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "pip failed: $($Arguments -join ' ')"
    }
}

if (-not $RequirementsFile) {
    throw "Could not find requirements-windows.txt or requirements.txt in $ScriptDir"
}
Write-Host "[OK] Requirements: $RequirementsFile" -ForegroundColor Green
if ($Wheelhouse) {
    Write-Host "[OK] Using bundled wheelhouse: $Wheelhouse" -ForegroundColor Green
}

Write-Host "[..] Upgrading pip..."
Invoke-Pip @("install", "--quiet", "--upgrade", "pip", "wheel")
Invoke-Pip @("install", "--quiet", "setuptools>=68,<82")

# PyTorch
Eli-Progress -Phase torch -Pct 20 -Msg "Installing PyTorch"
if ($CpuOnly) {
    Write-Host "[..] Installing PyTorch (CPU)..."
    Invoke-Pip (@("install") + $PipFindLinksArgs + @("torch", "--index-url", "https://download.pytorch.org/whl/cpu", "--quiet"))
} else {
    # The newest CUDA build for this Python and driver (eli_env.py torch-index) unless -CudaVersion
    # is given. Newer builds drop older cards, so one that won't run here gives way to the oldest.
    if ($PSBoundParameters.ContainsKey('CudaVersion')) {
        $TorchIndexes = @("https://download.pytorch.org/whl/$CudaVersion")
    } else {
        $TorchIndexes = @(& $PythonVenv $EnvHelper torch-index cuda | Where-Object { $_ })
    }
    $TorchTry = @(@($TorchIndexes | Select-Object -First 1) + @($TorchIndexes | Select-Object -Last 1) | Select-Object -Unique)
    $TorchOnGpu = $false
    foreach ($TorchIndex in $TorchTry) {
        Write-Host "[..] Installing PyTorch (CUDA build $($TorchIndex.Split('/')[-1]))..."
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            & $PythonVenv -m pip install torch --index-url $TorchIndex --only-binary=:all: --quiet
            if ($LASTEXITCODE -eq 0) {
                & $PythonVenv -c "import sys, torch; x = torch.ones(1, device='cuda'); sys.exit(0 if (x + 1).item() == 2 else 1)" *> $null
                $TorchOnGpu = ($LASTEXITCODE -eq 0)
            }
            if (-not $TorchOnGpu) { & $PythonVenv -m pip uninstall -y torch *> $null }
        } finally { $ErrorActionPreference = $prevEap }
        if ($TorchOnGpu) { Write-Host "[OK] PyTorch $($TorchIndex.Split('/')[-1]) runs on the GPU." -ForegroundColor Green; break }
    }
    if (-not $TorchOnGpu) {
        Write-Host "[WARN] No PyTorch CUDA build installed and ran on this GPU with Python $pyVer - using the CPU build." -ForegroundColor Yellow
        Write-Host "       What uses PyTorch runs on the CPU; the language model is not affected." -ForegroundColor Yellow
        Invoke-Pip (@("install") + $PipFindLinksArgs + @("torch", "--index-url", "https://download.pytorch.org/whl/cpu", "--only-binary=:all:", "--quiet"))
    }
}

# llama-cpp-python: ELI's own build, the one packaging\llama_source.py prepares (the pinned, checked
# source the packaged apps and GPU packs are built from), compiled here for this machine. PyPI's
# release is not it, nor is upstream's prebuilt wheel index: the pin corrects their bindings, and GPU
# packs exist only at the pin's version. scripts\eli_env.py llama does the work, with CMAKE_ARGS from
# the environment, and says why when it cannot. A source that could not be fetched or did not check
# out (exit 9) is not asked for again, and nothing is installed in its place.
Eli-Progress -Phase llama -Pct 35 -Msg "Installing inference engine"

# Visual Studio's C++ tools, which a build of llama-cpp-python needs on Windows.
function Test-MsvcPresent {
    try {
        if (-not ${env:ProgramFiles(x86)}) { return $false }
        $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
        if (-not (Test-Path $vswhere)) { return $false }
        $found = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
        return [bool]$found
    } catch {
        return $false
    }
}

# -DGGML_NATIVE=OFF + an explicit /arch: baseline, not cmake's native-detect default -- the same
# reasoning install.sh's _llama_safe_cpu_cmake_flags uses even for a local build: native detection
# can pick up an instruction set (e.g. on a hybrid P-core/E-core CPU) that is not present on every
# core, which SIGILLs the moment a thread lands on a core that lacks it. AVX2 is the safe floor, and
# the one the GPU packs are built at.
$LlamaCpuSafeArgs = "-DGGML_NATIVE=OFF -DCMAKE_C_FLAGS=/arch:AVX2 -DCMAKE_CXX_FLAGS=/arch:AVX2"
$LlamaCudaArgs = "-DGGML_CUDA=on $LlamaCpuSafeArgs"
$LlamaAgain = "& `"$Python`" `"$EnvHelper`" llama `"$ScriptDir`" --force-reinstall"

# The one way the engine is installed or rebuilt here. $true when ELI's own build is installed (pip's
# output goes to the screen, not into the answer); never ends the installer.
$LlamaUnprepared = $false
function Install-LlamaPin {
    param([string]$CmakeArgs = "", [string[]]$PipOptions = @("--quiet"))
    if ($script:LlamaUnprepared) { return $false }
    $before = $env:CMAKE_ARGS
    if ($CmakeArgs) { $env:CMAKE_ARGS = $CmakeArgs }
    try {
        & $Python $EnvHelper llama $ScriptDir @PipOptions | Out-Host
        $code = $LASTEXITCODE
    } catch {
        Write-Host "[WARN] $($_.Exception.Message)" -ForegroundColor Yellow
        $code = 10
    } finally {
        $env:CMAKE_ARGS = $before
    }
    if ($code -eq 9) { $script:LlamaUnprepared = $true }
    return ($code -eq 0)
}

# The CPU build. It is compiled here, so only where Visual Studio's C++ tools are; without them
# nothing is installed and the summary says so. $true when it is installed.
function Install-LlamaCpu {
    if (-not (Test-MsvcPresent)) { return $false }
    Write-Host "[..] Building llama-cpp-python from source with Visual Studio's C++ tools (several minutes)..."
    return (Install-LlamaPin)
}

$LlamaInstalled = $true
if ($CpuOnly) {
    Write-Host "[..] Installing llama-cpp-python (CPU)..."
    $LlamaInstalled = Install-LlamaCpu
} else {
    Write-Host "[..] Installing llama-cpp-python (CUDA)..."
    # A CUDA build needs the CUDA toolkit (nvcc) beside Visual Studio's C++ tools. Where either is
    # missing, or the build fails, the CPU build is installed so the install always completes with
    # a working ELI.
    $llamaCudaOk = $false
    $Nvcc = Get-Command nvcc -ErrorAction SilentlyContinue
    if ((-not $Nvcc) -and $env:CUDA_PATH -and (Test-Path (Join-Path $env:CUDA_PATH "bin\nvcc.exe"))) {
        $env:PATH = "$(Join-Path $env:CUDA_PATH 'bin');$env:PATH"
        $Nvcc = Get-Command nvcc -ErrorAction SilentlyContinue
    }
    if ($Nvcc -and (Test-MsvcPresent)) {
        Write-Host "[..] Building llama-cpp-python with CUDA (several minutes)..."
        $llamaCudaOk = Install-LlamaPin -CmakeArgs $LlamaCudaArgs
    }
    if (-not $llamaCudaOk) {
        Write-Host "[WARN] No CUDA build of llama-cpp-python was made here: it needs the CUDA toolkit" -ForegroundColor Yellow
        Write-Host "       (nvcc) and Visual Studio's C++ tools, or the build failed (said above)." -ForegroundColor Yellow
        Write-Host "       Installing the CPU build instead so the install completes." -ForegroundColor Yellow
        Write-Host "       ELI will run without GPU offload. Options:" -ForegroundColor Yellow
        Write-Host "         - re-run with -InstallCuda to install the CUDA toolkit and build with CUDA" -ForegroundColor Yellow
        Write-Host "         - after installing the toolkit: `$env:CMAKE_ARGS = '$LlamaCudaArgs'; $LlamaAgain" -ForegroundColor Yellow
        $LlamaInstalled = Install-LlamaCpu
        # Keep the rest of the run honest: the offload verify below and the
        # summary must not claim a GPU build that was not installed.
        $CpuOnly = $true
        $BuildLabel = "CPU-only (no CUDA build)"
    }
}
if (-not $LlamaInstalled) {
    # As install.sh does: the rest of ELI is installed, and what is missing is said plainly.
    $BuildLabel = "NOT installed - no local model until it is"
    Write-Host "[WARN] llama-cpp-python is NOT installed - ELI cannot run a local model yet." -ForegroundColor Yellow
    if ($LlamaUnprepared) {
        Write-Host "       Cause: its pinned source (packaging\llama_source.py) could not be downloaded or did not check out (said above)." -ForegroundColor Yellow
        Write-Host "       Fix: with a connection, run install.bat again, or: $LlamaAgain" -ForegroundColor Yellow
    } else {
        Write-Host "       Cause: it is compiled here, and this PC has no C++ compiler or the build failed (said above)." -ForegroundColor Yellow
        Write-Host "       Fix: install Visual Studio Build Tools ('Desktop development with C++'), then run install.bat again." -ForegroundColor Yellow
    }
}

# Verify the installed runtime actually STARTS on this CPU.
#
# Parity with install.sh's "measure init, not import" policy. A build tuned to an instruction set
# not on every core (or a hybrid CPU misread at build time) imports, and llama_backend_init() then
# dies with STATUS_ILLEGAL_INSTRUCTION (0xC000001D). Catch it here, while a rebuild is still cheap.
if ($LlamaInstalled) { & $PythonVenv -c "from llama_cpp import llama_cpp as _lc; _lc.llama_backend_init(); print('ok')" *> $null }
if (-not $LlamaInstalled) {
    # nothing to start: said above
} elseif ($LASTEXITCODE -ne 0) {
    Write-Host "[WARN] llama-cpp failed to initialise on this CPU (exit $LASTEXITCODE)." -ForegroundColor Yellow
    Write-Host "       It was built for an instruction set this CPU does not run on every core." -ForegroundColor Yellow
    Write-Host "[..] Rebuilding it for the portable CPU baseline the GPU packs are built at..."
    $rebuildArgs = if ($CpuOnly) { $LlamaCpuSafeArgs } else { $LlamaCudaArgs }
    $null = Install-LlamaPin -CmakeArgs $rebuildArgs -PipOptions @("--force-reinstall", "--no-cache-dir", "--quiet")
    & $PythonVenv -c "from llama_cpp import llama_cpp as _lc; _lc.llama_backend_init(); print('ok')" *> $null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[OK] llama-cpp runtime starts on this CPU (portable CPU baseline)." -ForegroundColor Green
        $BuildLabel = "$BuildLabel, portable CPU baseline"
    } else {
        Write-Host "[WARN] llama-cpp still will not start on this CPU." -ForegroundColor Yellow
        Write-Host "       ELI is installed, but inference cannot run until a compatible build exists." -ForegroundColor Yellow
        Write-Host "       Options: rebuild for a lower baseline ($LlamaAgain with `$env:CMAKE_ARGS set), or" -ForegroundColor Yellow
        Write-Host "       run ELI in server mode against another machine on your network." -ForegroundColor Yellow
    }
} else {
    Write-Host "[OK] llama-cpp runtime starts on this CPU." -ForegroundColor Green
}

# Verify llama-cpp GPU offload actually compiled in (catch a silent CPU-only build).
if ($LlamaInstalled -and (-not $CpuOnly)) {
    & $PythonVenv -c "import llama_cpp,sys; sys.exit(0 if llama_cpp.llama_supports_gpu_offload() else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[OK] llama-cpp-python has CUDA GPU offload." -ForegroundColor Green
    } elseif ($InstallCuda) {
        Write-Host "[WARN] llama-cpp is CPU-only -- installing CUDA toolkit (winget) + rebuilding..." -ForegroundColor Yellow
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            winget install --id Nvidia.CUDA --silent --accept-package-agreements --accept-source-agreements 2>$null
        } else {
            Write-Host "        winget not found -- install the CUDA Toolkit from https://developer.nvidia.com/cuda-downloads" -ForegroundColor Yellow
        }
        $null = Install-LlamaPin -CmakeArgs $LlamaCudaArgs -PipOptions @("--force-reinstall", "--no-cache-dir", "--quiet")
        & $PythonVenv -c "import llama_cpp,sys; sys.exit(0 if llama_cpp.llama_supports_gpu_offload() else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { Write-Host "[OK] llama-cpp-python rebuilt with CUDA." -ForegroundColor Green }
        else { Write-Host "[WARN] still CPU-only -- ELI will run on CPU." -ForegroundColor Yellow }
    } else {
        Write-Host "[WARN] llama-cpp-python is CPU-ONLY -- ELI will be slow. Re-run with -InstallCuda to fix." -ForegroundColor Yellow
    }
}

# ELI v3 wheel
Eli-Progress -Phase eli -Pct 55 -Msg "Installing ELI core"
Write-Host "[..] Installing ELI v3..."
$Wheel = Get-ChildItem (Join-Path $ScriptDir "dist") -Filter "eli_v3-*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
# [full] includes the llm extra, which asks for exactly ELI's llama-cpp-python: with that build not
# installed above, pip would look for it on PyPI, find no such version and install nothing of the
# set. Then the rest of [full] is installed (eli_env.py extras, as install.sh does).
$EliExtras = "full"
if (-not $LlamaInstalled) {
    $Rest = & $Python $EnvHelper extras $ScriptDir --without llm
    if ($LASTEXITCODE -eq 0 -and $Rest) { $EliExtras = "$Rest".Trim() }
}
$EliTarget = if ($Wheel) { @("$($Wheel.FullName)[$EliExtras]") } else { @("-e", ".[$EliExtras]") }
# The lock bounds this install too. Without it pip took the newest of everything here and the
# lock replaced it below: the newest Qt's add-on packages stayed behind, built for a Qt no
# longer installed. Where the lock cannot be met on this Python, as before.
$Locked = @()
if ((Split-Path $RequirementsFile -Leaf) -eq "requirements.lock.txt") { $Locked = @("-c", $RequirementsFile) }
Push-Location $ScriptDir
try {
    $EliInstalled = $false
    if ($Locked.Count -gt 0) {
        & $PythonVenv -m pip install @PipFindLinksArgs @EliTarget @Locked --quiet
        $EliInstalled = ($LASTEXITCODE -eq 0)
    }
    if (-not $EliInstalled) { Invoke-Pip (@("install") + $PipFindLinksArgs + $EliTarget + @("--quiet")) }
} finally {
    Pop-Location
}

# Remaining deps. The lock pins versions captured on one Python. Where a pin has no build for
# this one, pip installs none of the set, and that used to end the installer here. As in
# install.sh: the version ranges as a set, then one requirement at a time.
Write-Host "[..] Installing dependencies from $(Split-Path $RequirementsFile -Leaf)..."
& $PythonVenv -m pip install @PipFindLinksArgs -r $RequirementsFile --quiet
if ($LASTEXITCODE -ne 0) {
    $Ranges = Join-Path $ScriptDir "requirements-windows.txt"
    if (-not (Test-Path $Ranges)) { $Ranges = $RequirementsFile }
    Write-Host "[WARN] The dependency set did not install as a whole on Python $pyVer." -ForegroundColor Yellow
    $AsASet = $false
    if ($Ranges -ne $RequirementsFile) {
        Write-Host "[WARN] Retrying with version ranges ($(Split-Path $Ranges -Leaf))." -ForegroundColor Yellow
        & $PythonVenv -m pip install @PipFindLinksArgs -r $Ranges --quiet
        $AsASet = ($LASTEXITCODE -eq 0)
    }
    if (-not $AsASet) {
        Write-Host "[WARN] Installing the requirements one at a time; this takes a few minutes longer." -ForegroundColor Yellow
        & $Python $EnvHelper install-each $ScriptDir $Ranges @PipFindLinksArgs
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[WARN] Some packages could not be installed (named above). ELI runs without them; what uses them is unavailable." -ForegroundColor Yellow
        }
    }
}
# PyAutoGUI declares MouseInfo and PyMsgBox, which are under the GPL and which ELI runs without
# (packaging\gpl_sources.py, LEFT_OUT): take them out again, as every release build does.
& $PythonVenv (Join-Path $ScriptDir "packaging\gpl_sources.py") --leave-out
if ($LASTEXITCODE -ne 0) {
    Write-Host "[WARN] PyAutoGUI's GPL dependencies are still installed (named above); ELI works the same with them." -ForegroundColor Yellow
}

# Verify core + GUI imports in the project venv (GUI wheels belong in .venv only).
Write-Host "[..] Verifying installation..."
& $PythonVenv -c "import eli" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "'import eli' failed in the virtual environment - the package did not install."
}
& $PythonVenv -c "from eli.gui.qt_compat import QApplication" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[WARN] GUI bindings not importable - installing portable bootstrap into .venv..." -ForegroundColor Yellow
    $Bootstrap = Join-Path $ScriptDir "requirements-portable-bootstrap.txt"
    if (Test-Path $Bootstrap) {
        Invoke-Pip (@("install") + $PipFindLinksArgs + @("-r", $Bootstrap))
    } else {
        Invoke-Pip (@("install") + $PipFindLinksArgs + @("PySide6>=6.6.0"))
    }
    & $PythonVenv -c "from eli.gui.qt_compat import QApplication" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[OK] GUI bindings (PySide6) installed in .venv." -ForegroundColor Green
    } else {
        Write-Host "[WARN] PySide6 still not importable - terminal mode remains available." -ForegroundColor Yellow
    }
}

# Seed a clean offline config (never overwrite) + init data dirs/databases.
$Settings = Join-Path $ScriptDir "config\settings.json"
$Template = Join-Path $ScriptDir "config\templates\settings.template.json"
if ((-not (Test-Path $Settings)) -and (Test-Path $Template)) {
    New-Item -ItemType Directory -Force -Path (Join-Path $ScriptDir "config") | Out-Null
    Copy-Item $Template $Settings
    Write-Host "[OK] Seeded clean config: config\settings.json" -ForegroundColor Green
}
New-Item -ItemType Directory -Force -Path (Join-Path $ScriptDir "models") | Out-Null
$TemplateDbDir = Join-Path $ScriptDir "config\templates\db"
$ArtifactDbDir = Join-Path $ScriptDir "artifacts\db"
if (Test-Path $TemplateDbDir) {
    New-Item -ItemType Directory -Force -Path $ArtifactDbDir | Out-Null
    $Existing = Get-ChildItem -Path $ArtifactDbDir -Filter "*.sqlite3" -ErrorAction SilentlyContinue
    if (-not $Existing) {
        Copy-Item (Join-Path $TemplateDbDir "*.sqlite3") $ArtifactDbDir -ErrorAction SilentlyContinue
        if (Get-ChildItem -Path $ArtifactDbDir -Filter "*.sqlite3" -ErrorAction SilentlyContinue) {
            Write-Host "[OK] Seeded blank database templates from config\templates\db\" -ForegroundColor Green
        }
    }
}
Write-Host "[..] Initialising data directories and full database architecture..."
# Build EVERY store + table up front (blank slate -- schema only, no personal data).
& $PythonVenv -m eli.core.init_data
if ($LASTEXITCODE -eq 0) { Write-Host "[OK] Full database architecture ready (blank slate)." -ForegroundColor Green }
else { Write-Host "[WARN] Some stores deferred to first launch (self-build on first use)." -ForegroundColor Yellow }

Write-Host "[..] Ensuring capability manifest and command reference..."
# Native (python) non-zero exits do NOT throw in PowerShell, so a try/catch can't see
# them -- check $LASTEXITCODE explicitly (same pattern Invoke-Pip uses).
# No double quote inside the code: PowerShell has no backslash escape, so \" ended the string
# and Python was handed half a line (this step failed on every Windows install).
& $PythonVenv -c "from eli.tools.registry.capability_updater import update_capability_manifest; r=update_capability_manifest(); assert r.get('ok'), r; print('[OK]', r.get('total', 0), 'capabilities indexed')"
if ($LASTEXITCODE -ne 0) {
    if (Test-Path (Join-Path $ScriptDir "capability_manifest.json")) {
        Write-Host "[OK] Using shipped capability_manifest.json (regeneration skipped)." -ForegroundColor Green
    } else {
        Write-Host "[WARN] Capability manifest missing -- run: .venv\Scripts\python -m eli.tools.registry.capability_updater" -ForegroundColor Yellow
    }
}

# -- Optional system tools (best-effort via winget): ffmpeg = media/whisper, tesseract = OCR, graphviz = diagrams --
# Non-fatal. Windows uses native APIs for volume/clipboard/notifications, so only these help.
if (Get-Command winget -ErrorAction SilentlyContinue) {
    Write-Host "[..] Installing optional system tools (ffmpeg, tesseract, graphviz) via winget..."
    foreach ($id in @("Gyan.FFmpeg", "UB-Mannheim.TesseractOCR", "Graphviz.Graphviz", "mpv.MPV")) {
        winget install --id $id --silent --accept-package-agreements --accept-source-agreements 2>$null
    }
    Write-Host "[OK] Optional system tools step done (skips any already present)." -ForegroundColor Green
} else {
    Write-Host "[..] winget not found -- optional: install FFmpeg, Tesseract OCR and Graphviz for media, OCR and diagrams." -ForegroundColor DarkGray
}

# -- Optional model download -- the one online step --
$ModelStatus = "none yet"
$existingModel = Get-ChildItem (Join-Path $ScriptDir "models") -Filter "*.gguf" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($existingModel) {
    $ModelStatus = "already present"
} elseif ((-not $NoModel) -and ($AutoModel -or $Model -or $ChooseModel)) {
    Write-Host "[..] Model download - the one online step..."
    $modelArg = if ($Model) { $Model } elseif ($ChooseModel) { "--choose" } else { "--auto" }
    & $PythonVenv -m eli.core.model_download $modelArg
    if ($LASTEXITCODE -eq 0) { $ModelStatus = "downloaded" } else { $ModelStatus = "download failed (fetch later)" }
}

# Required support model: the text embedder (memory/RAG). Tiny (~85 MB), not optional;
# fetch it whenever online is allowed, even if a chat model was already present/skipped.
if (-not $NoModel) {
    Write-Host "[..] Ensuring the text embedder (required for memory/RAG) is present..."
    & $PythonVenv -m eli.core.model_download --aux
    if ($LASTEXITCODE -eq 0) { Write-Host "[OK] Embedder ready." -ForegroundColor Green }
    else { Write-Host "[WARN] Embedder fetch deferred (run: python -m eli.core.model_download --aux)" -ForegroundColor Yellow }
}

# Voice weights: required for web-server mic -- always fetch, not gated on chat model.
$VoiceStatus = "skipped"
Write-Host "[..] Ensuring voice models (local STT + TTS, for browser/desktop voice) are present..."
& $PythonVenv -m eli.runtime.voice_assets
if ($LASTEXITCODE -eq 0) { Write-Host "[OK] Voice models ready." -ForegroundColor Green; $VoiceStatus = "ready" }
else { Write-Host "[WARN] Voice models deferred (run: .venv\Scripts\python -m eli.runtime.voice_assets)" -ForegroundColor Yellow; $VoiceStatus = "deferred (fetch later)" }
# The more human GPU voice (Qwen3-TTS): its own runtime, made only where an NVIDIA GPU has room for it
# beside the language model (eli/perception/qwen3_runtime.py); a CPU-only machine skips it in a second.
Write-Host "[..] Checking whether this GPU has room for the more human voice (Qwen3-TTS)..."
& $PythonVenv -m eli.perception.qwen3_runtime --if-room
if ($LASTEXITCODE -ne 0) { Write-Host "[WARN] GPU voice deferred - ELI sets it up by itself later; Kokoro speaks meanwhile." -ForegroundColor Yellow }

Eli-Progress -Phase finish -Pct 100 -Msg "Installation complete"
Write-Host ""
Write-Host "==================================================" -ForegroundColor Green
Write-Host "  ELI v3 - installation complete" -ForegroundColor Green
Write-Host "==================================================" -ForegroundColor Green
Write-Host ""
Write-Host "--- Summary ---" -ForegroundColor Magenta
if ($LlamaInstalled) { Write-Host "[OK] Build       llama-cpp $BuildLabel" -ForegroundColor Green }
else { Write-Host "[WARN] Build     llama-cpp $BuildLabel" -ForegroundColor Yellow }
Write-Host "[OK] Model       $ModelStatus" -ForegroundColor Green
Write-Host "[OK] Voice       $VoiceStatus" -ForegroundColor Green
Write-Host "[OK] Data        fresh local databases, offline-by-default" -ForegroundColor Green
Write-Host ""
Write-Host "--- Launch ---" -ForegroundColor Magenta
Write-Host "[..] Installing Start Menu shortcuts with ELI icon..."
powershell -ExecutionPolicy Bypass -File "$ScriptDir\scripts\install_desktop_apps.ps1"
if ($LASTEXITCODE -ne 0) {
    Write-Host "[WARN] Start Menu shortcuts were not added. ELI is installed; add them later with the command below." -ForegroundColor Yellow
}
Write-Host "  .\eli.bat                                  # desktop app (GUI)" -ForegroundColor White
Write-Host "  .\scripts\eli_serve.ps1 -Lan               # web app for phone / tablet" -ForegroundColor White
Write-Host "  powershell -File scripts\install_desktop_apps.ps1   # add Start Menu shortcuts" -ForegroundColor White
Write-Host ""
if (($ModelStatus -eq "none yet") -or ($ModelStatus -like "download failed*")) {
    Write-Host "  No model yet - the first-run wizard offers a download, or run:" -ForegroundColor DarkGray
    Write-Host "    .venv\Scripts\python -m eli.core.model_download --auto" -ForegroundColor White
    Write-Host ""
}
Write-Host "ELI stays offline by default; model downloads are a deliberate one-time action." -ForegroundColor DarkGray
# The installation is complete. Say so to whatever started this script (the graphical
# installer, a build job): without this the result was the last optional step's.
exit 0
