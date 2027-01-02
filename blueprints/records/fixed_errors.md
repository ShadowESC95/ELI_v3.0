# What went wrong before, and what put it right

A record: each entry says how things were when it was written. Most of these faults cannot happen any
more. For something that is wrong now, see `../common_errors_and_fixes.md`.

---

## "Pause Fallout" paused Spotify

**Symptom (up to 3.0.205):** a film or a series playing in the browser was named, and the music player was paused, played or resumed.
**Cause:** the name was read right, and then given up when it was no program's name, so the command went to whichever player was active.
**Fix (3.0.206):** the player that holds the title named is the one commanded, a browser among them; a title that was paused is resumed
where it was before ELI asks where to play it.

## A long task was answered with a line about a document, after looking in a log that does not exist

**Symptom (up to 3.0.205):** asked to look into its own mistake, ELI opened a made-up log file and then said it would "not claim the document was read".
**Cause:** the words "file not found" in the task's report set off a reply made for documents. Every item of a list ("the traces") was
a thing to do. A model that did not know where something is made up a file for it.
**Fix (3.0.206):** a task is answered with its own report, a failed action in its own words. Names in a list and what not to do are no steps.
A file nobody named, and that is not there, is not opened; what ELI did itself is looked for in ELI's own records.
**Left:** ELI starts such an investigation with its real records, but a local model does not yet bring one this long to an end by itself.

## The number boxes at start-up took no typing

**Symptom (up to 3.0.205):** context and batch could not be typed in the window before ELI opens, and a batch below 128 was not used.
**Fix (3.0.206):** a click and a number is enough, in every number box, and a small batch is used as typed.

## A plain question gets "Which sum?" or a report on the speech engine (small models)

**Symptom (up to 3.0.204):** with a small model "what is the capital of France?" was answered "Which sum? Give it to me in
figures.", and "what is the chemical symbol for gold?" with which speech engine was loaded.
**Cause:** the model chose the calculator for a question that holds no sum; and an agent that looks for "mic" found it inside
"chemical".
**Fix (3.0.205):** the calculator is used only when the message holds a sum or tells ELI to work one out, and the agents
look for words, not letters inside them.

---

## A file is "opened" on a computer without a screen

**Symptom (up to 3.0.204):** on a server, or logged in from elsewhere, ELI said it had opened a file or a page; the program
it was handed to had crashed for want of a screen, and its crash record could fill the disk.
**Fix (3.0.205):** where there is no screen ELI starts nothing. It says where the file is, and not that it is open. An app asked for there is refused for that reason, and not offered for installing.

---

## ELI offered commands, but Run and Dismiss never came up

**Symptom (up to 3.0.201):** ELI listed commands and asked to run them; no buttons appeared, "run" did only the first, and
with Full Control on, commands that only read something still waited for a yes.
**Cause:** the window looked for the commands under another conversation than the one that kept them.
**Fix (3.0.202):** the bar comes up whenever commands wait, "run" does all of them, and with Full Control on, commands that
only read run by themselves. ELI reads what they printed before it says what it shows.

---

## The terminal fills with Ollama errors while Ollama is off

**Symptom (up to 3.0.201):** connection errors to port 11434 all session long, though the Ollama switch is off.
**Cause:** the toolbar asked every 30 seconds whether Ollama runs.
**Fix (3.0.202):** ELI looks once as its window opens, then only when you use the Ollama switch or its list.

---

## The graphics card is not used, or the text is gibberish (Intel Mac with an AMD card, older processors)

**Symptom (up to 3.0.201):** ELI runs on the processor though the PC has a card, or an Intel Mac with an AMD card writes nonsense.
**Cause:** the packs for the card needed a processor with AVX2, and on Intel Macs the engine used Metal, which is made for Apple's
own chips.
**Fix (3.0.202):** one engine per kind of computer with a library for every processor level, Vulkan on Intel Macs, and cards of two
makers used together. ELI tests each card against the processor before it trusts it. For an install from source,
`python3 scripts/eli_env.py llama .` picks and checks the engine again.

---

## ELI stopped starting after a system upgrade: `No module named ...`

**Symptom (from-source install, any OS):** ELI worked, the operating system or Python was
upgraded, and now every start ends in `ModuleNotFoundError: No module named 'requests'` (or
`eli`, `PySide6`, ...). On Windows the message is `No Python at '...\python.exe'`.
**Cause:** ELI's workspace (`.venv`) is tied to the Python it was built with. An upgrade that
replaces that Python (Ubuntu 24.04 to 26.04 swaps 3.12 for 3.14; uninstalling or upgrading
Python on Windows or macOS does the same) leaves the workspace starting as the new version,
which cannot see a single installed package.
**Fix:** start ELI the usual way. The launcher now says what happened and, if the old Python
version is still installed anywhere (PATH, the `py` launcher, uv, pyenv, Homebrew), points the
workspace back at it with nothing reinstalled. If it is not, run the installer once:

```bash
bash install.sh          # Linux / macOS
install.bat              # Windows
```

It rebuilds the workspace on the Python you have now. Models, memory and settings are not
touched. To check or repair by hand: `python3 scripts/eli_env.py status` / `repair`.
The release packages (AppImage, Setup.exe, dmg) bring their own Python and are not affected.

---

## "ELI's window cannot start: This system has no libGL.so.1"

**Symptom:** on a server, a container or a very minimal install the window does not open.
Older versions printed `Please install PySide6`, which was not the reason.
**Cause:** the graphics libraries (`libGL`, `libEGL`) belong to the GPU driver and the display
server. ELI cannot carry its own copy without breaking hardware acceleration, so it uses the
system's, which every desktop has.
**Fix:** run the command in the message, for example `sudo apt-get install -y libgl1 libegl1`.
`install.sh` adds these itself when it can and the `.deb` depends on them. The server
(`ELI-Server`) and terminal modes do not need them.

---

## `undefined symbol: g_variant_builder_init_static` / `Failed to load module: ...libgvfsdbus.so`

**Symptom:** warnings in the terminal at every start of the AppImage on a distribution newer
than the one it was built on (Ubuntu 26.04, Fedora, Arch); file dialogs without network places.
**Cause:** the AppImage carried GTK and GLib's I/O library from its build machine, brought in by
Qt's GTK theme plug-in. Those load their own plug-ins from the system (gvfs, dconf, input
methods), which are built for the system's newer GLib and do not load into the older one.
**Fix (this version):** the Linux bundle carries neither (`packaging/linux/trim_bundle.py`
removes the two Qt plug-ins that bring them in and every library only they needed, and the
release checks it). ELI draws its own widgets; a file dialog is the desktop's own, asked for
through its portal, or Qt's where there is no portal. Making the AppImage use the system's GLib
was tried earlier and withdrawn: GTK then failed to load on those same systems.

---

## The first-run questions took a command as my answer ("Your name is resume")

**Symptom:** a new profile is asked what to call you; you type a command instead (`resume`,
`louder`, `next`) and ELI stores it as your name.
**Cause:** the interview decided what was a command from a short list of verbs of its own.
**Fix (this version):** it asks the router, as every message is asked. A message the router
turns into an action is carried out and is never an answer; a name introduced as one
("call me Pause") is a name whatever the word. To correct a stored name: `my name is ...`.

---

## macOS: `install.sh: line ...: _PIP_LINKS[@]: unbound variable`

**Symptom:** `bash install.sh` stops at "Installing PyTorch" on a Mac; `scripts/eli_startup.sh`
stops with `APP_ARGS[@]: unbound variable` when started with no arguments.
**Cause:** macOS ships bash 3.2, which reads the expansion of an empty array as an unset
variable under `set -u`. Every Linux has a newer bash, so it was never seen there.
**Fix (this version):** every shell script expands arrays in the form bash 3.2 accepts, and
uses nothing newer than it; the tests hold that. The installers themselves now run in CI on
Linux, macOS and Windows (`installer-smoke.yml`).

---

## Windows: the installer stops at "Upgrading pip", or ends with `UnicodeEncodeError: 'charmap'`

**Symptoms:** `ERROR: To modify pip, please run the following command: ... python.exe -m pip
install --upgrade pip`, then `pip failed`; or the installation completes and the last step
prints `UnicodeEncodeError: 'charmap' codec can't encode character '\u2192'`.
**Cause:** `pip.exe` cannot replace itself while it runs, and the installer called it that way.
And any output that is piped or captured on Windows uses the legacy code page, which has no
arrow or emoji: the first one printed raised.
**Fix (this version):** pip is always run as `python -m pip`; importing ELI makes its output
streams write `?` for what they cannot show (the packaged apps already did); the installer
reports its own result, not its last optional step's. It also installs within the locked
versions from the start, so no newer Qt add-on packages are left beside the locked Qt, and it
falls back to version ranges, then to one requirement at a time, as `install.sh` does.

---

## Lessons were kept or retired on runs they could not have changed

**Symptom:** the Upgrade Bay and the Evidence Wall showed lessons with many checks, but nothing ELI did changed with
them, and the Self-Improve tab showed no lesson at all.
**Cause:** a lesson about an action was put on the record of a run after the action and its arguments were already
chosen, nothing read it there, and that run's outcome counted as its check. The mistakes ELI's replies made were each
written with the reply's own sentence as the error, so no two were ever one failure and none became a lesson. The
Self-Improve tab read failures from the memory database, where none are kept.
**Fix (3.0.199):** action lessons are shown to the planner choosing a step and checked by that step; the mistakes a
reply makes are written by the rule broken and become reply lessons in the system prompt; finished tasks become task
lessons for the next task like them. The Self-Improve tab lists every lesson with how it has done and reads the one
failure record. A reply rejected in the next message is a reply mistake too, and its lesson is checked by the
message after each reply it is used for; a lesson that only gives back the rule it was written under is not kept.
`run_eval.py --target learning` measures whether what is learned helps.

## The microphone hears you but nothing you say reaches ELI (a new Windows install)

**Symptom:** Windows' sound settings show the microphone level moving (a Bluetooth headset too), but ELI does nothing
with what is said and says nothing about it.
**Cause:** the speech-to-text model is not in the installer and is fetched on first use, and ELI fetches nothing while
the network is off, which it is by default. Each transcription failed into the log only. The first-boot wizard, which
fetches it, never opened on a packaged install: the memory embedder every build carries counted as a chat model.
Where whisper went on an NVIDIA card without cuBLAS and cuDNN beside it, every transcription failed the same way.
**Fix (3.0.199):** a failed transcription is said in the status bar ("I heard you, but speech recognition failed
(...)"), and an absent model is named with where to get it: *the speech model small.en is not on this computer ...
download it under Settings ▸ Models ▸ Download models ▸ Speech to text*. The first-launch model choice has a speech
tab, the wizard opens when no chat model is installed, whisper goes on the GPU only when its GPU libraries load, and
a GPU it cannot use moves it to the processor instead of failing.
**What to do:** download a speech model in that tab (or let the first launch fetch the recommended one), or turn the
network on for its first use.

---

## A small model takes your name, or mixes up "you" and "me"

**Symptom:** on a 3B model, ELI calls itself by your name, or answers "my" questions about itself.
**Cause:** the prompt labelled your lines "You:" in the recent conversation, the session thread and the evidence, so a
small model read your words as its own.
**Fix (3.0.199):** your lines are "User:" in every prompt, never "You:".

---

## No list of models to choose from at first launch

**Symptom:** the installed ELI opened without asking which model to use, or the list had only the chat model.
**Cause:** the model choice was in a window a packaged install never opened (above), and the frozen chooser had no
speech tab.
**Fix (3.0.199):** the first launch, the start-up window (**Download models**) and **Settings ▸ Models ▸ Download
models** show one catalogue with a tab for each job: chat, vision, memory and speech to text. Each model says where
it would run on this computer, its size, its licence and whether it is already here, and the recommended one is
chosen.

---

## A 3B model takes 30 seconds or more a reply on a PC with a graphics card (Windows)

**Symptom:** a small model replies slowly on a PC with a 4 GB card, as if there were no card.
**Cause:** with Smart App Control on, Windows runs only files it trusts or that are code-signed, and ELI's GPU pack is
not code-signed; the first launch did not offer the pack and said so only in the console, so the model ran on the
processor. Each turn's prompt also said the time twice and repeated the message near its start, so little of the
previous turn's saved model state was used, and a cut brief on a small window ended mid-line with its facts gone.
**Fix (3.0.199):** the first launch (once) and the start-up window say that Smart App Control keeps the GPU pack off,
that models run on the processor, and where the setting is. Every prompt states the time once from one clock line,
the brief no longer repeats the message, and a cut brief ends at a line: measured on 37 turns at a 4096 window, 6%
less of each prompt is read again, with every fact still recalled. The reply's own budget is unchanged.
**What to do:** see "Windows blocked ELI's inference engine" below for the setting; once it is off, restart ELI and it
offers the pack.

---

## The end-of-session note is always the short fallback (`session summary written (llm=False ...)`)

**Symptom:** every close logs `llm=False`; the model is asked twice and returns nothing.
**Cause:** closing the window signals every running generation to stop, and the summary written
after that was stopped by the same signal.
**Fix (this version):** that one call is exempt (`allow_one_call_during_shutdown`); it runs after
the window has gone, so closing is not slowed.

## Closing ELI takes minutes

**Symptom:** after `Shutdown: flushing`, a background call ends hundreds of seconds in, many calls
return '' in a thousandth of a second, the session summary runs for minutes, and only then
`inference abort signalled`.
**Fix:** the close stops every model call first and starts none (the readings waiting for the owner's
pause are dropped; the word cues' readings stand). The summary is the one call allowed, only when this
model's measured speed (llama.cpp's own counters) says its prompt and whole 420-token budget fit in the
owner's usual pause, and it is stopped at that time; otherwise, or on a model whose window cannot hold
it, the heuristic summary is written now and the note from the stored turns at a later pause with a
model loaded (`profile_extractor.write_pending_session_summaries`, listed in
`runtime/session_summaries_pending.json`).

---

## The Linux AppImage does nothing, or: `version 'GLIBC_2.38' not found`

**Symptom:** double-clicking the AppImage does nothing. From a terminal:
`Failed to load Python shared library ... libm.so.6: version 'GLIBC_2.38' not found`.
**Cause:** a Linux program only starts where the system library (glibc) is at least as new as
the one it was built against. The AppImage is built on Ubuntu 24.04 and needs **glibc 2.39** or
newer: Ubuntu 24.04+, Debian 13+, Fedora 40+, Linux Mint 22+, Pop!_OS 24.04+, RHEL / AlmaLinux /
Rocky 10+, openSUSE Leap 16+ and Tumbleweed, Arch. Ubuntu 22.04 (2.35), Debian 12 (2.36),
Mint 21 and RHEL 9 (2.34) are older. Check with `ldd --version`.
**Fix:** on an older system install from source, which builds against the libraries the system
has: download the `linux-portable.tar.gz` package from the same release, unpack it and run
`./ELI_Setup.sh`. Nothing can be added to the AppImage to make it start; upgrading the
distribution also works. Current AppImages say this themselves, in a sentence and a dialog,
instead of the loader's message.

---

## From-source install on a clean system: stops early, or "complete" with no GUI

**Symptoms (a clone or the source package, Linux):**
- `The virtual environment was not created successfully because ensurepip is not available`
  at the first step (stock Debian and Ubuntu).
- `bash install.sh` ends without a message right after `Installing ELI (editable)`, exit
  status 2 (any clone: there is no built wheel in `dist/`).
- `ERROR: Failed building wheel for PyAudio` (`Python.h: No such file or directory`), the
  installer prints "installation complete", and ELI then says `Please install PySide6`.

**Cause:** three separate faults on a system that has only Python. Debian and Ubuntu package
the part of Python that makes environments separately. A lookup for a prebuilt wheel ended the
script when there was none. And pip installs a set of requirements all or nothing: PyAudio has
no ready-made Linux build and needs Python's headers and PortAudio's to compile, so without
them none of ELI's dependencies were installed, while the final check passed because it
imported ELI from the folder it was run in.
**Fix (this version):** the installer first works out what it builds with and is missing, adds
it when that takes no password and otherwise prints one command, for example

```bash
sudo apt-get install -y python3.12-venv python3.12-dev build-essential portaudio19-dev
```

then installs ELI itself whatever happens to its dependencies, falls back from the pinned set to
version ranges and then to one requirement at a time (naming any that failed), and checks the
result from outside the source folder. An install that ended with errors now says so and exits
non-zero. On an older checkout: run the command above, `mkdir -p dist`, and run the installer
again.

---

## Voice is silent: the Kokoro voice did not load

**Symptom:** no speech; the log says `the Kokoro voice did not load: ... its files are not on this
machine` or a download error, and the speech diagnostics show `Kokoro files: not fetched yet`.
**Cause:** a source install fetches the voice's files (about 340 MB, pinned and checksum-checked)
the first time ELI speaks, and the machine was offline or the Net switch was off. (The release
builds carry them.)
**Fix:** fetch them once while online: `.venv/bin/python -m eli.runtime.voice_assets`. After that
ELI speaks offline. A file that does not match its checksum is refused and fetched again.

---

## The graphics engine (GPU pack) does not install, or ELI stays on the processor

**Symptom:** AppImage/portable fails loading llama with missing `libcudart.so.12`, or Iris Xe
logs `Vulkan backend forced` while downloading an ~800 MB CUDA wheel.
**Cause (≤3.0.115):** `--vulkan` / Intel / AMD picker preferred `cuda-` assets, labelled them
vulkan, and skipped cudart vendoring.
**Fix (v3.0.116+):** upgrade; `rm -rf …/runtime/gpu` and relaunch. Real `vulkan-` wheels for
Iris/AMD; installing a CUDA pack fetches cudart/cublas from NVIDIA's wheels on PyPI or fails closed.

---

## GPU pack: `no CUDA wheel found` while offline-by-default

**Symptom:** Dialog says no CUDA wheel; logs show NetGuard blocking `abetlen.github.io`.
**Cause (≤3.0.115):** GPU pack install used raw `urlopen` without `allow_network()`.
**Fix (v3.0.116+):** install opens a scoped NetGuard allow and falls back to CI `cuda-` packs
on ELI v3's own `gpu-packs` GitHub release (built by `gpu-packs.yml` at the bundled runtime's
version; v3 took ELI v2's packs before it had a llama.cpp of its own).

---

## Windows: "Windows blocked ELI's inference engine" (`WinError 4551`), or ELI did not open at all

**Symptoms:** at start-up, `Failed to load shared library ... llama_cpp\lib\llama.dll` and
`OSError: [WinError 4551] An Application Control policy has blocked this file`. Up to 3.0.185 the notice
said *"This processor is not supported by the bundled runtime"*, and ELI then stopped with an unhandled
exception in `eli_entry` (`gguf_inference.py` importing `llama_cpp`).
**Cause:** Windows refused the file, not the processor: **Smart App Control**, or an **Application
Control** (WDAC) policy set by whoever manages the PC, lets only files Windows already trusts run, and
ELI's binaries are not yet signed with a certificate Windows trusts. The notice blamed the processor for
any failure of the engine to start, and the window imported the engine unguarded.
**Fix (v3.0.186):** the notice names what stopped the engine, from what loading it reported
(`eli/core/llama_cpu_compat.py`, `runtime_failure`): Windows blocking the file, a missing library, a
build for another kind of computer, a processor without an instruction (Windows' own code for that,
`0xC000001D`, counts too), or anything else, quoted. ELI opens without the engine; a model load says why
it cannot. A blocked verdict is never cached, so allowing the file ends it with nothing else changed, and
the library is not tried again in the same process. Windows' own "Bad Image" box no longer opens for each
refused load (the loader reports the refusal to ELI instead); the notice says "Smart App Control is on on
this PC" when Windows records it so; the GPU pack is not offered while it is on (its libraries would be
refused the same way), and a pack Windows refused is not called "fully functional on the CPU". Setup says
before it installs that Smart App Control is on, no longer downloads the GPU pack itself (ELI offers it at
first start, for any GPU), and installs the Visual C++ runtime only when it is missing, through Windows'
permission prompt in front of Setup. The lasting fix is code signing, which v3's builds do not have yet.
**What to do on that PC:** on your own PC, Smart App Control is in *Windows Security > App & browser
control > Smart App Control* (read Windows' note there before switching it off: on some versions it can
only be switched on again by resetting Windows). On a PC your organisation manages, ask its
administrator to allow ELI. Or run ELI in server mode against another computer on your network. Signing
every ELI binary is the lasting fix (`docs/RELEASE_PIPELINE.md`, signing).

---

## Windows: two ELI windows after Setup.exe

**Symptom:** Finish the installer and two GUI windows appear (or desktop has ELI + ELI Server).
**Cause:** Desktop used to pin both `ELI.exe` and `ELI-Server.exe`; post-install could race.
**Fix (v3.0.114+):** Desktop shortcut is **ELI only**; Server stays in Start Menu. Frozen GUI
takes a singleton lock — a second launch shows “ELI is already running” and exits.
Close the extra window; upgrade to the current release.

---

## Setup wizard: nomic / the voice “won’t download”

**Symptom:** Chat model downloads, but embedder/voice stay missing.
**Cause:** Older wizard called `download_aux(required_only=False)` and ignored failures; offline-by-default blocked FirstBoot prefetch.
**Fix (v3.0.114+):** Wizard uses `python -m eli.core.model_download --aux` with a real exit code.
Click **Fetch embedder + voice now** (scoped network) or run:
```bash
.venv/bin/python -m eli.core.model_download --aux
.venv/bin/python -m eli.runtime.voice_assets
```

---

## Web server / phone “Home” page won’t connect

**Symptom:** Settings → Web Server starts, phone can’t open the URL / QR is `<this-computer-ip>`.
**Cause:** LAN IP detection lacked a Windows path; Apply-port left a stale `ELI_API_PORT`; HTTPS sidecar couldn’t stop; Windows firewall tip omitted 8443.
**Fix (v3.0.114+):** Shared `resolve_lan_ip()` (UDP + PowerShell); Stop clears port env; HTTPS handle is retained; firewall hints include HTTPS. Use **phone / Wi-Fi** mode, allow the firewall command, open the **token** URL (Home tab = devices/MQTT, not Home Assistant).

---

## Microphone / voice input silent or "ELI can't hear me" (desktop)

**Symptom:** ELI starts, `[AUDIO] Listening...` appears, but nothing is transcribed — or
you had to set `ELI_MIC_DEVICE_INDEX` manually on v2.3.30.
**Cause:** another device was taken for the microphone: a webcam, a virtual "Stereo Mix", or a PipeWire
wrapper that passed a short check and then stayed silent.
**Fix (v2.3.92, v2.5.55):** ELI tries the input your system is set to first, then the others, at each
device's own sample rate. Nothing needs setting on Linux, macOS or Windows.
**Diagnostics:**
```bash
python -m eli.tools.mic_diag          # lists devices + measures speech vs ambient
```
**Manual override (only if auto-resolve picks the wrong endpoint):**
```bash
python -m eli.tools.mic_diag   # note the [N] of your working device
export ELI_MIC_DEVICE_INDEX=N  # use YOUR index from mic_diag — not a fixed number
# Linux PipeWire/Pulse pin (optional):
export ELI_MIC_PULSE_SOURCE="$(pactl get-default-source)"
```
On Windows gaming headsets, set the **Chat** mic (not Game) as the default recording device in
Sound settings. On macOS, pick your AirPods or headset under System Settings → Sound → Input.

---

## YouTube won't play / "mpv is not installed" / no video window

**Symptom:** “play X on YouTube” fails, opens browser only, or plays audio with no video.
**Cause:** `mpv` and/or `yt-dlp` missing. `yt-dlp` is a Python package (installed into ELI's bundled interpreter); `mpv` is an OS package.
**Fix:** Say **yes** when ELI offers to install after a failed attempt, or run manually:
```bash
# Linux
sudo apt install mpv   # or dnf/pacman equivalent
# yt-dlp is installed by install.sh into ELI's Python — or: python -m pip install yt-dlp
# macOS
brew install mpv
# Windows
winget install mpv.MPV
```
**Note:** Plain “play X on youtube” uses **visible mpv**. “play X on youtube.com” opens the browser.

---

## Spotify: "play <song>" opened the search but played nothing

**Symptom:** on a Wayland desktop (GNOME 50 has no X11 session) every "play X" took about 16 s and
ended with "I opened the Spotify search ... couldn't confirm it started playing".
**Cause:** the only way ELI had to start a named song was typing into Spotify's search box. Spotify
runs there as a native Wayland window: xdotool/wmctrl cannot see it, so nothing could focus it or
confirm focus, and ELI (rightly) refused to type blind.
**Fix (in the code):** ELI asks Spotify over MPRIS to open `spotify:search:<song>`, which makes the
desktop client play its top result with no window focus, then checks the song that started is the
one asked for. A song named with its artist is judged by both: every word of the title asked for is in
the track's title, the track's own title (without "(feat. …)" or "- Remastered") says nothing more, and
the artist is among its artists. Numbers count as the same however they are written ("third" and "3rd",
"part two" and "Pt. II"). When the words start another song (the artist's best-known one, say),
it is turned down as soon as it starts and the search is made again held to the title and artist with
Spotify's `track:` and `artist:` filters, their colons sent as codes because a bare colon ends the search
words in a Spotify address; if that does not start it either, ELI pauses the wrong song it started and
says which song was asked for and what came up. Where the search plays, a results tab is no longer opened and play
pressed after it: that only resumed whatever was there, a song paused meanwhile included. Typing into
the search box is now only tried on X11 or for an XWayland window.

**Albums the same way.** "play <artist>s album <name>" never played: ELI looked the album up on
open.spotify.com (a call to Spotify's web service, whose page has no results in it) and then opened the
albums tab of a search, which only shows results. An album is now started by the search that plays
(its name and artist, then the same held to the album with Spotify's `album:` and `artist:` filters),
and a track counts only when the player says it is from that album; a track from another record is
turned down when it starts. "veridians album" is read as Veridian's album, the artist named without
the possessive "s". Where a search does not play (macOS, Windows) the albums tab is still opened.

---

## AppImage: an app ELI opened closes at once, or Spotify/yt-dlp calls fail

**Symptom:** "open spotify" says "Opened app: Spotify" but nothing appears; "play X on spotify"
names the wrong song every time; `dbus-send` fails with `LIBDBUS_PRIVATE_1.16.2 not found`, or the
system `yt-dlp` fails on `libcrypto`. Seen from the AppImage; a source install works.
**Cause:** a frozen build points `LD_LIBRARY_PATH` at its own libraries and sets `QT_PLUGIN_PATH`,
`SSL_CERT_FILE` and similar to paths inside itself. Programs ELI started inherited that, so a system
program loaded the bundle's older libraries and died.
**Fix (in the code):** every program from outside the bundle now gets the machine's own environment
(`LD_LIBRARY_PATH` as it was before ELI started, no paths into the bundle); ELI's own helper
processes keep theirs. "Opened app" is only said once the app is still running a moment later;
otherwise ELI says it started and closed. Programs Qt starts itself (links opened in the browser)
are not covered.

---

## Startup: "could not verify your settings in time"

**Symptom:** at launch the log says `[GUI][LOAD] could not verify your settings in time (probe timed
out after Ns ...)` and the model loads with fewer GPU layers than you set.
**Cause:** your GPU layers are above what ELI measured as fitting the free VRAM, so before loading
them it runs them once in a separate process with a prompt the size of a real conversation. That
check did not finish within its time budget. It runs the prompt in chunks and the line says how far
it got: "the model had not finished loading", or "loaded in Ns; the test prompt was at N/M tokens after
Ns (R tokens/s)". Other programs keeping every core busy slow it most (measured: the layers left on
the CPU ran about ten times slower), so a slow rate points at what else is running.
**Fix:** free VRAM (another program holding the card is listed at startup), lower the GPU layers or
context to the measured fit, give the check more time with `ELI_LOAD_PROBE_TIMEOUT=<seconds>`, or
skip it with `ELI_LOAD_PROBE=0` to load your settings unchecked. A timeout is remembered for an
hour, so the next launch within that hour does not wait again.

---

## ELI quits with "Fatal Python error: none_dealloc: deallocating None"

**Symptom:** after a while (twenty minutes in one session) the window closes and the terminal shows
`Fatal Python error: none_dealloc: deallocating None: bug likely caused by a refcount error in a C
extension`, with the main thread in a Qt call such as `refresh_audit_tab`.
**Cause:** PySide6 6.12.0 on Python 3.11 and earlier takes one reference to `None` away on every Qt
call that returns nothing (`setText`, `setItem`, `addItem`, ...). When the count reaches zero Python
aborts. From Python 3.12 `None` cannot be freed, so source installs on 3.12+ never see it.
**Fix (in the code):** ELI gives `None`, `True` and `False` a large reserve of references at startup
on Python before 3.12 (`eli/core/singleton_refs.py`), so no extension can bring them to zero, and
installs on 3.11 skip PySide6 6.12.0. The release packages bundle Python 3.12 (they were on 3.11
before), and the release self-test fails when the bundled Qt loses references.

---

## Wayland: mouse clicks do nothing / ydotool errors

**Symptom:** MOUSE_CONTROL or screen locate clicks fail on GNOME/KDE Wayland; error mentions `ydotoold`.
**Cause:** `xdotool` only reaches XWayland windows. Native Wayland needs `ydotool` + the `ydotoold` daemon with `/dev/uinput` access.
**Fix:**
```bash
sudo apt install ydotool    # or your distro equivalent
ydotoold &                  # run daemon (may need uinput group)
```
Or use AT-SPI/OCR click paths for labelled controls. See `docs/CROSS_PLATFORM.md`.

---

## Clicking a link opens no browser page
**Symptom:** the server prints the URLs fine and copy-paste works, but Ctrl/right-click →
"Open Link" opens nothing.
**Cause:** broken **snap Firefox** — a `mesa-2404` auto-refresh leaves Firefox's GPU
content-mount stale (`/snap/firefox/…/gpu-2404-provider-wrapper` goes missing), so
*launching* a fresh Firefox fails silently while an already-open window still works.
**Fix:**
```bash
pkill -9 firefox
sudo snap disconnect firefox:gpu-2404
sudo snap connect firefox:gpu-2404 mesa-2404:gpu-2404
# if it's still stuck:
sudo snap refresh firefox
sudo snap refresh mesa-2404
```
Reopen Firefox once, then relaunch the server — clicks (and the auto-open) work again.
*(Nothing wrong with ELI — the URLs and server are fine; it's the snap.)*

---

## Wrong / tiny model loads instead of your usual one
**Symptom:** ELI boots on a small model (e.g. tinyllama-1B) even though settings point at
your 35B A3B.
**Cause:** a stray `ELI_GGUF_MODEL_PATH` / `ELI_MODEL_PATH` env var in your shell
**overrides config** (it wins over everything).
**Fix:**
```bash
echo $ELI_GGUF_MODEL_PATH        # if this prints a model path, that's the culprit
unset ELI_GGUF_MODEL_PATH ELI_MODEL_PATH
```
Or just switch live from the dashboard: **Settings → Model**.

---

## Server won't start / "address already in use"
**Cause:** a previous instance is still bound to the port. (When the port is held by something
that is not ELI v3, ELI v2 included, ELI v3 serves on the next free port by itself.)
**Fix:**
```bash
pkill -f "api/server.py"      # or find it: ss -ltnp | grep 8081
```
Then relaunch. ELI's web port is **8081**, HTTPS **8443**.

---

## Phone can't connect after a restart
**Symptom:** a paired phone gets 401 / "can't access the server."
**Cause:** it's carrying an old token (server restarted, or you rotated the token).
**Fix:** the token now **persists** across restarts — just re-open the current link/QR from
the **Connect** tab. To deliberately kick a lost phone off, hit **rotate** and re-pair.

---

## Phone can't connect at all (fresh pairing)
**Cause:** the firewall is blocking the port.
**Fix:** run the exact `sudo ufw allow …` lines the server prints on startup, and make sure
the phone is on the **same Wi-Fi**.

---

## Phone microphone / voice doesn't work
**Cause:** browsers block the mic (`getUserMedia`) on a plain `http://LAN-IP` page.
**Fix:** start with `--https` and open the `https://…:8443/` link on the phone; accept the
one-time self-signed "not private" warning.

---

## Model dropdown in the dashboard is empty
**Cause:** the list endpoint was being shadowed by the OpenAI-compatible `/v1/models` route.
**Fix:** already fixed — the list lives at `/v1/models/installed`. If a fork regresses it,
make sure the dashboard fetches that path, not `/v1/models`.

---

## News shows old stories as "the latest"
**Cause:** the interest-matched half wasn't recency-gated.
**Fix:** already fixed (a freshness gate drops stale niche matches). If it recurs, say
`refresh the news`.

---

## Terminal shows escape-code junk around a URL (`^[]8;;…`)
**Cause:** you're looking at a **log file** or `cat -v` output — those *always* render raw
escape codes. A live terminal renders the link normally. Not a bug.

---

## `git push` → "Could not resolve host github.com"
**Cause:** a transient DNS/network blip (ELI is offline-by-default, but git is separate).
**Fix:** just retry the push.

---

## Vision / CLIP segfaults on the GPU
**Cause:** the CLIP/vision path can segfault on some GPUs.
**Fix:** CLIP runs on **CPU** by design; keep it there. Main-model + vision hot-swap handle
VRAM automatically — don't force CLIP onto the GPU.

---

## Arch / lean distros: "attempt to write a readonly database" (portable install)
**Symptom:** on the portable Linux build, first-run DB init (Step 5) fails for the `user.*`
stores with `sqlite3.OperationalError: attempt to write a readonly database`, while
`body` / `coding_memory` / `agent` succeed in the same folder; the GUI then can't
open the memory DB and exits.
**Cause:** the folder you extracted ELI into lives on a filesystem whose locking SQLite's
**WAL journal** needs isn't supported — **NTFS, exFAT/FAT, or a network mount** (very common
for a `~/Downloads` on a dual-boot data drive). WAL returns `SQLITE_READONLY` there; the
rollback-journal stores beside it work fine, which is the tell-tale split. (This is also why
the AppImage — which stores data under `~/.local/share/ELI_v3` on your main partition — worked
while the portable build in `~/Downloads` didn't.)
**Fix:** fixed in **v2.1.19** — ELI detects a WAL-hostile filesystem and falls back to a
DELETE (rollback) journal automatically, so it runs wherever you put it. On an older build,
extract ELI onto an **ext4/btrfs** path (e.g. under your home partition) instead. Confirm your
mount with: `findmnt -T . -o TARGET,FSTYPE`.

---

## Arch / lean distros: GUI won't open — "libxcb-cursor0 is needed to load the Qt xcb platform plugin"
**Symptom:** the AppImage's engine loads (you see the `ELI v3.0` banner and the module log)
but the window never appears; it aborts with the `xcb-cursor0 … xcb platform plugin` message.
**Cause:** Qt 6.5+'s xcb platform plugin (`libqxcb.so`) links the **whole xcb-util family** —
`libxcb-cursor`, `libxcb-icccm`, `libxcb-image`, `libxcb-keysyms`, `libxcb-render-util`,
`libxcb-util` — which a minimal desktop doesn't install. **Qt's message is misleading:** it
always blames `libxcb-cursor0` even when the real missing library is a different member (on a
test Arch box the actual culprit was `libxcb-icccm.so.4`).
**Fix:** fixed in **v2.1.21** — the AppImage now bundles the full xcb-util family (in
`PySide6/Qt/lib`), so it launches out of the box on bare Arch/Debian with no extra packages.
Since PySide6 6.11 the plugin also links `libxcb-shape` and the other xcb extension libraries; the
build now reads the list from the plugin itself, bundles every one, and fails if one is missing.
On an older build, install them yourself:
```bash
# Arch
sudo pacman -S xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil xcb-util
# Debian/Ubuntu
sudo apt install libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-util1 libxcb-shape0
```
Diagnose exactly which library is missing (Qt's own trace names it):
```bash
QT_DEBUG_PLUGINS=1 ./ELI_v3-*-x86_64.AppImage 2>&1 | grep -iE 'cannot|not found'
```

---

## Running ELI on Arch

The **AppImage** is the easiest path: it brings its own Python 3.12 and every Qt xcb library, so nothing of
Arch's own is needed. Take `ELI_v2-<version>-x86_64.AppImage` from the
[latest release](https://github.com/ShadowESC95/ELI_v2.0/releases/latest), then:
```bash
U=https://github.com/ShadowESC95/ELI_v3.0/releases/download/v3.0.206
wget "$U/ELI_v3-3.0.206-x86_64.AppImage"
chmod +x ELI_v3-3.0.206-x86_64.AppImage
./ELI_v3-3.0.206-x86_64.AppImage
```
**Run it directly** (as above) so it FUSE-mounts in place: `--appimage-extract-and-run` unpacks several GB
into `/tmp`, which fails with `libz.so.1: file too short` when `/tmp` is a small `tmpfs`. If you launch it
over **SSH** into a running desktop session, prefix the command with `export DISPLAY=:0`.

---

## "ELI can't see my Ollama models" (any OS)

**Symptom:** Backend is set to Ollama but the model list is empty, or ELI reports Ollama
unreachable (`[Errno 111] Connection refused`) while Ollama is installed.

**Fix:** the usual cause is that the Ollama server is off. Press **Ollama: OFF** in the toolbar: ELI starts it and
lists its models, no terminal needed. If it cannot start (not installed, or another computer), ELI says why.
Full walkthrough: `blueprints/ollama_startup_guide.md`.

**Fix (v2.1.31): the toolbar dropdown itself was broken.** Separately from the server ever
starting, the toolbar's Ollama dropdown could sit permanently empty with the status dot stuck
on "Checking Ollama…" *even when Ollama was running and serving models perfectly*. The widget
fetched the list on a background thread and handed the result back with
`QTimer.singleShot(0, …)` — but a Qt timer started from a plain `threading.Thread` has no Qt
event loop to run on, so the callback was silently dropped and the combo was never filled. It
now hands results back over a Qt **signal**, which queues to the GUI thread correctly. The
model-pull progress dialog had the same defect (progress never advanced, dialog never closed)
and was fixed the same way. Regression-tested in
`tests/test_ollama_selector_threading.py`, including a guard that fails if a future refactor
reintroduces a timer on that path. Note this was invisible to the existing GUI tests because
they only asserted the widget *constructs* — the new tests assert models actually land in the
dropdown.

Earlier address-handling fixes (still in place) — you no longer need to do anything special
about how the host is written:

- **`OLLAMA_HOST` set the way Ollama documents it** (`OLLAMA_HOST=127.0.0.1:11434`, with no
  `http://`) used to break ELI with `unknown url type`. Scheme-less hosts, bare IPs and missing
  ports are now all understood, everywhere — client, startup picker, wizard, Settings.
- **`localhost` resolving to IPv6 first** (common on Windows) while Ollama listens on IPv4 —
  ELI now automatically retries `127.0.0.1`, so this no longer looks like "Ollama is down".
- **Ollama on another machine** was blocked by ELI's offline-by-default guard with no
  explanation. A host you configure is now treated as a deliberate local service, like a LAN
  MQTT broker, so it is allowed and the Net toggle can stay OFF.

If it is still not found:

```bash
ollama list                     # is it running, and does it have models?
ollama pull llama3.2            # pull one if the list is empty
```

Per-OS start: **Windows/macOS** — Ollama starts itself (tray / menu bar); launch "Ollama" if it
isn't running. **Linux** — `sudo systemctl start ollama`, or `ollama serve`.

For Ollama on a **different machine**, on that machine:

```bash
OLLAMA_HOST=0.0.0.0:11434 ollama serve   # listen beyond localhost
```

and allow port `11434` through its firewall. Then in ELI set **Settings → Model → Ollama →
Host** to that machine (e.g. `192.168.1.20` — the port is filled in for you).

---

## ELI dies mid-session: `double free or corruption` / `Aborted (core dumped)`

**Symptom:** the GUI is running fine, then the terminal prints a run of
`Warning: maximum number 350 of (N_VOICES_LIST = 350 - 1) reached`, followed by
`double free or corruption (!prev)` and `Aborted (core dumped)`. The whole app is gone.

**Cause:** not ELI. espeak-ng has a hardcoded `N_VOICES_LIST` of 350. On a machine with more
installed voice/variant combinations than that, `espeak_ListVoices` walks off the end of its
array and corrupts the heap. ELI reached it through `pyttsx3.init()` while listing system
voices. Because that is a **native** `abort()`, the Python `try/except` around it caught
nothing — the crash took the entire GUI with it.

**Fix (v2.1.32):** system-voice enumeration now runs in a **subprocess**. If espeak crashes, it
kills a throwaway child; ELI logs the non-zero exit and continues with no system voices listed.
Nothing to configure.

---

## The terminal floods with `Audio source must be entered before listening`

**Symptom:** thousands of identical `[AUDIO] Listen error: Audio source must be entered before
listening…` lines, a pinned CPU core, and a log that grows without limit.

**Cause:** `listen_once()` and the mic-calibration helper open `with self.microphone` on the
**same** Microphone object the background listen loop is holding. `speech_recognition`'s
`__exit__` sets `stream = None`, so when either finishes it closed the stream out from under the
running loop — which then failed on every iteration, forever, at full speed.

**Fix (v2.1.32):** the loop detects the closed stream and **re-enters** it instead of spinning,
and that error is rate-limited (once per 5s with a count) so no fault can bury the log again.

---

## ELI reports facts about you, then calls them a hallucination when you push back

**Symptom:** ELI gives a grounded profile answer, you say "wrong", and it retracts everything —
"that was likely a hallucination", "I don't have access to your personal files", "I only see the
text in this window".

**Cause:** those statements are **false**. The facts came out of `user.sqlite3`. This is the base
model's generic cloud-assistant reflex overriding what ELI actually is. There was a rule against
*inventing* mechanisms, but none against *denying real ones* — the mirror failure.

**Fix (v2.1.32):** a `NO FALSE SELF-DENIAL` rule. Push-back is not proof ELI was wrong: it must
correct the **specific** disputed field and say where the stored value came from, never retract a
whole grounded answer as imaginary. The phrases also now trip the evidence validator. A companion
rule stops "what do you know about yourself" being answered with *your* profile.

---

## A reply ends abruptly on a dangling `-`

**Symptom:** a list-shaped answer stops mid-structure with an empty bullet on the last line.

**Cause:** the generator hit its token cap just as it opened the next bullet. The truncation
detector missed it (a `-` is neither alphanumeric nor a sentence terminator, so it read as a clean
ending), and the re-generation repair is deliberately **non-quick only** — a second inference
would defeat quick mode's latency.

**Fix (v2.1.32):** the detector now recognises an orphan list marker, and the output governor
trims it in **every** mode, so a capped answer ends on its last complete line.

---

## "ELI refuses a general question with 'the net's off, I can't verify that'"

**Symptom:** an everyday advice/how-to question — *"what is the best way to eat breakfast"* —
is met with *"I can't verify that right now — the net's off … turn the Net toggle on"*, and with
the Net on it returns an irrelevant web snippet (a user saw *"Best Buy doesn't offer breakfast
recommendations"*).

**Cause:** the fact classifier matched the "**what … is**" shape and treated the advice question
as a checkable external fact (oddly, the apostrophe form *"what's the best way…"* slipped through
and answered normally). So offline it hit the honest can't-verify hedge, and online it was
web-searched — surfacing whatever the search returned.

**Fix:** two layers, no action needed on your part.
- **v2.1.25** — advice / how-to / recommendation questions ("best way to…", "how do I…",
  "how to…", "what should I…", "tips for…", "should I…") are no longer classed as external facts.
  They're answered directly from the model's own knowledge, offline, like any other chat. Genuine
  facts ("what is the capital of Japan", "how old is …", "who won …") still verify as before.
- **v2.1.26** — a *relevance gate* on web results: when a genuine fact is searched and the search
  returns topically-unrelated pages (the "Best Buy" case), ELI no longer synthesises them into a
  confident non-answer. It says it searched but couldn't find anything that answers the question,
  and asks you to rephrase or add a detail — an honest miss instead of a made-up one. Tune with
  `ELI_WEB_RELEVANCE_FLOOR` (default `0.34`; higher = stricter).

---

## Natural voice / cloning: `pip install "eli-v3[natural]"` fails with "No matching distribution"
**Symptom:** following an in-app message or older doc literally (`pip install "eli-v3[natural]"`)
fails — pip tries to fetch `eli-v3` from PyPI, where this project isn't published.
**Cause:** that string only resolves once `eli-v3` is already installed under that name from a
real index; a source checkout needs the local-path form instead.
**Fix:** from the ELI project root: `pip install -e ".[natural]"` (or `.[clone]`/`.[voice]` —
all three are aliases for the same Coqui XTTS-v2 extra). Fixed at the source in v2.1.29 — every
in-app message now shows the correct form.

## Natural voice / cloning: `ImportError: cannot import name 'isin_mps_friendly'`
**Symptom:** after installing the `[natural]`/`[clone]` extra, the first clone/natural-voice
attempt raises `ImportError: cannot import name 'isin_mps_friendly' from 'transformers.pytorch_utils'`.
**Cause:** `coqui-tts` (latest release, 0.27.5) still calls a `transformers` helper that existed
only as an old Apple-MPS `torch.isin()` fallback and was removed in `transformers>=5` — the exact
version ELI's own lock file pins for the rest of the stack, so downgrading transformers isn't an
option.
**Fix:** fixed in v2.1.29 — `eli/perception/tts_xtts.py` restores the function with a lazy compat
shim (plain `torch.isin()`, identical behaviour off MPS) before `TTS` is imported. No action needed
on an up-to-date checkout.

## Natural voice / cloning: hangs or `EOFError` on first use
**Symptom:** the very first clone or natural-voice synthesis after installing the extra either
hangs indefinitely or raises `EOFError: EOF when reading a line`, and the GUI/voice command
silently falls back to a normal voice instead.
**Cause:** `coqui-tts` gates the first XTTS-v2 model download behind an interactive y/n terminal
prompt (agree to the non-commercial Coqui Public Model License, or confirm a paid licence). ELI's
GUI has no terminal for that prompt to read from.
**Fix:** fixed in v2.1.29 — `tts_xtts._get_model()` sets `COQUI_TOS_AGREED=1` before loading,
which is always the correct branch here (a local, personal voice, never redistributed by ELI). No
action needed on an up-to-date checkout; using this feature at all implies agreeing to the
non-commercial CPML (a commercial deployment needs a separate paid licence directly from Coqui).
**Since then:** ELI v3, sold under its own licence, carries no XTTS-v2 engine and agrees to the CPML
for nobody; Qwen3-TTS (Apache-2.0) speaks cloned voices.

## Natural voice / cloning: `ModuleNotFoundError: No module named 'torchaudio'` (or `torchcodec`)
**Symptom:** `xtts_available()` / a clone attempt fails with a missing `torchaudio` or `torchcodec`
import, even though `coqui-tts` installed successfully.
**Cause:** `coqui-tts` doesn't declare `torch`/`torchaudio`/`torchcodec` as install dependencies
(same reasoning as ELI's own `training` extra — a GPU build must match your CUDA, so it can't be
hard-pinned), but genuinely needs all three at import time.
**Fix:** fixed in v2.1.29 — the `clone`/`natural`/`voice` extras now pull in `torch`, `torchaudio`,
and `torchcodec` themselves, so a plain `pip install -e ".[natural]"` on a fresh machine resolves
everything together. If you already had a bleeding-edge `torch` installed *ahead* of the latest
published `torchaudio`/`torchcodec` (e.g. a nightly build), install the matching version manually
from `https://download.pytorch.org/whl/<your-cuda-tag>` — same pattern as the main `torch` line in
`requirements.txt`.

---

*House rule: when a new error bites, add it here — symptom, cause, and the **exact** commands
that fixed it. Future-you will thank present-you.*


## A community plugin won't install

ELI refuses at the first stage that fails, and the dialog names it:

| Stage | Meaning | What to do |
|---|---|---|
| `listing` | the registry entry is malformed | the publisher must fix their manifest |
| `payment` | paid plugin, no licence key stored | buy from the publisher, then enter the key |
| `download` | source URL unreachable | check the URL, and that networking is on |
| `integrity` | **checksum or signature mismatch** | do not retry — the file does not match what the listing described |
| `code` | uses a capability it never declared | the publisher must declare it; do not force this |
| `malware` | a scanner found malicious indicators | do not install |
| `dependencies` | wants PyPI packages | approve separately with the pip-inclusive button |
| `consent` | nothing was available to ask you | install from the GUI, not headless |

An `integrity` or `malware` refusal is not a bug to work around. Both mean the file
on the server is not the file the listing promised, or is actively hostile.

## A plugin is installed but does nothing

Installed plugins arrive **switched off with no permissions granted** — that is
deliberate. Enable it in Settings ▸ Advanced ▸ Open Marketplace, under Installed. It will then ask, one
capability at a time, the first time it needs each one.

If you chose **Never allow** for a capability, the plugin is never asked again and
will keep failing silently at that step. Revoke the decision under
Permissions in the same window to be asked afresh.

## A plugin asked for nothing and was denied anyway

Permission requests **fail closed** when there is nothing to ask: a headless run, the
API server, or a scheduled overnight task. That is intended — a plugin must not gain
a capability by running at 3am. Run it once from the desktop GUI and choose
**Always allow** if you want it to work unattended.

## An MCP server was added but has no tools

Run the doctor (Settings ▸ Advanced ▸ Open Marketplace, or `eli.plugins.mcp.doctor()`). It reports
each configured server with the exact fault:

- **runtime missing** — `npx`/`uvx` is not installed or not on PATH. The message
  names the install command for your platform.
- **handshake timeout** — the process started but never answered MCP `initialize`.
  Usually the wrong command, a missing argument, or a required environment variable.

Note that installing already runs a real handshake, so a server that was accepted
did answer at least once. There is exactly one config file —
`mcp.config_path()` — and ELI reads no other; a previous config from a different
host will not be picked up.

## "ELI is offline" but a plugin still reached the internet

Expected, and important to understand. `netguard` patches Python's socket layer
**inside ELI's process**. An MCP server, a `pip` install, or any other child process
has its own network stack and is not affected. ELI's offline switch does not stop
them and ELI cannot see what they send. Only install MCP servers you trust with
that. See `security.md` §17.

## Training says my GPU can't do it

Read the sentence — it names the shortfall and the fix, e.g. *"6.37 GiB free but
this run needs ~9.04 GiB."* Options, in order of effort: close what is using VRAM,
lower the sequence length in Advanced, install `bitsandbytes` for 4-bit training, or
pick a smaller base model. CPU training works but takes hours to days, which is why
it is never selected silently.


## "Install" opened a review dialog instead of just installing

That is the design. The one-click path proceeds only when there is nothing to decide.
It stops, and names the reason, when: the scan is not clean, the listing has no
checksum, the plugin wants permissions, it installs PyPI packages, it costs money, or
its download URL is plain `http`. Missing optional scanners and an unsigned plugin do
**not** stop it — they are reported afterwards.

## A plugin is enabled but raises PermissionError

Runtime enforcement is doing its job. `eli/plugins/sandbox.py` blocks an operation
whose capability the plugin's manifest never declared — including one made by
importing `socket` or `subprocess` directly rather than through ELI's API. The message
names the plugin, the operation and the missing capability.

If the plugin genuinely needs it, the publisher must declare it in the manifest; there
is deliberately no way for you to grant a capability the plugin never asked for.
`ELI_PLUGIN_SANDBOX=0` leaves enforcement out, and then only the plugins that ship with
ELI load at all.

## A registry or download was "refused for safety"

`netguard.safe_fetch` refuses URLs that are not http(s), and hosts that resolve to
loopback, private, link-local or reserved addresses — including after a redirect.
This stops a listing you do not control from pointing ELI at your own machine or LAN.

If it is your own registry on your own network, add it as a source: `add_registry`
detects a local address, records the exception explicitly, and warns you. A public
registry that then redirects somewhere private is still refused.

---

## ELI did something I did not ask for, in the middle of a sentence about something else

**Symptom:** a long message that mentions an app or a command ("...you did not open spotify or
play any song just now, you need to stop lying to me...") stops what is playing, pauses a
player or opens a settings panel. Or a "yes" to ELI's question runs steps taken from its own
explanation.

**Cause:** the last routing stages match on words wherever they stand, and the reader of ELI's
own offers took a sentence of narrative ("Spotify received that stop signal, paused the
track, ...") for a step.

**Fix (v3.0.133):** a command that changes something is carried out only from a sentence that
tells ELI to do it. A message is read sentence by sentence: the commands in it are carried out,
and the rest is answered. `eli/runtime/command_splitter.py`, `route_contracts.fits`.

---

## ELI said it had done something and it had not

**Symptom:** "Spotify is opening now.", "Done. Playing ...", "Scanning `/home/...`
(Waiting for system execution output...)", "Project `X` initialized." with nothing happening.

**Cause:** the message was answered by the model alone, and a model asked to do something
writes that it did.

**Fix (v3.0.133):** on a turn in which nothing was carried out, a sentence that reports an act
on the machine is removed and the reply ends "Nothing was carried out in this turn." If you
see that line, the request did not reach a command: say it as an instruction on its own
("open spotify"), or tell ELI which app, file or site you mean.

---

## "open nasa website" answered "not installed, install it?"; "open that website" searched for the words

**Cause:** the target was taken for an application, and a made-up name was offered for install
although no package source had it. "that website" was passed to a search as it stood.

**Fix (v3.0.133):** a site is opened by its address. An address you give is used as it is; a
name ("nasa website", "the bbc's home page") is looked for in the conversation and then on
the web; "that website", "the second link", "open it in the browser" point at addresses
already in the conversation. When no address is found ELI says so and opens nothing. An
install is offered only when a package source on your machine has the application.

---

## "maximise browser" changed ELI's own window, or nothing came back

**Cause:** there was no rule for maximising a named window, the intent model resolved it
without the name, and the command then ran on the window in front, which is ELI's when you
type into it.

**Fix (v3.0.133):** "maximise firefox", "fullscreen the browser", "minimise the browser window",
"switch to firefox" keep the window they name. "switch to the futurama tab" raises the window
showing that tab; a tab that is not in front in its window cannot be reached from outside the
browser, and the reply says so. On a Wayland session without `kdotool` or `wlrctl`, other
programs' windows cannot be moved at all: the reply says that as well.

---

## I gave ELI a folder and it asked me to run `ls` and paste the output

**Fix (v3.0.133):** a file or folder written as a path in your message is looked at before the
model answers: the reply has in front of it how many files there are, of what kinds, where,
and the newest by name, and the documents in the folder (PDF, DOCX, ODT, EPUB, text) are read
into the document index, newest first. A large folder is read behind the conversation; ask
again after a minute for passages from files that were still queued. Scripts and data files
are listed, not read: ask for one by path ("read /path/to/run.py").

---

## A short remark took half a minute before the reply started

**Cause:** a message under six words was always sent to the intent model first, which needs
its whole action catalogue in the prompt (about 2,400 tokens).

**Fix (v3.0.133):** a short remark with no question, no command verb, no request and no word in
common with anything ELI can do ("doing well, good one") goes straight to conversation.

---

## Normal mode takes two or three minutes to answer even a short remark

**Cause:** Normal mode makes two passes, a private scratchpad and then the answer, and each one
read the whole prompt (persona, rules, retrieved evidence: about 7.5k tokens). On a hybrid model
such as Qwen3.6-35B-A3B llama.cpp cannot reuse a shared start of a prompt, so the second pass
paid the full read again (about 65 s on an RTX 2060 SUPER with the experts in RAM). The two
passes were also given slightly different system prompts.

**Fix (v3.0.135):** both passes get one system prompt, and the model's state at its end is kept
between them, so the second pass reads only its own message: 3.2 s instead of 63.8 s, with the
same answer. The intent resolver keeps the state of its action list the same way (2.5 s instead
of 22-27 s after the first call of a session). The first pass still reads the whole prompt once.
`ELI_PROMPT_STATE_REUSE=0` turns this off.

**Fix (v3.0.183):** the next turn's first pass no longer reads the part every turn shares
either. The state is also kept where a turn's prompt stops matching the turns before it, and the
system prompt puts what stays the same first (the persona, the profile, the self-model, the
grounding rules and the common guards) and what the message chose after it. The self-model was in
every prompt three times, and is in it once. A small hybrid model's third turn read 39 of 891
tokens instead of all of them, with the same words.

---

## Voice input never works: `transcription failed: TypeError: open() got an unexpected keyword argument 'metadata_errors'`

**Cause:** the packaged app's build installed the newest of each package instead of the locked
versions, and took PyAV 18. faster-whisper 1.2.1 opens a recording with PyAV and passes an
argument PyAV 18 no longer takes, so every transcription failed. Source installs were not
affected: the installers keep to `requirements.lock.txt`.

**Fix (v3.0.137):** ELI reads the recording itself and hands faster-whisper 16 kHz samples, so
faster-whisper never opens a file. The release build now installs under the lock as well
(`packaging/lock_constraints.py`), and the packaged app's `--selftest` checks that a recording
can be read for speech input. Since then no release carries PyAV at all (its wheels' FFmpeg holds
x264 and x265, under the GPL; `packaging/gpl_sources.py`, LEFT_OUT): ELI reads WAV, FLAC, Ogg and
MP3 itself and anything else through the system's `ffmpeg` program when there is one
(`eli/perception/audio_samples.read_mono`), and the web page sends a WAV its browser decoded.

---

## The first message after start-up takes minutes and the model loads a second time

**Cause:** the settings named one model (for example a 7B) and the model picked in the start-up
dialog was another. Before the first reply ELI compared the two, called the difference a broken
"persona lock", and loaded the model again.

**Fix (v3.0.137):** the model in memory is the one ELI answers with; a different file in the
settings is not a fault, and the model is loaded again only when none is loaded.

---

## ELI's voice: `PortAudioError: Error opening OutputStream: Invalid sample rate`

**Cause:** some sound devices (a USB headset's ALSA device, for one) take only their own sample
rate, and the voice is made at 22,050 Hz. Playback fell back to the system player, without the
avatar's lip movement.

**Fix (v3.0.137):** when the device refuses the voice's rate, the voice is resampled to the
device's own rate and played there.

---

## The voice reported usage to Microsoft

**Cause:** the voice (Piper then, Kokoro now) runs on onnxruntime, and onnxruntime 1.30 sends usage
telemetry to Microsoft from native code that the network guard cannot see. Every time ELI spoke,
it queued events in `~/.cache/Microsoft/DeveloperTools/.onnxruntime`.

**Fix (v3.0.138):** the library telemetry switches (`ORT_DISABLE_TELEMETRY` and the others) are set
when ELI starts, and every program ELI starts inherits them. Hosts that only collect telemetry are
refused by name in `netguard`, even with the Net switch on.

---

## Starting the AppImage removed other ELI products from the app menu

**Cause:** the AppImage's menu set-up deleted every `eli*.desktop` entry (v2's, ELI Legal's, ELI VR's)
before writing its own. It wrote those under v2's file names and pointed the generic
`~/.local/bin/eli` at itself. The uninstaller removed every ELI entry too.

**Fix (v3.0.138):** v3 writes `eli-v3*.desktop`, the `eli-v3` icon and the `~/.local/bin/eli-v3`
command, and it replaces or removes only its own entries. The generic `eli` command is removed only
when it is a v3 AppImage's own. The same fix is in v2 2.5.17.

---

## v3 used folders and temp files other ELI versions use

**Cause:** an installed v3 kept its data in `~/.local/share/eli`, `~/.config/eli` and `~/.cache/eli`.
A few files had generic fallbacks (`~/.eli/`, `~/.eli_user_id`) or relative `artifacts/` paths.
Locks, sockets and logs in the temp folder had the same names in v2 and v3, so with both running,
v2 speaking muted v3's microphone.

**Fix (v3.0.138):** everything of v3's is under `ELI_v3`, temp files are named `ELI_v3-...`, and the
terminal command is `eli-v3`. Older generic folders are left as they are.

---

## A statement beside a question was carried out as a command

**Symptom:** a message that gives some material and then asks about it ("Note: the blue crate
holds bolts. Which crate holds the bolts?") writes a note; a puzzle about switches and a lamp
goes to the smart home; "repeat exactly" in a request for text sets the player to repeat; a
sentence about a transcript starts a transcription.

**Cause:** beside other sentences, any sentence that was not about "you" or "it" was taken for
an instruction, and the repeat and transcribe rules matched their word anywhere.

**Fix (v3.0.167):** a sentence among others is an instruction only by its form: it asks ELI
("could you ..."), starts with what to do ("open ...", "go search the web"), or is made of
command words only ("volume down"). `command_splitter.tells_by_form`, `route_contracts.fits`.

---

## "normal" from an API caller ran with no reasoning stage

**Cause:** `engine.process` compared the mode it was given with the internal keys, so a caller
passing a public name got the generic profile.

**Fix (v3.0.167):** the mode is turned into its one key first (`reasoning_modes.canonical_mode`).

---

## A second ELI window opens, or ELI will not start after a crash (packaged app)

**Cause:** one window at a time was kept by a file holding the process number. On Windows the
check for a live process sent Ctrl+C to it, and after a crash the file stayed behind.

**Fix (v3.0.168):** the lock is one the system holds on a file (`msvcrt` on Windows,
`fcntl` elsewhere) and lets go of when the process ends, however it ends.
`ELI_ALLOW_MULTI_INSTANCE=1` allows more than one.

---

## "pause" answered "No model is loaded yet"

**Cause:** with no model loaded the window refused every message, though the engine runs
pause, next and volume without one.

**Fix (v3.0.168):** a command that needs no model is run at once, with no model loaded as
well as while one is loading or a reply is coming.

---

## A YouTube play reached the network with the Net toggle off

**Cause:** `yt-dlp` and `mpv` are other programs and fetch the stream themselves, past ELI's
socket guard.

**Fix (v3.0.168):** offline, they are not started, and ELI says the play did not happen
because it is offline. A play that failed is listed in "what did we play" as asked for and not
played, not as a search that opened.

---

## "Could not open me a sense of how tides work … not installed on this machine"

**Cause:** every chat message went to the install-offer reader first, and it took the rest of a
sentence starting with get, start, open, set up or download as an app's name. While an install
offer was open, any "install/download/get …" was read as the answer to it, so "get the news at
7am" went to the offer.

**Fix (v3.0.169):** an open offer is answered only by naming what was offered; in conversation
only an app this machine has or a package source offers is answered as one, never "get …" or
"open …"; words with spaces between them are looked up as no package, and "it" or "that" as no
app ("install it" said "it appears to be already installed").

---

## "open with a short story…" opened an app; "run me through…" ran a shell command

**Cause:** three rules turned a free name into an app, each with its own test of a name, and
the "run" rule ran anything after "run" as a command.

**Fix (v3.0.169):** they ask the command language's reading (`command_parser.app_to_open`,
`names_an_app`); "run …" runs a command only when it is said to be one or names a program on
the machine.

---

## ELI VR closed, but ELI still says it is in its world

**Cause:** the session was ended by an await in the world link's handler. A handler cancelled as
the link closed (a server stopping) had that await cancelled too, and the job was dropped before
a thread took it.

**Fix (v3.0.170):** the session is ended on a thread of its own when the link closes, whatever
happens to the handler.

---

## A test lane read the checkout's own `artifacts/state.json`

**Cause:** the executor fixed its state file's path when it was imported, so a data folder set
afterwards was not followed.

**Fix (v3.0.170):** the path is asked for when the file is used. `tests/test_core_paths.py` lists
the modules that still fix a store path at import, and fails on a new one.

**Fix (v3.0.171):** none is fixed at import any more: the settings, training runs, job queue, system
index, test drafts, personal-memory report and the window's folders are looked up when used,
and `tests/test_core_paths.py` fails if a module fixes one again.


---

## The packaged app embeds and answers far slower than the processor allows (its engine ran SSE2 code)

**Cause:** every release job sets `SOURCE_DATE_EPOCH`, which turns llama.cpp's tuning for the build
machine off, and nothing else named a target. The Linux and Windows apps' engine ran SSE2 code
only, with no AVX, AVX2 or FMA: an embedding took about 15 times as long as with AVX2. The Mac
app's had no dot-product instructions. Nothing before a release used the engine: the `--selftest`
imports modules.

**Fix (v3.0.182):** the Linux and Windows apps carry one CPU backend for each level of x86
instructions and ggml loads the best the processor runs; the Mac app is built for Apple M1
(`docs/RELEASE_PIPELINE.md`, "The engine's CPU code"). ELI's own calls into ggml reach the libraries
llama.cpp uses, never a copy opened by name. Each build then runs the built app on
`packaging/pyinstaller/use_check.py`: the embedder, the voice, speech input, the wake word's
features, the memory index and PyTorch in one process, and the build fails when llama.cpp's CPU code
does not use the instructions the runner has.

---

## ELI credited the user with its own words, and the guard against it was never in the prompt

**Cause:** the rule against attributing ELI's turns to the user (`CONVERSATION ATTRIBUTION`,
`kernel/prompt_rules.py`) is put in only when ELI's own turns are in the history, and that was read
as a line starting `ELI:`. Every history line now starts with its timestamp (`[today 20:26] ELI:`,
`- [today 20:26] assistant:`), so no line matched and the rule was left out of every turn. The
`NO FALSE SELF-DENIAL` rule also opened "The mirror of the rule above", and the rule it meant is put
in only for questions about how ELI works: on most turns "above" was another rule.

**Fix (v3.0.183):** a history line is read past its list mark, timestamps and label notes, so the
rule is in whenever ELI's turns are; no rule refers to another by where it sits. The rules most
turns carry come before the ones a message sets off, so two turns' prompts begin alike through them.

---

## Inkling 2 Mini answered with its reasoning, three times, and then gave up

**Cause:** its template thinks at an effort of 0.9 unless told otherwise, and ELI only knew the
`enable_thinking` switch; its reasoning markers are control tokens that a reply read plainly leaves out,
so the reasoning and the answer arrived as one run of words.
**Fix (v3.0.184):** a template's effort level is its thinking switch, a reply that should not reason opens
in the model's answer channel, and control-token markers stay in the reply so the reasoning is taken out
(`inference_and_hardware.md`, "Each model is prompted in its own format").

---

## A reply carried "__MAIN_REPLY_DONE__", said things twice, or left "1. 2." behind

**Cause:** the claim check held the engine's end-of-reply mark with the last sentence; saying that a
promise was not kept wrote a second reply with a reply's whole budget, repeating itself and promising
again; a rewording split "1." off as a sentence of its own and kept it when its item was dropped.
**Fix (v3.0.184):** the mark passes the check on its own; the wording of an unkept promise has a few times
the fact's room, and what it said already or promises again is left out; rewordings are split as the live
check splits them, so an item goes with its number and a lead-in with no items left goes too.

---

## "You chose a 29/12 split" when the split was on automatic

**Cause:** the start-up window's share boxes showed 50 % each on automatic, whatever the plan chose.
**Fix (v3.0.184):** on automatic the boxes show the split the plan chose, and the plan notes how it filled
each card ("automatic split, each card filled to its free memory: …") and why the first layers weigh less
when their experts are in RAM.

---

## ELI quoted lines of its own code that do not exist

**Cause:** asked where the GPU split was set, a reply gave "core/hardware_profile.py, Line 143" and a file
runtime/llm_engine.py; the claim check held paths to the disk but never quoted code to the file.
**Fix (v3.0.184):** a file of ELI's own code named in a reply, and code quoted from it with a line, are held
to the code (`self_claims._against_the_source`); a file that is not ELI's is not ELI's to check.

---

## A licence number entered as a key: "license key format is invalid"

**Fix (v3.0.184):** a licence number is told apart from a key, and the answer says so and gives this
computer's activation code to send for the key (`licensing.activation.is_licence_number`).

---

## A generated script never opened

**Cause:** generated scripts, and .py files double-clicked in Files, went to a main IDE whose tab was never
built: "no attribute 'code_editor'".
**Fix (v3.0.184):** they open in the Labs IDE, else as text.

---

## A plugin from the marketplace ran while the plugin sandbox was not running

**Cause:** the plugin manager logged a failed sandbox install at debug level and loaded every plugin anyway;
`ELI_PLUGIN_SANDBOX=0` did the same on purpose, and the boot loader imported plugin folders unchecked.
**Fix (v3.0.185):** a plugin that does not ship with ELI loads only while the sandbox enforces
(`sandbox.may_load`); otherwise the log and the enable answer say why it did not.

---

## A plugin pressed keys, showed notifications or played sound without asking

**Cause:** those three permissions were asked about but not enforced, and the consent text said so.
**Fix (v3.0.185):** ELI's input, notification and sound functions carry their permission
(`sandbox.entry_point`), like the clipboard, screen, camera, microphone, memory and model ones; a granted
call's own helper programs no longer also need "run other programs".

---

## An MCP server ran with my whole account on macOS or Windows

**Fix (v3.0.185):** macOS servers are contained by Seatbelt; a server ELI cannot contain (Windows, Linux
without user namespaces) starts only after its own "Allow without containment" answer, recorded and void
once the server changes. See `mcp.md`, "Containment".

---

## ELI hung on an MCP server that stopped answering

**Cause:** the client and the install probe read with a blocking `readline()`, and the probe read the
server's stderr to its end; the timeout was only checked between lines.
**Fix (v3.0.185):** reads are on a thread with a deadline, writes are watched, and a server that misses its
deadline is stopped with everything it started; the failure says what it last printed.

---

## A goal's proposal was approved by itself

**Cause:** an action class the approval engine did not know, or none, became `observe-only`, which is
approved automatically.
**Fix (v3.0.185):** an unclassified action waits for the user's yes, Full Control included.

---

## An MCP client allowed "control" could do everything, and a SEQUENCE carried any step

**Fix (v3.0.185):** MCP clients get what the owner grants, by category or by name, and every action and
step is checked where it runs by the one authority gate, which records its decisions
(`security.md` §22). `ELI_MCP_ALLOW_CONTROL=1` and the old switch no longer grant anything.

## A reply about ELI's speed lost true sentences ("the record timed it at …")

**Symptom (3.0.186):** asked why it was slow, ELI's answer showed figures straight from its GPU
report (8,872 MiB used, 48 layers on the GPUs, "191 s total"), and the log said each was dropped as
something "neither the load nor the reading shows".
**Cause:** a report told in words is written outside the orchestrator, and its claim check read the
evidence of the last turn the orchestrator ran, not the report it was written from. The check also
put "191 s total" on the writing, rounded "1.1–1.3 tokens/s" to whole numbers, did not know the
loader's "48/48 layers" of a looped model, and took the user's own "12 minutes", said back in quotes,
for an invention.
**Fix:** the claim check reads the turn's own evidence (`self_claims.note_evidence`; the orchestrator
notes its context on the turn), and the four readings hold as said.

## The GPU report said "room for 44,303 more tokens" while one card was nearly full

**Symptom (3.0.186, two GPUs):** "Spare: 4413 MiB, room for about 44303 more tokens of context",
next to "Loaded BELOW request … reduced to fit available VRAM".
**Cause:** the spare memory of both cards was added up, though more context needs room on every
card in its share of the layers; and the reason for a reduced load was a fixed sentence.
**Fix:** the report gives each card's spare memory and the context the fullest card allows, and
leaves why a load was reduced to the load plan's own notes.

## Replies took minutes with a mixture-of-experts model on two GPUs

**Symptom:** a large mixture-of-experts model (here a looped Q8 model) loaded with every layer on
the GPUs, yet read its prompt at about 11 tokens/s and wrote about 1 token/s; the load plan's notes
said "18.3 GB of this model stays in RAM … and 13.4 GB of RAM is free: the rest is read from the
disk again for every reply".
**Cause:** a **Manual** GPU split (`tensor_split`, here 50/50) shares the model's blocks, not its
weight; on a looped model all its real layers sat on the first card, so every layer's experts had
to stay in RAM, more than RAM could hold.
**Fix:** choose **Automatic** in the start-up window's GPU split (each card filled to its free
memory), a smaller quantisation, or a shorter context; the load plan's notes say which applies.

## "shut … up" closed an app; a complaint played music; a question started an audit

**Symptom:** "shut the fuck up eli.." closed an app called "eli"; "half right, you did not play the
album on youtube…" played a search; "what's the deal with this memory diagnostic bench?" ran the
runtime audit; "what is your generation v eval tk/s?" went to plain chat.
**Cause:** "shut" was read as close wherever its particle stood; a remark in front ("half right")
hid that the sentence was about what happened; the audit's name and "diagnostic" were matched
anywhere in a message; token rates were not among the runtime's words.
**Fix:** a phrasal verb is another verb wherever its particle stands; a remark followed by what
happened tells ELI nothing to do; the audit's name counts said alone or with a verb; token rates
are in the runtime explanation's `explains` words.


## A model file failed with "unknown model architecture" or "unknown pre-tokenizer type"

**Symptom (3.0.186):** Qwen4 (`qwen4exp`, pre-tokenizer `qwen4`) and MiniCPM5 (`minicpm5_moe`) did not
load; v2.5.43 also refused Inkling 2 (`inkling2_loop`) and qwen35 files with fused gate and
beta/alpha tensors.
**Cause:** ELI's llama.cpp predated them.
**Fix (3.0.187):** llama.cpp v1.1.1 (build 0.3.38.2) reads every one of them. Which files this
machine's llama.cpp opens is listed by `python -m eli.runtime.gguf_runtime_report`.

## A video, speech or image GGUF was taken to llama.cpp

**Symptom:** chosen by path, a video model (`ltxv`) and a speech model (`haru`) went to llama.cpp, and
the answer was that "an ELI release with a newer llama.cpp may run it".
**Cause:** the check that tells a chat model from a file that is not one was not asked before the
load, or by the start-up window's preview.
**Fix (3.0.187):** what the file is comes from its own metadata (no tokenizer, its keys and the model
classes its configuration names; pooling; `clip.*`) and is said before anything is loaded.

## A reply read out the profile, described the conversation, or was only "END OF THINKING"

**Symptom:** small models answered with the user profile ("User manages …; User is named …"), with
an account of the prompt ("It appears you are asking for a response to the user's greeting. Keep in
mind that ELI is designed to …"), with lines of the conversation's record ("[20:19] You: …"), or with
"END OF THINKING" alone.
**Cause:** the check for a reply that reads its prompt back caught a sentence only when it was a line
of the prompt word for word.
**Fix (3.0.187):** a reply whose start is in the prompt's register is held and the model asked again
(`reply_check`); a sentence mostly made of the prompt's wording, telling of the user or of ELI in the
third person, or copying the record's lines is not served (`self_claims`).

## Told "that is not true", ELI agreed with its own claim

**Symptom:** the user quoted ELI's sentence and said it was not true; the reply began "Exactly …".
**Cause:** the correction was answered from the quoted words alone, so the model was asked about the
claim, not about the correction.
**Fix (3.0.187):** the correction is answered as written, a quote of ELI's own words is named as what
is disputed, and the reply being corrected is seen even before it is stored.

## "Think: ON" did nothing in Quick mode

**Symptom:** the button showed ON, the model did not think, and it then said it was thinking.
**Cause:** Quick mode switched thinking off whatever the button showed.
**Fix (3.0.187):** the button decides in every mode. Since then the model thinks only while the button is
on: it starts off (a new install, a run without the window) and no mode changes it.

## ELI brought up old or sensitive subjects unasked

**Symptom:** weeks-old requests were raised as current topics, and asked what had been going on in
the last few hours, a model raised a sensitive memory from months before.
**Cause:** profile facts reached the prompt with the user's old words kept as their evidence, and
keyword retrieval put any matching memory in the prompt.
**Fix (3.0.187):** profile facts reach the prompt without those words, and a memory of a death,
self-harm, illness or abuse reaches it only when the user's own words touch the subject, or with a
note not to raise it when they name someone it names.

## A reasoning model's thinking was shown as its reply

**Symptom (3.0.187):** with Think on, Qwen4, MiniCPM5 and qwen35 fine-tunes answered "The user asks: … 42.42"
or "Thinking Process: 1. Analyze the request …".
**Cause:** their templates open the reasoning at the end of the prompt (`<think>`), so ELI found no
reasoning markers in them; the reply began inside the reasoning, and its closer is a control token left out
of the text.
**Fix (3.0.188):** the opener the prompt writes is found, the reply is read as starting with it (the closer
shown), and the reasoning is taken out of streamed and whole replies alike; a reply that never closed its
reasoning shows none of it and is asked again without thinking.

## A model in the format before GGUF was called truncated or corrupt

**Symptom:** a GGML file (`.bin`, llama.cpp's format from before August 2023) was refused as "not a valid GGUF —
the download is truncated or corrupt".
**Cause:** any file without GGUF's magic number was taken for a broken download.
**Fix (3.0.189):** the old formats' magic numbers are read; such a file is named as GGML before anything loads,
with how to get a GGUF of it (the model's GGUF version, or llama.cpp's `convert_llama_ggml_to_gguf.py`).

## "Let's continue to work together" was kept as an offer to resume a task

**Symptom:** a reply ending "Let's continue to work together seamlessly and productively" was stored as an offer, so a
"yes" next would have resumed a task; after "What's next?" or "How can I help?" the next message was never read as
talk and went to the model's guess at an action.
**Cause:** ELI's own sentence was routed with its lead ("let's"), and "continue" read as resuming a task; and a
question a reply only closed on counted as something left open with a reader of its own.
**Fix (3.0.189):** a statement of ELI's that is only conversation is no offer, and only an offer, a detail an
action asked for or a listing keeps the next message from being read as talk (`pending_proposal.has_a_reader`).

## In a conversation, "shut down the pc" or "make a folder" needed no wake word

**Symptom:** with conversation mode on, "could you shut down the pc", "restart my laptop" and "make a folder called
projects" went through without the wake word (a television or another person could say them); "shut down firefox"
did nothing; "browse reddit" went to chat.
**Cause:** the voice gate kept its own list of verbs as prefixes ("shutdown", "create folder"), and a request in
front of one ("could you") hid it; the parser read "shut down" as "shut" with "down" as a particle and had no
"browse".
**Fix (3.0.189):** the gate asks the parser what a sentence acts on (`command_parser.acts_on_the_machine`): apps,
windows, files, installs, the shell and the machine's power need the wake word in a conversation, whatever is said
in front. "Shut down" is the machine's power when the machine is said and closes an app otherwise; "browse" opens
what it names.

## A conversation sent as a list of messages was answered from its first line

**Symptom:** through the API (and the model check), a model answered the first turn again: "Hello! 42" to "and that
number doubled?".
**Cause:** every turn was joined into one message, ELI's own replies marked "ELI said previously".
**Fix (3.0.189):** the last user message is the one asked; the earlier turns are laid out as ELI's chat path lays
them (`session_continuity.build_inline_exchange_block`).

## A document "saved and opened" held nothing; "save that as a document" became a memory

**Symptom:** asked to save a document with no text, ELI wrote "*Document generated by ELI.*" and said it was saved
and opened; "save that as a document" stored the words "as a document" as a memory.
**Cause:** two writers saved given text as a document, one of them with a placeholder; DOC_GENERATE, catalogued as
another name for drafting a document, only saved text; no reading took "save that" to mean ELI's own reply.
**Fix (3.0.189):** one writer for text given, which refuses without it; GENERATE_DOCUMENT, CREATE_DOCUMENT and
DOC_GENERATE draft a topic with one handler; and "save that as a document", "put your answer in a file" save ELI's
last reply, titled by its first line. The intent resolver is offered the same action names and descriptions as
before: taking CREATE_DOCUMENT out of its list and rewording DOC_GENERATE moved its answers on unrelated sentences
(measured with two models, each sentence routed alone).

## "Save that to my notes" and "save that as report.md" became memories

**Symptom:** "save that to my notes" was stored as a memory reading "to my notes", "save that as report.md" as one
reading "as report.md"; "save the page" and "save my progress" were stored as memories too.
**Cause:** the memory rule read every sentence starting with "save" as something to remember.
**Fix (3.0.189):** the parser reads "save" with what follows: ELI's reply into the notes, or into a document under
the name and format given; a thing named with nothing to put in it ("the page", "the game") is neither a memory nor
an empty file; a statement after "save" ("save that my car is blue") is still remembered.

## "No thank you" opened an app called "thank you"

**Symptom:** after "Do you want me to open the website instead?", "no thank you" opened an app named "thank you";
"nah, never mind" and "no, I'm good" re-ran the last command on those words.
**Cause:** a "no, X" right after a command is read as a correction naming a new target, and turning an offer down
has the same shape.
**Fix (3.0.189):** a message made only of declining words ("no thanks", "not now", "I'm good", "maybe later") turns
the offer down; "not that one, the blue one" still names the blue one.

## "Yes" answered the first of two offers in one reply

**Symptom:** a reply asking "Do you want me to open the website instead? … Do you want me to check the logs
instead?" was answered "yes", and ELI opened the website.
**Cause:** every offer in the reply was kept, and the first one was taken.
**Fix (3.0.189):** a "yes" answers the offer the reply asked last; numbered steps can still be picked by number.

## "Speak in full" spoke the words "in full"

**Symptom:** after a one-word answer, "speak in full" made ELI say "in full" aloud; "speak english", "say that
again" and "say something" were spoken the same way.
**Cause:** a rule took everything after "say" or "speak" as the words to say.
**Fix (3.0.189):** the parser reads "say" and "speak": the words after "say", or quoted after "speak", are said; how
to speak, what was said before and things to talk about go to the conversation.

## "No, still not opened" opened a web address "still not opened"

**Symptom:** after a site failed to open twice, "no still not opened" tried to open the address "still not opened".
**Cause:** "no, X" right after a command redid the command on X, and nothing asked whether X named anything.
**Fix (3.0.189):** how an action went ("still not opened", "nothing happened", "it won't load") names nothing to
redo it on; it is read with the words that already said an action didn't happen.

## "What did you actually search for?" searched again

**Symptom:** asked what it had searched for, ELI ran a web search for "what did you actually search for".
**Cause:** "did you actually …" is read as doubt that something ran, to be redone, even after "what".
**Fix (3.0.189):** a question about what was done ("what did you actually …", "which file did you even …") is
answered, not redone.

## A one-word message typed in the web page was asked about again

**Symptom:** typing "thanks" in the web page or ELI VR got "I only caught 'thanks' — could you say that again?".
**Cause:** the question is for speech, where one word can be all that was caught, and only the desktop window said
when a message was typed.
**Fix (3.0.189):** the server keeps what its own speech-to-text last heard from each caller; a message that is that
text was spoken, and any other message was typed.

## Replies were written slowly while ELI was busy with something else

**Symptom:** with a model's experts kept in RAM, a reply could come a word every half second or so while something
else in ELI was working (the window, a background job, the profile being updated).
**Cause:** llama.cpp calls ELI's stop check at every step it computes on the processor, 112 times a reply token for
a 35B model with its experts in RAM, and each call waits for Python's interpreter lock. While another thread held
it, 65 tokens took 41.5 s; with nothing else running they take 3.2 s.
**Fix (3.0.189):** that check is made while a prompt is read, which nothing else can interrupt; while the reply is
written the stopping check at every token stops it instead. With another thread busy the 65 tokens take 6.2 s,
and Stop still stops a reply at the next token.

## A screenshot the desktop's portal saved late was missed

**Symptom:** when the desktop's screenshot portal (GNOME, KDE, wlroots desktops) saved the picture but did not
answer in time, the capture could still be reported as failed with the picture left in Pictures: one in a few
hundred on an ext4 home folder, more often on a FAT or network folder. A portal-named picture already in Pictures
but dated ahead of the clock could be taken as the new one.
**Cause:** the picture saved since the request was told by its date against the clock read before the request,
and a file system dates a new file by its own clock: Linux to its last clock tick, FAT to two seconds, a network
share by the server's. A picture saved just after the request was dated just before it.
**Fix (3.0.190):** ELI notes the portal-named pictures in Pictures (each one's inode, size and date) before it
asks, and the picture the portal saved is the one that is new or has changed since then, whatever its date.

## A full test run could die in its last tenth

**Symptom:** about one full run of the tests in several stopped with a segmentation fault when a test pumped Qt's
events (the start-up dialog's test, at about 90%).
**Cause:** Python's cycle collector runs on whichever thread is allocating when it falls due. A QTextDocument a
test had laid out on the main thread was kept in a reference cycle by its frame, and a later test's worker thread
collected it. Qt stops a timer from another thread without a word, so the document's layout timer stayed on the
main thread's event loop, and the next processEvents fired it at freed memory.
**Fix (3.0.190):** what a collection on another thread finds is kept and freed on the main thread when the test
ends (tests/conftest.py). ELI's window is not affected: its chat and task text belong to their widgets, and a PDF
is written on the turn's or the background job's thread, where Qt starts no timer on the window's thread.

## "Tell me a story" wrote a document

**Symptom:** with some models (KorshAI every time), "tell me a story" was carried out as GENERATE_DOCUMENT: a
document was written instead of a story told.
**Cause:** no rule reads "tell me a story", so the intent model chose an action, and the check that a message
tells ELI to do what was chosen passed it: the instruction's words ("tell", "story") were all in the model's own
arguments.
**Fix (3.0.191):** a message whose every instruction asks to be told something ("tell me a story", "tell us about
the tides") asks for the reply, and no action that changes something fits it; a reading action still does ("tell me
the time"). "Tell me to …" and "tell me when …" ask for something later and are read as before.

## ELI gave commands and left the user to run them

**Symptom:** ELI answered with a block of commands to paste into a terminal. "Run the commands yourself" opened an
app search, "run the command please" was answered with "Firing it" and nothing ran, and "also run git log | grep
fix" went to the file opener.
**Cause:** nothing read a reply for the commands in it; only "run that command" was recognised, and the rules that
open apps and places took the rest, because nothing asked whether an action could act on what it was given.
**Fix (3.0.192):** the commands in a reply are ELI's to run: reads run, changes wait for a yes, what can't be undone
waits for "confirm" (`runtime/shell_followup.py`, `shell_gate.classify`). The parser reads a line for the shell and
the ways of pointing at ELI's commands, and every route is held to what its action can take
(`route_contracts.cannot_take`).

## A folder on this machine was searched for on the web

**Symptom:** "search ~/projects/kite" opened a web search with the folder's name in it.
**Cause:** the rule for "search" took whatever followed the verb as words for a search engine.
**Fix (3.0.192):** a place on this machine is not sent to the web unless the message says the web; with words to look
for, the folder's files are searched.

## A line that only reads could run anything

**Symptom:** with Full Control off, `GIT_EXTERNAL_DIFF=... git diff` ran the program the variable named, and
`git log --outp=x` wrote a file.
**Cause:** the gate read past a variable set in front of a command, and knew an option only by its full name, while
programs take a long option cut short.
**Fix (3.0.192; the variable also in v2.5.52):** a variable that can change what runs is judged as a command of its own,
and an option that begins one that acts counts as that one.

## A command that printed nothing, or ended with a status, looked like a failure

**Symptom:** "No user-visible response was produced for action SHELL_EXEC" after a command that worked, and a shell ELI
said "worked 5 of 14 times" because `grep` had found nothing.
**Cause:** the output was the whole answer, and any exit status but 0 was recorded as ELI failing.
**Fix (3.0.192):** a command that ran says so, with its folder and its status, and counts as having run.

## ELI thought for minutes to say again what it had just said

**Symptom:** one answer took 407 s, 175 s of them after it looked finished, and ended with a list headed "What I have
for that period".
**Cause:** a true sentence ("there was nothing stored ... because I never measured it") was taken for a denial of the
period's record, so the whole reply was asked for again, with reasoning on.
**Fix (3.0.192):** "nothing stored" denies a period only when it speaks of a time; a reply that told the period
stands; and saying known facts again is done without reasoning first.

## True sentences were cut from ELI's answers, or cut only from its memory of them

**Symptom:** asked why it was slow, ELI's own figures from the load plan were dropped as invented ("8 of 256 experts per
layer" read as 8 layers), and for some reports the screen kept sentences its memory of the reply had lost.
**Cause:** the check did not know the load plan's notes, the report the answer was written from, or what commands had
printed; and for reports told in words it ran only on the stored copy.
**Fix (3.0.192):** all three are evidence, a time worked out from a speed is arithmetic, and the check runs before the
reply is shown.

## Only the first part of a request was done

**Symptom:** "read north.txt, south.txt and yard.txt in ~/stock and write the total to total.txt" read one file and
wrote nothing. "List the files in ~/kite and delete the empty ones" only listed them.
**Cause:** the first part matched a command and took the message. A later part that depends on what the first one finds
has no command of its own, so it was left out or done to the word "them".
**Fix (3.0.193):** such a message is one task (`route_contracts.goes_by_what_was_found`), and ELI works through it by
itself until each thing it asks for is shown to be done (`planning/work_loop.py`). Parts that stand by themselves are
run one after the other, as before.

## The words after a command were run as part of it

**Symptom:** "run git log and tell me what changed" ran `git log and tell me what changed`; "run the command: ls -la"
ran `the : ls -la`; "run nvidia-smi" opened an app that showed nothing.
**Cause:** three rules read such lines, each in its own way, and none knew where the command ended.
**Fix (3.0.193):** the parser alone reads them (`command_parser.shell_line`). A line ends where the next instruction
starts, unless that is inside quotes. A program that no installed app starts is a command, not an app.

## A goal stopped after two steps, or took one step every half hour

**Symptom:** a goal that asked for two things was marked done after one, waiting for a yes counted as a failed try, and
a goal moved one step per half hour.
**Cause:** one successful step finished a goal, attempts were counted to a fixed number, and the work hung on a timer.
**Fix (3.0.193):** each thing a goal asks for is judged by itself, against what the steps gave and what is on disk. ELI
works in the pauses of the conversation and asks for a yes only where a step could not be put back. When a step fails
twice the same way, the next is looked for without that action before the task is given up.

## A task was called finished when it was not

**Symptom:** with a 7.5B model, "run cost.py, repair it so that it writes the price times the count to cost.txt, and
run it again" was called finished after ELI had read the program and run it once, unrepaired; in another run, after it
had read it and started a debugger that found nothing. In a third, `chmod +x cost.py` was listed as having run it. With a
27B model, "find the code ... and write only that code to code.txt" was given up after the code had been written.
**Cause:** a step counted for a change when its action could change things, not when it had; a read counted for running
the program, and so did any line that named it; and one run counted for "run it", "repair it" and "run it again". The
write read the code back, so it was taken for the step that found it, and the write was left no later step.
**Fix (3.0.193):** a change needs a step that changed something on disk (the record of changes, or a file the task names
that is not as it was before the step), a run needs a step whose line runs that program (`shell_gate.runs_files`:
the program, or the script an interpreter is given), a finding is done by a step that changed nothing where one can be,
and the parts one sentence asks for are done in its order, each by a later step than the one before.

## A folder was run as a program, and ELI said to put bash in front of it

**Symptom:** a model left `find` out of `find <folder> -name '*.tmp' -delete`. ELI answered that the program that runs
files of that kind has to stand in front of it, and the model ran `/bin/bash <folder> ...`.
**Cause:** every line the system could not start (status 126) got the advice meant for a script that is not executable.
**Fix (3.0.193):** when the program, or the script an interpreter is given, is a folder, ELI says it is a folder and that
the program that is to work on it goes in front of it (`effectors/shell._not_started`).

## ELI without its window ran on the processor only

**Symptom:** started without a window (the server, an eval), ELI loaded the model without the graphics card, although
the GPU runtime was installed.
**Cause:** the model library was loaded before the GPU pack was switched on, and it can be chosen only once.
**Fix (3.0.193, and v2.5.53):** the pack is switched on first.

## "Enroll speaker Robin" did nothing

**Symptom:** ELI says to say "enroll speaker <your name>", and saying it was answered as talk.
**Cause:** the action existed, but no sentence led to it.
**Fix (3.0.193):** the parser reads it, and the actions that had no line in the catalogue have one.

## A remark about ELI's memory got the memory report, and "remember that" stored nothing

**Symptom:** "You were patchy, your memories/databases were a mess last spring haha. It is only one detail Eli, so yes -
keep March 3rd as the boiler service day, remember that" got the memory system's counts, and nothing was stored.
**Cause:** the three rules that give a memory report read the whole message, its statements too, and "remember that"
at the end of a sentence pointed back at nothing.
**Fix (3.0.194):** those rules read what a message asks (`command_splitter.without_statements`): a sentence that says
what something is or was, whether it starts with "you" or with what it names ("your memories were ..."), is talk. "X,
remember that" remembers X, and the rest of the message is answered.

## The calendar offer named the event with the whole message

**Symptom:** "Ha, thought I told you. Your interview is in 2 days at 10am. Good luck with it!" offered to add an
event named with the whole message, at the time it was said rather than at 10am.
**Cause:** an event's name was taken only after "a", "the" or "my", so "Your interview" was passed over; and "in 2
days" was given the clock's time now.
**Fix (3.0.194):** the name comes from the sentence that gives the time, and what is said to be ELI's ("your
interview") is named as ELI's. "In 2 days" names a day, and the time said with it is kept.

## Commands in ELI's reply ran when nothing was asked

**Symptom:** after "what?" or "why did you open all that?", the commands written in ELI's reply were run.
**Cause:** a reply's commands were run after any message.
**Fix (3.0.194):** they run only when the message asks something of the machine (`shell_followup.asks_of_the_machine`):
not for talk, and not for a question about ELI itself.

## STOP in a complaint stopped the film, and "resume, pal" was not resumed

**Symptom:** "WHY ARE YOU STILL OPENING THINGS I NEVER ASKED FOR?! STOP!!" stopped the film in the browser.
"resume, pal" was answered with a question about what to resume, and "pause on netflix" looked for a player called
"on netflix".
**Cause:** a verb with nothing to act on was taken for a command, even next to talk about ELI; the words after a comma
were read as what to act on; the place a player is in kept its "on".
**Fix (3.0.194):** a bare verb beside talk about ELI is said to ELI ("ugh this song is awful. stop" still stops the
song, and "STOP!!" alone stops it). One or two words after a comma that follows a one-word command are said to ELI,
and what follows "on" or "in" names where it plays.

## A click went to ELI's own chat, or played a search for "button"

**Symptom:** "press the play button" clicked "Play" in ELI's own chat; "tap the play button on youtube" played a
search for "button"; "no you did not!" clicked the words "you did not" on the screen; "press ctrl c" pressed only
ctrl; "click 300,400" looked for the text "300,400".
**Cause:** four regex rules read clicks, each in its own way; the screen was read with ELI's window on it; a correction
that named nothing was taken for an instruction.
**Fix (3.0.194):** the parser reads clicks and keys (`command_parser`, the "click" and "key" frames). A click names
what is on the screen by its words, a point, or where the pointer is; a player's button said with the player goes to
the player; keys held together are kept together. ELI's own window is never clicked, words on the screen that are
lines of this conversation are not clicked, and a click that found its words only there says so. A sentence about what
happened names nothing to act on.

## Words to find on a site were dropped, or glued into its address

**Symptom:** "open otters on example.net" opened the site without looking for "otters"; "go to example.org and look up
tide tables" opened an address with the rest of the sentence in it; "open notes.txt" opened https://notes.txt; "open
github.com and gitlab.com" opened one address made of both.
**Cause:** the address was built from all the words after the verb.
**Fix (3.0.194):** a written address is found among the words; what is said to be found on it is searched for on that
site; a following instruction is left to itself; a file name is not an address, and two addresses open two tabs.

## Sentences of ELI's were cut as claims of acting, or as causes

**Symptom:** "I'm running smoothly today" and "the old plan is starting to look sensible" were cut as claims that
ELI was doing something; "I gave you a status report instead of an answer" was cut as a cause the record did not carry.
**Cause:** "running" was read as running something, "starting to" as starting something, and "instead of" as a cause.
**Fix (3.0.194):** how ELI runs and what something comes to be are no acts, and what was done in place of what was
asked is ELI's account of the turn. A fault named as an error, or one thing triggering another, is still a cause.

## Things that were not apps counted as failures of opening apps

**Symptom:** ELI said opening apps "failed 9 of its 11 recent uses"; most of the nine were words that are not apps.
**Cause:** every failed open was counted against the action, whether or not what it was told to open was there.
**Fix (3.0.194):** an app or a folder that is not on the machine is said to be not there, and that use is neither a
success nor a failure of the action.

## Writing something down generated a script

**Symptom:** "write down that the boiler code is 4471" opened the code editor with a script.
**Cause:** two rules took "write" and "code" anywhere in a sentence for a request for code.
**Fix (3.0.194):** both ask the parser whether the sentence asks for a note.

## A Python file was run as shell commands

**Symptom:** told that cost.py is not a file the system starts by itself, a model made it executable; the shell read
the Python as its own commands, ended with status 2, and the task was given up.
**Cause:** the advice named no program, and a failure of that kind said nothing about why.
**Fix (3.0.194):** both say the line that runs the file: with the program its first line names, or the one for its
kind (`coding.sandbox.runner_for`).

## "go to settings" was talked to

**Symptom:** "go to settings" got a reply, while "open settings" opened them.
**Cause:** "go to" opened only web addresses and folders.
**Fix (3.0.194):** it also opens an app ELI knows by that name: an alias, or one the system's app table has a place
for (settings, sound settings, the terminal). "go to sleep" is still talk.

## A repaired program was never counted as run again

**Symptom:** "run cost.py, repair it so that it writes the price times the count to cost.txt, and run it again" fixed
the program and ran it again, and cost.txt was right; ELI then kept asking to run it once more and gave the task up.
**Cause:** the repair was proved by what cost.txt held, and was put down to the last step that changed something, the
run after it. The parts of a task are done in their order, so "run it again" had no later step left.
**Fix (3.0.194):** a step can be the next part's when the part before it was also done by an earlier step, and that part
moves there: the repair is the step that changed the program, and the run after it is "run it again"
(`planning.work_loop._judge`).

## "Run the commands" and the Run button ran nothing

**Symptom:** ELI listed commands under "Not run yet", and "run the commands", "I confirm: run the commands" or the
Run button (which says the same) were answered as talk. Nothing ran, however often it was said.
**Cause:** the router read the word to run them as agreement, but the engine only carried out agreement read by two
older routes. The route for the word to run ELI's own commands (3.0.192) was never added to the engine's check.
**Fix (3.0.195):** one list says which routes read agreement (`pending_proposal.AGREED_BY`), and the engine reads it
(`engine.agreement`). The tests route the message and then ask the engine what it would carry out, so the two cannot
drift apart again.

## Looking inside a database waited to be confirmed

**Symptom:** `sqlite3 notes.sqlite3 ".tables"`, `".dump"` or a `SELECT` waited for "confirm" with "ELI knows no way
to undo it", and so did a loop over every database that only counted a word in each.
**Cause:** sqlite3 was not in the shell gate's table of commands that only read.
**Fix (3.0.195):** sqlite3 only reads when it is given a database that is there and what it runs only shows: its own
show commands (`.tables`, `.schema`, `.dump` and the like) or queries (`SELECT`, `WITH`, `EXPLAIN`, `VALUES`) with no
word that writes. `.shell`, `.output`, `-cmd`, `writefile()` and any change still wait. A name that is not there waits
too, because sqlite3 makes an empty database for it. A variable in double quotes (`rm "$FOUND"`) is now unknown, as an
unquoted one was: it had been taken for a file called `$FOUND`.

## The waiting list read the reason as part of the command

**Symptom:** `` - `for db in ...; done`: ELI knows no way to undo it `` looked like one long command.
**Fix (3.0.195):** the reason is shown in brackets after the command, as the Run bar shows it.

## "Come on, ..." in front of a remark got the memory report

**Symptom:** "Come on, you should have kept that by yourself" was answered with counts of memory rows.
**Cause:** "come on" was not read as an interjection, so the memory report's words were read in a remark.
**Fix (3.0.195):** it is one of the leads taken off before a message is read (`command_splitter._LEAD`).

## What the owner told ELI about itself was never kept

**Symptom:** "your name day is the 3rd of May" was said, and later ELI had no record of it.
**Cause:** a statement became a memory only when the user said it about themselves.
**Fix (3.0.195):** what the user tells ELI it is or has is kept in ELI's name ("ELI's name day is the 3rd of May")
when what it says is a date, a number or a name (`salience.said_of_eli`). An opinion ("your answer is wrong"), a
question or a hedge is not kept.

## "Store it" stored the word "it", and an empty store answered "empty_text"

**Symptom:** "store it properly in the database" after a statement kept nothing, or kept "it". When the model read a
store with nothing in it, the reply was the bare word `empty_text`.
**Fix (3.0.195):** a store that only points back keeps what was said before it: the user's last statement, in ELI's
name when it was about ELI, or ELI's last reply when the user's last message was a question
(`session_continuity.said_before`). With nothing before it, ELI asks what to remember.

## "What is special about today?" did not find a date named a year before

**Symptom:** a birthday named months earlier was not found when the day came.
**Cause:** a question about a day read only the memories made on that day.
**Fix (3.0.195):** for a window of a week or less, the memories that name one of its days, in any year, are read too
(`Memory.memories_naming_days`), and the search says how many it found that way.

## ELI searched its source folder for its own memories

**Symptom:** asked to check its memories, ELI's commands searched `artifacts/db` in the folder its code came from,
not the folder where it keeps its databases.
**Fix (3.0.195):** asked about its memories or data, ELI is told the folder that holds every database it keeps, with
the paths of the main ones (`self_facts`).

## "How are you? What day is it?" got the date line alone

**Symptom:** the greeting went unanswered; only the date was shown.
**Cause:** a reading that takes nothing (the date, the time) shows its result as the reply, so the rest of the message
was dropped.
**Fix (3.0.195):** beside talk asked of ELI (a greeting asked as a question), the reading runs and the talk is answered
with its result in hand. Beside a remark or a thank-you, the reading alone is still the answer.

## The log repeated "used again" and stored empty proposals

**Symptom:** `[LOAD_PLAN] ... used again` about twenty times in a session, and `[PENDING_PROPOSAL] stored: ''`.
**Fix (3.0.195):** a plan used again is only logged at debug level (the search for a plan is still logged), and a
stored proposal made only of waiting commands names the first of them.

## The startup model window did not fit a smaller screen

**Symptom:** on a smaller monitor the last options of the startup model window, and its OK and Cancel buttons, were
below the bottom of the screen, with no way to reach them.
**Fix (3.0.195):** the options scroll, OK and Cancel stay under them, and the window is no taller or wider than the
screen it opens on. The mouse wheel over a box that was not clicked into scrolls the options instead of changing
the box's value.

## A Bluetooth headset is not heard while another microphone is plugged in

**Symptom:** with a Bluetooth headset connected (and set as the input in the system's sound settings), the web page
heard it but the desktop window heard nothing of what was said, while a USB microphone (a VR headset's, a webcam's)
was still plugged in.
**Cause:** ELI ranked microphones by name: anything with "USB" in its name was tried first, and one sitting in the
room delivers sound, so it passed the check. The choice was also kept for the whole session, so a headset connected
after the first Mic press was never tried.
**Fix (3.0.196):** the input the system is set to is tried first, as a browser uses it; a loopback of the speakers
(a `.monitor`, Stereo Mix) is never taken as that choice. The other devices follow in the order they had. The choice
is made again when the devices offered change, and the microphone is let go at Mic off: connect the headset, then
press Mic. To use another microphone, choose it in Settings ▸ Audio or in the system's sound settings.

## Talking to ELI through a headset from another room needed a button

**Symptom:** with a headset on, away from the computer, nothing ELI heard was acted on unless a button was
pressed: the window's Mic had to be turned on at every start, a running server never listened at all, and the
answer to something said aloud was shown on a screen nobody was in front of.
**Cause:** the "Microphone / wake word" setting was read by nothing, so a server without the window never started
ELI's listener, and the window started with Mic off every time. Replies were spoken only with Auto-Speak on.
**Fix (3.0.196):** the window's Mic button is that setting: left on, it is on at the next start. A server with no
window running ELI starts ELI's own listener when the setting is on, or when it is switched on in the web page's
settings, and runs what it hears as the owner's spoken turn. A turn said aloud is answered aloud, in the window and
from the server, on this computer's output (the headset, while the system uses it). Say the wake word ("computer"
unless changed: "change the wake word to eli"), then the request. A headset's own buttons are not read.

## The web page kept recording after the command was said

**Symptom:** the web page's mic turned speech into text, but only after the mic (or Send) was tapped again; it
never knew a command had ended.
**Fix (3.0.196):** while it records, the page sends the levels of what it hears to ELI (`/v1/voice/heard`), which
judges them by the desktop listener's own rule, and the recording stops a short pause after the voice does, then is
transcribed and sent as before. A tap still stops it at once. A television talking as loud as the person at the
phone's microphone can start and end a phrase; music loud in the first second can keep it waiting for the tap.

## The microphone was opened at every start, and on Windows the window sometimes never opened

**Symptom:** the microphone came on (a privacy light, a busy device) each time the window opened, before Mic was
pressed; on Windows, about one start in forty, the window build stopped inside the sound system and never finished.
**Cause:** the Settings page asked for the listener to show its state, and asking made one: it found and opened a
microphone on the window's thread.
**Fix (3.0.196):** the page shows the listener's state only when it runs, and the listener finds its microphone on
its own thread when Mic is pressed, so the window never waits on a device. With no microphone, Mic turns itself off
and the status bar says why.

## "Using the files in ~/folder, work out ..." was answered in the chat and nothing was done

**Symptom:** a message that first says what to use, or sets the scene in a sentence, and then asks for something
to be worked out, calculated or drafted got an answer in the chat; nothing was read or written.
**Fix (3.0.196):** an instruction after a phrase saying what to use ("using …,", "from …,", "with …,") or after a
sentence that sets it up is read as the task; "work out", "figure out", "calculate", "compute" and "draft" start
a command like any other verb. A message that only names a folder is still talk.


## The window could hang on close on Windows, after everything was saved

**Symptom:** on Windows, now and then, closing ELI left its process running with no window (the window's check in
the test suite printed its result and then sat for ten minutes, 3 runs in 16 on Windows runners).
**Cause:** ELI ends with a hard exit once the exit handlers have saved everything (CPython's own destructor pass
crashed with llama.cpp and FAISS loaded). On Windows that exit ends every other thread and then runs each library's
detach routine, and one waiting on a lock or worker a killed thread held never returned.
**Fix (3.0.197):** the process ends without the libraries' detach routines (`platform_compat.hard_exit`:
TerminateProcess on Windows, after the same exit handlers and flushes as before).

## The builds passed on most third-party notices without their text

**Symptom:** 3.0.195's Windows build held the licence files of 25 of the 200-odd packages it carried, and none of
the libraries wheels copy in from other projects (OpenBLAS, the GCC runtime, libquadmath, OpenSSL); the engine's
wheel carried the bindings' licence but not llama.cpp's; ELI's own wheel and sdist carried LICENSE but not the EULA,
NOTICE or the third-party notices; the CUDA runtime fetched for a GPU pack lost NVIDIA's licence with its wheel.
**Cause:** PyInstaller copies a package's licence files only with its metadata, which it copies for a few, and
nothing checked what a build passed on.
**Fix (3.0.197):** every build writes `THIRD_PARTY_LICENSES/` from the files it collected, each component with
its own licence, copyright and notice files (else its source's, else the published text of a licence that names
no holder, else the texts in `packaging/notices/`), listed in `INDEX.md`; a component with none it can find stops
the build. Every wheelhouse a release ships gets its own, and a GPU pack without them is not published. The engine
wheel carries llama.cpp's `LICENSE`, `AUTHORS` and the licences of what it compiles in (0.3.38.3, so the packs are
built again), `pyproject.toml` names the legal files the wheel and sdist carry and the release checks them, and
the fetched CUDA runtime keeps `nvidia-…-<version>.License.txt` beside it.

## The LGPL Python packages were compiled into the program

**Symptom:** zeroconf, python-xlib, num2words and Qt for Python's own Python were inside the program's archive,
where a user cannot change or replace them, as the LGPL asks they can.
**Fix (3.0.197):** every LGPL package a build carries is collected as plain `.py` files beside the program, and
a build that archived one stops. THIRD_PARTY_NOTICES.md says where each LGPL component is on each system and how
to replace it, and the EULA lets a user reverse-engineer ELI as far as needed to debug such a change.

## A test run or a script that opened the start-up window could abort as it ended

**Symptom:** every test passed, then the process ended with "QThread: Destroyed while thread '' is still running"
and an abort (exit code 134), on a macOS runner.
**Cause:** the start-up window reads the machine and previews the load on worker threads, kept until they finish.
A process that ended while one still ran (the probe is slower on some machines) destroyed it as the interpreter
shut down, and Qt aborts on that. The app itself was not affected: it ends with a hard exit.
**Fix (3.0.197):** at exit, each start-up worker still running is waited for, so it finishes before it goes.

## Stopping the proactive daemon took up to a minute, and in the tests it never stopped

**Symptom:** after the daemon was told to stop, its thread lived on for up to a minute; in the test suite a daemon
one test started kept working through the tests after it, and one run in many a lessons test failed because the
daemon had already opened the lesson the test was about to open.
**Cause:** `stop()` only cleared a flag, and the loop slept a minute between rounds before it looked again; and
nothing between tests stopped the thread the engine or the window had started.
**Fix (3.0.197):** `stop()` ends the loop's wait at once. Each test starts with any daemon thread an earlier test
left running stopped (`tests/conftest.py`); the daemon keeps its state, and `start_daemon` gives it a new thread.

## A new install started with stores whose tables were made only on first use, and the shipped templates were months old

**Symptom:** the blank databases a download starts from (`config/templates/db/`) had not changed since 10 November:
four files, where an install in use has nine; ELI's own memory store (`agent.sqlite3`) held 2 tables of its 32, and
the user's store lacked 7 (the claims spine, the emotion timeline, thoughts, working-memory pins, the stance word
index, the two backfill logs).
**Cause:** the first run (`init_data.init_all_data`) built only some stores; the rest of the tables were made by the
code that writes them, the first time it did. The template check compared the templates with that first run, so it
passed. The memory schema also held a second copy of the `improvements` and `failures` tables that had drifted
from the first.
**Fix (3.0.198):** the first run builds every store and every table, each by the code that owns it (the agent store
as a memory store like the user's, with its lessons and self-repair records; the calendar, capability state, audit
ledger, document index, coding repo index and job queue). `tools/seed_template_dbs.py --check` now also fails on any
table the code creates (a `CREATE TABLE` in `eli/`) that the first run does not build, on a store with no template
and on a template of a store no longer built, so the templates cannot fall behind again. The nine templates were
rebuilt, still with no rows. The memory schema has one definition of each table.

## A Python script given to a program on its input was read as shell

**Symptom:** a command ELI offered, `python3 - <<'PY'` followed by a script, waited for "confirm" with the reasons
"it writes over 5:", "it writes over 6:" and "it writes over 1e12:".
**Cause:** the shell gate's reader treated `<<` as an ordinary input redirection and read the lines after it as
commands, so the script's `if n >5:` was a write over a file called `5:`.
**Fix (3.0.198):** the lines of a here-document, up to its closing word, are text handed to the command and are not
read as commands (`shell_gate.read_line`). With the closing word unquoted the shell still runs the `$( )` and
backticks in them, and those are read. The script now waits for "confirm" as a program ELI can't read ahead of time.

## After "I confirm: run the commands" ELI showed the output and said nothing about it

**Symptom:** the commands ran and their output was the whole reply; the owner asked "and, so ??" and then "so??"
to be told what it showed.
**Cause:** when only commands were agreed, the engine's reply was their output (`engine._carry_out_agreed`); a
turn that reads it followed only when the same message also asked a question.
**Fix (3.0.198):** each offered command keeps the message it was offered for (`shell_followup.as_offers`), and when
one runs on the owner's word a turn follows that says what the output shows, for that message (`read_back`). A
command still waiting for its word runs nothing, and nothing is read.

## "and, so ??" took 32 seconds before the reply began

**Symptom:** the follow-up was sent to the model to pick an action (a 3,000-token routing call); "so??" a minute
later was routed at once.
**Cause:** a bare reaction is a short question made only of words that name nothing (`self_claims._REACTION_WORDS`),
and the joining words were not among them.
**Fix (3.0.198):** "and", "but", "or", "then", "well", "anyway" and "yet" are, so "and, so ??", "well?" and
"and then?" go to the conversation without a routing call.

## A quote from another day was cut as ELI getting today's weekday wrong

**Symptom:** ELI quoted what had been said on 27 October ("it's tuesday ...") and the sentence was dropped as saying
today is a Tuesday.
**Cause:** the weekday check (`query_planner.wrong_day_now`) read every "it's <weekday>" against the clock.
**Fix (3.0.198):** words quoted or reported are someone else's, and a sentence that names another date places its
weekday on that date; neither is held to today. Named days (Christmas Eve, a holiday) are not checked: ELI has no
calendar of them, and the clock it is given names the date.

## Asked why it named the wrong day, ELI gave a cause and a span of time nothing recorded

**Symptom:** greeted on 23 December, ELI said it was Christmas Eve morning; asked why, it said it had "reached for a
seasonal vibe" and called the owner "two weeks into poking holes".
**Cause:** the correction reply has the exchange and the clock, but nothing told it that the reason for an earlier
statement is not on record, so it supplied one.
**Fix (3.0.198):** a correction that asks why ELI said or did something tells the model that no reason is on
record, to say what the exchange and the clock show its earlier words got wrong, and to state no cause, span of
time, count or date that is not there (`engine._correction_repair`). What a model writes against its prompt is not
recorded anywhere, so ELI cannot say why the model wrote it.

## ELI looked for its own databases by searching the home folder

**Symptom:** asked to pull its own records, ELI wrote a script that searched the home folder for "the four stores"
and read the blank templates beside them; the owner had to give it the folder.
**Cause:** where the install keeps its databases was not in front of the model.
**Fix (3.0.198):** a message about ELI's databases or stores is given where they are, read from its paths at that
moment, with the note that a copy under `config/templates/db` is a blank one (`live_reads.live_facts`).

## The session note was thrown away when its sections were headings

**Symptom:** at shutdown, "the model's answer had none of the note's sections", and no note was kept.
**Cause:** the sections were looked for only as `SUMMARY:` at the start of a line; the model wrote `# SUMMARY`.
**Fix (3.0.198):** a section set out as a heading, in bold or alone on its line is one, and is written as
`SUMMARY: ...` before it is kept (`profile_extractor._usable_summary`).

## A GPU pack the start-up was about to update drew a "retry with --force" warning

**Symptom:** the start-up log said the GPU pack was installed but not active and to retry with
`ELI --install-gpu-pack --force`, then updated the pack by itself and used it.
**Cause:** the start-up hook warned about any pack that did not activate, including one of an earlier ELI's
llama.cpp, which the entry point updates without asking.
**Fix (3.0.198):** the warning is for a pack of this build's runtime that still did not start.

## The Mac app closed at once on some Macs

**Symptom:** the .dmg opened, and ELI's icon bounced and went, or macOS said the app needs a newer version.
**Cause:** there was one Mac app, for Apple chips, and files in it had been built for the macOS of the
build machine. An Intel Mac had none.
**Fix:** two apps, for Intel (macOS 13.5 and later) and Apple chips (macOS 14 and later). Every file in each is
checked for the chip and the macOS it was built for, and the finished download is opened on both kinds
of Mac before it can be published.

## With Net off, some addresses on the internet were still reached

**Symptom:** none that showed. An Ollama or smart-home address on the internet, or any request sent through a
proxy on this computer, went out while the Net toggle was off.
**Cause:** an address the user had typed counted as local whatever it was, and through a local proxy the
guard saw only the proxy.
**Fix:** only a host on this computer or this network is let through, and a proxy here counts as the
outside.

## Another embedding model found nothing, or anything

**Symptom:** with an embedder other than the default, memories and documents were not found by their
meaning, or unrelated ones were.
**Cause:** what counts as close was a figure measured on the default one, and vectors the last embedder had
made stayed in use.
**Fix:** closeness is measured for the embedder in use, and memory, documents and research are read again for
it. Long texts are read to their end.

## "Remove duplicates from data.csv" could be read as removing the file

**Cause:** a file's name anywhere in the sentence counted as what the sentence was about.
**Fix:** a file is moved, copied, printed or deleted only when the words after the verb name that file and
nothing else. Deleting puts it in the trash, "undo that" brings it back, and in its own work ELI asks
before it deletes.

## A small model opened "/home/u/plans.pdf", a file nobody has

**Cause:** the model wrote a folder and an ending of its own beside the name it was given.
**Fix:** a file or folder is held to what was said: a folder nobody named and an ending nobody said are
left out, the file is looked for by its name, and one nobody named is asked for.

## ELI still knew a wording after it was told to forget

**Cause:** what ELI had learned from a request was kept apart from the request.
**Fix:** forgetting takes the wordings and steps learned from the forgotten words with it.

## A program was called missing on a busy computer

**Cause:** one that took longer than a moment to answer its first call counted as not working.
**Fix:** a program that is still running is there. Only one that ends with an error is passed over.

## A request in unusual words only got a chat reply

**Symptom:** "poke me in a quarter of an hour" or "have a peek in the documents folder" was talked about and
not done, whichever model was loaded.
**Cause:** a sentence that did not start with a known command word was taken for talk before the model saw it.
**Fix:** what no rule reads and the parser does not know as talk goes to the model. ELI goes by the chance the
model really gave its choice, corrected by how earlier ones turned out, and does nothing on one more likely
wrong than right.

## Every message waited seconds before ELI began

**Symptom:** with a small model on the graphics card, a sentence no rule reads took over a second of processor
time before anything happened.
**Cause:** the whole vocabulary was held to the answer's format at every token, and read again for every prompt.
**Fix:** the likeliest tokens are held to the format first, and the vocabulary is read once for each model. The
answers are the same.

## A large model did less of what it was asked than a small one

**Symptom:** a model made to think before it answers took nearly every request in unusual words for talk: "fire up the
calculator would you" only got a chat reply.
**Cause:** it had to name the action with its first word. Such a model is at its best only after some words of its own.
**Fix:** a model that misses some of ELI's own questions is asked them again, saying first in a few words what is meant.
It reads that way from then on when that is clearly better; the others go on answering at once.

## ELI did not learn from a request until it was started again

**Cause:** a request that ended just while ELI was going through the earlier ones was saved, and left out of the list ELI
was learning from.
**Fix:** one of the two waits for the other.

## Ollama runs although nobody started it

**Cause:** with an Ollama model chosen, ELI started the server by itself as the model loaded and when the start-up
window showed it. Ollama's own installer also has the system start it with the computer.
**Fix:** ELI starts it only when its switch in the toolbar is pressed or the user says yes when asked. A server ELI
started ends with ELI, also when ELI is killed or crashes. For the system's: `sudo systemctl disable --now ollama` on
Linux, Startup apps on Windows, Login Items on a Mac. ELI still finds the models the Linux service kept.

## An alarm rang on the wrong day, or the volume went to the wrong level

**Symptom:** "7am on friday" rang the next morning. "Turn the volume up to 50" added 50. "Wake me in 20 minutes" and
"lower the volume to 30%" only got a chat reply. A model's "5m" for a timer failed, and its "10" for ten minutes rang
after ten seconds.
**Cause:** the day was dropped on the way to the alarm, "to" and "by" were read alike, and a model's values were taken as
it wrote them.
**Fix:** one reader of times serves alarms, timers and scheduled tasks. "To" sets the level. A model can only answer with
what the action takes, and a length, time, day or place is the one the user said. A missing time is asked for.

## The first launch's window took long to appear

**Cause:** to list the names of the speech models ELI loaded the whole speech library, and PyTorch with it.
**Fix:** the list is read from the one small file that holds it.

## Working by itself, ELI put a file's text into its notes, or did something unrelated

**Symptom:** "work out which boat came in second and write its name to second.txt" ended with a calendar entry or a note.
"Run cost.py" ran ELI's own tests.
**Cause:** ELI chose an area of its actions first, from their names alone, and only then an action. Nothing it could do was
"think about this", so a small model filed the thinking under whatever came nearest.
**Fix:** it chooses the action from what each one does and how often it has worked here. Thinking is a step of its own. A
file that is asked for and not there yet can only be written by something that can be told where to write.

## ELI stopped a task to ask about a step that was plainly right

**Symptom:** the code was worked out and only had to be written to the file the task named, and ELI waited: "not sure this is what
was meant (a 13% chance)". Thinking a question over waited too.
**Cause:** the figure was how undecided the model was between several ways of doing the same thing, not how likely it was to be
wrong, and it was corrected by what became of people's messages, never by what became of ELI's own steps.
**Fix:** a step that only reads or thinks is never held for it, nor is making a file the task names where there is none yet. For
the rest, how sure ELI is rests on how its own steps turned out: every finished or given-up task teaches it.

## A task ended with ELI going back and forth between two actions

**Cause:** it was told of one step it was about to repeat, and went back to another it had taken before. A picture nothing could be
seen in also counted as looked at.
**Fix:** it is told of every step it would repeat, what each gave or how it failed, and looks for another way. Told and still at it, it
has to choose something else. The same step is tried again only when something has changed, or when the failure may pass (the
network, a timeout, something busy). A picture ELI could make nothing of is a failure and says why.

## A task ELI had done was given up, or one it had not done was called finished

**Cause:** a file ELI was shown while it thought did not count as read, so a right answer in the right file was never recognised. A
sentence that only told how things are ("the codes follow one rule") was waited for as something to do, and "from the logs in
~/kite, work out which came second and write its name to b.txt" was taken for one thing instead of two. A step that thinks kept its
whole working where only the answer was wanted. And a file written with nothing in it was not said to be empty, so a telephone
number that was nowhere counted as written down.
**Fix:** what ELI was shown counts as read, such a sentence goes with the instruction beside it, a phrase in front no longer hides that
two things are asked for, the answer of a thinking step is held to its form, and an empty file is said to be empty, in ELI's answer
and where it decides whether a thing is done.

## "My locker is 212, remember that" asked for a memory instead of keeping one

**Cause:** what stood before "remember that" was only taken as the thing to keep when it did not look like an instruction, and a short
statement can look like one. "Keep that in mind" and "don't forget it" were not read as pointing back at all.
**Fix:** what counts is whether ELI would act on what was said before. If not, it is kept, whichever of these ways it is asked for.

## "Find the files that mention X and move them" moved one and was called finished

**Cause:** the check was asked about "move them" alone, and any step that had changed something counted as the move, also
the one that saved a report while ELI was looking.
**Fix:** it is asked with what "them" stands for, the files ELI worked out are counted against the ones a step has touched,
and a step that only made new files has moved nothing. A small model can still fail here: it mostly says it gave up, but when it
works out only one of the two files it still calls the task finished. Look at the folder, or use a larger model.

## A task is given up as "no action of ELI's brings it further" after several steps, with a small context window

**Cause:** the list of actions and what the steps gave filled the window, and the next choice was given the tokens left
over: two, in one task. Its answer broke off in the first words and was read as "nothing fits".
**Fix:** the middle of what the steps gave is left out until the choice has the room it needs, counted with the model's own
tokenizer. The task, what is still to be done and the list of actions stay whole.

## "Remember that the code is 4530. Now copy a.txt to b.txt" copied nothing

**Cause:** the second sentence was stored as part of what to remember, or, after "remember that" at the end, left to the chat.
**Fix:** when what is left of a message tells ELI to do something to files here, the whole message is a task: both are done, in order.

## The advice shown to a small model could outgrow its context

**Cause:** how often each action has worked was kept to a share of the model's context, and the lessons learned from mistakes were not.
**Fix:** both share the one limit, each action's best lesson first. A lesson that was left out is not counted as shown.

## ELI answered from one file of a folder and left the others

**Cause:** the next step was chosen from the names of the files alone, not from which of them had been opened.
**Fix:** ELI is told which files of the folder no step has opened yet.

## ELI could not work out a power, a root or a percentage, or said "144 = 144"

**Cause:** the Labs tab had a calculator of its own, and ELI answered with a smaller one.
**Fix:** there is one (`eli/core/calculator.py`). "what is 2^10", "15% of 80", "sqrt(144)" and "sin(30°)" are answered at once.
Angles are in radians unless they are given in degrees. A number too long to write out is refused instead of holding ELI up, and
the `ħ` button works.

## How sure ELI was of its replies never changed

**Symptom:** "how accurate are you?" listed readings and actions, and nothing about replies, memories or claims about you.
**Cause:** the chance of a reply was kept on one rare path only, so "no, that's wrong" had nothing to be held against.
**Fix:** every reply to you carries its chance, and your next message settles it with the memories and claims it rested on.

## A file could not be put in the trash on a new account

**Cause:** the trash is made in the account's data folder (`~/.local/share`), which does not exist until a program makes it.
**Fix:** ELI makes the folder first.

## Code ELI writes, or an MCP server, does not start on a Mac or on Fedora's image-based systems

**Symptom:** "realpath: … Operation not permitted" on a Mac with ELI installed from source in the home folder, or with a program there
such as Node under `~/.nvm`; "Can't mount tmpfs" on Linux when the home folder is reached through a link.
**Cause:** the sandbox hides the home folder and gives back the program's own folders. A program also looks up each folder on the way to
itself, which macOS refused, and bubblewrap cannot mount on a link.
**Fix:** each folder on the way may be seen to be there, not read, and the folder a link leads to is the one used (3.0.202).

## A model you set up in the Training tab is never trained by itself, or its adapter is "unsupported"

**Symptom:** "lora status" lists only ELI's two Phi targets; a scheduled run never picks yours.
**Cause:** the readiness report and the adapter check knew those two by name. A target whose base model had been moved was also given any
other trainable model on the computer.
**Fix:** every declared target is reported, scheduled and checked, and only a model of the same family stands in for one that has gone.

## "Analyse the ORBIT folder on the Desktop" took a picture of the screen

**Symptom:** the reply was about a screenshot, "open" of such a folder did nothing, and "check my schedule" said in the sentence before was lost.
**Cause:** "the desktop" was always the screen, and no reader took a folder together with the place it is in.
**Fix:** a folder said with its place is that folder, for every action that reads, lists or opens one. A look asked for before it is a step of its own.

## Only the first of several commands ran, after a typing slip

**Symptom:** "pause orbit, opem spotify amd play lanterns" paused and did nothing else; "open spotify and plllay lanterns" only opened Spotify.
**Cause:** a slip was put right in messages of up to four words only, and a part that held two commands was handed to the chat.
**Fix:** a slip in the verb of any instruction, or in the "and" before it, is put right first, and every command of a list is a step of its own.

## The Audit page said the record had been tampered with, and nobody had touched it

**Symptom:** "Chain broken at row N: content tampered" on a record only ELI wrote.
**Cause:** a confidence or a time that was a whole number was signed as "1" and read back from the database as "1.0".
**Fix:** both are signed as they are read back, and a row signed the old way still checks. A row whose number was changed does not (3.0.203).

## The web page's microphone had to be tapped to stop

**Symptom (up to 3.0.203):** speaking to the server's page through a Bluetooth headset, the recording went on until the mic was tapped.
**Cause:** the level that tells speech from the room was set once, before the phrase. A headset opens on digital silence and a
browser raises its gain once nobody talks, so the room that followed counted as speech. And the page took one message a tap.
**Fix:** the silence before a microphone's first sound is no room, and a phrase has ended too once it stays among its own quiet
levels. **Conversation** in the page listens, answers aloud and listens again, with no tap between.

## "... and mute it. Also set an alarm" lost the alarm

**Symptom:** a last command that began with "also" was dropped without a word.
**Cause:** what follows the last command was cut off as talk, whatever it said.
**Fix:** a tail that starts an instruction is one.

## Settings files stayed at the version first installed

**Symptom (finished apps):** a file under `config/` that a later release changed never changed on a computer that had ELI already.
**Cause:** the files were copied on the first start only.
**Fix:** each is refreshed with the release, unless it was changed there.

## "Image generation is not installed" in the finished apps

**Symptom:** ELI would not draw, on any system.
**Cause:** `transformers`, which the image models need, had left the finished apps with another feature.
**Fix:** it is back, and the build draws a picture before it is released (not on Intel Macs: PyTorch has no build for them).

## A picture asked for in the chat did not follow Settings

**Symptom:** the number of pictures, the steps, the guidance, the device and the backend chosen in Settings changed nothing,
"Auto-preview the first generated image" did nothing, and a picture model without its files gave "Generated 0 image(s)".
**Cause:** the chat read the controls of the Image Studio tab, which had moved to ELI Creation Station, and the picture engine's
own defaults stood before the settings.
**Fix:** what a request leaves out is as Settings say, the first picture is shown under its message, and a picture that could not
be made says why and what to fetch. On a Mac with an Apple chip a picture model uses the chip's graphics.

## Mute could not be turned over without pactl

**Symptom:** "toggle mute" was unavailable on Windows, on a Mac, and on a Linux with PipeWire's own program only.
**Cause:** it asked `pactl` and nothing else. Setting, reading and muting the volume was written three times.
**Fix:** one place does it on every system (`platform_compat`). Where Linux has no volume program, the one to install is named.

## Apps from Flatpak and Snap were "not installed", and a desktop under its own name got no icons

**Cause:** two folders were looked in, whatever the system said; a desktop's folder was read in a second, simpler way.
**Fix:** both follow what the system names.

## An add-on's answers were written in ELI's log

**Symptom (up to 3.0.203):** the first 400 characters of every answer of the model went into `logs/`, those ELI gave another
program over its server too.
**Fix:** only ELI's own turns are followed there. An answer to another program is not written anywhere.

## Code mode could choose only from the start of the alphabet

**Symptom (up to 3.0.203):** a program in code mode called actions ELI does not have, or the wrong one.
**Cause:** the model was shown the first 40 names of the list and nothing on what each does or takes.
**Fix:** it is shown every action it may call, as fully as its context has room for.

## Work done in Creation Station and CAx while ELI was closed was never known to ELI

**Symptom (Creation Station up to 0.3.5, CAx up to 0.7.2):** asked what was made, ELI knew nothing of it.
**Cause:** each told ELI once, as the work ended, and kept no note of what it could not tell.
**Fix:** each notes what ELI was told and tells the rest when both are next open, under the day it was made. ELI keeps
a record that is told twice once.
