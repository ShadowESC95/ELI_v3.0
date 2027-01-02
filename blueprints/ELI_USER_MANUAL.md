# ELI — The Complete User Manual

### Plain-English Edition · with flowcharts

*A friendly, no-jargon guide to everything ELI can do and how to make it do it.*

---

This manual assumes **zero** technical background. You talk to ELI in normal English — by
**typing** in the chat box or **speaking** — and it does things on your computer, answers
questions, remembers what matters to you, and learns your routines. Everything runs **on your own
machine**, not in the cloud.

> **The one rule worth knowing:** ELI is **offline by default**. It only touches the internet
> when *you* ask for something that needs it (a web search, the news, downloading a model). Your
> conversations, files, and memories never leave your computer.

How to read this manual:
- **Just want to use it?** Read §1–§5 and the cheat sheet (§18). That's enough to be productive.
- **Want the whole picture?** Read straight through — every feature is here, in plain terms.
- **🟢 / 🟡 / 🔴 tags** at the start of some sections mean *anyone / a little technical / advanced*.

---

## Table of contents
1. [What ELI is (in one minute)](#1-what-eli-is-in-one-minute)
2. [How ELI works when you ask it something](#2-how-eli-works-when-you-ask-it-something)
3. [Getting started](#3-getting-started)
4. [Your first hour with ELI](#4-your-first-hour-with-eli)
5. [Talking to ELI](#5-talking-to-eli)
6. [A tour of the window](#6-a-tour-of-the-window)
7. [What ELI can do — by everyday task](#7-what-eli-can-do--by-everyday-task)
8. [ELI remembers you (memory)](#8-eli-remembers-you-memory)
9. [ELI learns your routines (habits)](#9-eli-learns-your-routines-habits)
10. [ELI helps before you ask (proactive)](#10-eli-helps-before-you-ask-proactive)
11. [Voice, wake word, and dictation](#11-voice-wake-word-and-dictation)
12. [Seeing your screen and images (vision)](#12-seeing-your-screen-and-images-vision)
13. [The ELI server & using it from your phone](#13-the-eli-server--using-it-from-your-phone)
14. [Models: picking, switching, and training your own](#14-models-picking-switching-and-training-your-own)
15. [How hard ELI thinks (reasoning modes)](#15-how-hard-eli-thinks-reasoning-modes)
16. [Settings you'll actually touch](#16-settings-youll-actually-touch)
17. [Privacy & staying offline](#17-privacy--staying-offline)
18. [Troubleshooting](#18-troubleshooting)
19. [Quick phrasebook (cheat sheet)](#19-quick-phrasebook-cheat-sheet)
20. [Add-ons: plugins & the community marketplace](#20-add-ons-plugins--the-community-marketplace)
21. [Making ELI your own: custom agents](#21-making-eli-your-own-custom-agents)
22. [Glossary](#22-glossary)
23. [Appendix A — Under the hood: how ELI thinks (the full pipeline)](#23-appendix-a--under-the-hood-how-eli-thinks-the-full-pipeline)
24. [Appendix B — Under the hood: how ELI remembers (the full memory system)](#24-appendix-b--under-the-hood-how-eli-remembers-the-full-memory-system)
25. [Appendix C — Under the hood: how ELI stays safe and yours (security)](#25-appendix-c--under-the-hood-how-eli-stays-safe-and-yours-security)

---

## 1. What ELI is (in one minute)

ELI is a **personal AI assistant that runs on your own computer**. Think of it as a capable helper
that can:

- **Talk with you** like a knowledgeable person — by text or voice.
- **Operate your computer** — open apps, play music, manage windows, type for you.
- **Look at things** — your screen, images, PDFs, spreadsheets — and explain them.
- **Write for you** — documents, notes, code, scripts.
- **Remember** what matters about you, and **learn** your daily routines.
- **Act on its own** when helpful — a morning briefing, a heads-up, a suggestion.

The big difference from cloud assistants: **it's yours**. It runs locally, stays private, has no
subscription, and you can even retrain its "voice" yourself (§14).

Here's the whole thing at a glance:

```mermaid
mindmap
  root((ELI))
    Talk
      Type or speak
      Wake word
    Do
      Open apps
      Play music
      Manage windows
      Type for you
    See
      Your screen
      Images and PDFs
      Spreadsheets
    Create
      Documents
      Notes
      Code and scripts
    Know you
      Memory of facts
      Living profile
      Learned habits
    Act on its own
      Morning briefing
      Suggestions
      Overnight tasks
    Private
      Runs locally
      Offline by default
      No accounts
```

---

## 2. How ELI works when you ask it something

🟢 *Anyone — this is the mental model that makes everything else click.*

When you say or type something, ELI follows the same honest loop every time:

```mermaid
flowchart TD
    A([You ask ELI something<br/>type or speak]) --> B{Is it a command<br/>or a conversation?}
    B -->|A command<br/>'open spotify'| C{Does it need<br/>the internet?}
    B -->|A conversation<br/>'how are you?'| H[ELI replies in its<br/>own voice]
    C -->|No| D[ELI does it<br/>on your computer]
    C -->|Yes, e.g. news/search| E{You allowed<br/>online for this?}
    E -->|Yes| F[ELI fetches it,<br/>tells you it went online]
    E -->|No| G[ELI stays offline<br/>and says so]
    D --> I{Did it actually<br/>work?}
    F --> I
    I -->|Yes| J([ELI confirms what it did])
    I -->|No / unsure| K([ELI tells you honestly —<br/>never pretends it worked])
    H --> J
```

**The promise in that diagram:** ELI is **built not to fake an action**. When it says it played a
song or fixed a file, that claim comes from the code that actually ran it — and when it couldn't,
it is designed to say so plainly instead of bluffing. This is enforced in software, not just good
manners. It is a strong guard rather than a mathematical guarantee: no filter over a language
model can promise perfection, so ELI is built to fail loudly rather than quietly invent.

---

## 3. Getting started

🟡 *A little technical, but only once.*

### Installing (one download per platform)
Get the latest from **GitHub Releases**. Every release is built in CI and **launch-tested on
Windows, macOS and Linux** before it can publish.

- **Windows:** run `ELI-Setup-<version>.exe` — installs per-user, no admin password. ELI offers GPU
  acceleration at its first start, for any card; with Smart App Control on, Windows keeps the GPU pack
  off (the pack is not code-signed), and ELI says so, that models run on the processor, and where the
  setting is. If Setup finds an older ELI it offers a **fresh install** (resets settings & memory;
  keeps downloaded models). You get three shortcuts: **ELI**, **ELI Server**, **Uninstall ELI**.
- **macOS:** take the `-macos-arm64.dmg` for a Mac with an Apple chip (macOS 14 or later) or the
  `-macos-intel.dmg` for an Intel one (macOS 13.5 or later); Apple menu → About This Mac says which. Open it, drag **ELI** into Applications. The first
  time, macOS says it cannot check ELI (it is not notarised yet): press **Done**, then System Settings →
  Privacy & Security → **Open Anyway**. An Apple chip's graphics are used as they are; an Intel Mac's
  graphics card is offered its engine.
- **Linux:** `chmod +x ELI_v3-<version>-x86_64.AppImage` and run it. On first launch it offers
  **applications-menu entries** (ELI, ELI Server, and a working Uninstall).

```mermaid
flowchart TD
    A([Run the installer / AppImage]) --> B[First launch]
    B --> C{GPU detected?}
    C -->|NVIDIA| D[Offer: CUDA engine<br/>one-time download, verified]
    C -->|AMD, Intel, Qualcomm,<br/>integrated, Intel Mac| E[Offer: Vulkan engine<br/>one-time download, verified]
    C -->|Apple chip| F[Metal built in]
    C -->|None / decline| G[CPU engine - always works]
    D --> H{Chat model installed?}
    E --> H
    F --> H
    G --> H
    H -->|No| I[Choose a chat model, vision and memory:<br/>by tier and role, where each runs, one recommended]
    H -->|Yes| J
    I --> J[Quick interview]
    J --> K([Ready - say hello])
```

### What arrives on first launch
| Asset | When | Size |
|---|---|---|
| **The Kokoro voice** (speech out) | already inside the installer (a source install fetches it on first use) | ~340 MiB |
| **Memory embedder** (memory/recall) | the one chosen at first launch (nomic-embed-text v1.5 unless you choose another) | ~70 MiB – ~640 MiB |
| **Vision model** (images, the screen; optional) | if you choose one at first launch | ~0.7 – ~17 GiB |
| **Whisper** (speech in) | the one chosen at first launch, or fetched on first voice use while the network is on | ~460 MiB |
| **GPU engine** (optional) | if you accept the GPU offer | ~25 MiB (AMD, Intel, integrated) · ~1 GiB (NVIDIA) |
| **Chat model** | if you accept the model offer | sized to your hardware (e.g. ~4.7 GiB) |

Everything ELI knows and downloads lives in **one per-user folder** that **survives upgrades**
— like a save-game: `%LOCALAPPDATA%\ELI_v3` (Windows), `~/Library/Application Support/ELI_v3`
(macOS), `~/.local/share/ELI_v3` (Linux). Databases start as a **true blank slate** — no
personal data ships in any installer.

### Starting over, or uninstalling
- **Clean slate:** tick *Fresh install* in the Windows setup, or run `ELI --fresh-start`
  anywhere (keeps downloaded models unless you add `--purge-models`).
- **Uninstall:** Windows → the **Uninstall ELI** shortcut. Linux → the **Uninstall ELI** menu
  entry (removes the entries, offers to delete your data, then delete the AppImage file).
  macOS → drag the app to Trash; your data folder is listed above.
- **GPU later / undo:** `ELI --install-gpu-pack` (ELI picks the right one) ·
  `ELI --remove-gpu-pack`.
- **From source (developers):** `bash install.sh` from a clone works exactly as before.

### First launch — the quick interview
The very first time you open ELI, it doesn't know you yet, so it asks **three short questions**
(your name, what you do, how you like to be spoken to). Ten seconds, and you can **skip it**
entirely. From there, ELI builds its understanding of you naturally as you talk.

### Opening ELI
- **Desktop app (full experience):** the **ELI** shortcut / menu entry (installer builds), the
  AppImage itself (Linux), or `scripts/eli_launch.sh` from a source clone.
- **From your phone:** the **ELI Server** shortcut (or `ELI --server`) starts the home server
  with the connect QR — see §13.

---

## 4. Your first hour with ELI

🟢 A gentle on-ramp. Try these in order — each builds confidence.

1. **Say hello.** Type `how are you?` — get a feel for ELI's voice.
2. **Ask what it can do.** `what can you do?` lists its capabilities.
3. **Open something.** `open the file manager` or `open firefox`.
4. **Play music.** `play lo-fi on YouTube`, then `pause`, then `skip`.
5. **Look at your screen.** `what's on my screen?`
6. **Tell it a fact.** `remember that my dog's name is Rufus`. Later: `what's my dog's name?`
7. **Set a reminder.** `set a timer for 5 minutes`.
8. **Get a briefing.** `what's the news?` (this one goes online — ELI will say so).
9. **Check on ELI itself.** `what are you running on?` shows its model and hardware.
10. **Go hands-free.** Say the wake word **"computer"**, then a request.

By the end you've touched conversation, control, vision, memory, reminders, the web, voice, and
introspection — the whole surface.

---

## 5. Talking to ELI

There are two ways, freely mixed:

- **Type** in the chat box and press Enter.
- **Speak** — click the microphone, or say the **wake word** (default **"computer"**) then your
  request. Change the wake word to anything (§11).

You don't need special phrasing. Talk normally:

> "open spotify and play some lo-fi"
> "what's on my screen?"
> "remember that my sister's name is Anna"
> "set an alarm for 7am"

**Chaining:** ask for several things at once —
> "close steam and set an alarm for 7am"
> "open spotify then play Juicy by Notorious B.I.G."

**If ELI isn't sure** what you meant, it asks — it won't guess wildly or pretend. And if a request
needs the internet, it tells you before going online.

**If you're having a hard time:** ELI is tuned to notice genuine first-person distress (it's built
to ignore ambient audio and dark jokes, not to over-react). When it does, it steps out of
task-mode and gently checks in — pointing you toward real human support rather than ploughing on
with commands or reciting a canned line. It's a steer, not a script.

---

## 6. A tour of the window

🟢 ELI Pro is organised into **tabs**. You'll mostly live in **Chat**; here's the rest in plain
terms:

| Tab | What it's for |
|---|---|
| **Chat** | Talk to ELI, by voice or text. Home base. |
| **Quick Actions** | One-tap buttons for the things you do most. |
| **Memory** | What was said and what ELI remembers: search it, read it, add a memory, export it; and **What ELI knows**: everything it holds about you, to read, correct and forget. |
| **Proactive** | What ELI does of its own accord: what is **waiting for you**, your **Habits** (turn on and off, edit, add your own), its **Suggestions**, **Summaries** and **Insights**, and **Self-Improve**: what it has learned and how each lesson has done, each failure once, and the fixes it proposes to its own code, each waiting for your yes. |
| **Tasks** | Scheduled & overnight jobs and their status. |
| **Screen** | Watch/read your screen, take screenshots, OCR. |
| **Coding** | Your code with ELI beside it: ask about it, have it changed while you watch, run it, or have ELI write and test something new. |
| **Report Builder** | Generate longer documents/reports with sources (evidence → outline → draft → revise). |
| **Files** | Browse and open your files, and talk about one with File Chat. |
| **Eli's World** | ELI's own world-model view: its rooms and what is in them. |
| **Labs** | Power-user workshop — notebook, Jupyter, calculator, physics, file-chat, **projects/workspaces**, sim-IDE, **training** (§14). |
| **Extensions** | Plugins, MCP servers and the **Marketplace** (§20). |
| **Settings** | Models (incl. the model switch), runtime and hardware, reasoning and reply length, identity, audio (ELI's voice, the microphone, the wake word), agents, gaze, the **Web Server** for your phone, and advanced options; privacy (§16). |
| **Audit** | What ELI did and how each thing ended, whether that record was ever changed, and how the last answer was made. |

Pictures asked for in the chat are made as Settings → Identity says (model, size, number, steps) and the
first one is shown under its message; the image studio itself is in **ELI Creation Station**.

You rarely need the tabs directly — almost everything is reachable by **asking** in Chat:
"show my habits", "what do you remember about me", "show background jobs", "make an image of …",
and ELI opens or reports the right thing.

---

## 7. What ELI can do — by everyday task

🟢 Real things you can say. ELI understands many phrasings — these are examples.

### 🎵 Music & media
- "play lo-fi on YouTube" · "play Juicy by Notorious B.I.G. on Spotify"
- "pause" · "skip" · "next song" · "previous track" · "shuffle" · "repeat this song" (with no player named,
  the button on the screen first, then the player)
- "what's playing?" · "stop the music" · "skip the ad" (YouTube, when skippable)

### 🪟 Apps & windows
- "open spotify" · "launch firefox" · "open the file manager" · "open github.com" · "go to settings"
- "open pasta recipes on bbc.co.uk" (looks for them on that site)
- "write an email to anna@example.com saying I will be late" · "draft an email to my landlord about the boiler":
  it opens in your mail program, or in Gmail, Outlook or Yahoo, filled in. You send it; ELI never does.
- "close chrome" · "focus the browser" · "switch to workspace 2"
- "tile windows" · "maximise the window" · "show desktop" · "next window"

### 🔊 Volume, typing, mouse
- "volume up" · "mute" · "set volume to 30"
- "type hello world" · "press enter" · "press ctrl+c" (keys held together) · "left click" · "move the mouse up"
- "click 300,400" (that point on the screen) · "click the pause button on youtube" (the player's own control)

### 📄 Files & notes
- "create a file notes.txt" · "make a folder called projects" · "read notes.txt"
- "move the tide tables into documents" · "copy report.docx to my desktop" · "rename draft.md to final.md" ·
  "delete old.txt" (it goes to the trash, and "undo that" brings it back) · "print the harbour plans".
  A file is found by its name in full, without its ending, or as you would say it.
- "find the pdf on my desktop" · "which files mention the harbour project" · "find the newest file in my downloads":
  by name, kind, folder, date or the words written in them. It looks in your own folders first, and says so when it
  stopped before it had looked everywhere.
- "list the files in ~/Documents" · "write a note saying buy milk" · "search notes for budget"
- "compare a.csv and b.csv" · "diff old.txt new.txt" (what differs between two files)
- What ELI just wrote: "save that as a document" · "save your answer as report.md" · "save that to my notes"
- "what's in my clipboard?" · "summarise report.docx" · "convert report.md to pdf"

### ✍️ Writing, documents & code
- "write a report on renewable energy" · "generate a document about X"
- "write a bash script to monitor the GPU" · "solve this: implement a function that …"
- "fix the bugs in foo.py" · "examine eli/memory/memory.py for errors" → ELI scans, **offers**
  fixes, and applies them only if you say "yes, fix it". · "show the diff"
- "fabricate a test dataset for X" → ELI generates synthetic/test data on a topic.
- The **Report Builder** tab turns "generate a document on X" into a real report: it gathers
  evidence, plans an outline, drafts each section, then **reviews and revises** it — with
  document-type quality profiles. It's generation-first, not a one-shot dump.

### 📊 Screen, images, PDFs, spreadsheets
- "what's on my screen?" · "find the submit button on screen" · "find the word compose" ·
  "click compose" (finds the text and clicks it) · "take a screenshot"
- "describe cat.jpg" · "read the text in image.jpg" (OCR)
- "summarise report.pdf" · "analyse data.csv" · "watch my screen" / "stop watching"

### 🌐 Information
- "what time is it?" · "what's the date?" · "weather in Paris"
- "what's the weather in Dublin tomorrow?" → that day's forecast. With no place ELI asks "Where?"
  once and remembers it for the session.
- "what's the news?" / "catch me up" → a **synthesised** briefing, not a raw dump
- "search the web for X" (goes online — ELI tells you) · "gpu status" · "system stats"

### ✅ Saying yes, picking, answering
Whatever ELI offers or asks, your next message is read against it. This is the same for every
topic, not only reminders.
- **"yes" does it.** "Want me to walk you through how that works?" → "yes please" and ELI does
  exactly that. So do "go ahead", "sounds good", "do it".
- **Pick from a list.** When ELI lists steps and asks whether to go ahead, "do 2", "1 and 3",
  "the second one" or "the abstract one" runs just those; "yes" runs them all. Steps ELI can
  act on are carried out; steps it does by writing are written.
- **Answer in a word.** After "Which one, A or B?" a bare "B" is the answer. After "Is it formal
  or casual?" so is "formal".
- **"no thanks" drops it.**
- A few things ELI will not do on a "yes" to its own offer (clearing a persona lock, deleting
  memories, running a shell command). It tells you the words to say instead.
- An offer stays open until ELI says something else, or the conversation ends.

### ⏰ Reminders, timers, calendar, scheduling
- "set an alarm for 7am" · "wake me up at 7am on friday" · "set a timer for 10 minutes" · "wake me in 20
  minutes" · "remind me at 4pm to go over my slides" · "remind me in 20 minutes to stretch"
- **Calendar.** ELI keeps its own calendar on your machine: no account, nothing leaves the
  computer. "add dentist appointment on friday at 2:30pm to my calendar" · "what's on today?" ·
  "what have I got on this week?". A timed event gets a reminder 30 minutes before and one at the
  start: a desktop notification with a sound, and a line in the chat. Reminders survive a restart;
  one that came due while ELI was closed is shown as missed when ELI next starts (up to 18 hours
  later).
- **Changing it.** "i meant 8pm" or "move the dentist to next monday" moves the event and its
  reminders. "cancel the dentist appointment" removes it; "clear my reminders" removes them all.
  When more than one entry matches, ELI lists them and asks which.
- **Mention it and ELI offers.** Say "I have a presentation at 7.30pm" in passing and ELI asks
  whether to put it in the calendar; "yes" adds it.
- **When ELI has to ask, answer in a word.** "add dentist appointment to my calendar" gets
  "When is it?"; "friday at 3pm" finishes the job. "cancel the dentist" with two entries gets a
  numbered choice; "the second one" or "the check-up" picks.
- ELI knows what is coming up: "how long until the presentation?" is answered from the calendar
  and the clock, not from the web.
- The calendar is also written to `calendar.ics` in ELI's data folder, which any calendar app can
  import. Repeating events are not supported.
- "start a pomodoro"
- "research the best solar inverters overnight" · "build me a script at 2am" → **background jobs**
- "show background jobs" · "check job 5"

### 🔧 Asking ELI about itself (honest introspection)
- "what are you running on?" (model, context, GPU) · "how does your memory work?"
- "what do you know about me?" · "what updates have you made recently?" · "status"
- "what has worked lately?" · "which of your commands keep failing?" → ELI's own record of its
  runs: how often each action worked here, why it failed, and what worked instead. When an
  action fails, ELI says what failed and why; if something else has worked for the same thing
  before, it tries that at once and tells you, or offers it.
- Every silent decision ELI makes (a memory it recalled, a belief it used, how it read your
  sentence, something it made in its house, a fix it proposed, a memory it let go, a note it wrote)
  is kept with its reasons, how sure ELI was, and what came of it. In ELI VR they appear on the
  screens of the room they belong to and hang as sheets there (the Evidence Wall, the Debug
  Basement, the Upgrade Bay, the Core, the Memory Archive, the Anomaly Room); pick a sheet up and
  ask "why did you think that?", "how sure were you?", "is this still right?": ELI answers from
  that record, and says what the record does not hold.

### 🎯 Playing with ELI in its rooms (ELI VR)
- "let's play a game", "set up a catch game", "hide something for me to find": a game is set the
  moment you ask, from how you did last time (a step harder after a good game, kinder after a bad
  one); ELI's own name and lines for it follow when its mind has them.
- "set up the range", "give me a gun": a table of guns beside you and targets ahead; a target
  scores by the ring it is hit in. "stop the game" ends one; "how did I do" has a true answer.
- Of its own accord ELI builds, paints, relights, and now writes notes of its own, pinned on the
  Evidence Wall; the moments it acts on include what surprised it and what it let go.

### 🧰 Having your add-ons do the work
With ELI Creation Station or ELI CAx installed (and licensed), ask ELI, and the add-on does it:
- "compose a calm 20 second tune in Creation Station for Northwind" · "write posts for X and LinkedIn about our spring sale
  in Creation Station" · "make a browser game about catching stars in Creation Station"
- "create a room ventilation study in CAx called Office" · "solve the Office study in CAx" · "what did the Office study give?"

The work runs in the background: ask "how is it going?", say "cancel job 3" to stop it, and ELI tells you when it is done
and where the result is. If something needed is missing, ELI asks for it. Each add-on works without ELI as well.

### 👁️ Eye control (gaze)
- "calibrate gaze", then "enable gaze". With it on, ELI clicks **where you're looking** when you
  say "open" / "left click" / "right click" / "hit enter" — hands-free pointing.
- **Fully hands-free *and* voice-free — dwell-click.** Say **"enable gaze clicking"** (or turn on
  **Dwell-click** in Settings) and ELI clicks wherever you **rest your gaze for about a second** —
  no mouse, no voice needed. This is built for people who can't use their hands *or* speak
  reliably. Tune the hold time, wander radius, and sensitivity in Settings (`gaze_dwell_seconds`,
  `gaze_dwell_radius`). Turn it off any time; it's opt-in.
- "gaze status" · "disable gaze"

### 🎨 Making images
- "make an image of a red bike by the sea" · "generate a picture of …"
- Two engines: a fast **procedural** one (always available) and **diffusion** (SSD-1B) for
  photoreal results — ELI briefly frees the model's VRAM to run it. Results save locally; the
  defaults are in Settings → Identity. For a studio of its own (kinds, colours, styles, quality,
  variations, editing), use **ELI Creation Station**.

### 🧩 Coding & building things
- "solve this: implement a function that …" → ELI plans it, writes it, then **verifies and
  repairs** it.
- "generate a project that does X" (a full multi-file scaffold) · "write a bash script to …"
- "examine eli/memory/memory.py for errors" → a tiered scan; it **offers** fixes and applies them
  only if you say "yes". · "show the diff" · "generate tests for your code" (it writes *and*
  sandbox-verifies them). The **Coding** tab and the built-in **IDE** are home for this.

### 🔧 ELI improving itself
- "improve yourself" → a self-improvement patch cycle — proposed, and **gated by your approval**.
- "generate patch" · "improve yourself and propose verified fixes" → the coding agent drafts verified
  fixes for recent failures as a **background job**
  (it can take many model calls); "check job N" for the result. Say "in the foreground" to wait for it.
- "show your self-improvement log" · "patch yourself" · "upgrade yourself" (git pull → deps →
  rebuild indexes) · "run your self-tests". The **Self-Improve** tab shows what it's proposing.

### 🔌 Plugins & your own agents
- "list plugins" · "enable the X plugin" · "install the X plugin" · "plugin status"
- You can **build your own agent** just by describing it — ELI runs a short dialog, validates it,
  and registers it live (the create-agent flow).

### 🌙 Overnight & scheduled work
- "research the best solar inverters overnight" · "build me a script at 2am" · "every night,
  regenerate the test report" → durable **background jobs** that survive restarts.
- "show background jobs" · "check job 5". The **Tasks** tab lists them.

### 🎭 Shaping ELI's voice (persona)
ELI's personality is **emergent** — it forms from your profile, your history, and the way you talk
to it, not from a hand-written script. Most of the time you leave it alone and it just *becomes*
itself with you. When you want to steer it, you can, without erasing that:
- "lock your persona to a terse senior engineer" · "what persona are you locked to?" · "clear
  persona lock". A lock **layers on top** of the emergent voice for the session; clearing it hands
  the wheel back to the natural persona.
- "refresh your persona" reloads it from your latest profile (after ELI's learned something new
  about you).
- **Set how it talks to you** — say *"speak to me more bluntly"*, *"be funnier"*,
  or *"respond as Rick"* and it **sticks** (say *"reset your tone"* to clear it). You can also set
  it in **Settings → Identity → Tone / how ELI speaks**. This explicit preference takes priority
  over the tone ELI infers, but leaving it blank keeps ELI's natural emergent voice in charge.
- ELI also keeps a small set of **core values** (memory policy, verbosity, safety) that are part
  of its persona and evolve alongside it.

The rule of thumb: **the emergent voice is the default; a
lock is put on top of it when you ask.** ELI won't drift into a scripted character on its
own, and a lock never overwrites the underlying personality — it sits on top until you clear it.

### 🎚️ Tone & emotion — reading the room
ELI **reads the emotional situation from two independent signals** — the *sound* of your voice
(energy, mood) and the *content* of what you say — and shades **how** it delivers: its wording, its
voice (pace, warmth, pauses), and its avatar expression all move together. If you're clearly
frustrated it gets calmer and more direct; if you're playing, it plays back; if you're upset, it
softens. **This never changes who ELI is** — its core personality stays exactly the same; it just
picks the tone that's most useful for the moment.

You can also set the register yourself: *"be comedic"*, *"talk street"*, *"sound more
professional"*, *"use a deadpan tone"* — and *"go back to normal"* (or *"be yourself"*) to hand it
back to ELI's own read of the room. There's a growing palette of tones (comedic, professional,
curious, deadpan, tender, street-smart, gremlin, and more), and you can add your own in
`config/voices/tones.json`. Turn the whole thing off with `ELI_TONE_ADAPT=0`.

---

## 8. ELI remembers you (memory)

🟢 ELI builds a private, evolving understanding of **who you are** and reads it every time you
talk, so you never repeat yourself.

```mermaid
flowchart TD
    A([You're talking to ELI]) --> B{What kind of thing<br/>did you say?}
    B -->|'Remember that ...'| C[Saved as a durable fact<br/>kept until you remove it]
    B -->|Just chatting<br/>interests, focus, tone| D[Quietly updates ELI's<br/>living profile of you]
    C --> E[(Local memory<br/>on your computer)]
    D --> E
    E --> F([Read every turn so ELI<br/>stays in context])
    G[/Old, abandoned topics<br/>fade over time/] --> E
```

**Tell it something to keep:** "remember that my sister's name is Anna" · "my name is Alex" · "store it"
(what you said just before) · "your name day is the 3rd of May" (kept as ELI's own)
**Ask what it knows:** "what do you remember about my car?" · "what do you know about me?" ·
"explain everything you know about me and where it's stored" (a sourced, detailed answer) ·
"what's special about today?" (also what was said of this date before, in any year).

**It remembers the thread, not just facts:** when a conversation ends, ELI quietly summarises it
and carries a digest of your recent sessions forward — so it recalls what you've been *working
through* over days, not just isolated one-off facts.

**It knows your projects and your work:** "what have I made for Northwind?" · "where did I get to with the shed?" ·
"what did I make in Creation Station yesterday?" Projects from Labs, tasks, and work done in your add-ons are all searched
when you ask. (ELI Legal's matters are its own and never among them.)

Everything is stored **locally** in small private databases. The **Memory** tab's page **What ELI knows** lists all of it in
one place: read it, correct it, or have ELI forget it. A brand-new install is a **blank slate** — ELI knows nothing about you until you talk.

---

## 9. ELI learns your routines (habits)

🟢 If you ask for the same thing again and again on **several different days**, ELI notices
and **offers** to automate it. It never activates anything without your "yes".

```mermaid
flowchart TD
    A[You open your email app<br/>around 9am, several days] --> B{Asked for on most of the days<br/>you used ELI, 3 or more?}
    B -->|No| X[ELI stays quiet<br/>no nonsense suggestions]
    B -->|Yes| C[ELI offers:<br/>'Add this as a habit? yes/no']
    C --> D{Your answer}
    D -->|No| E[Dropped, won't ask again]
    D -->|Yes| F{Has today's time<br/>already passed?}
    F -->|Yes| G[Runs it now once,<br/>then daily from tomorrow]
    F -->|No| H[Runs at the time, daily]
    G --> I([Active habit — edit in Proactive, Habits])
    H --> I
```

A routine can be anything you ask for: an app, the news, music, a device at home. ELI looks at how often you asked
for it on the days you used ELI, whether it goes with a time, certain weekdays or starting ELI, and it learns
from which offers you took. Manage them in **Proactive ▸ Habits** (add, edit, turn off), or say "show my habits". It
only proposes what you **really repeated on several days**, and it **always asks first**.

---

## 10. ELI helps before you ask (proactive)

🟢 With **proactive mode** on, ELI can do helpful things on its own — a **morning briefing**, a
gentle suggestion, or a goal it thinks would help. It's conservative and easy to control:

- "start proactive mode" / "stop proactive mode" · "proactive status"
- "morning report" / "give me my briefing" (news, weather, your agenda)
- "do you have any proposals for me?" / "what's on your agenda?"

Schedule real unattended work too:
> "research X overnight" · "generate tests for your code tonight"

These appear in the **Tasks** tab and survive restarts.

### Give ELI a whole task

Say what you want done, in as many parts as it takes:

> "read north.txt, south.txt and yard.txt in ~/stock and write the total number of crates to total.txt"

ELI works on it in your pauses, one step at a time: each step is chosen from what the last one found. You can keep
talking to it. "How is the task going?" shows the steps, and the **Tasks** tab shows them too. It ends with a report: what
was done, what shows it, and what was not done and why. Closing ELI does not lose the task.

**When it asks you.** It reads files and makes changes that can be put back without asking. It asks before anything it
could not put back: sending something, installing something, running a program. You can answer "yes", "no", or
"always", which allows that one thing from then on; the **Tasks** tab lists what you allowed and takes it back. Web
look-ups follow the **net toggle**.

**The model matters, and the report says how it went.** In our tests a 27B model finished nine of the eleven tasks it
was given and a 7.5B model five. A 4B model finished six of fourteen, and in three it called something finished that was
wrong or half done, so with a small model look at the result yourself. A sum or a rule it got wrong is written as it
got it, so check what it worked out. The report lists what was done with the step that shows it, and what was not
done and why.

**If you do not like the result**, say "undo that". ELI keeps what was there before it changes a file.

**It learns from the replies you turn down.** When your next message rejects a reply ("no, that's not what I
asked"), ELI keeps that turn with what you said of it. A lesson from it is kept only when, tried on the turn as you
asked it, it gives a better reply, and it counts as helping while your message after a reply it was used for does not
reject that one too. The **Self-Improve** tab lists every lesson and how it has done.

**What it thinks of itself it only suggests.** When something keeps failing, or it finds a weak spot in its own code,
it suggests a goal. Nothing happens until you say yes, and what you turn down is not suggested again. Say "yes, always"
to a fix for its own code and it applies such fixes by itself from then on, each checked on a copy first; if you put
back more of them than you let stand, it asks again.

To have ELI start on your goals without a yes for each, set the operator policy to `goal_driven` in the Operator
Console. `observe_only` there, or `ELI_AUTONOMY_TICK=0`, stops all of its own work.

How far it gets depends on the model: a larger one plans better.

---

## 11. Voice, wake word, and dictation

🟢 ELI is fully usable hands-free.

```mermaid
flowchart LR
    A([Say the wake word<br/>'computer']) --> B[ELI starts listening]
    B --> C[You speak your request]
    C --> D[ELI transcribes it<br/>on your computer]
    D --> E[ELI does the task]
    E --> F([Optionally speaks the answer back])
```

- **Wake word:** say **"computer"** then your request. Change it: "change the wake word to athena".
  ELI trains its listener on the new word automatically — works even over background music.
- **Personalise to your voice:** "enroll my wake word" (records you saying it and adapts).
- **Hands-free with a Bluetooth headset, from any room:** connect the headset (the system makes it the
  input; ELI listens on the input the system is set to), press **🎤 Mic** once, and talk: the wake
  word, then the request. What you say aloud is answered aloud, in the headset. Mic stays on across
  restarts until you turn it off. Running only the server (no window)? In the web page, turn on **Settings ▸ Voice ▸
  Microphone / wake word** and the server listens on this computer's microphone the
  same way. A headset's own buttons are not read: the wake word is what wakes ELI.
- **Dictation:** "start dictation" / "stop dictating" — speak and ELI types into the active field.
- **Transcribe a recording:** "transcribe audio.wav"
- **ELI speaking back:** "say good morning", or words in quotes after "speak" (*speak "dinner is ready"*).
  "Speak slower", "speak in full" or "say that again" are about how ELI talks, not words to say aloud.
- **A more human voice:** ELI's voice is Kokoro on every machine. On a computer with an NVIDIA GPU that
  has room for it beside the model, ELI sets up **Qwen3-TTS** by itself (the installer, the first-run
  setup, or ELI in the background: a runtime of its own and 2.5 to 4.5 GB of weights, fetched once).
  At the **startup model picker** leave **Voice engine** on **Automatic** and ELI uses it wherever the
  GPU has that room, or pick **"Natural neural (Qwen3-TTS)"**; or say *"use the natural voice"* any time. Pick **Kokoro** to keep all of the GPU
  for the model. When the GPU voice cannot run, ELI speaks with Kokoro and Settings says so.
- **Change ELI's voice:** the voice dropdown next to the chat box, **Settings ▸ Audio ▸ "ELI's voice"**, or
  just ask — *"use the alan voice"*, *"switch your voice to amy"*, *"use a natural male voice"*.
- **ELI's voices:** ask ELI directly — *"what voices do you have"*, *"use a British male voice"*,
  *"use the emma voice"* — or use **Settings ▸ Audio ▸ "ELI's voice" > "Voice library..."**. ELI has
  **36 voices: American and British English and Mandarin**, female and male, each graded by its makers;
  all come with the voice and are selectable immediately. A reply in another language is spoken by the
  GPU voice where it runs (ten languages), else by your system's own voice for that language.
- **Character voices:** choose `char:calm`, `char:robotic`, `char:energetic`, `char:synthetic`, or `char:refined`
  from the same dropdown — each is a real voice plus a live effect chain. You can make your own,
  and downloading a character's "ideal base" voice (flagged in the voice library) sharpens it.
- **Make your own voice:** **Settings ▸ Audio ▸ "Make a voice from a recording"** — either **drop in a clip** (a short, clean
  ~6–20s .wav/.mp3/.mp4 of the voice you want) or click **"Record a voice now"** to capture 12
  seconds from your mic on the spot. You can also say *"create a voice called Nova from clip.mp4"*.
  It sounds like your sample where the GPU voice runs (above); elsewhere it is kept, and ELI uses a normal voice.
- **ELI's face reacts:** the little animated face shows how ELI feels, **moves its mouth while it
  speaks**, and shows a focused look while it's thinking.
- **Teach ELI your voice & tone:** "train my voice" — it learns your pitch/energy and even emotion
  cues, then adapts how it speaks to you.
- **Conversation mode — just talk:** click **💬 Converse** next to the microphone button, or say or
  type *"let's have a conversation"*. Now there is no wake word for each turn: say what you want,
  pause to think if you need to (ELI waits for the rest of a sentence you leave hanging), and ELI
  answers out loud as it writes, in its fast mode. The label beside the button says whether ELI is
  listening, thinking, speaking or paused.
  - **Cut in** any time: just start talking. ELI goes quiet at your first syllable and listens.
    What it had said so far is what it remembers saying.
  - **Pause and go on:** *"wait"*, *"hold on"*, *"pause"* — ELI stops where it was; *"go on"*,
    *"continue"* — it carries on from there. *"Stop"* or *"that's enough"* — it stops and listens.
  - **Change how it sounds:** *"speak slower"*, *"faster"*, *"softer"*, *"louder"*, *"calmer"*,
    *"more excited"*, *"more serious"*, *"speak normally"*, *"use the British voice"*,
    *"switch to Emma"*, *"blend Heart and Emma"*. The change is heard from the next phrase on, kept
    for next time, and shown beside the button. (With the GPU voice the same words steer its
    delivery.)
  - **Finish:** *"stop the conversation"* (or *"goodbye"*), or click the button again. It also ends
    by itself after a silence longer than you usually take to answer.
  - Typing works the whole time; replies are still spoken.
  - **What still needs the wake word:** anything that acts on the computer — opening, closing or
    switching apps and windows, deleting, copying, moving or renaming, installing, a shell command,
    making a folder or file, shutting down or restarting — however it is asked (*"could you shut
    down the pc"*). A television or someone else in the room cannot start those; say the wake word
    first. Talk, questions, timers, notes and the music need none.
- **Hearing you in a noisy room:** ELI measures the room all the time and listens for speech just
  above it — a fan, a television or music raise the level it needs, and it comes back down when the
  room is quiet. **Settings ▸ Audio** shows the level live; *Automatic sensitivity* is on by default
  (turn it off to set a number yourself). Each time you say the wake word and ELI acts on what
  follows, it keeps that recording (never its own voice, never music alone) and, once it has enough
  new ones, retrains its wake-word listener on how you actually say it, in the rooms you actually
  use it in. If you have enrolled your voice ("enroll speaker <name>"), your voice wakes ELI more
  easily and a stranger's or a television's less. On Linux with PipeWire, *echo cancellation* in the
  same page takes ELI's own voice and music out of what the microphone hears.
- **If voice misbehaves:** "run voice diagnostics".

---

## 12. Seeing your screen and images (vision)

🟢 ELI can actually **look**:

- **Your screen:** "what's on my screen?" · "what does this error say?" · "find the submit button"
- **Image files:** "describe cat.jpg" · "read the text in this image" (OCR)
- **Documents:** "summarise report.pdf" · "analyse data.csv" · "analyse the pdfs in that folder"
- **Continuous watching:** "watch my screen" (and "stop watching")

Vision needs a vision model: choose one at first launch, or download one later (§14).
With a webcam set up, ELI even supports **eye-tracking control**: "enable gaze control",
"calibrate gaze", then click where your eyes rest.

---

## 13. The ELI server & using it from your phone

🟡 *Slightly technical, but only at setup.*

ELI includes a built-in **server** and **web app**. Start the server on your computer and chat with ELI from your
**phone or tablet's browser** over your home Wi-Fi — while all the actual thinking stays on your
computer.

```mermaid
flowchart TD
    A([Start the ELI Server<br/>on your computer]) --> B{Who should reach it?}
    B -->|Just this computer<br/>default| C[Private to localhost]
    B -->|My phone/tablet<br/>on home Wi-Fi| D[Start in LAN mode]
    D --> E[It prints an address<br/>+ a security token]
    E --> F[Open that address in<br/>your phone's browser]
    F --> G[Enter the token once]
    G --> H([Chat with ELI from your phone<br/>thinking stays on the PC])
    C --> H
```

- Start it from the desktop app — **Settings → Web Server** (a "this computer" button and a
  "phone / Wi-Fi" button that shows the exact link to open). Or run `scripts/eli_serve.sh` (Mac/Linux) /
  `scripts/eli_serve.ps1` (Windows). Full details: `docs/SERVER_AND_WEB_APP.md`.
- The web app is **installable** — your phone's "Add to Home Screen" makes it open like an app, and the
  shell works offline. Light/dark themes; you can recolour the chat.

### Starting the server, and what it prints
Start the server and it does two friendly things so you never have to hunt for the address: it
**prints a clickable link** (Ctrl/Cmd-click it right in the terminal), and it **auto-opens your
local browser** to the dashboard. (Set `ELI_API_NO_BROWSER=1` if you'd rather it didn't.)

- **This computer only (default):** the dashboard opens at `http://127.0.0.1:8081/`. No token —
  you're on the machine, so you're trusted automatically.
- **Phone / Wi-Fi (LAN mode):** it prints your computer's LAN address (e.g.
  `http://192.168.1.20:8081/`) with a **one-time token** baked into the link, plus a **QR code**
  in the Connect tab. Scan it or open the link and you're in.

### The token, and the rotate button
The phone's token is **stable** — it's saved (permissions `0600`, under your config dir) and
survives server restarts, so a paired phone stays paired; no re-scanning every reboot. Lost the
phone, or just want a clean slate? Hit **rotate**: it mints a fresh token and instantly cuts off
anything still using the old one.

### How the link keeps your token safe
The token rides in the link's **fragment** — the part after the `#` (`…:8081/#token=…`). Browsers
**never send the fragment to the server**, so your token can't land in the server's access log (or
any proxy log in between). When the page loads it reads the token from the fragment, stores it
locally, then **wipes it from the address bar** so it isn't left in your history either. Links with
`?token=` work too, but everything ELI prints or displays uses the safe fragment form.

### Talk hands-free, with a headset
Press **💬 Conversation** under the message box once. Then just talk: ELI hears when you stop, answers aloud, and listens
again. Nothing more to press. Say "stop the conversation" to end it; "speak slower" and "use the British voice" work too.
Keep the page open: the screen stays on by itself, as a phone that locks takes the microphone away. While ELI speaks it
does not listen: press the microphone button to cut it off.

### Voice from the phone needs HTTPS
Browsers block the microphone on a plain `http://` LAN address, so the phone **mic** needs a
secure page. Start with `--https` (or the HTTPS toggle) and ELI runs a *second* server alongside
on port **8443** with a self-signed certificate — accept the one-time "not private" warning and
the mic works. Plain HTTP stays the primary path (it's what QR scanners open reliably); HTTPS
runs *in addition*, purely for voice.

### Switching the model from the dashboard
**Settings → Model** lists every chat model in your model folders, with sizes. Pick one and ELI
**hot-swaps** it live — no restart. Only real, installed files show up, so you can't point it at
something that won't load, and only an **admin** can switch it. The dashboard's Voice, Vision and
Image groups also take the speech-to-text model, the vision model and projector, and the image
model, and the Model group takes extra **model folders** (separated as PATH is).

### Two servers, one machine
Worth knowing: "the server" is really **two** local services. The **web/API server** (port 8081)
serves the dashboard, the phone app, and a small API. The **device server** is a separate MQTT
service that talks to your smart-home gear (see the Home tab, below). Both run locally; both are
yours. Everything about who's allowed in — tokens, roles, the loopback trust — is laid out in
**Appendix C (Security)**.

### Under the hood (for scripts & power users)
The web/API server is a **FastAPI** app served by **uvicorn** (`api/server.py`). You rarely touch
it directly — the desktop app and the launcher scripts wire everything up — but if you script it,
a handful of environment variables control it:
- `ELI_API_HOST` — `127.0.0.1` (default, this-computer-only) or `0.0.0.0` (LAN mode).
- `ELI_API_PORT` — the HTTP port (default `8081`); the HTTPS voice server uses `8443`. ELI v2
  uses the same default: `/api` says which ELI answered (`"product": "eli_v3"`), and when another
  program (ELI v2 among them) holds the port, ELI v3 serves on the next free one instead of
  reporting "already running", and writes the port it serves on to `server.json` in its data folder
  so ELI VR finds it.
- `ELI_API_TOKEN` — set your own token; if unset, ELI uses the saved stable one
  (`config/api_token`, permissions `0600`) so a paired phone survives restarts.
- `ELI_API_ALLOW_TOKENLESS` — honoured only on loopback; LAN mode always requires the token.
- `ELI_API_NO_BROWSER=1` — start without auto-opening the local browser.

The launchers wrap all of this: `scripts/eli_serve.sh` (Mac/Linux) and `scripts/eli_serve.ps1`
(Windows) start LAN mode, then print the phone link (with the safe `#token=` fragment) and the
**exact** firewall command for your OS — the quickest way in from a terminal. The API itself is a
small REST surface (chat, status/telemetry, model list/switch, voice, memory, research, audit);
full endpoint detail lives in `docs/SERVER_AND_WEB_APP.md`.

### If a phone can't connect
Nine times out of ten it's the firewall. When it starts in LAN mode ELI prints the **exact**
command to open the port for your OS — run that, and make sure the phone is on the **same
Wi-Fi**. It's all scoped to your local network; nothing is exposed to the internet.

### What's in the web app
It has a sidebar with several sections:
- **Overview** — a live dashboard (clock, GPU/CPU/RAM gauges, status, recent activity).
- **Chat** — streamed replies with markdown/code, saved sessions, stop/regenerate, and voice in/out.
- **Commands** — a searchable list of everything ELI can do.
- **Home** — ELI's own **home-AI** (see below).
- **System** — live, measured GPU/CPU/RAM/model telemetry.
- **Research** — shared document corpora you can build and query **together**, with citations.
- **Audit** — a tamper-evident log of every action.
- **Admin** — (admin only) per-user activity, the risk-gate policy, and user management.

### Roles (optional)
By default the person on the computer is the operator (full admin). If others share it, you can create
accounts with roles — **viewer** (read-only dashboards), **member** (use everything), **admin** (also the
Admin console) — in the Admin tab. Each gets a one-time link; the audit trail then attributes actions to
the right person.

### The Home tab — ELI as your home assistant
ELI controls smart devices **directly over MQTT** (ESPHome / Tasmota / Zigbee2MQTT) — no Home Assistant,
no cloud:
- **Find devices** on your network with one click (mDNS), or add one by its topics.
- **Control** lights/switches, group them into **rooms**, and run room-wide on/off — from the app or by
  voice ("turn on the desk lamp", "turn off the kitchen").
- **Scenes** — save a set of device states as "Movie mode" and activate it (by voice too).
- **Automations** — *when* something happens (a time, **sunrise/sunset**, or a device turning on/off),
  *do* something (control a device or run a scene), optionally *only if* a condition holds.
- ELI **learns** how you use your home and **suggests** automations you can accept with one tap.

---

## 14. Models: picking, switching, and training your own

🟡 The **model** is the "brain" ELI thinks with — a file on your computer. Bigger = smarter but
needs more memory. ELI offers a choice at first launch and recommends one for your computer; change
it anytime.

### Which model should I get?

ELI lists its open chat models by **tier**, the hardware your computer has: no graphics card of its own
(the processor alone, integrated graphics, or a Mac, whose graphics share its memory), or graphics with
up to 4 GB, 4 to 12 GB, 12 to 24 GB, or 24 GB or more (your graphics cards' free memory together). Each
tier offers its picks in three roles: **fast** (quick replies), **normal** (the everyday choice) and
**large** (a bigger model, or a mixture of experts). Beside each one it says where it would run on
*your* computer:

- **runs on your graphics card**: the whole model on the card, the fastest;
- **runs on your graphics card, its experts in memory**: a *mixture-of-experts* model (MoE) whose layers sit on
  the card and whose experts sit in RAM; only a few experts are read per word, so it stays quick. This
  is how a 35B-A3B model runs on one 8 GB card;
- **runs in the memory your processor and graphics share** (a Mac, integrated graphics);
- **runs partly on your graphics card, partly in memory (slower)** or **runs on the processor (slower)**;
- **needs more memory than this machine has free**: shown, not offered.

```mermaid
flowchart TD
    A([Your computer's<br/>graphics and memory]) --> B{Tier}
    B -->|no graphics card<br/>of its own| C[fast: Qwen3.5-2B, Gemma 4 E2B<br/>normal: Qwen3.5-4B, Phi-4-mini, Ministral 3 3B<br/>large: gpt-oss-20b, Qwen3.6-35B-A3B]
    B -->|a card with<br/>up to 4 GB| D[fast: Qwen3.5-2B, Gemma 4 E2B<br/>normal: Qwen3.5-4B, Phi-4-mini<br/>large: Qwen3.6-35B-A3B, gpt-oss-20b]
    B -->|4 to 12 GB| E[fast: Qwen3.5-4B, Gemma 4 E4B<br/>normal: Qwen3.5-9B, Ministral 3 8B, Gemma 4 12B<br/>large: Qwen3.6-35B-A3B, gpt-oss-20b, Phi-4]
    B -->|12 to 24 GB| F[fast: Qwen3.5-9B, gpt-oss-20b<br/>normal: Ministral 3 14B, Phi-4, Qwen3.8-27B<br/>large: Qwen3.6-35B-A3B, Gemma 4 26B-A4B, Inkling 2 Mini]
    B -->|24 GB or more| G[fast: Qwen3.6-35B-A3B, gpt-oss-20b<br/>normal: Qwen3.8-27B, Gemma 4 31B, Olmo 3.1 32B<br/>large: gpt-oss-120b, Qwen3.5-122B-A10B, Mistral Small 4 119B]
    C --> H([ELI recommends one and sizes it<br/>to your hardware — you tune nothing])
    D --> H([ELI recommends one and sizes it<br/>to your hardware — you tune nothing])
    E --> H([ELI recommends one and sizes it<br/>to your hardware — you tune nothing])
    F --> H([ELI recommends one and sizes it<br/>to your hardware — you tune nothing])
    G --> H([ELI recommends one and sizes it<br/>to your hardware — you tune nothing])
```

The recommended one is the most capable of your tier's picks that runs on your graphics card (whole, or
with its experts in RAM); without one, the most capable that reads no more per word than an everyday
model does, which is often a mixture of experts. Every model is from its maker or unsloth on Hugging
Face, under Apache-2.0 or MIT, checked against its published checksum as it downloads, and kept with
its licence beside it. The full list, with sizes and sources: **models/MODEL_LICENSES.md**.

**Vision** (describing images and the screen) is a second model with its projector, chosen the same
way by tier and role (Qwen3.5 0.8B to Qwen3.8 27B, Gemma 4 E4B and 12B); it is downloaded into a
folder of its own and used from then on. **Memory** uses one embedder: nomic-embed-text v1.5 unless you
choose another (BGE small, EmbeddingGemma 2, nomic-embed-text v2, Qwen3-Embedding 0.6B); changing it
rebuilds the memory index from your stored memories by itself.

### Downloading
- **When ELI starts** its window takes two steps. **Step 1** is the models: the ones on this computer, or
  **Download** with a list you can search (conversation, seeing, memory, hearing), or your own Ollama. Each
  model says where it would run on this computer, its size, its licence and whether it is already here; the one
  that suits this computer is marked. **Step 2** says in plain words how the chosen model fits your graphics
  cards and memory, and lets you change it. The same page is **Settings → Models**.
- **From a terminal, the same three choices:** `python -m eli.core.model_download --choose` — this is
  what the installers use: chat models (any number, or `all` / `auto` / `none`), then a vision model
  (or none), then the embedder (Enter keeps the recommended one).
- Let ELI download the recommended chat model and the embedder: `python -m eli.core.model_download --auto`
- See the list without downloading: `python -m eli.core.model_download --list`
- Grab a specific one: `python -m eli.core.model_download qwen3.5-9b` (a vision model or an embedder by
  its key the same way, e.g. `qwen3.5-4b-vision`, `embeddinggemma-2`)

A file you already have is not downloaded again: choosing Qwen3.5-4B for chat and for vision links the
one copy.

You're not limited to one — download several and switch between them anytime (§"Switching models").
A download that stops resumes where it stopped.

You can also just **drop any `.gguf` file** into the `models/` folder and ELI finds it.

### Switching models
**Settings → Models** is the one place for every model ELI uses, and the first step of the start-up window:

- **On this computer**: *Talking and thinking* lists every chat model in your model folders. **Browse…** takes a
  file from anywhere, and the folder you took it from is remembered. **Suggest one** picks the one that suits
  this computer. ELI sizes the model to your hardware by itself.
- **Download**: the catalogue, searched by name. Each kind goes into its own folder: `models/chat/`,
  `models/vision/`, `models/embeddings/`. A model you already keep elsewhere is still found.
- **Ollama**: optional; the address of your Ollama and the models it has.
- **ELI's voice**: *Kokoro* on every computer, *Natural* where a graphics card has room for it, or *Automatic*.
  Which voice, a test and the voice library are under **Settings → Audio**.
- **Models for ELI's other work** opens the rest: *Seeing* and *A quick glance* (a vision model with its projector),
  *Drawing*, *Hearing* (speech to text), *Memory* (the embedder; another one is used from the next start, when
  memory's index is made again) and *Your own speech server*, for a program of yours that takes OpenAI's speech
  calls (Speaches, Kokoro-FastAPI, LocalAI, whisper.cpp's server).
- **Folders ELI looks for models in**: its own, those of the models in use, and the ones you add. Every list reads
  these. (`ELI_MODEL_DIRS` in the environment names folders too.)

**Save** at the foot of the page keeps what you chose.

### Using Ollama instead (Windows, macOS, Linux)
🟡 Optional. ELI runs its own GGUF models by itself, and that is the default. If you keep models in
**Ollama**, ELI can answer with one of those, and uses it in the window as it uses its own: the same
modes, voice, tools and memory.

1. Install Ollama (`https://ollama.com/download`).
2. Press **Ollama: OFF** in the toolbar. It turns to **Ollama: ON** once the server is ready.
3. Take a model from the list beside it. **⚙** downloads others and sets the address.

At start-up you can also set **Provider** to **Ollama**; if it is off, ELI asks whether to start it.

**Starting and stopping is yours.** ELI starts the server only when you press the switch, **Start** in the
⚙ window, or yes when it asks. The switch stops it, and ELI answers with its own model again. Closing ELI
stops a server ELI started, even when ELI is ended by force. One that was running before (a system
service, Ollama's own app) stays on when ELI closes; the switch's tip says which it is, and the switch
stops that too where your system lets it. On Linux, `sudo systemctl disable --now ollama` keeps the system
from starting it with the computer; ELI still finds its models.

**Address.** Leave it blank for this computer. Another port (`localhost:9999`), another machine on your
network (`192.168.1.20`) or a container can be typed as you would say it; ELI fills in the rest.

**With Net off** Ollama on this computer or your network works as usual. What is refused is an address
on the internet, and Ollama's *cloud* models, which run on Ollama's servers and not here. The server ELI
starts then makes no connection of its own either (Ollama asks ollama.com for recommendations otherwise).

**If ELI can't see your models:** look at the Ollama switch in the toolbar, and open ⚙. For
another machine, start Ollama there with `OLLAMA_HOST=0.0.0.0:11434` and let port `11434` through its
firewall.

### 🔴 Training your own ELI-flavoured model (advanced, optional)
You can fine-tune a model so it speaks in **ELI's voice** out of the box.

➡️ **See `blueprints/finetuning_guide.md`** — a full step-by-step from choosing a base model,
through approving the exchanges it learns from and training, to a `.gguf` ELI can load. Crucially,
ELI's **personality stays live** (never frozen into the model); training only shapes the *manner*
of speech.

---

### Training ELI on your own conversations

🟡 ELI can fine-tune a model on **the way you actually talk to it** — all on your
computer, nothing uploaded. **Labs ▸ 🎓 Training**, four steps.

**1. Can this machine do it?** ELI checks your graphics card, how much memory is
free, and whether the training software is installed — then tells you plainly. If
your card is too small it says how much it needed and what would fix it, rather than
starting something that runs for days.

Works with NVIDIA cards, and with AMD cards on Linux. Apple and Intel graphics cannot run it;
ELI says so.

**2. What are you training?** You need a **Hugging Face model folder**, which is a
different thing from the `.gguf` file ELI chats with. ELI lists every one it can find
on your computer. Pick one, give it a name, done.

**3. Which conversations should it learn from?** This is the important step. ELI
gathers your past exchanges and sorts them for you:

- exchanges that were clearly broken are **removed automatically**;
- exchanges that look odd are **flagged for you to read**;
- the rest are shown as clean.

You approve the clean batch in one click and then read the flagged ones. **Nothing
trains on anything you have not approved.** Typically that means reading a few hundred
rather than every single exchange.

You can also edit an exchange — fix ELI's answer to what it *should* have said — and
train on the corrected version.

**4. Train.** Pick Light (minutes), Standard, or Deep (hours). "Check readiness" runs
every check without training. "Start training" runs it, showing progress and loss, and
you can cancel.

> **After training finishes**, the result is a small "adapter" file, not a new brain.
> To actually chat with it, the adapter has to be merged into the base model and
> converted to `.gguf`. ELI tells you this when the run ends — it will not pretend the
> model has changed when it hasn't. See the fine-tuning guide for that step.

---

## 15. How hard ELI thinks (reasoning modes)

🟢 ELI has five effort levels. Faster modes answer quickly; deeper modes think longer and use more
of ELI's internal helpers for hard problems.

| Mode | Feel | Use it for |
|---|---|---|
| **quick** | snappy | greetings, simple commands, quick facts |
| **normal** | balanced (default) | everyday questions and tasks |
| **advanced** | more thorough | tricky, multi-step asks |
| **research** | digs deep | gathering and synthesising a lot |
| **expert** | maximum effort | the hardest problems |

Ask "what reasoning mode are you in?" or "explain all your reasoning modes". For most people the
default is right — ELI also deepens on its own when a problem clearly needs it.

**🧠 Think** is separate from the mode: a model whose own template has a thinking step (reasoning
models such as Qwen4, MiniCPM5 or the qwen35 family) thinks before it answers only while this button is
on, in every mode. It starts off; on is slower and often better on hard questions, and choosing a mode
never changes it. Models without a thinking step answer the same either way.

---

## 16. Settings you'll actually touch

🟡 Most people never need these. The few that matter:

- **Models** — which models ELI uses (§14).
- **Audio** — ELI's voice, the microphone, the wake word.
- **Runtime** — ELI works these numbers out itself; what experts may change is folded under its own line.
  How much graphics memory to hold back is in step 2 of the start-up window, under *Advanced*.
- **Net** — ELI is offline by default; the switch in the window's toolbar turns that on and off.

Two graphics cards? ELI uses both by itself; step 2 of the start-up window lets you name one.

---

## 17. Privacy & staying offline

🟢

- **What you say and what ELI knows stay on your computer.** ELI goes online for what you ask that
  needs it (web search, news, weather, a page you name) while the **Net** toggle is on, and for a
  model, voice or update you choose to download.
- **At the very first start** ELI fetches, by itself, the parts the install did not carry: the memory
  embedder, the default voice, the speech recognition model and, where the graphics card has room, the
  natural voice's runtime. Only files are fetched; nothing about you is sent.
- **With Net off** every other connection to the internet is refused at the socket.
- **Programs that are not ELI answer for themselves:** Ollama, MCP servers, plugins, a speech server of
  your own, and the browser ELI opens.
- **Your data is yours** — conversations, memories, files, profile live in local databases. Delete
  anytime.
- **No accounts, no telemetry, no subscription.** A licence, if you activate one, is checked with its
  key and this machine's id.
- A fresh install is a **blank slate** — ELI starts knowing nothing about you.

---

## 18. Troubleshooting

🟡 Most issues map to one of these. When in doubt, **ask ELI** — "run a full runtime audit" or
"status" — it reports honestly.

### "ELI is replying very slowly"

```mermaid
flowchart TD
    A([Replies feel slow]) --> B[Ask: 'what are you running on?']
    B --> C{Running on GPU<br/>or CPU?}
    C -->|CPU| D[Reinstall with graphics support,<br/>or pick a smaller model]
    C -->|GPU but big model| E[Switch to a smaller model<br/>see section 14]
    C -->|GPU, right-sized| F[That's normal speed for<br/>your hardware]
    D --> G([Faster])
    E --> G
```

### Everything else

| Problem | Try this |
|---|---|
| **Replies look like gibberish** | A model whose context is too small. Pick a recommended one (§14); ELI sizes context automatically. |
| **"I couldn't find a model"** | `python -m eli.core.model_download --auto` |
| **Memory/recall seems empty** | Normal on a fresh install. Ensure the embedder downloaded: `python -m eli.core.model_download --aux` |
| **Voice/wake word not responding** | "run voice diagnostics"; check the microphone in Settings → Audio. |
| **Won't go online for news/search** | By design: ELI is offline until you turn on the **Net** toggle. |
| **A habit didn't run** | Open **Proactive ▸ Habits** — confirm it's enabled and the time is right; or "show my habits". |
| **Something seems broken** | "run a full runtime audit" or "status". |

---

## 19. Quick phrasebook (cheat sheet)

**Everyday**
- "open spotify and play lo-fi" · "pause" · "skip"
- "what's on my screen?" · "summarise report.pdf"
- "set an alarm for 7am" · "set a timer for 10 minutes"
- "what's the news?" · "weather in Dublin" · "what time is it?"

**Memory & you**
- "remember that …" · "what do you know about me?" · "my name is Alex"

**Habits & proactive**
- "show my habits" · "yes" / "no" (to an offer) · "morning report" · "start proactive mode"

**Writing & code**
- "write a report on X" · "write a script to …" · "fix the bugs in foo.py"

**Voice**
- wake word "computer" + request · "change the wake word to athena" · "start dictation" ·
  "say good morning" · "train my voice"

**Check on ELI**
- "what are you running on?" · "status" · "what updates have you made recently?"

**Models (in a terminal)**
- `python -m eli.core.model_download --list` · `python -m eli.core.model_download --auto`

---

## 20. Add-ons: plugins & the community marketplace

🟡 **Extensions ▸ 🛒 Browse.** Plugins add abilities to ELI. Some ship with it;
others are written by **other people in the community**.

### The honest bit, first

The marketplace belongs to the community, not to ELI's author. Anyone can host one
and anyone can publish to it. **Nobody vets what goes in**, so ELI will never tell you
a plugin is safe — it isn't in a position to know.

What it does instead, before a single file lands on your computer:

- **Checks the file is the file.** The listing publishes a fingerprint; ELI checks the
  download against it. If it doesn't match, it refuses — that means the file was
  changed somewhere between the publisher and you.
- **Checks who wrote it**, if they signed it and you have chosen to trust their key.
  Unsigned isn't blocked — it's clearly labelled *unverified*.
- **Reads the code.** If it uses an ability it never declared, ELI refuses.
- **Scans it for malware** — eleven different checks, looking for things like remote
  access backdoors, password stealing, hidden start-up entries, disguised code, and
  crypto miners. If you have ClamAV or YARA installed, those run too.
- **Shows you everything it found**, then asks.

If a scanner couldn't run, ELI says the check was **partial**. It won't call something
clean that it didn't fully check.

### Permissions — like your phone

A newly installed plugin arrives **switched off with no permissions at all**.

When you enable it and it first wants to do something — reach the internet, read your
files, use your microphone — ELI asks. The message names the plugin, says what it can
do to you, and how risky that is. Four answers:

| Answer | What happens |
|---|---|
| **Allow once** | Allowed now. You'll be asked again next time. |
| **Always allow** | Allowed from now on, no more asking. |
| **Not now** | Refused this time. You'll be asked again. |
| **Never allow** | Refused permanently. It can never ask again. |

Every answer is recorded, and you can take any of them back in **Marketplace ▸
Permissions**.

If a plugin asks while nobody's there — an overnight scheduled job, or the phone
server — the answer is automatically **no**. A plugin can't get permission by waiting
until you're asleep.

### Paid plugins

Some publishers charge. You buy from **them**, not from ELI, and paste the licence key
in. ELI has no payment system, takes no cut, and **cannot confirm a purchase happened
or that a refund is possible**. Treat it exactly like buying software from a stranger's
website — because that's what it is.

### MCP servers — one thing to know

MCP servers are add-ons that run as **their own separate program** alongside ELI. That
means ELI's "stay offline" switch **cannot stop them** reaching the internet, and ELI
can't see what they send. This isn't a flaw in ELI — it's how MCP works. Only add MCP
servers you'd trust with that.

ELI does make sure they actually work: it checks the required software is installed,
then genuinely starts the server and talks to it before saving anything. If it can't
answer, it isn't added.

---

## 21. Making ELI your own: custom agents

🔴 An **agent** is a small specialist that runs alongside ELI's main reply — one that
watches for a certain kind of request and contributes something extra.

You can write your own. A custom agent needs four things, and ELI won't accept it
without them:

| | |
|---|---|
| **Objective** | One sentence: what is this agent responsible for? |
| **Instruction** | What it should actually do — the prompt it runs on. |
| **Triggers** | When it should wake up (a keyword, a pattern, or a type of request). |
| **How you'd know it worked** | Checks ELI can run on the answer — must mention X, must not say Y, must be at least N characters, must be valid JSON. |

That last one is the part people skip, and it's the reason it's required. Without it,
an agent either seems fine or doesn't, and you can never tell which. With it, ELI
**tests** the agent and an agent that fails its own test contributes nothing rather
than quietly adding noise to your answers.

Agents are created switched off. You can edit one and reload without restarting ELI.

> If you write an agent as actual Python code rather than a specification, ELI treats
> it as untrusted until you approve it — and it scans the code first, recording what it
> found and when you approved it. Editing the file afterwards cancels the approval
> automatically.

---

## 22. Glossary

| Term | Plain meaning |
|---|---|
| **Model / GGUF** | The "brain" file ELI thinks with. `.gguf` is just its file format. |
| **VRAM** | Memory on your graphics card. More VRAM → you can run a bigger, smarter model. |
| **Embedder** | A tiny helper model that powers ELI's memory/recall. Installed automatically. |
| **Context** | How much of the conversation ELI can "hold in mind" at once. ELI sets this for you. |
| **Vision model** | The model that lets ELI understand screens and images. |
| **Wake word** | The phrase that makes ELI start listening (default "computer"). |
| **Proactive mode** | ELI doing helpful things on its own (briefings, suggestions). |
| **Habit** | A routine ELI learned and you approved, run on a schedule. |
| **Fine-tuning** | Optional advanced step to teach a model ELI's voice (§14). |
| **Offline-by-default** | ELI never uses the internet unless you ask for something that needs it. |

---

## 23. Appendix A — Under the hood: how ELI thinks (the full pipeline)

🔴 *For the curious / technical. You never need this to use ELI — but here is the whole path
from your words to ELI's reply.*

Every request goes through one place, `CognitiveEngine.process()`. A plain command is carried out at once, without a
model. Everything else is answered by the model, with as much gathering and thinking as the reasoning mode asks for.

```mermaid
flowchart TD
    U([Your input — text or voice]) --> R[Router<br/>taken apart, read by the parser,<br/>then what ELI learned, then the model]
    R --> P[CognitiveEngine.process<br/>action · args · confidence · mode]
    P --> FP{Plain deterministic command?<br/>open app · media · volume · status · job}
    FP -->|Yes| FX[execute_action] --> VERB([Reply returned verbatim<br/>no LLM, instant])
    FP -->|No| MODE{Reasoning mode}

    MODE -->|Quick · Normal · Advanced · Research · Expert| ORCH[Gradient Orchestrator<br/>depth scales with mode]

    subgraph DEEP[Orchestrator pipeline — S01–S12]
      direction TB
      O1[S05 · Planner — mode-aware budgets] --> O6[S06 · Shared retrieval + specialist bus]
      O6 --> O7[S07 · Context assembly + heuristic rerank]
      O7 --> O8[S08 · LLM generation via broker]
      O8 --> O9[S09 · Private reasoning algo for mode]
      O9 --> O12[S12 · Learning / state commit]
    end
    ORCH --> O1
    O12 --> GOV

    ORCH -.->|fallback if orchestrator fails| BUS[Agent Bus dispatch]
    BUS --> AG[15 specialist agents over a DAG]
    AG --> GOV

    GEN[LLM generation<br/>broker.infer / stream] --> GOV[Output governor<br/>+ No-Fake-Actions guard]
    GOV --> OUT([Reply to you])
    VERB --> OUT
```

**The retrieval stages (5–7) are where memory plugs in** — that's Appendix B. The two guarantees
baked into the end of every path: the **Output governor** cleans the reply, and the
**No-Fake-Actions guard** ensures ELI never claims it did something it didn't.

### A.1 — The router (before any path is chosen)
Your message is first taken apart: several commands in one, a paste, a greeting, talk around a command. Each part is
read by its grammar (**the command parser**: which verb, which object, which time or place), and then by readers for one
kind of thing each, such as files, music or the screen. What none of them reads goes to the wordings ELI has learned from
you, and then to the model, which may only choose from ELI's own actions and only with values you said. At the end one
check asks whether the sentence told ELI to do that at all, so "metabolise" never presses a tab key and a story about
closing a shop closes nothing. "Do it again" and "the second one" are read against what was said before.

### A.2 — The paths, and when each is taken
- **Commands — no model involved.** Plain, deterministic actions (open an app, pause
  music, set volume, report status, check a job) are executed directly and the result is returned
  as it is.
- **Conversation and questions.** Every mode from Quick to Expert runs `AgentOrchestrator` at a depth chosen for that mode: Quick uses a **fast
  planner** and a **lean specialist fan-out**; Expert uses full retrieval budgets and the broadest
  agent profile.
- **Fallback — Agent Bus.** If orchestration fails, the engine falls back to a direct
  `AgentBus.dispatch()` — the same 15-agent parallel fan-out documented below.

### A.3 — The specialist bus (composed inside orchestration)
The bus runs **`dispatch_specialists()`** after shared retrieval on CHAT turns (memory agent
skipped when evidence was already prefetched). It selects a mode-aware subset of agents, runs
them concurrently over a dependency DAG, and aggregates into context. Key agents:

| Agent | Contributes |
|---|---|
| **Memory** | recalls facts/turns from SQLite + full-text + vector search |
| **Knowledge-Graph** | entities and how they relate (who/what/where) |
| **System** | runs executor actions (web search, audits, status) |
| **File-Code** | searches the actual codebase for grounded answers about ELI itself |
| **Introspection** | live runtime/self state |
| **Capability** | what ELI can do (the capability manifest) |
| **Habit / Proactive / Reflection / Self-Improve** | routines, signals, insights, fixes |
| **Plugin / Voice / Frontier / Orchestrator** | plugin dispatch, speech state, deeper reasoning hooks, planning |

After the bus returns, a **grounding-escalation hook** checks: *is this a factual question that
came back weakly supported?* If so, ELI escalates — a web tier (if you allow online), a local
tier, or an **honest hedge** ("I'm not certain, but…") rather than a confident guess. Offline,
which is the default, ELI answers what does not change (what a river is, who wrote a play) from
what its model knows, and says so plainly when a question is about something that changes (news,
prices, results) and cannot be checked without the network. Then the
result is finalised: a self-contained action returns directly, a grounded control action gets a
short grounded synthesis, and a conversation goes to generation with the full persona + memory
context.

### A.4 — The 12 stages, one by one (canonical S01–S12)
Logged via `pipeline_trace.py`; enable with `ELI_PIPELINE_TRACE=1`.

1. **S01 PERCEIVE_INGEST** — normalise voice/text input.
2. **S02 INPUT_GUARDS** — safety and policy gates.
3. **S03 ROUTER** — intent → action.
4. **S04 GROUNDING_GATE** — pre-generation grounding check.
5. **S05 PLANNER** — mode-aware retrieval budgets (fast / balanced / deep).
6. **S06 AGENT_BUS** — `retrieve_for_turn()` (shared, 8 s turn cache) then
   `dispatch_specialists()` fan-out.
7. **S07 CONTEXT_ASSEMBLY** — merge channels + **heuristic rerank** (lexical × recency ×
   importance; not a neural cross-encoder today).
8. **S08 INFERENCE_BROKER** — model generation (stream or one-shot).
9. **S09 REASONING_SYNTHESIS** — private mode algorithm (CoT / self-consistency / ToT / …).
10. **S10 OUTPUT_GOVERNOR** — post-generation policy and sanitisation.
11. **S11 RESPONSE_DELIVERY** — user-visible reply.
12. **S12 LEARNING_STATE_UPDATE** — `learning_coordinator.finalize_turn()`: store the
    assistant turn, publish meta, and run `_learn_from_result()`.

Every pipeline log line, the orchestrator's trace keys (`S06_hyde`, `S06_retrieval`, `S07_rerank`,
`S09_generation`, …) and each reasoning mode's steps (`S03_intent_route`, `S09_private_scratchpad_reasoning`,
…) carry these numbers: the retrieval orchestrator's own steps run inside S02–S11, and a pass of a reasoning
mode is a pass within S09. `tests/test_cognition_architecture_upgrades.py` fails on any other stage label.

### A.5 — The two end-of-path guarantees
Every path, no matter which, ends at:
- **Output governor** — normalises and cleans the reply (strips artefacts, enforces formatting).
- **No-Fake-Actions guard** — if ELI's reply *claims* it did something (played a song, fixed a
  file), the system verifies it actually happened; if not, the claim is replaced with the honest
  truth. This is enforced in code, not left to the model's goodwill.

---

## 24. Appendix B — Under the hood: how ELI remembers (the full memory system)

🔴 *For the curious / technical. ELI's memory is a genuine hybrid — relational + full-text +
vector + graph — all local. This is the whole path from input to storage to recall.*

```mermaid
flowchart TD
    subgraph IN[INPUT — everything ELI may write]
      direction LR
      I1[Conversation turns]
      I2["'Remember X' durable facts"]
      I3[Observations + user patterns]
      I4[Habits + habit events]
      I5[Failures · corrections · improvements]
      I6[Knowledge-graph entities + relations]
      I7[User Model brief]
    end
    IN --> MEM[Memory class<br/>memory.py routes every write]

    MEM --> D1[(user.sqlite3<br/>memories · turns · habits<br/>patterns · user_model · KG)]
    MEM --> D2[(agent.sqlite3<br/>dispatch + metrics)]
    MEM --> D3[(body.sqlite3<br/>ELI's code · this machine)]
    MEM --> D4[(coding_memory.sqlite3<br/>bug fixes)]
    MEM -->|embeds new text| V[[FAISS vector index<br/>nomic embedder<br/>serialized — segfault-safe]]
    MEM -->|indexes text| F[[FTS5 full-text<br/>memories + turns + KG]]
    MEM -->|entities/relations| KG[[Knowledge graph<br/>subject - predicate - object]]

    subgraph MECH[UPKEEP MECHANISMS]
      direction LR
      M1[Weight decay<br/>fades by AGE, half-life stretched by importance]
      M2[Embedder lock<br/>one-at-a-time embedding]
      M3[recall_log<br/>records what was recalled]
    end
    M1 -.-> D1
```

And how a memory is found again when you ask something:

```mermaid
flowchart TD
    Q([Recall request<br/>from pipeline stages 5-7]) --> RC[recall_memory<br/>hybrid retriever]
    V[[FAISS vector index]] --> S1
    F[[FTS5 full-text]] --> S3
    RC --> S1[1 · FAISS vector search]
    RC --> S3[1 · FTS5 keyword search]
    S1 --> S2[2 · Both rankings combined]
    S3 --> S2
    S2 --> S4[3 · Noise filter<br/>drop ELI's own insights, reflections<br/>and session summaries]
    S4 --> S5[4 · Ordered by importance and by how<br/>readily each comes to mind]
    S5 --> CTX([Grounded context handed to the prompt])
    KG[[Knowledge graph]] -.->|context_for_prompt| CTX
    I7[User Model brief] -.->|read fresh every turn| CTX
```

**Why it's trustworthy:** the **noise filter** stops ELI's own past replies and reflections from
resurfacing as if they were *your* facts; the **embedder lock** keeps the vector engine from
crashing under concurrent use; and **weight decay** is the gentle "forgetting" that lets stale
topics fade while active ones stay fresh — a memory fades with its age, and every time one is
recalled its half-life stretches, so what you keep coming back to keeps its place. Nothing is
ever deleted by fading, and **consolidation** folds duplicate entries into one rather than
letting the same thought accumulate. Nothing here leaves your computer.

### B.1 — What ELI writes (the inputs)
Everything that flows into memory passes through one **Memory** module, which decides where each
item belongs:
- **Conversation turns** — what you said and what ELI replied, with timestamps.
- **Durable facts** — anything you explicitly ask it to "remember".
- **Observations & user patterns** — quiet signals about your interests, focus, and tone that
  build the living profile.
- **Habits & habit events** — your repeated actions and the routines learned from them.
- **Failures, corrections, improvements** — ELI's own mistakes and fixes, kept for self-learning
  (these are deliberately **excluded** from normal recall — see the noise filter).
- **Knowledge-graph entities & relations** — named things and how they connect.
- **User Model brief** — a compact, pre-rendered summary of who you are, refreshed over time.

### B.2 — Where it's stored (eight local databases + three indexes)
Everything is plain local files on your machine — no server, no cloud:
- **`user.sqlite3`** — the main store: memories, conversation turns, habits, patterns, the User
  Model, and the knowledge graph.
- **`agent.sqlite3`** — ELI's own memory: its lessons, its mistakes and fixes, and its agents' activity
  and performance metrics.
- **`body.sqlite3`** — ELI's own code and the machine it runs on: its parts, drives, programs and services, with
  when each was first and last seen. It stays on your computer, and other accounts are not told what you have installed.
- **`coding_memory.sqlite3`** — remembered code bug-fixes.
- **`agenda.sqlite3`** — ELI's own calendar and reminders.
- **`documents.sqlite3`** — the text of every document ELI has read, so it can quote and search them.
- **`capability_state.sqlite3`**, **`orchestrator_audit.sqlite3`** —
  what each action can do right now, and the tamper-evident record of what ran.

A new install starts with every table of every one of them already built and empty; nothing of yours is
written until you use ELI. Ask ELI about its databases and it is told where this install keeps them.

On top of the relational data sit three search indexes:
- **FAISS vector index** — every stored text is turned into an "embedding" (a list of numbers
  capturing meaning) by a small local **nomic embedder**, so ELI can find things by *meaning*, not
  just exact words. Embedding is done **one-at-a-time** behind a lock (the embedder isn't
  thread-safe; serialising it prevents crashes).
- **FTS5 full-text index** — fast exact/keyword search over memories, conversation turns, and the
  knowledge graph.
- **Knowledge graph** — a subject → predicate → object web (e.g. *you → own → a Tesla*) that ELI
  can walk to answer relational questions.

### B.3 — How recall works (step by step)
When the cognition pipeline (stages 5–7) needs memory, it calls **`recall_memory`**, a genuine
hybrid retriever that runs in this order:
1. **Vector search first (FAISS).** The semantic index is the primary path — it finds things that
   *mean* the same even if worded differently.
2. **Keyword search (FTS5) alongside it.** Both run every time and their rankings are combined,
   so a memory found by meaning and by the exact word comes first. The keyword search reads what
   was said, never the labels ELI files it under. A plain LIKE scan covers the case where it finds
   nothing.
3. **Noise filter.** Results are scrubbed of ELI's *own* output — assistant insights, reflections,
   session summaries, and its own bookkeeping. This is
   the safeguard that stops ELI's past musings from masquerading as *your* facts.
4. **Ordering.** What is left is ranked by importance and by how readily it comes to mind (how often and how lately
   it was needed), and near-copies of one another make room for something else.

When you ask what ELI remembers, every memory it shows has its date in front of it. Asking how
its memory is doing ("how's your memory holding up?") gets a short health check instead: how
much is stored and whether every store is readable.

Alongside this, the **knowledge graph** contributes a lightweight relational context, and your
**User Model brief** is read **fresh every single turn** — that's why ELI stays in context about
who you are without you repeating yourself.

### B.4 — Upkeep (the mechanisms that keep memory healthy)
- **Weight decay** — old, low-importance memories are gently faded (their weight falls with age), so
  abandoned topics naturally recede while active ones stay prominent. This is ELI's "forgetting".
- **Embedder serialization** — the single lock around the embedder that keeps the vector engine
  stable under concurrent access.
- **Recall log** — a record of what was retrieved, used for tuning and for honestly explaining
  *where* a piece of knowledge came from ("how do you know that?").

### B.5 — Privacy, restated
Every database and index in this appendix is a local file under your user profile. There is no
sync, no upload, no account. Delete the files (or use the **Memory** tab) and that knowledge is
gone. A fresh install starts with the full structure but **zero** personal rows — a true blank
slate.

---

## 25. Appendix C — Under the hood: how ELI stays safe and yours (security)

🔴 *For the curious / technical. ELI is meant to be safe by construction, not by good
intentions — every guard below is enforced in code, not left to a setting you might forget to
flip. *

### C.1 — Offline by default (the socket failsafe)
ELI doesn't just *prefer* to stay offline — it's physically stopped from reaching the internet
unless you asked for something that needs it. At startup, `netguard` installs a **process-wide
socket guard**: it patches the low-level `connect()` call so that *any* outbound connection to a
non-loopback address raises an `OfflineError` while ELI is offline. Loopback and local sockets
(the phone web server, the local model) always work. So even if some stray bit of code *tried*
to phone home, the operating-system call itself is blocked — belt and braces. When you do turn
networking on for a task, that flip is written to the audit ledger; "internet on" is never
silent.

Ask for something online while offline and you don't get a crash or an invented answer — you get
an honest refusal: *"I can't fetch that right now, I'm offline."*

### C.2 — The fail-closed command gate
ELI can run shell commands and open apps, so each one is judged first by what it does (below). If the part that judges
cannot be loaded, the answer is **no**, never yes. Programs ELI writes run shut in: without the network and without your
files where the system allows it.

When ELI's reply gives you a command, you don't have to copy it anywhere. A command that only looks
(`git status`, `df -h`, `sqlite3 notes.sqlite3 ".tables"`) runs when the reply ends and you see what it printed.
One that changes something you can put back waits, listed over the message box with why it waits in brackets:
press **Run** or say "run it" or "run the commands". One that deletes, stops a
program, reaches another computer or runs a script says why it is serious and waits for the word "confirm". Ask
"how do I …" and ELI just shows you the command. A folder is searched the same way: "search ~/projects/kite
for licence".

### C.3 — The approval gate (nothing risky happens behind your back)
Anything ELI proposes on its own — an autonomous action, a self-improvement patch, a scheduled
job — goes through the **approval engine** before it can execute. Each proposal carries an
*action class*, and the engine decides: auto-approve the harmless ones, or hold the riskier ones
until **you** confirm. Who is even allowed to propose what is also gated — a background daemon
can't quietly emit a dangerous action. There's a **Full Control** switch, off by default,
that lifts the confirmation barrier if you want ELI to just act.

### C.4 — The phone: who's allowed in
The web server (§13) is locked down. On the same machine (loopback) you're trusted
automatically. From the network, every request must carry a **token**. The phone's own is kept in a file
only your account can read; those of the users you add are kept only as SHA-256 hashes. The token travels in the link's URL
**fragment** (after the `#`), which browsers never transmit to the server, so it can't appear in
the access log; the page reads it locally and immediately clears it from the address bar. Define one or more users and **RBAC** switches
on: each token maps to a role (viewer, member, admin), and admin-only actions — changing settings,
switching the model — reject anyone who isn't admin. With no users defined it's single-operator
mode: just you. The **rotate** button issues a fresh token and kills the old one, so a paired
phone can be cut off in one tap.

### C.5 — The audit ledger
Security-relevant events — settings changes, the network being turned on or off, research
collaborations — are written to a **tamper-evident audit ledger**: a local, append-only trail so
there's always an honest record of what changed and when.

### C.6 — Privacy, restated
Every guard, token, ledger, and database above is a local file under your own user profile. No
account, no sync, no telemetry. ELI's default posture is *closed* — offline, gated, and yours.
You open doors deliberately, one at a time.

---

*That's the whole assistant — inside and out. You don't need any of the last three appendices to
use ELI; just talk to it in plain English, and ask "what can you do?" whenever you're curious.
Everything here happens on your computer, for you, privately.*
