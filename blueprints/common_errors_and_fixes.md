# When something goes wrong

What you see, why, and what to do. Update to the [newest version](https://github.com/ShadowESC95/ELI_v3.0/releases/latest)
first: a fault that was put right is not listed here (those are in `records/fixed_errors.md`).

## Installing and starting

### Windows says it blocked ELI's engine, or ELI does not open

**Why:** Smart App Control, or a rule set by whoever manages the PC, runs only programs Windows already
trusts, and ELI's builds are not signed yet. The message can be `WinError 4551` or "Bad Image".
**Do:** Windows Security → App & browser control → Smart App Control → Off. On some versions of Windows it
can only be switched on again by resetting Windows. On a PC someone else manages, ask them to allow ELI.

### The Mac says it cannot check ELI

**Why:** ELI is not notarised by Apple yet.
**Do:** press **Done**, then System Settings → Privacy & Security → **Open Anyway**. The app for Apple chips and
the one for Intel Macs are two downloads: take the one for your Mac.

### The Linux AppImage does nothing, or says `version 'GLIBC_2.38' not found`

**Why:** it needs glibc 2.39 or newer: Ubuntu 24.04, Debian 13, Fedora 40, Linux Mint 22, RHEL 10 or later, or
Arch. `ldd --version` shows yours.
**Do:** on an older system install from source: unpack `linux-portable.tar.gz` from the same release and run
`./ELI_Setup.sh`. Started with `--appimage-extract-and-run`, it unpacks several GB into `/tmp` and fails when
`/tmp` is small: start it directly.

### "This system has no libGL.so.1"

**Why:** the graphics libraries belong to the system, and a server or a very small install has none.
**Do:** run the command in the message, for example `sudo apt-get install -y libgl1 libegl1`. ELI's server and
its terminal mode do not need them.

### An install from source stops, or ends without a window

**Why:** the system lacks what some parts are built with.
**Do:** run the command the installer prints, then the installer again. On Debian and Ubuntu that is, for
example, `sudo apt-get install -y python3-venv python3-dev build-essential portaudio19-dev`.

### ELI stopped starting after a system upgrade: `No module named ...`

**Why:** a source install is tied to the Python it was made with, and the upgrade replaced it.
**Do:** start ELI as usual: it says what happened and repairs itself if that Python is still there. If not, run
`bash install.sh` (Windows: `install.bat`) once. Models, memory and settings stay. The downloaded apps bring
their own Python and are not affected.

## Models and the graphics card

### ELI answers slowly and the graphics card is idle

**Do:** ask "is the GPU being used?". ELI tests each card before it uses it, and says why one is not used. Common
reasons: the driver is missing or old, the engine for the card was not fetched (allow it at the start, or
switch Net on), or another program holds the card's memory.

### Another model loads than the one you chose

**Why:** `ELI_GGUF_MODEL_PATH` or `ELI_MODEL_PATH` is set in your shell, and goes before the settings.
**Do:** `unset ELI_GGUF_MODEL_PATH ELI_MODEL_PATH`, or choose the model again in the window.

### "could not verify your settings in time"

**Why:** you set more GPU layers than ELI measured as fitting, so it tries them first, and that took too long.
Other programs keeping the processor busy slow it most.
**Do:** close what holds the card, or lower the layers or the context. `ELI_LOAD_PROBE_TIMEOUT=<seconds>` gives it
more time, and `ELI_LOAD_PROBE=0` leaves the check out.

### ELI does not see my Ollama models

**Why:** the Ollama server is off. ELI never starts it by itself.
**Do:** press **Ollama: OFF** in the toolbar; ELI starts it and lists its models, and stops it again when ELI closes. More in
`ollama_startup_guide.md`. If Ollama runs though nobody asked for it, its own installer set it to start
with the computer: `sudo systemctl disable --now ollama` on Linux, Startup apps on Windows, Login Items on a
Mac.

### Training says the card cannot do it

**Do:** the sentence says what is missing. Close what uses the card, lower the sequence length, choose a smaller
base model, or on an NVIDIA card install `bitsandbytes`.

## Voice

### ELI does not hear me

**Do:** choose the right input in the system's sound settings: ELI takes that one first. On a Mac, allow the
microphone when asked. On a gaming headset in Windows choose the **Chat** input. To see what each microphone
hears: `python -m eli.tools.mic_diag`. If ELI still takes the wrong one, set `ELI_MIC_DEVICE_INDEX` to the number it
shows.

### ELI does not speak

**Why:** in a source install the voice's files (about 340 MB) are fetched the first time ELI speaks, and Net was off.
**Do:** `.venv/bin/python -m eli.runtime.voice_assets` while online, once. The downloaded apps carry them.

### The microphone does not work in the phone's browser

**Why:** browsers allow it only on a secure page.
**Do:** start the server with `--https`, open the `https://…:8443/` address, and accept the warning about the
certificate, which your own computer made.

## Phone and web page

### The phone does not connect

**Do:** use the same Wi-Fi, and run the firewall command the server prints. Open the link or the QR code from the
**Connect** page: it carries the token. "401" means the token is an old one: open the current link again.

### "address already in use"

**Why:** another ELI server is still running.
**Do:** close it, or start this one with `--port`. ELI's port is 8081, and 8443 with `--https`.

## Music, video and the desktop

### A YouTube video does not play

**Do:** it needs `mpv`: say yes when ELI offers to install it, or `sudo apt install mpv`, `brew install mpv`,
`winget install mpv.MPV`. "On youtube.com" opens the browser instead. With Net off, nothing is fetched.

### Spotify plays another song, or none

**Do:** name the artist too. ELI checks what started, and says so when it is not the song you asked for. The Spotify
app has to be installed and signed in.

### Clicks and typing do nothing on Linux with Wayland

**Why:** Wayland lets no program control another's window except through `ydotool`.
**Do:** `sudo apt install ydotool`, then start `ydotoold`. More in `../docs/CROSS_PLATFORM.md`.

### Links open no browser page on Ubuntu

**Why:** the snap version of Firefox can lose its graphics files in an update; an open window goes on working.
**Do:** close Firefox, then `sudo snap refresh firefox mesa-2404`, and open it again.

## Plugins and MCP servers

### A plugin will not install

ELI stops at the first check that fails, and names it:

| Check | What it means | What to do |
|---|---|---|
| `listing` | the registry's entry is malformed | the publisher has to mend it |
| `payment` | a paid plugin, and no licence key | buy it, then enter the key |
| `download` | the address cannot be reached | check it, and that Net is on |
| `integrity` | the file is not the one the listing describes | do not install it |
| `code` | it uses something it did not declare | the publisher has to declare it |
| `malware` | a scanner found something | do not install it |
| `dependencies` | it wants more Python packages | allow them separately |
| `consent` | nobody was there to ask | install it from the window |

"Refused for safety" means the address leads to your own computer or network. A registry of your own can be
added as a source, and ELI asks.

### A plugin is installed and does nothing

**Why:** plugins arrive switched off, with nothing allowed.
**Do:** switch it on under **Extensions**. It asks for each thing the first time it needs it. After **Never allow** it is
not asked again until you take that back there. Without a window nobody can be asked, so the answer is no:
run it once in the window and choose **Always allow**. `PermissionError` means it tried something its publisher
never declared, and you cannot allow that.

### An MCP server shows no tools

**Do:** **Extensions ▸ MCP servers ▸ Re-check** names the fault: `npx` or `uvx` is missing, or the program started and never
answered (a wrong command, or a setting it needs).

### Net is off, and a plugin's program still reached the internet

**Why:** the Net switch covers ELI itself. An MCP server is a program of its own: on Linux and macOS ELI shuts it in
without a network unless it declared one, and on Windows it cannot. `security.md` says what is shut in where.

## Files

### "attempt to write a readonly database"

**Why:** ELI's folder cannot be written to, for example on a drive mounted read-only, or one made by another user.
**Do:** move ELI to a folder of your own.
