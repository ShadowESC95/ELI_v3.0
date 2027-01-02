<div align="center">

# ELI v3
Website: https://geteli.tech · proprietary, not open source: the source may be published for anyone to read, which grants no licence (see [LICENSE](LICENSE))

**A strictly local, private AI assistant and cognitive runtime.**

Everything runs on your own machine — the model, your data, and all processing. Nothing is ever
sent to a server. No cloud, no accounts, no telemetry. Offline by default, enforced at the network socket.

![License](https://img.shields.io/badge/license-proprietary-red)
![Platform](https://img.shields.io/badge/platform-Linux%20·%20macOS%20·%20Windows-lightgrey)
![Python](https://img.shields.io/badge/python-3.11%20to%203.12-blue)
![Offline](https://img.shields.io/badge/network-offline%20by%20default-informational)
![Models](https://img.shields.io/badge/models-local%20GGUF-orange)
[![Support on Ko-fi](https://img.shields.io/badge/support-Ko--fi-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/shadowesc95)

</div>

---

ELI is an AI assistant that runs **entirely on your own machine** — and I mean *entirely*. It holds
a real conversation, drives your computer, reads your screen and your documents, writes and fixes
code, and quietly builds up a private picture of who you are the more you use it. Talk to it or type
to it — your call. The model and every last byte of your data stay on your hardware and never leave:
no cloud, no account, nobody else in the loop. It's offline by default and it *enforces* that down at
the network socket — not on the honour system. Point it at whatever local model you like and it tunes
itself to the hardware you've got, from a laptop to a multi-GPU tower.

> **What changed in each release:** the notes on the [Releases page](https://github.com/ShadowESC95/ELI_v3.0/releases), and [`blueprints/records/fixed_errors.md`](blueprints/records/fixed_errors.md) for each fault and its fix.
> Something is wrong now? [When something goes wrong](blueprints/common_errors_and_fixes.md).

## Contents
- [What is ELI?](#what-is-eli)
- [What it does](#what-it-does)
- [Design principles](#design-principles)
- [Features](#features)
- [Download and install](#download-and-install)
- [Quick Start (from the source)](#quick-start-from-the-source)
- [Choose your model](#choose-your-model)
- [Optional: a remote view over your own network](#optional-a-remote-view-over-your-own-network)
- [Privacy](#privacy)
- [Documentation](#documentation)
- [Under the hood](#under-the-hood)
- [Tested on & known limitations](#tested-on--known-limitations)
- [Security](#security)
- [Project status & contributing](#project-status--contributing)
- [Licensing & purchasing](#licensing--purchasing)
- [License](#license) · [Contact](#contact)

---

## What is ELI?

ELI is not a chatbot bolted onto someone else's cloud API — I had no interest in building another
one of those. It's a complete, self-contained cognitive runtime — a 12-stage reasoning pipeline, a
fleet of specialist agents on a DAG orchestrator, layered
memory (SQLite + a FAISS vector index + a knowledge graph), local voice and vision, its own
smart-home server, and a full desktop app *and* web dashboard — all running with no external service
of any kind. It's model-, user-, and hardware-agnostic by design.

Beyond answering questions, it acts on your machine, remembers you across sessions, reports its own
state from real runtime evidence rather than guessing, and can even read its own source, write and
repair code, and fine-tune on your conversation history so it gets better at serving *you*.
**248 capabilities** sit behind a single typed or spoken interface.

And because the model is *yours* and swappable, ELI's ceiling isn't fixed — it rises with the
open-model frontier and the hardware you give it. The quality is a dial you control, not a
subscription tier someone sells you back.

## Why ELI exists

I built ELI on one conviction: **your AI should belong to you — the person using it — not the
company serving it.** That isn't a slogan I put on a badge; it's the constraint every single
architectural decision in here has to answer to.

- **Everything is local. Nothing phones home.** Offline isn't a setting you toggle —
  `eli/core/netguard` enforces it at the socket layer, so the default is silence on the wire. Turn Net on
  and ELI asks GitHub once per start whether there is a newer ELI; the question carries nothing about you.
- **Your model of *you* stays on your machine.** ELI learns your patterns and preferences and writes
  them to your disk, never a data centre.
- **It improves for you, not for a vendor.** Self-training means ELI gets better at serving *you* —
  not at serving someone's next corporate model update.
- **Privacy isn't a feature checkbox. It's the founding constraint of the whole design.**

There's an underdog logic to it, too. The people who most need a capable assistant — those who can't
justify a monthly subscription, who live with bad or no internet, who simply don't want their
conversations sitting on a stranger's server — are exactly the people cloud AI underserves. A
capable, free, offline, self-improving assistant that runs on hardware you already own is
**genuinely democratising**, in a way most "AI for everyone" copy only pretends to be.

## What it does

You talk to it or type — it's not fussy about exact wording. Here's the sort of thing I use it for
day to day:

| Area | Examples |
|---|---|
| Computer control | open / close / focus applications, tile windows, set volume, type text, click |
| Media | play / pause / skip on Spotify or YouTube; "what's playing?" |
| Screen & documents | "what's on my screen?"; summarise a PDF; describe an image; analyse a CSV |
| Writing & code | draft a grounded report; write a script; fix bugs in a file; examine a codebase |
| Memory | "remember that…"; "what do you know about me?" — a private profile that updates as you talk |
| Planning & automation | alarms, timers, calendar, overnight / scheduled jobs; learns routines and offers to automate them |
| Information | news synthesis, weather, web search — network-gated, and it tells you when it goes online |
| Voice | configurable wake word, dictation, text-to-speech; adapts to your voice and tone |

Asking *"what can you do?"* lists the full surface.

<details>
<summary><b>The documented actions, area by area (228 actions in 18 areas)</b></summary>

| Area | What's in it |
|---|---|
| **Conversation & persona** | chat, persona lock, explain its last answer, several commands in one message |
| **App & window control** | open/close/focus apps, tile/minimise/maximise, workspaces, settings panels, smart home |
| **Input control** | type text, mouse move/click, key presses |
| **Media** | play/pause/skip/shuffle on Spotify or YouTube, "what's playing?", skip ads |
| **Vision & screen** | read your screen, describe images, read text in a picture, analyse PDFs/CSVs, ambient watching |
| **Gaze (eye-tracking)** | enable/calibrate the webcam tracker, click where your eyes rest |
| **Voice** | wake word (set your own), dictation, text-to-speech, learns your voice and tone |
| **Files & notes** | **find files by name, kind, folder, date or the words in them**, create/read/list, notes, clipboard, summarise, **convert between formats**, undo what ELI changed on disk |
| **Generation (docs/code)** | grounded documents and reports from your own evidence, scripts, projects, fixes to a file |
| **System status & info** | CPU/RAM/GPU status, time/date, weather, news digest, web search (network-gated) |
| **ELI's world** | bring 3D models into ELI's rooms, make up a small game to play in ELI VR |
| **Grounded introspection** | runtime, memory and pipeline status reported from *recorded* evidence, not guessed |
| **Memory & profile** | remember facts, recall, a sourced profile of what it knows about you |
| **Self-maintenance** | analyse failures, patch itself (with rollback), run tests, **fine-tune a LoRA on your conversations** |
| **Plugins** | install / enable / disable tools at runtime |
| **Tasks, time & planning** | **a whole task said in one message, worked through by itself**, alarms, timers, calendar, pomodoro, overnight and scheduled background jobs |
| **Proactive** | morning briefing, habits it offers to automate, its own proposals |
| **Shell & advanced** | run a shell command and the ones in ELI's own replies (reads run, changes wait for your yes, what can't be undone waits for "confirm"), search a folder's files, multi-step sequences |

Every action is real and traceable to code. Asking ELI *"what can you do?"* lists them, and the
web app's **Commands** tab has the full reference with example phrases.
</details>

## Design principles

What sets ELI apart from a typical assistant isn't cosmetic — it's baked into the architecture. I
can stand behind every one of these because each is a real mechanism in the code, not a line I liked
the sound of:

1. **Local and offline-first.** Everything runs on your hardware. A process-wide network guard
   (`eli/core/netguard`) fail-closes at the socket layer: with networking disabled, no outbound
   connection can be made, even by a component that tries. Online actions (search, news) are explicit
   and individually gated.

2. **Model-agnostic.** No model name or size is hardcoded on the inference path. ELI loads any local
   GGUF model, detects its chat template, and sizes context to the model's real `n_ctx_train`. Newer
   open models can be dropped in without code changes.

3. **Grounded introspection.** Asked about its own state, ELI reports from live runtime evidence —
   actual database row counts, the loaded model, the active pipeline — rather than generating a
   plausible answer. A no-fake-actions guard prevents it from claiming an action it did not perform.

4. **Self-maintaining.** It logs its own failures and can generate, syntax-check, apply, and
   automatically roll back patches to its own source. A LoRA/QLoRA pipeline (PyTorch/PEFT) can
   fine-tune the model on your own conversation history.

5. **Embodied.** It operates the desktop directly — applications, windows, input, screenshots,
   clipboard, image and live-screen understanding, and optional webcam gaze control — not just text.

6. **User-aware.** A continuous, semantic user model is read on every turn and feeds the persona,
   proactive, reflection, and memory subsystems, so context persists across sessions and adapts to
   how you work.

## Features

### Conversation and reasoning
Five reasoning modes — Quick, Normal, Advanced, Research, Expert. Quick uses a **single-pass
reasoning algorithm** at **light orchestrator depth**; Normal is one reasoned pass; Advanced, Research and
Expert use genuinely multi-pass strategies (self-consistency sampling, tree-of-thoughts branches, draft → critique).
**Every CHAT mode — including Quick — runs the gradient orchestrator and 15-agent bus** at scaled
depth; Quick is faster, not a bypass. The mode is auto-selected by how deep the question is, and
when supporting evidence is weak ELI deepens on its own: it re-gathers harder and escalates one
tier to raise its confidence *before* answering. For a Quick reply it can keep working in the
background and surface a better-grounded answer afterwards. Retrieval combines HyDE query expansion
(when eligible), vector + full-text + knowledge-graph search, re-rank, and synthesis — inside the
**12-stage cognition pipeline** (S01–S12 in `eli/kernel/pipeline_trace.py`), orchestrated with
parallelism, retries, caching, and fallback.

### Memory that persists
A four-store memory — a FAISS vector index, full-text search, a knowledge graph, and working memory —
maintains a living, versioned profile of you. It is dynamic: active projects stay current while
abandoned ones fade, so its picture of you reflects the present. It is read on every turn, so you
don't repeat yourself across sessions.

### Operates your computer
Open, close, focus, tile, minimise, or maximise applications and windows; switch workspaces; open
system / audio / power / network settings; open URLs and your IDE. Application launch is backed by a
live index of your machine's own executables — and if an app isn't installed, ELI offers to install
it for you (with your system's own package manager, on your confirmation). It also controls volume, types
text, moves and clicks the mouse, and writes
an email from a sentence and opens it filled in, in your mail program or web mail, for you to send. ELI never sends it.

### Voice, hands-free
Always-listening with a wake word **you can train** — and that hears you over background music. It
ducks your media to listen, waits for an unfinished command to complete, ignores its own spoken
output, and builds a per-user voice profile. Includes dictation, audio transcription, and a Kokoro
text-to-speech voice (36 voices, American and British English and Mandarin, on the CPU of any machine;
on a GPU with room for it, the more human Qwen3-TTS in ten languages, which also clones a voice from your
recording; elsewhere your system's own voice for a reply in another language) that never voices garbled
fragments. A separate "train my voice" session learns
your pitch, energy, and tone so its delivery adapts to how you sound.

### Vision and screen understanding
Local vision-language models describe any image or your live screen; OCR extracts text from
pictures; "find the button that says X" locates UI elements on screen; optional ambient glances keep
a rolling awareness. All local — no cloud vision APIs.

### Gaze control (webcam)
Eye-tracking via MediaPipe with calibration and smoothing — "open / click that" moves the cursor to
where you're looking and clicks it. A genuine hands-free and accessibility capability.

### Images
ELI reads images (descriptions, the text in a picture, what's on your screen). Ask in the chat for a
picture ("draw an image of a lighthouse at dusk") and it makes one with its local image engine: a
fast procedural renderer, or a diffusion model when one is set in Settings. The full image studio
(its kinds, colours and quality) is in **Creation Station**, sold on its own and in the ELI Suite.

### Documents and files
Find files by name, kind, folder, date or the words written in them; create, read, and list files and folders; summarise any file; analyse CSVs, PDFs (single or whole
folders), and images. **Convert any document** to PDF, PDF-via-LuaLaTeX, `.docx`, `.odt`, `.rtf`,
HTML, Markdown, `.tex`, EPUB, or `.txt` (pandoc + a LibreOffice fallback). Two standout tools:
- **Report Builder** — drop in your sources (PDFs, data, code, notebooks) and ELI writes a full
  document grounded in your evidence: every claim is tied to a source or marked `[source needed]` —
  no fabricated citations or numbers.
- **File Chat** — open a file or folder and have a conversation about its actual contents.

Even a quick "generate a document about X" runs a multi-stage grounded pipeline — gather evidence →
plan an outline → draft section by section against that evidence → review and revise.

### Coding agent
Describe a task and it plans it, decomposes it into a dependency graph, writes it, runs it in a
sandbox, tests it, and repairs its own bugs — remembering fixes for next time. Plus examine-and-fix
on your existing files (tiered scan → offer → verified, auto-reverting patch), project scaffolding,
diffs, and a built-in Sim-IDE. The IDE ships with ELI's own native code editor (line numbers,
Python syntax highlighting, current-line highlight, auto-indent); on a PyQt6 install with
`PyQt6-QScintilla` present it upgrades to QScintilla automatically.

### Scheduling and automation
Defer any command to a time — "open Spotify at 8pm", "get the news at 7am", "morning report ready
for 7:15" — to durable background workers that survive restarts ("every morning" makes it recurring).
Chain several commands in one sentence ("close Steam and set an alarm for 7am"). Alarms, timers, and
pomodoro included.

### Proactive and self-aware
A background daemon notices your patterns and *offers* (never silently) to automate routines, builds
your morning briefing, and surfaces things worth your attention through a governed, approval-gated
layer. Each time you step away it looks its own code and this machine over for changes, refreshes its
self-model, and moves its goals and tasks on; a step that could not be put back waits for your yes.

### Maintains and improves itself
Logs its own failures and runs a self-repair cycle (generate → verify → apply → auto-revert); runs
maintenance (update, rebuild indexes, refresh capabilities); audits its own runtime from live health
probes; detects a missing dependency and heals its environment; and can **train a LoRA adapter on
your own conversations**, locally.

### Web, news, and weather (network-gated)
With the Net switch on, ELI fetches web answers, weather, and a **synthesised news digest** — a
rolling, interest-matched read rather than raw headlines. With it off, networking is sealed at the
socket and nothing leaves your machine.

### Interfaces — desktop, terminal, and an optional local screen-share
The primary interface is a desktop GUI (Chat plus Labs, Report Builder, Coding, Tasks, and an
embodied self-model view); there's also a headless CLI. **ELI itself always runs on your computer
and only your computer** — the AI never runs on, or sends anything to, another device. Optionally,
you can open a window onto it from a phone or tablet browser **on your own home network** via a
built-in local server (loopback-only and token-gated by default). The phone is just a remote screen:
no AI runs on it, and nothing touches the internet.

### Make it yours
Swap the model (any local GGUF). Tune the mind via a dedicated Cognition settings panel that exposes
every knowledge-gathering limit and the synthesis budget. Extend it with a real plugin system
(weather, web, calendar, notes, pomodoro, and your own). Teach it routines it proposes. And control
the boundary with a single network toggle.

## Download and install

Every release on the **[Releases page](https://github.com/ShadowESC95/ELI_v3.0/releases)** carries
ready-to-run builds; you don't need Python or a source checkout for these.

| Your computer | Download | Then |
|---|---|---|
| **Windows** (x64) | `ELI-Setup-<version>.exe` | Run it. It installs the Microsoft C++ runtime if it is missing, and ELI offers the models for your hardware on first launch |
| Windows, no installer | `ELI_v3-<version>-windows-x64.zip` (also a portable and an Arm64 portable zip) | Unzip and run `ELI\ELI.exe` |
| **macOS 14+** (Apple chip: M1 or later) | `ELI_v3-<version>-macos-arm64.dmg` | Drag ELI to Applications and open it |
| **macOS 13.5+** (Intel) | `ELI_v3-<version>-macos-intel.dmg` | The same, for a Mac whose Apple menu → About This Mac names an Intel processor. Models run on its graphics card when the card passes ELI's test, else on the processor. Image generation isn't in it: PyTorch has no Intel Mac build. |
| **Linux** (x86_64) | `ELI_v3-<version>-x86_64.AppImage` | `chmod +x` it and run it. Needs glibc 2.39 or newer (`ldd --version`): Ubuntu 24.04+, Debian 13+, Fedora 40+, Linux Mint 22+; on an older system use the portable package below |
| Linux (Debian/Ubuntu) | `eli-v3_<version>_amd64.deb` | `sudo apt install ./eli-v3_<version>_amd64.deb` |
| Linux, hardware-aware setup | `ELI_v3.0-<version>-linux-portable.tar.gz` | Unpack it and run `./ELI_Setup.sh` |

`SHA256SUMS.txt` on the same page lets you check each download.

**Windows: Smart App Control.** ELI's Windows builds are not code-signed yet. Where Smart App Control
is on, Windows lets a program run only when it already trusts it or the program is signed, so it may
refuse ELI's programs and its inference engine; the installer warns you on its first page, and ELI
says so when it opens. For ELI to run there, Smart App Control has to be off (Windows Security →
App & browser control → Smart App Control). Read Windows' note before you switch it: on some versions
of Windows it can only be switched on again by resetting Windows.

**macOS: Gatekeeper.** ELI isn't notarized by Apple yet, so the first time you open it macOS says it
cannot verify ELI. Click **Done**, then go to **System Settings → Privacy & Security** and click
**Open Anyway**. Grant microphone, Screen Recording and Accessibility access when asked; they are
what voice, screenshots and desktop control need.

The first run is a **blank slate** (no preloaded data): a short, skippable "what should I call you?"
intro, then the model chooser for your hardware.

## Quick Start (from the source)

**Linux / macOS**: `install.sh` gives you a system report, a plan, installs ELI's own
inference engine built for your kind of card (or compiles it here), then offers the models for your hardware (chat, vision, memory), each with where it would run:

```bash
cd ELI_v3.0                    # private distribution — obtain from the licensor
bash install.sh                 # interactive: report → plan → install → pick model(s)
./scripts/eli_launch.sh         # launch the desktop app (first run shows a quick setup)
```
Flags: `--yes` (no prompts) · `--cpu-only` (leave the graphics card out) · `--choose` (pick models) · `--auto` (the recommended model) · `--model=<key>`, e.g.
`--model=qwen3.5-9b` · `--no-model` · `--latest` (newest packages instead of the frozen lock) ·
`--skip-torch`.
With several Pythons installed, the installer uses the one the most of ELI's packages come
ready-made for on your machine, and the newest PyTorch build your GPU and driver can run.

**Windows** (double-click `install.bat`, or PowerShell):
```powershell
.\install.bat            # frozen lock + engine check + database set-up  (/cpu, /latest)
.\eli.bat                # launch
```

## Choose your models

ELI needs one local **model** (the brain). The first launch (a tab each for the chat model, vision and
memory), the start-up window and the installers' chooser (`--choose`) offer 21 open chat models for the
hardware a computer has — from no graphics card of its own (the processor, integrated graphics, a Mac)
to graphics with 24 GB or more — each tier's picks as **fast**, **normal** or **large** (a bigger model,
or a mixture of experts), each with where it would run on your computer and one recommended. A
mixture-of-experts model can run on a small card with its experts in RAM: a 35B-A3B on one 8 GB GPU.
Grab several and switch any time:

```bash
python -m eli.core.model_download --choose   # chat models (any number), a vision model, the embedder
python -m eli.core.model_download --auto      # the recommended chat model and the embedder
```

| for a computer with | fast | normal | large |
|---|---|---|---|
| no graphics card of its own (the processor, integrated graphics, a Mac) | Qwen3.5-2B, Gemma 4 E2B | Qwen3.5-4B, Phi-4-mini-instruct, Ministral 3 3B | gpt-oss-20b (MoE), Qwen3.6-35B-A3B (MoE) |
| a graphics card with up to 4 GB | Qwen3.5-2B, Gemma 4 E2B | Qwen3.5-4B, Phi-4-mini-instruct | Qwen3.6-35B-A3B (MoE), gpt-oss-20b (MoE) |
| graphics with 4 to 12 GB | Qwen3.5-4B, Gemma 4 E4B | Qwen3.5-9B, Ministral 3 8B, Gemma 4 12B | Qwen3.6-35B-A3B (MoE), gpt-oss-20b (MoE), Phi-4 |
| graphics with 12 to 24 GB | Qwen3.5-9B, gpt-oss-20b (MoE) | Ministral 3 14B, Phi-4, Qwen3.8-27B | Qwen3.6-35B-A3B (MoE), Gemma 4 26B-A4B (MoE), Inkling 2 Mini (MoE) |
| graphics with 24 GB or more | Qwen3.6-35B-A3B (MoE), gpt-oss-20b (MoE) | Qwen3.8-27B, Gemma 4 31B, Olmo 3.1 32B | gpt-oss-120b (MoE), Qwen3.5-122B-A10B (MoE), Mistral Small 4 119B (MoE) |

**Vision** (images and the screen) is a model of its own with its projector, chosen the same way:
Qwen3.5-0.8B, Qwen3.5-2B, Qwen3.5-4B, Gemma 4 E4B, Qwen3.5-9B, Gemma 4 12B, Qwen3.8-27B. **Memory** uses one embedder, chosen by role: nomic-embed-text v1.5 (fast), BGE small (English) v1.5 (fast), EmbeddingGemma 2 (normal), nomic-embed-text v2 (mixture of experts) (normal), Qwen3-Embedding 0.6B (large); nomic-embed-text v1.5 is
installed unless another is chosen, and changing it rebuilds the memory index by itself.

Every one is from its maker or unsloth on Hugging Face, under Apache-2.0 or MIT, pinned to a revision,
checked by its SHA-256 on download, and kept with its licence beside it: the full list with sizes and
sources is in **[models/MODEL_LICENSES.md](models/MODEL_LICENSES.md)**.

You can also drop **any `.gguf`** into `models/`, or point ELI at your own catalog
(`ELI_MODEL_CATALOG`). Default TTS is Kokoro's **`af_heart`** (Kokoro-82M + whisper STT, fetched pinned and checksum-checked
on install or first use; the release builds carry the voice) — see
**[models/MODEL_LICENSES.md](models/MODEL_LICENSES.md)**. Want ELI to *speak in its own voice*
out of the box? Fine-tune your own model — see **[`blueprints/finetuning_guide.md`](blueprints/finetuning_guide.md)**.

## Optional: a remote view over your own network

The desktop app is the main event, but I also gave ELI a small built-in **home server** (a local
FastAPI app) so you can pull it up in any phone/tablet/desktop browser **on your own home network**
as a second screen. **The AI still runs entirely on your computer** — the browser is just a window
onto it. Nothing runs on the device, and nothing reaches the internet.

```bash
./scripts/eli_serve.sh             # this computer only  → http://127.0.0.1:8081/
./scripts/eli_serve.sh --lan       # your home network   → prints a token-protected URL
```

### The web app — ten tabs
The web app is installable (PWA: "Add to Home Screen", offline shell), has light/dark themes and a
sidebar, and lets you recolour the chat to taste.
- **Overview** — a live dashboard of cards you choose and arrange: ask ELI, GPU/CPU/RAM vitals, the
  model and runtime, goals and scheduled tasks, now playing, rooms, scenes and automations, research
  corpora, internet access, audit integrity and a recent-activity feed that refreshes on its own.
- **Chat** — talk to ELI from any device; inference stays on the host. Streams replies token-by-token,
  renders **markdown + code** (with copy), keeps **multiple sessions/history**, and has **stop** and
  **regenerate**. Plus **"Talk to ELI"** voice: tap the mic and speak; it stops when you do (your phone's
  audio is transcribed by ELI's *local* whisper model), and tick **Speak replies** to have answers read back in ELI's *local*
  voice — no cloud STT/TTS, the audio never leaves your machine.
- **Commands** — a searchable catalogue of every documented action (with descriptions and example
  phrases). Tap a phrase to drop it into the chat box.
- **Home** — ELI's **own** device server (see below): **find** devices on your network, group them into
  **rooms**, control them (toggles, brightness, per-room "all on/off"), build **scenes** and
  **automations** — all over **MQTT**, no Home Assistant, no cloud. ELI learns how you use them and
  suggests automations.
- **System** — ELI's own **measured** telemetry: GPU temperature/utilisation/VRAM, CPU load/temp,
  RAM, the loaded model, and uptime — the same grounded source ELI reports from, so the numbers are
  real, never guessed.
- **Research** — **shared** local document corpora for working alone or **together**: collaborators on
  the server ingest files (`.pdf` / `.txt` / `.md`), paste notes, and ask questions **grounded only in
  those sources, with citations** — all on ELI's own embedder + FAISS. Every contribution is
  **attributed** (who added/edited/asked what), shown as members + a per-corpus activity feed and
  recorded in the tamper-evident Audit trail. Documents never mix with ELI's memory; nothing leaves the box.
- **Audit** — a **tamper-evident** trail of every action (who did what, with what outcome). Each record
  is **HMAC-SHA-256 chained** to the one before it, keyed with a secret stored *separately* from the
  database (`config/.audit_hmac_key`, owner-only, or `$ELI_AUDIT_HMAC_KEY`). So any edited / deleted /
  reordered / downgraded record is detected — and a local attacker who can write the database but can't
  read the key can't forge a clean chain. The tab shows a live "verified intact / tampering detected"
  verdict and a per-user event list. (Keep the key off the DB's backups/media to preserve that property.)
- **Admin** — an enterprise management console (admin role): chain-integrity status, totals, a
  **per-user activity** rollup (click a user to drill into their recent actions), the **approval /
  risk-gate policy**, and **user management** — create **admin / member / viewer** accounts (each gets a
  one-time token) and revoke them.
- **Settings** — ELI's settings in groups, its voices and the installed models; an admin can change them.
- **Connect** — a QR code and the address for opening ELI on a phone on your network.

An **MCP** page alongside lists the external tools ELI is connected to over the Model Context Protocol.

### ELI device server (the Home tab) — a local home-AI, MQTT, no Home Assistant
ELI keeps its **own** device registry and talks to devices **directly over MQTT** — the open DIY-IoT
standard (ESPHome / Tasmota / Zigbee2MQTT, or anything that speaks MQTT). No Home Assistant, no vendor
cloud. It is a full local home-AI:
- **Find devices** — scan the LAN over **mDNS** for MQTT brokers + smart devices (one click fills the
  broker for you), or register a device by its command/state topics, or auto-populate from the standard
  retained MQTT discovery messages.
- **Control** — toggles, brightness, rooms with per-room "all on/off" — from the web, or by **voice**
  ("turn on the desk lamp", "turn off the kitchen").
- **Scenes** — name a group of device states ("Movie mode"); activate from the tab or by voice
  ("activate movie mode").
- **Automations** — a **trigger** runs **action(s)**: triggers are a clock time, **sunrise/sunset**
  (±offset, computed locally from your lat/lon — no network), or **when a device turns on/off**; actions
  control a device or activate a scene; optional **conditions** ("only if the TV is off") and
  **multi-action**.
- **Learns + proactive** — ELI tracks how you use devices (recorded as a preference in its memory),
  is **aware of the home state** when you ask in chat, and **suggests automations** from your patterns
  ("you usually turn the lamp on around 20:00 — automate it?") — accept and it's scheduled for real.

The broker/mDNS are local-network only: ELI registers **only your broker host** with its offline socket
guard (`netguard`), so the offline-by-default policy is unchanged for everything else. Credentials are
stored locally and never returned by the API.

### Security
- **The auth gate fails closed.** By default — no `ELI_API_TOKEN`, no explicit opt-out — every
  action endpoint returns `401`. The guarantee no longer depends on the launcher script: a raw
  `uvicorn api.server:app`, a Docker `CMD`, a systemd `ExecStart`, or any other ASGI-direct launch
  that never runs `main()` is **locked down**, not wide open.
- **Roles (admin / member / viewer), opt-in.** Define users (`python -m eli.runtime.api_users add <id>
  <role>`, or the Admin tab) and every request's token resolves to a **(user, role)**: a **viewer** is
  read-only (browse dashboards, no actions), a **member** acts but is `403`'d from the Admin console,
  an **admin** manages everything. **Attribution is authenticated** — a member can't claim to be someone
  else in the audit trail. With no users defined it stays single-operator (the loopback owner is admin).
  Tokens are stored only as **SHA-256 hashes**; the raw token is shown once.
- **Loopback is zero-friction.** Launch via `scripts/eli_serve.sh` (or `python -m api.server` on the
  default `127.0.0.1`) and same-machine use is tokenless — `main()` enables tokenless serving *only*
  for a genuine loopback bind (set `ELI_API_ALLOW_TOKENLESS=0` to require a token even locally).
- **Any non-loopback bind requires a token.** Expose beyond loopback (`--lan`, `ELI_API_HOST=0.0.0.0`)
  with no token and ELI **auto-generates one and prints it** rather than ever serving unauthenticated.
  Every endpoint — chat, command execution, smart-home/system controls, research ingest — sits behind it.
- **Research ingest is sandboxed.** The Research tab can only read documents under a configured root
  (default `artifacts/research/_sources/`, or set `ELI_RESEARCH_ROOT`); paths outside it are rejected and
  a directory ingest is bounded by file-count / total-byte caps. A client can never make the server read
  arbitrary host files.
- Keep it on your **own LAN**. Don't port-forward it to the public internet; it's a personal-network tool.

### Maintenance
- **Stable token:** set `ELI_API_TOKEN=<your-token>` (env or your service unit) so clients don't break
  on restart; otherwise a fresh token is generated each non-loopback start and printed to the logs.
- **MQTT broker password changed?** Re-enter it in the Home tab: it replaces the stored one.
- **Port/host:** `ELI_API_PORT` (default 8081) and `ELI_API_HOST` (default `127.0.0.1`).

Full details: **[`docs/SERVER_AND_WEB_APP.md`](docs/SERVER_AND_WEB_APP.md)**.

## Privacy

What you say, what ELI remembers and your files stay on your computer. No accounts, no telemetry, no
subscription, no asterisks. A fresh install knows **nothing** about you until you talk to it, and you can
wipe your data whenever you want.

**What does go online, and when:**

- *With the Net toggle on:* what you ask for that needs it: a web search, the news, the weather for your
  place, a page you name. The site gets that request, as it would from your browser.
- *Whatever the toggle says, because you asked:* a model or voice you choose to download, an update you start.
- *Once, by itself, at the first start:* the parts ELI needs and the install did not carry (the memory
  embedder, the default voice, the speech recognition model and, where the graphics card has room, the
  natural voice's runtime). Only files are fetched; nothing about you is sent.
The licence is checked on your computer; nothing goes online for it.

With the toggle off every other connection from ELI to the internet is refused at the socket. A program
that is not ELI answers for itself: Ollama, an MCP server, a plugin you install, a speech server of your
own, or the browser ELI opens for you.

**Your choice of models.** ELI is tied to none. Chat takes any GGUF model or, if you want it, one Ollama
runs; vision any GGUF with its projector; pictures a diffusers model; memory any GGUF embedder; speech
recognition the Whisper family, and voices ELI's own, your system's or a clone. A speech server of your
own can bring any other voice or recognition model. Each has a list on the Models page.

## Documentation

- **[First-time installation](first%20time%20Installation/INSTALLATION_GUIDE.md)** — downloads, the setup wizard, hardware matrix
- **[First run](docs/FIRST_RUN.md)** — what happens the first time ELI opens
- **[Server & Web App](docs/SERVER_AND_WEB_APP.md)** — the local FastAPI server and the phone/web app
- **[Cross-platform coverage](docs/CROSS_PLATFORM.md)** — capability × platform matrix
- **[Model runtime policy](docs/model_runtime_policy.md)** — how context, layers and batch are sized
- **[Train your own model](blueprints/finetuning_guide.md)** — from your approved conversations to a GGUF
- **[MCP server](docs/MCP_SERVER.md)** — ELI's tools for other programs over the Model Context Protocol
- **[Embodiment](docs/EMBODIMENT.md)** — ELI's world, rooms and VR body
- **[Bundles](docs/BUNDLES.md)** · **[Marketplace](docs/MARKETPLACE.md)** · **[Commercial licensing](docs/COMMERCIAL_LICENSING.md)** · **[Store](docs/STORE.md)**
- **[Release pipeline](docs/RELEASE_PIPELINE.md)** — how a release is built, checked and published
- **[Blueprints](blueprints/)** — how every part works, subsystem by subsystem, with the faults found and fixed

## Under the hood

<details>
<summary><b>Architecture / project layout</b></summary>

- `eli/core` — paths, settings, contracts, hardware profile
- `eli/kernel` — control loop, cognitive engine, state models (`stages/` pipeline)
- `eli/cognition` — reasoning, grounding, agent bus, working memory
- `eli/memory` — episodic, semantic, FAISS vector index, knowledge graph
- `eli/planning` — goals, jobs, autonomy, proactive daemon, scheduling
- `eli/execution` — router + executor + **`effectors/`**: a dispatch **registry** where each action
  family is its own module. **231 actions across 45 effector modules** (of 247 `SUPPORTED_ACTIONS`);
  adding a capability is a drop-in module + one `register()` call, never a god-file edit. Each
  module loads on its own, and a packaged build that is missing one fails its self-test
- `eli/perception` — audio, screenshots, OS controller, TTS/STT
- `eli/runtime` — arbitration, verification, security policy
- `eli/plugins` — tool plugins (install/enable/disable at runtime)
- `eli/gui` — PySide6 desktop app, decomposed into `main_window/` (mixin-composed `EliMainWindow`)
  and `labs/` (one file per Labs tab)
- `eli/editions` · `eli/bundles` · `eli/licensing` — edition packs (a manifest each), bundles
  (separate ELI applications opened on this core) and the licence gate; a licence names products,
  and editions overlay the core, never fork it
- `eli/cli` — headless REPL (`eli --headless`)
- `config` — portable default settings · `models` — local GGUF payloads (gitignored)
- `tests` — a large pytest suite (including a `claims/` layer that checks the project against
  its own documentation); CI gates a cross-platform portable subset (no GGUF/display/GPU) on
  Linux, macOS, and Windows, and runs the whole suite on a Linux runner on every push to `main`;
  a release tag is refused until those checks have passed on its commit

**Scaling:** the loader reads each model's real `n_ctx_train` from GGUF metadata, and its load plan
fits layers, context, batch and (for a mixture of experts) which experts stay in RAM to the memory
free on each card, measured with llama.cpp before the model loads; it then says what it chose and why.
One path runs a 3B on a laptop and a 35B on a workstation. Several GPUs: the start-up window's split is
**Automatic** (each card filled to its free memory) or **Manual** (the shares you set), and profiles in
`config/gpu_profiles.json` still apply. Always local, never cloud, at every size.
</details>

<details>
<summary><b>Developer setup (from a source checkout)</b></summary>

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements-full.txt
python -m pip install -e .[full]
python -m eli            # GUI   ·   python -m eli --headless   # terminal REPL
```
Per-platform requirement profiles: `requirements.lock.txt` (frozen, reproducible),
`requirements-windows.txt`, `requirements-macos.txt`, `requirements-android.txt`,
`requirements-full.txt`. Headless slash commands: `/status`, `/mode`, `/reset`, `/help`, `/quit`.

Use the path helpers in `eli.core.paths` (`project_root`, `data_dir`, `models_dir`,
`user_db_path`, …) instead of hard-coded machine paths — the repo is designed to be movable.
Most users leave `ELI_PROJECT_ROOT` unset (auto-detected). Env reference: `.env.example`,
`.env.full.example`.
</details>

<details>
<summary><b>Packaging & releases</b></summary>

```bash
bash scripts/package_eli_release.sh                 # wheel/sdist
bash scripts/package_desktop_app.sh                 # portable Linux desktop package
bash build_packages.sh wheel deb appimage macos windows
```
A real Windows `.exe`/`.msi` must be built on Windows; a signed/notarized macOS `.dmg` on macOS.
Large model/voice binaries are distributed separately (GitHub Release assets) via
`scripts/upload_github_asset_files.py` / `restore_github_asset_files.py` — they exceed Git's
100 MB blob limit.
</details>

<details>
<summary><b>Cross-platform limits</b></summary>

Guards + aliases cover Windows, macOS, Linux, BSD, and Android/Termux, but no package makes every
OS permission instant: Windows may need SmartScreen approval + audio/COM packages; macOS needs
Screen-Recording/Accessibility permissions; Linux desktop control depends on Wayland/X11 +
PulseAudio/PipeWire; Android/Termux is headless-only; GPU acceleration depends on local drivers
(CUDA for NVIDIA, Vulkan for AMD, Intel and Qualcomm graphics and for older NVIDIA cards, Metal on Apple
chips; ELI tests each card first and uses the processor when a card gets the test wrong). Full matrix: **[`docs/CROSS_PLATFORM.md`](docs/CROSS_PLATFORM.md)**.
</details>

## Tested on & known limitations

*Last updated 2027-01-01 (v3.0.205).*

I'd rather tell you exactly what I've run than pretend it's flawless everywhere.

**What I run every day, end to end:** Linux (x86_64) with NVIDIA GPUs (two cards). That's my
machine, so it's the one platform where I can say the whole thing — install, first run, the full
test suite, voice, vision, the server, all of it — genuinely works. If you're on Linux + NVIDIA,
you're on the tested path.

**What every release is checked on:** each push builds and smoke-tests ELI on Linux, macOS and
Windows, and runs the whole test suite on Linux; each release builds the Windows installer, the
macOS disk image and the Linux AppImage, starts each one and runs its self-test (on Windows after a
silent install, the way a user installs it).

**What testers have run:** a Windows PC with a 4 GB GPU, a Windows laptop with no GPU, and a Mac.
What they hit on 3.0.183 is handled in 3.0.186: Smart App Control refused ELI's inference engine
without a word, and now the installer and ELI say when it is in the way; one small model was offered
for a 4 GB card, and now the chooser offers several fast, normal and large models for each kind of
computer; and up to 3.0.199 macOS refused to open the Mac app, which from 3.0.201 is opened by macOS
itself before every release. **AMD and Intel graphics** run through Vulkan; I haven't run ELI on such a
card myself yet. If you run ELI on any of these, I'd genuinely love the output (working or broken) so I
can close the gap for everyone.

**The honest edges:**
- **Desktop control varies by OS.** The core — chat, memory, the model, the server, vision — is
  portable. The part that drives your actual desktop (window control, some audio, screenshots) is
  built on Linux and routed through a cross-platform layer; it's the piece most likely to be rough
  on Windows/macOS on first run.
- **macOS needs permissions.** The first time ELI takes a screenshot or moves the mouse, macOS asks
  for Screen-Recording and Accessibility access (System Settings → Privacy). Grant them and retry.
- **Not run on real hardware yet:** an Intel Mac with an AMD card (tried on GitHub's Intel Mac only), and an NVIDIA card
  beside an AMD or Intel one in the same PC. ELI tests every card before it uses it and stays on the processor when the card
  gets it wrong.
- **No ready-made app for ARM Linux or Windows on ARM.** On ARM Linux, install from source; for Windows on
  ARM there is a portable zip that installs from the source (experimental).
- **AMD voice is CPU-only.** The speech-to-text engine (CTranslate2) has no ROCm support, so on an
  AMD GPU it stays on the CPU — it works, just not accelerated. On NVIDIA it uses the GPU when there
  is room beside the model, and the CPU otherwise.
- **Windows secret-file permissions are best effort.** ELI writes its token/key/settings files
  `0600` on Unix; on Windows, where that bit means nothing, it removes inherited permissions and
  grants only your account (`icacls`, in `eli/core/secure_io.py`). If that call fails, the file
  keeps the permissions of the folder it is in — for an installed ELI, your private profile folder
  (`%LOCALAPPDATA%\ELI_v3`).
- **Big models can be slow to load or run out of memory.** A large model takes a minute on first
  use, and if VRAM/RAM is tight the server can drop mid-reply. Running the server on its own (not
  alongside the desktop app) loads the model once and avoids most of that.
- **Android/Termux is headless** — server + CLI only, no desktop GUI.

None of these are hidden gotchas — they're the honest edges of a local, embodied assistant that
touches real hardware. I'd rather you know them going in.

## Security

Defence-in-depth, all local:

| Layer | Protects against |
|---|---|
| Prompt-injection guard | Strips `[INST]`, `<\|im_start\|>system`, jailbreak phrases before the model sees input |
| SQL identifier validation | Allowlist regex on every f-string SQL identifier — no injection via table/column names |
| Shell gate (`RUN_CMD`) — denylist | Destructive patterns (`rm -rf /`, `mkfs`, fork bombs) and dangerous executables (`dd`, `fdisk`, …) are **denylisted**. With Full Control off (the default), every command in the line is checked — after `;`, `&&`, `\|`, inside `$( )` and backticks: commands that only read run (read-only subcommands of tools like `git status` count), anything else must be listed in `ELI_ALLOWED_CMDS`, and writing a file needs Full Control |
| Shell gate — Full Control caveat | The **ELI Full Control** toggle (off by default) **bypasses the shell gate entirely** — every command runs, *including* the destructive denylist. Enable it only when you intend ELI to have full machine access |
| Custom-agent trust | SHA-256 registry — unregistered/tampered agent files are skipped at load |
| Offline-by-default | A process-wide network guard fails closed unless a task is explicitly authorised online |

## Project status & contributing

I work on ELI most weeks and keep shipping. I'm the one who decides what goes in and when it
releases — but bug reports and ideas are genuinely welcome, and I'll keep it moving as long as it's
useful to people. So far, it very much is.

- **Found a bug or have an idea?** Email [clearbuild.tech@proton.me](mailto:clearbuild.tech@proton.me).
- **Want to contribute code?** ELI v3 is proprietary and doesn't take code from outside; see
  **[CONTRIBUTING.md](CONTRIBUTING.md)**. The open-source edition, ELI v2 (AGPL-3.0), does.
- **Security issue?** See **[SECURITY.md](SECURITY.md)** — report it privately, not in a public issue.
- **Want to build on ELI?** Plugins, MCP servers and bundles for the marketplace are yours to license
  and price — see **[docs/MARKETPLACE.md](docs/MARKETPLACE.md)** and the developer terms.

## Licensing & purchasing

ELI v3 is **paid, proprietary software**: you buy it once and keep it. The full terms are the
**[ELI End User Licence Agreement](COMMERCIAL_EULA.md)** (final wording shown at checkout), plus the
supplement for your tier in [docs/eula/](docs/eula/).

| | |
|---|---|
| **Price** | To be confirmed: ELI v3 for one computer, or the **ELI v3 Suite** with ELI VR and ELI Creation Station ([geteli.tech](https://geteli.tech)) |
| **Payment** | One-time. No subscription |
| **Updates** | Every 3.x release is included. ELI v4 will be a separate, paid upgrade |
| **Tiers** | Personal (1 machine) · Pro (up to 3 machines, commercial use) · Enterprise (per order) — a 7-day trial runs first |
| **Internet** | Not needed to keep using it — the key is checked on your machine. With Net on, ELI asks GitHub once per start for a newer release, and sends nothing about you |
| **Reinstall / new machine** | Allowed — re-activate with your key |
| **Your data** | Yours. ELI never sends your conversations, memories or files anywhere |
| **Modify** | For your own licensed machines; **no redistribution** |
| **Bundles** | ELI Legal, ELI VR and the other official bundles are separate products, bought separately ([schedules](docs/eula/bundles/)) |

**Buying a license:** see **[docs/STORE.md](docs/STORE.md)** (Ko-fi / email until automated checkout).
Pro, Enterprise, hosting rights, or bulk: **[clearbuild.tech@proton.me](mailto:clearbuild.tech@proton.me)**.

### License key & activation

1. Purchase → receive a **license key** (receipt / email).
2. First run → **enter the key** (or `eli --activate-key …` from the CLI). A bundle's key is
   entered the same way; each product has its own key.
3. The key is verified **on your machine** against a signature built into ELI. ELI never goes
   online for its licence: no server, no account. A licence covers a number of computers, each with
   its own key: send the seller your licence number and the computer's activation code
   (`eli --activation-code`, a one-way code made from the operating system's install id), and enter
   the key you get back.
4. Moving to a new computer: `eli --deactivate-license` on the old one removes its key; tell the
   seller, who frees its seat.

Details: **[COMMERCIAL_EULA.md](COMMERCIAL_EULA.md)** §5 · how it works:
**[docs/COMMERCIAL_LICENSING.md](docs/COMMERCIAL_LICENSING.md)**.

## License

ELI v3 is **proprietary commercial software** — © 2026 Jason Fitzgibbon Bridgeman (GitHub: [ShadowESC95](https://github.com/ShadowESC95), <clearbuild.tech@proton.me>). All rights
reserved. It is licensed only under the **[ELI End User Licence Agreement](COMMERCIAL_EULA.md)**
(see [LICENSE](LICENSE)); having a copy of the software or its source does not by itself grant a
licence. Third-party components keep their own licences — see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md); every build carries each one's own licence and notice
files in its `THIRD_PARTY_LICENSES/` folder, listed in `INDEX.md`.

**Seeing ELI redistributed, hosted, or sold somewhere?** That is not permitted.
Please report it — with a link — to [clearbuild.tech@proton.me](mailto:clearbuild.tech@proton.me).

## Contact

Questions, feedback, or interested in a license/services beyond the terms above?

- **Email:** [clearbuild.tech@proton.me](mailto:clearbuild.tech@proton.me)

For **purchasing**, **commercial licensing**, redistribution rights, or hosting beyond the
[license](LICENSE), see **[Licensing & purchasing](#licensing--purchasing)** or email directly.
