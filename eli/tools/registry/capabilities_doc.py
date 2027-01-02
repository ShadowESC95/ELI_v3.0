#!/usr/bin/env python3
"""capabilities_doc.py: regenerate blueprints/capabilities_and_actions.md.

Renders the reference table (every routable action, an activation phrase, Core/Plugin source) from
capability_manifest.json plus the curated map below. A routable action not in the map is emitted
under "New / undocumented" with a "(needs activation phrase)" marker and reported in `needs_phrase`.
capability_updater calls generate_capabilities_doc() after writing the manifest.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import textwrap
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Tuple

from eli.core.calculator import IN_WORDS
from eli.core.paths import project_root
ELI_ROOT = project_root()
OUT = ELI_ROOT / "blueprints" / "capabilities_and_actions.md"


def out_path() -> Path:
    """Where an engine start writes the table: ELI_CAPABILITIES_DOC, else this install's runtime state
    (paths.data_dir()). The tracked blueprint is written only when it is asked for (running this module,
    `out=OUT`): every engine start rewrote it, so a test or an eval run from a checkout did too."""
    named = os.environ.get("ELI_CAPABILITIES_DOC", "").strip()
    if named:
        return Path(named).expanduser()
    from eli.core.paths import data_dir
    return data_dir() / "runtime" / "capabilities_and_actions.md"


_DATE_LINE = re.compile(r"^(\*Auto-generated )\d{4}-\d{2}-\d{2}( from)", re.M)


def _same_but_for_the_date(path: Path, text: str) -> bool:
    """A new date over an unchanged table is not an update: written anyway, the tracked file was
    changed in git by every start (the manifest beside it follows the same rule)."""
    try:
        old = path.read_text(encoding="utf-8")
    except OSError:
        return False
    return _DATE_LINE.sub(r"\1\2", old) == _DATE_LINE.sub(r"\1\2", text)

from eli.execution.effectors import registry as _registry

_C: "OrderedDict[str, Tuple[str, str, List[str]]]" = _registry.CATALOGUE


def _add(cat: str, action: str, desc: str, *phrases: str, **facets) -> None:
    _registry.declare(action, about=(cat, desc, phrases), **facets)


def action_words(action: str, *, with_phrases: bool = True) -> str:
    """What the catalogue says one action is about, as text: its name, what it does and, with
    `with_phrases`, how it is asked for. The example phrases name particular things ("launch
    firefox"); leave them out to keep only what the action is about in general. "" for an action
    the catalogue does not describe."""
    entry = _C.get(str(action or "").upper())
    if not entry:
        return ""
    _cat, desc, phrases = entry
    said = list(phrases or []) if with_phrases else []
    return " ".join([str(action).upper().replace("_", " "), desc or "", *said]).lower()


def catalogue() -> List[dict]:
    """Structured command catalogue grouped by category, for the web UI / API, built from the same `_C` table as the markdown reference."""
    by_cat: "OrderedDict[str, List[dict]]" = OrderedDict()
    for action, (cat, desc, phrases) in _C.items():
        by_cat.setdefault(cat, []).append(
            {"action": action, "description": desc, "phrases": list(phrases)})
    return [{"category": c, "actions": acts} for c, acts in by_cat.items()]


_WHOLE_SYSTEM = tuple(f"{of} {what}" for of in ("full system", "cross-system", "cross system", "full project", "full eli")
                      for what in ("audit", "wiring", "wiring matrix", "matrix", "status")) + ("frontier status",)

_add("Conversation & persona", "CHAT", "Open conversation / fallback; persona-bound reply", "anything not matching a command", "“how are you”", "“tell me a story”", offered=False)
_add("Conversation & persona", "EXPLAIN_LAST_RESPONSE", "Explain why ELI gave its previous answer", "“why did you say that”", "“explain your last response”", shown="raw", direct=True)
_add("Conversation & persona", "CLEAR_CHAT_HISTORY", "Clear the current chat history", "“clear chat history”", "“start a new chat”", shown="quick", explicit=True,
     runs={w: {} for w in ("new chat", "new conversation", "fresh chat")}, takes={})
_add("Conversation & persona", "PERSONA_LOCK_SET", "Pin a persona/role for the session", "“lock your persona to X”", shown="quick", explicit=True, takes={"model": "the persona or role"}, needs=("model",))
_add("Conversation & persona", "PERSONA_LOCK_CLEAR", "Release a pinned persona", "“clear persona lock”", shown="quick", explicit=True, takes={})
_add("Conversation & persona", "PERSONA_LOCK_STATUS", "Show the current persona lock", "“what persona are you locked to”", shown="quick", open=True, takes={}, whole=("is your persona locked", "is the persona locked", "is persona locked", "what is your persona locked to"))
_add("Conversation & persona", "PERSONA_REFRESH", "Refresh/reload ELI's persona from the latest profile", "“refresh your persona”", "“reload your persona”", shown="quick", explicit=True,
     whole=("reload your persona",), takes={})
_add("Conversation & persona", "SET_COMMUNICATION_STYLE", "Persist how you want ELI to speak to you (empty or a reset phrase clears it)", "“speak concisely from now on”", shown="quick", explicit=True, takes={"style": "how to speak"})
_add("Conversation & persona", "HELP", "List what ELI can do", "“help”", "“what commands do you have”", shown="quick", open=True, takes={}, whole=("help", "help me", "i need help", "need help", "i need help using you", "help me with commands", "commands", "show help", "show me the help", "show commands", "show me your commands", "list commands", "what commands are there", "what can i say", "what can i ask you", "what can i ask you to do"))
_add("Conversation & persona", "LIST_CAPABILITIES", "Enumerate ELI's capabilities", "“what can you do”", "“list your capabilities”", shown="quick", direct=True, open=True, takes={}, whole=("what can you do", "what are you capable of", "what are you able to do", "what else can you do", "full list of your capabilities"))

_add("App & window control", "OPEN_APP", "Launch an application (installs it if missing)", "“open spotify”", "“launch firefox”", shown="quick", direct=True, takes={"name": "the app", "file": "a file to open in it"}, needs=("name",))
_add("App & window control", "CLOSE_APP", "Close an application", "“close spotify”", "“quit chrome”", shown="quick", takes={"name": "the app", "tab": "only this browser tab", "force": "true to end it without asking it to close"}, needs=("name",))
_add("App & window control", "APP_STATUS", "Whether an app is running now, or which apps are", "“is spotify open”", "“what apps are running”", shown="quick", direct=True, open=True, takes={"name": "the app; nothing for all of them"},
     whole=("what apps are open", "what apps are running", "which apps are open", "which apps are running", "what programs are running", "which programs are running", "what is open", "what have i got open", "what do i have open", "list running apps", "list open apps", "show running apps", "show open apps", "running apps"))
_add("App & window control", "COMPUTER_USE", "Work inside an open app as a person does: read its window, click, type and send, step by step, until it is done", "“computer use: reply to the last message”", "“fill in the form that is open”", by_name=True)
_add("App & window control", "FOCUS_APP", "Bring an app's window to the front", "“focus firefox”", "“switch to the browser”", shown="quick", takes={"name": "the app"}, needs=("name",))
_add("App & window control", "OPEN_BROWSER", "Open the default web browser", "“open the browser”", shown="quick", direct=True, whole=("browser", "the browser"), takes={"url": "the address", "query": "what to search for"})
_add("App & window control", "OPEN_URL", "Open a URL in the browser", "“open github.com”", "“go to youtube.com”", shown="quick", direct=True, takes={"url": "the address", "query": "words to look for on that site"}, needs=("url",))
_add("App & window control", "OPEN_IDE", "Open the code IDE", "“open the IDE”", shown="quick", direct=True, takes={"name": "the editor"})
_add("App & window control", "OPEN_FILE_SYSTEM", "Open the file manager", "“open files”", "“open the file manager”", shown="quick", direct=True, takes={"path": "the folder"},
     whole={f"{do} storage matrix": {"path": "~"} for do in ("access", "open", "launch")})
_add("App & window control", "OPEN_SYSTEM_SETTINGS", "Open OS settings", "“open system settings”", shown="quick", direct=True, takes={},
     whole=("settings", "system settings", "open settings", "open the settings", "show settings", "show system settings", "launch settings", "preferences", "open preferences", "open the preferences", "open my preferences", "show preferences"))
_add("App & window control", "OPEN_AUDIO_SETTINGS", "Open sound settings", "“open audio settings”", shown="quick", direct=True, takes={},
     whole=("audio settings", "sound settings", "open the audio settings", "open audio interface", "launch audio interface", "initiate audio interface"))
_add("App & window control", "OPEN_POWER_SETTINGS", "Open power settings", "“open power settings”", "“shut down the computer”",
     "“restart my pc”", shown="quick", direct=True, takes={})
_add("App & window control", "OPEN_NETWORK_BROWSER", "Open network settings", "“open network settings”", shown="quick", direct=True, takes={})
_add("App & window control", "OPEN_COMMUNICATION_HUB", "Open the comms hub (mail/chat apps)", "“open communication hub”", shown="quick", direct=True, takes={},
     whole=("communication hub", "open the communication hub", "access communication hub", "launch communication hub"))
_add("App & window control", "WRITE_EMAIL", "Write an email and open it in the user's mail program, filled in, for them to send", "“write an email to anna@example.com saying I will be late”", "“draft an email to my landlord about the broken boiler”", shown="always", direct=True,
     takes={"to": "the address or the person", "subject": "its subject", "body": "all of its text, when they gave it", "about": "what it should say", "site": "gmail, outlook or yahoo"})
_add("App & window control", "OPEN_MEDIA_HUB", "Open the media hub", "“open media hub”", shown="quick", direct=True, takes={})
_add("App & window control", "TILE_WINDOWS", "Tile windows in a grid", "“tile windows”", "“2x2 grid”", "“4x2”", shown="quick", direct=True, takes={})
_add("App & window control", "MAXIMISE_WINDOW", "Maximise a named app's window (args: name), or the focused one when none is named", "“maximise firefox”", "“maximise the window”", shown="quick", takes={"name": "the app"})
_add("App & window control", "MINIMISE_ALL", "Minimise all / show desktop", "“minimise everything”", "“show desktop”", shown="quick",
     whole=("minimise everything", "minimize everything", "minimise all windows", "minimize all windows"), takes={})
_add("App & window control", "MINIMISE_WINDOW", "Minimise the focused window", "“minimise the window”", "“minimise this”", shown="quick", takes={"name": "the app"})
_add("App & window control", "MINIMIZE_WINDOW", "Minimise the focused window (US spelling)", "“minimize this window”", shown="quick", takes={"name": "the app"})
_add("App & window control", "MINIMISE_APP", "Minimise a specific app's window", "“minimise spotify”", shown="quick", takes={"name": "the app"}, needs=("name",))
_add("App & window control", "MINIMIZE_APP", "Minimise a specific app's window (US spelling)", "“minimize chrome”", shown="quick", takes={"name": "the app"}, needs=("name",))
_add("App & window control", "HIDE_APP", "Hide an application's window", "“hide spotify”", "“hide the window”", takes={"name": "the app"}, needs=("name",))
_add("App & window control", "NEXT_WINDOW", "Switch to the next window", "“next window”", shown="quick", takes={})
_add("App & window control", "PREVIOUS_WINDOW", "Switch to the previous window", "“previous window”", shown="quick", takes={})
_add("App & window control", "RESTORE_WINDOWS", "Restore minimised windows", "“restore windows”", shown="quick", takes={})
_add("App & window control", "SWITCH_WORKSPACE", "Switch virtual desktop/workspace", "“next workspace”", "“workspace left”", shown="quick", takes={"direction": "left or right", "number": "its number, for one named by number"})
_add("App & window control", "SMART_HOME", "Control smart-home devices", "“turn off the lights”", shown="quick", takes={"device": "the device", "command": "what it should do"}, needs=("device", "command"))
_add("App & window control", "CONFIRM_PENDING_REMEDIATION", "Approve a pending fix/install offer", "“yes” (to an “install X?” offer)", shown="quick", direct=True, offered=False)
_add("App & window control", "CANCEL_PENDING_REMEDIATION", "Decline a pending fix/install offer", "“no” (to an “install X?” offer)", shown="quick", direct=True, offered=False)

_add("Input control", "VOLUME", "Adjust, mute or read the system volume", "“volume up”", "“mute”",
     "“set volume to 30”", "“what's the volume?”", shown="quick", direct=True, takes={"level": "0 to 100", "direction": "up, down, mute, unmute or get"})
_add("Input control", "KEYBOARD", "Send keystrokes / type text", "“press enter”", "“type hello world”", shown="quick", direct=True, takes={"key": "a key or combination, as ctrl+c", "type": "text to type"})
_add("Input control", "MOUSE_CONTROL", "Move/click the mouse", "“left click”", "“move the mouse up”", shown="quick", direct=True, takes={"action": "move, click or scroll", "x": "pixels from the left", "y": "pixels from the top", "button": "left, right or middle", "double": "true for a double click", "direction": "up or down", "amount": "how far"}, needs=("action",))

_add("Media", "PLAY_MEDIA", "Play a track on the named platform", "“play Juicy by Notorious B.I.G. on Spotify”", "“play lo-fi on YouTube”", shown="quick", direct=True, takes={"query": "the song, artist or playlist", "target": "where to play it"}, needs=("query",))
_add("Media", "PAUSE_MEDIA", "Pause playback", "“pause”", "“pause the music”", shown="quick", direct=True, takes={})
_add("Media", "STOP_MEDIA", "Stop playback", "“stop the music”", shown="quick", direct=True, takes={})
_add("Media", "NOW_PLAYING", "Report the current track and where it's playing (Spotify or headless-mpv YouTube audio)", "“what's playing”", "“what song is this”", shown="quick", direct=True, takes={})
_add("Media", "NEXT_MEDIA", "Next track", "“next song”", "“skip”", shown="quick", direct=True, takes={})
_add("Media", "PREVIOUS_MEDIA", "Previous track", "“previous track”", "“go back a song”", shown="quick", direct=True, takes={})
_add("Media", "REPEAT_MEDIA", "Repeat current track", "“repeat this song”", shown="quick", takes={"target": "the player", "state": "track, playlist or off"})
_add("Media", "SHUFFLE_MEDIA", "Toggle shuffle", "“shuffle”", shown="quick", takes={"target": "the player", "state": "on or off"})
_add("Media", "MEDIA_CONTROL", "Generic transport control (MPRIS)", "“play/pause”", shown="quick", direct=True,
     whole=("play/pause", "play pause", "toggle playback"), takes={"command": "play, pause, next, previous, stop, seek, mute or unmute", "target": "the player", "seconds": "how far to move for seek, less than 0 for back"})
_add("Media", "SKIP_YOUTUBE_AD", "Skip a YouTube ad when skippable", "“skip the ad”", shown="quick", takes={})

_add("Vision & screen", "SCREEN_READ_ANALYZE", "Screenshot → vision model + OCR; answers questions about on-screen content", "“what's on my screen”", "“can you see this”", "“what season is on the screen”", shown="quick", direct=True, takes={"query": "what to find out from the screen", "region": "the part of the screen"})
_add("Vision & screen", "SCREEN_LOCATE", "Find on-screen UI text/element", "“find the submit button on screen”", "“click the submit button”", shown="quick", direct=True, takes={"query": "the text or element", "click": "true to click it"}, needs=("query",))
_add("Vision & screen", "SCREENSHOT", "Capture a screenshot", "“take a screenshot”", shown="quick", direct=True, takes={"region": "the part of the screen"}, whole=("screen capture", "screen grab", "screen shot"))
_add("Vision & screen", "OCR_IMAGE", "Extract text from an image file", "“ocr photo.png”", "“read the text in image.jpg”", shown="quick", takes={"path": "the image file"}, needs=("path",))
_add("Vision & screen", "ANALYZE_IMAGE", "Describe/analyse an image file (VLM)", "“describe cat.jpg”", "“analyse this image”", shown="quick", takes={"path": "the image file", "prompt": "what to find out from it"}, needs=("path",))
_add("Vision & screen", "ANALYZE_PDF", "Read/summarise a PDF", "“summarise report.pdf”", "“analyse this pdf”", shown="quick", takes={"path": "the PDF file", "instruction": "what to find out from it"}, needs=("path",))
_add("Vision & screen", "ANALYZE_PDF_FOLDER", "Analyse all PDFs in a folder", "“analyse the pdfs in that directory”", shown="quick", takes={"folder": "the folder", "instruction": "what to find out", "recursive": "true for its subfolders too", "per_file": "true for an answer for each file"}, needs=("folder",))
_add("Vision & screen", "ANALYZE_CSV", "Analyse a CSV/spreadsheet", "“analyse data.csv”", shown="quick", takes={"path": "the table's file"}, needs=("path",))
_add("Vision & screen", "AMBIENT_VISION", "Toggle continuous screen-watching", "“watch my screen”", "“stop watching”", shown="quick", takes={"enabled": "true or false"}, whole={**{w: {"enabled": True} for w in ("keep an eye on my screen", "keep an eye on the screen", "keep watching my screen", "watch what i'm doing", "keep watching what i'm doing")}, "stop watching": {"enabled": False}, "stop keeping an eye on my screen": {"enabled": False}})

_add("Gaze (eye-tracking)", "GAZE_ENABLE", "Enable webcam gaze control", "“enable gaze control”", shown="quick", explicit=True, takes={"dwell": "true to click by resting the eyes"})
_add("Gaze (eye-tracking)", "GAZE_DISABLE", "Disable gaze control", "“disable gaze control”", shown="quick", explicit=True, takes={})
_add("Gaze (eye-tracking)", "GAZE_CALIBRATE", "Calibrate gaze tracking", "“calibrate gaze”", shown="quick", explicit=True, takes={})
_add("Gaze (eye-tracking)", "GAZE_STATUS", "Show gaze tracker status", "“gaze status”", shown="quick", takes={})
_add("Gaze (eye-tracking)", "GAZE_CLICK", "Click where the eyes rest", "“open” / “left click” / “hit enter” (while gaze is on)", shown="quick", explicit=True, takes={"button": "left or right", "double": "true for a double click"})

_add("Voice", "DICTATE", "Start/stop dictation into the active field", "“start dictation”", "“stop dictating”", shown="quick", direct=True, takes={"action": "start or stop"}, whole={"dictate": {"action": "start"}, "take dictation": {"action": "start"}})
_add("Voice", "TRANSCRIBE", "Transcribe an audio file", "“transcribe audio.wav”", shown="quick", direct=True, takes={"source": "the audio file"}, needs=("source",))
_add("Voice", "SPEAK", "Speak text aloud (TTS)", "“say good morning”", shown="quick", direct=True, takes={"text": "what to say"}, needs=("text",))
_add("Voice", "LIST_VOICES", "List ELI's voices (36 Kokoro voices, American and British English and Mandarin) and which are on this machine", "“what voices do you have”", "“list voices”", "“which accents can I get”", shown="quick", takes={})
_add("Voice", "DOWNLOAD_VOICE", "Fetch one of ELI's Kokoro voices (American or British English) and switch to it", "“download a British voice”", "“get me a female British voice”", "“install bf_emma”", shown="quick", takes={"query": "the voice"}, needs=("query",))
_add("Voice", "SET_VOICE", "Switch the active TTS voice/accent (distinct from persona tone)", "“use the alan voice”", "“switch your voice to amy”", "“use the robotic style voice”", "“use the natural voice”", shown="quick", explicit=True, takes={"query": "the voice or accent"}, needs=("query",))
_add("Voice", "CREATE_VOICE", "Make a new ELI voice from a recording (wav/mp3/mp4 drop-in; Qwen3-TTS clone)", "“create a voice called Nova from clip.mp4”", "“make an ELI voice from recording.wav”", shown="quick", takes={"path": "the recording", "name": "the voice's name", "transcript": "what is said in it"}, needs=("path",))
_add("Conversation & persona", "SET_TONE", "Shade ELI's expressed tone/emotion (words+voice+face) without changing its core personality", "“be comedic”", "“talk street”", "“sound more professional”", "“use a deadpan tone”", shown="quick", explicit=True, takes={"tone": "the tone"}, needs=("tone",))
_add("Conversation & persona", "CLEAR_TONE", "Drop a pinned tone — back to autonomous, situation-adaptive delivery", "“go back to normal”", "“be yourself”", "“drop the tone”", shown="quick", explicit=True, takes={})
_add("Voice", "LISTEN_FOR_COMMAND", "Start listening for a voice command", "“listen” / the wake word “computer”", shown="quick", takes={"timeout": "seconds"})

_add("Files & notes", "CREATE_FILE", "Create a file with the text it is given", "“create a file notes.txt”", shown="quick", effect="local-file-write", takes={"path": "the file", "content": "all of its text", "overwrite": "true to replace the file that is there"}, needs=("path", "content"), makes=("path",))
_add("Files & notes", "CREATE_FOLDER", "Create a folder", "“make a folder called projects”", shown="quick", direct=True, effect="local-file-write", takes={"path": "the folder"}, needs=("path",), makes=("path",))
_add("Files & notes", "MOVE_FILE", "Move a file or folder to another folder, or rename it", "“move report.pdf to my documents”", "“rename notes.txt to plan.txt”", shown="quick", direct=True, effect="local-file-write",
     takes={"path": "the file or folder", "to": "the folder it goes to", "name": "its new name", "overwrite": "true to replace the file that is there"}, needs=("path",))
_add("Files & notes", "COPY_FILE", "Copy a file or folder to another folder", "“copy report.pdf to my desktop”", shown="quick", direct=True, effect="local-file-write",
     takes={"path": "the file or folder", "to": "the folder the copy goes to", "name": "the copy's name", "overwrite": "true to replace the file that is there"}, needs=("path",))
_add("Files & notes", "DELETE_FILE", "Put a file or folder in the trash", "“delete the file old plan.txt”", shown="quick", direct=True, by_name=True, takes={"path": "the file or folder"}, needs=("path",))
_add("Files & notes", "PRINT_FILE", "Print a document or picture on the printer", "“print report.pdf”", shown="quick", direct=True, takes={"path": "the file"}, needs=("path",))
_add("Files & notes", "UNDO", "Put back what ELI last changed on disk: a file it wrote, moved or deleted, or all that one of its goals did", "“undo that”", "“put it back the way it was”", "“undo everything you did for the goal tidy my notes”", shown="quick", direct=True, effect="local-file-write",
     whole=("undo", "undo it", "undo this", "undo that", "undo the last change", "put it back", "put that back", "put it back the way it was", "take that back", "revert that", "revert it", "roll that back"), takes={"goal": "the task to undo; nothing for the last change"})
_add("Files & notes", "READ_FILE", "Read a file's contents", "“read notes.txt”", shown="quick", direct=True, takes={"path": "the file"}, needs=("path",))
_add("Files & notes", "LIST_DIR", "List a directory", "“list the files in ~/Documents”", shown="quick", direct=True, takes={"path": "the folder"})
_add("Files & notes", "FIND_FILES", "Find files on this computer by name, kind, folder, date or the words written in them", "“find the pdf on my desktop”", "“which files mention the harbour project”", "“find the newest file in my downloads”", shown="always", direct=True,
     takes={"name": "words of its name or what it is about", "kind": "pdf, picture, spreadsheet, folder and so on", "where": "the folder to look in", "contains": "words written in it",
            "when": "when it was changed", "order": "newest, oldest, biggest or smallest"})
_add("Files & notes", "FILE_AUDIT", "Count the files in each folder of ELI's code, or of a folder named",
     "“audit your files”", shown="quick", runs={w: {} for w in ("file audit",)},
     whole=("file audit", "do a file audit", "perform a file audit"),
     takes={"path": "the folder; ELI's own code when none is named"})
_add("Files & notes", "SUMMARIZE_FILE", "Summarise a document/file", "“summarise report.docx”", shown="quick", takes={"path": "the file", "instruction": "what to find out from it"}, needs=("path",))
_add("Files & notes", "CONVERT_DOCUMENT", "Convert between document formats", "“convert report.md to pdf”", shown="quick", effect="local-file-write", takes={"source": "the file", "format": "the format it should have"}, needs=("source", "format"))
_add("Files & notes", "WRITE_NOTE", "Write a quick note into ELI's own notes", "“write a note saying buy milk”", "“save that to my notes”", shown="quick", direct=True, effect="local-file-write", takes={"text": "the note"}, needs=("text",))
_add("Files & notes", "NEW_NOTE", "Create a new note", "“new note”", shown="quick", effect="local-file-write", takes={"title": "its title", "content": "its text"})
_add("Files & notes", "LIST_NOTES", "List saved notes", "“list my notes”", shown="quick", takes={})
_add("Files & notes", "SEARCH_NOTES", "Search notes", "“search notes for budget”", shown="quick",
     searches=("notes", "my notes", "the notes"), takes={"query": "what to look for"}, needs=("query",))
_add("Files & notes", "GET_CLIPBOARD", "Read the clipboard", "“what's in my clipboard”", shown="quick", direct=True, takes={}, whole=("paste the clipboard", "clipboard"))
_add("Files & notes", "SET_CLIPBOARD", "Write to the clipboard", "“copy this to the clipboard”", shown="quick", direct=True, takes={"text": "the text"}, needs=("text",))

_add("Generation (docs/code)", "GENERATE_DOCUMENT", "Grounded document via the multi-stage pipeline (evidence → plan/outline → sections → review→revise)", "“generate a document about X”", "“write a report on Y”", shown="quick", effect="local-file-write", takes={"topic": "what it is about", "format": "md, docx, pdf or txt"}, needs=("topic",))
_add("Generation (docs/code)", "CREATE_DOCUMENT", "Multi-stage grounded document (plan→draft→review); single-pass fallback", "“create a document on X”", shown="quick", effect="local-file-write", takes={"topic": "what it is about", "format": "md, docx, pdf or txt"}, needs=("topic",))
_add("Generation (docs/code)", "DATA_FABRICATOR", "Generate synthetic/test data", "“fabricate a test dataset for X”", shown="quick", effect="local-file-write", takes={"topic": "what the data is about"})
_add("Generation (docs/code)", "GENERATE_SCRIPT", "Generate a runnable script via the coding agent", "“write a bash script to monitor the GPU”", effect="local-file-write", takes={"description": "what the program should do", "language": "the language"}, needs=("description",))
_add("Generation (docs/code)", "GENERATE_PROJECT", "Scaffold a multi-file project", "“generate a project that does X”", shown="quick", effect="local-file-write", takes={"description": "what the project should do"}, needs=("description",))
_add("Generation (docs/code)", "CODE_SOLVE", "Write and test a new program that solves a coding task (plan→DAG→verify→repair)", "“solve this: …”", "“implement function X”", effect="local-file-write", takes={"description": "the problem", "language": "the language"}, needs=("description",))
_add("Generation (docs/code)", "FIX_FILE", "Find and fix bugs in a file", "“fix the bugs in foo.py”", effect="local-file-write", takes={"path": "the program's file", "error": "what is wrong with it"}, needs=("path",))
_add("Generation (docs/code)", "EXAMINE_CODE", "Tiered error scan of named files/codebase", "“examine eli/memory/memory.py for errors”", "“review the codebase for bugs”", shown="always", direct=True, takes={"request": "the files and what to look for"}, needs=("request",))
_add("Generation (docs/code)", "CONFIRM_CODE_FIX", "Apply the offered code fixes (pending-confirm)", "“yes, fix it”", "“fix the logic ones too”", shown="always", direct=True, offered=False)
_add("Generation (docs/code)", "CANCEL_CODE_FIX", "Decline the offered code fixes", "“no, leave it”", shown="always", direct=True, offered=False, takes={})
_add("Generation (docs/code)", "SHOW_DIFF", "Show a code diff", "“show the diff”", "“compare a.csv and b.csv”", takes={"paths": "two files; nothing for ELI's own last changes"}, many=("paths",))
_add("Generation (docs/code)", "OPEN_IN_IDE", "Open a generated artifact in the IDE", "(post-action; auto after generate)", shown="quick", direct=True, takes={"path": "the file or folder"}, needs=("path",))

_add("System status & info", "CPU_USAGE", "Current CPU usage", "“cpu usage”", shown="quick", direct=True, open=True, takes={}, whole=("how busy is the cpu", "how hard is the cpu working", "how hot is the cpu", "how hot is my cpu", "what's using my cpu", "what is using my cpu"))
_add("System status & info", "RAM_USAGE", "Current memory usage", "“how much ram is free”", shown="quick", direct=True, open=True, takes={}, whole=("how much ram is used", "how much ram am i using", "how much ram is in use", "how much memory is in use", "what's using my ram", "what is using my ram"))
_add("System status & info", "GPU_STATUS", "GPU/VRAM status", "“gpu status”", "“nvidia-smi”", shown="quick", direct=True, open=True,
     state_of={w: {"explain": True} for w in ("gpu", "gpus", "vram", "cuda", "nvidia", "nvidia-smi", "graphics card", "graphics cards", "graphics memory", "video memory",
                                              "layers", "gpu layers", "n_gpu_layers", "offload", "offloaded", "offloading", "gpu temperature")}, takes={"question": "what is asked about it"})
_add("System status & info", "SYSTEM_STATS", "Combined system stats", "“system stats”", shown="quick", direct=True, open=True, whole=("system stats",), takes={})
_add("System status & info", "HARDWARE_PROFILE", "Detected hardware profile", "“show hardware profile”", shown="quick", runs={f"hardware {what}": {} for what in ("profile", "benchmark", "scan")},
     whole={**{f"{of} {what}": {} for of in ("hardware", "system") for what in ("profile", "benchmark", "scan")},
            **{f"{which} model should i {how}": {} for which in ("what", "which") for how in ("use", "run")}, "which model do you recommend": {},
            **{f"{how} {of}{what}": {} for how in ("optimise", "optimize") for of in ("", "my ", "the ", "for my ", "for the ", "for this ") for what in ("model", "settings", "parameters", "config", "hardware", "hardware settings", "machine")},
            "apply hardware recommendation": {"apply": True}}, takes={"apply": "true to use its settings"})
_add("System status & info", "GET_STATUS", "General status", "“status”", takes={})
_add("System status & info", "WORK_OUT", "Work something out by thinking, from what the steps gave: an order, a rule, a comparison, which one is meant, the words of a text", "(a step of ELI's own work, not a message)", shown="quick", offered="step", takes={"question": "what is to be worked out"}, needs=("question",))
_add("System status & info", "CALCULATE", "Work out a sum exactly", "“what is 17.5 * 240 + 12”", shown="quick", direct=True, open=True, takes={"sum": f"the sum in figures, with {IN_WORDS}"}, needs=("sum",))
_add("System status & info", "TIME", "Current time", "“what time is it”", shown="quick", direct=True, open=True, takes={})
_add("System status & info", "GET_TIME", "Current time (alt)", "“tell me the time”", shown="quick", direct=True, open=True, takes={})
_add("System status & info", "DATE", "Current date", "“what's the date”", "“what day is it”", shown="quick", direct=True, open=True, takes={})
_add("System status & info", "GET_DATE", "Current date (alt)", "“get the date”", shown="quick", direct=True, open=True, takes={})
_add("System status & info", "GET_WEATHER", "Weather for a place", "“weather in Paris”", shown="quick", direct=True, effect="external-network", takes={"location": "the place; nothing for here"})
_add("System status & info", "NEWS_FETCH", "Synthesised news digest of the latest stories and headlines; topic-scoped re-fetch of a story after a briefing when you go deeper", "“what's the news”", "“catch me up”", "“go deeper into Hubble”", "“more on the transformer story”", shown="always", direct=True,
     whole=("catch me up",), effect="external-network", takes={"topic": "what the news is about"})
_add("System status & info", "WEB_SEARCH", "Web search (Net-gated)", "“search the web for X”", direct=True, effect="external-network", takes={"query": "what to search for"}, needs=("query",))
_add("System status & info", "VERSION_CHANGES", "Which version ELI is, when it was first seen here and the versions before it; no invented diffs", "“notice any updates to your code?”", "“what version are you”", "“check the diff pre and post install”", shown="quick", direct=True, open=True, takes={})
_add("ELI's world", "IMPORT_MODEL", "Bring a 3D model file on this computer (.gltf/.glb) into ELI's rooms", "“import the model at ~/things/lamp.glb”", shown="quick", direct=True, takes={"path": "the model's file", "name": "what to call it"}, needs=("path",))
_add("ELI's world", "FETCH_MODEL", "Fetch a CC0 model of a thing from Poly Haven for ELI's rooms (Net-gated)", "“fetch a model of a pine tree”", "“get a rocking chair model”", shown="quick", direct=True, takes={"query": "the thing"}, needs=("query",))
_add("ELI's world", "PLAY_GAME", "Make up a small game to play in ELI VR (targets, catch, sort, order, hide) where you stand, from the room, ELI's memories and how you did last time; the score is journalled and remembered", "“let's play a game in VR”", "“set up a catch game”", "“challenge me”", shown="quick", direct=True, takes={"kind": "targets, catch, sort, order or hide"})
_add("ELI's world", "STOP_GAME", "Stop the game ELI set", "“stop the game”", "“I give up”", shown="quick", direct=True, takes={})
_add("System status & info", "WEB_FETCH", "Read a linked web page and answer about it (Net-gated)", "“https://example.com/post what do you think?”", "“summarise this https://example.com/article”", direct=True, effect="external-network", takes={"url": "the address"}, needs=("url",))
_add("System status & info", "MESSAGE_TIME_QUERY", "Time-of-a-message query", "“when did I say that”", shown="quick", takes={"topic": "what was talked about", "which": "first or last", "scope": "today or all"})
_add("System status & info", "CHECK_CHRONAL_ALIGNMENT", "Playful date/time sanity check", "“check chronal alignment”", offered=False,
     whole=("check chronal alignment", "check the chronal alignment", "what is the chronal alignment", "what is chronal alignment"), takes={"question": "what is asked about it"})

_add("Grounded introspection", "RUNTIME_STATUS", "Live runtime: model, ctx, GPU layers, batch", "“what are you running on”", "“runtime status — everything”", shown="raw", direct=True, open=True,
     state_of={w: {} for w in ("settings", "parameters", "params", "config", "configuration", "cpu", "threads", "thread count",
                               "n_threads", "provider", "inference provider", "llm provider", "model provider", "backend",
                               "model name", "model path", "model file", "model size", "model weights", "quant",
                               "quantization", "quantisation", "inference temperature", "inference temp", "generation temperature", "generation temp",
                               "sampling temperature")},
     whole=tuple(f"{of} {what}" for of in ("runtime", "system") for what in ("status", "report", "health", "check")) + ("runtime stats", "what are your system stats", "runtime status — everything", "check model", "look at model", "what's your temperature", "what temperature are you running at", "what temp are you running at",
            "what temperature are you using", "what temperature are you set to"), takes={})
_add("Grounded introspection", "RUNTIME_AUDIT", "Full runtime audit (what's broken/missing)", "“run a full runtime audit”", shown="quick", direct=True,
     runs={w: {} for w in ("diagnostics", "diagnostic", "health check", "runtime audit", "system audit", "full audit",
                              "full runtime audit", "full system audit", "audit", "self check", "self-check")},
     whole=("diagnostics", "health check", "runtime audit", "system audit", "full audit", "full runtime audit", "run audit", "audit now", "self audit",
            "what's actually broken", "what is actually broken", "check runtime", "check system", "check modules", "check pipeline")
           + tuple(f"audit {what}" for what in ("yourself", "your self", "runtime", "system", "pipeline", "agents", "own code", "own codebase"))
           + tuple(f"{look} {which}{what}" for look in ("audit", "test", "check", "verify") for which in ("", "all ", "every ")
                   for what in ("agents", "agent", "systems", "system", "modules", "module", "components", "component", "pipeline")), takes={})
_add("Grounded introspection", "IMPORT_AUDIT", "Which imports are failing/missing", "“what imports are failing”", shown="raw", direct=True,
     whole=tuple(f"{which} imports are {how}{now}" for which in ("what", "which") for how in ("failing", "missing", "broken", "failing or missing") for now in ("", " right now")), takes={})
_add("Grounded introspection", "RESOLVE_RUNTIME_PATHS", "Resolved paths of critical files", "“show the resolved runtime paths”", shown="always", direct=True,
     whole=tuple(f"{how}runtime paths{of}" for how in ("", "resolved ") for of in ("", " for every critical file", " for every critical file you depend on")), takes={})
_add("Grounded introspection", "GUI_RUNTIME_AUDIT", "Audit GUI wiring with file-read proof", "“audit your gui file”", "“scan the gui runtime wiring and prove every hook”", shown="raw", direct=True,
     runs={w: {} for w in ("gui audit", "gui runtime audit", "gui file audit")}, whole=("gui runtime audit", "gui audit", "audit the gui") + tuple(f"{how} {of}gui file{full}" for how in ("audit", "read")
                                                                       for of in ("", "audio ", "whole ", "entire ") for full in ("", " in full")), takes={"question": "what is asked about it"})
_add("Grounded introspection", "DIAGNOSE_WRAPPERS", "Show the executor middleware/wrapper chain", "“show the executor wrapper chain”", shown="quick", offered=False,
     whole=tuple(f"{of}{what} {how}" for of in ("", "executor ") for what in ("wrapper", "middleware") for how in ("chain", "stack", "table"))
           + ("diagnose wrappers", "list executor wrappers", "list wrappers", "what wraps the executor"), takes={})
_add("Grounded introspection", "COGNITION_STATUS", "Cognition runtime status", "“cognition status”", shown="quick", direct=True, open=True,
     whole=("cognition status", "cognition runtime status", "cognition stats", "cognition report", "cognition check", "cognition health"), takes={})
_add("Grounded introspection", "EXPLAIN_COGNITION_RUNTIME", "Explain the cognition runtime verbatim", "“explain your cognition runtime”", shown="raw", direct=True, open=True,
     parts=("your cognition", "cognition pipeline", "cognitive pipeline", "cognition runtime", "reasoning pipeline", "input to output", "memory input to output",
            "your agents", "the agents", "agent bus"),
     explains=("slow", "slower", "slowly", "fast", "faster", "speed", "response time", "reply time", "latency",
               "taking so long", "take so long", "takes so long", "taking long", "lag", "lagging",
               "tokens per second", "tokens a second", "tokens/s", "tok/s", "tk/s", "t/s", "token rate",
               "generation speed", "eval speed", "prompt eval", "eval rate", "throughput"),
     state_of={**{w: {"diagnostic_focus": "inference_ram"} for w in ("ram", "inference ram")},
               **{w: {"diagnostic_focus": "inference_runtime"} for w in ("context", "context window", "context size", "context length",
                                                                        "ctx", "n_ctx", "batch", "batch size", "n_batch", "max_tokens", "max tokens",
                                                                        "inference runtime")}}, takes={"question": "what is asked about it"})
_add("Grounded introspection", "EXPLAIN_GGUF_DIAGNOSTICS", "Live GGUF load/inference compatibility report (runtime version, preflight, last load error)", "“gguf errors”", "“why won't nemotron load”", "“empty response from the model”", shown="quick", direct=True, takes={"question": "what is asked about it"})
_add("Grounded introspection", "EXPLAIN_FAILURE_LOG", "Grounded executor failure log from agent.sqlite3 (not GGUF console lines)", "“what are the failures”", "“show the failure log”", "“what's tripping you up”", shown="quick", direct=True, takes={"question": "what is asked about it"})
_add("Grounded introspection", "EXPLAIN_LAST_FAILURE", "Explain the most recent grounded or executor failure", "“what was the last failure”", shown="quick", direct=True, takes={"question": "what is asked about it"})
_add("Grounded introspection", "MEMORY_STATUS", "Memory subsystem status / counts, and what the memories hold", "“how is your memory doing”", "“what do your memories contain”", shown="raw", direct=True,
     reports={"your memories": {"memory_scope": "contents"}, "your memory": {"memory_scope": "contents"},
              "your recent memories": {"memory_scope": "recent_processing"}, "your latest memories": {"memory_scope": "recent_processing"}},
     counts={w: {"memory_scope": "count_only"} for w in ("memories", "memory rows", "memory entries", "conversation turns")},
     changed={w: {"memory_scope": "recent_processing"} for w in ("been learning", "been remembering", "been processing", "remembered lately", "remembered recently")},
     whole={**{w: {"memory_scope": "count_only"} for w in ("memory count", "memories count", "memory rows", "count memory", "how big is your memory", "how big is your memory now")},
            **{f"{when} {what}": {"memory_scope": "recent_processing"} for when in ("recent", "latest")
               for what in ("memories", "memory activity", "memory processing", "memory updates")}},
     runs={w: {"memory_scope": "health"} for w in ("memory check", "memory health check")}, takes={})
_add("Grounded introspection", "MEMORY_STATS", "Memory statistics", "“memory stats”", open=True, takes={})
_add("Grounded introspection", "EXPLAIN_MEMORY_RUNTIME", "Explain the memory runtime verbatim (4 DBs)", "“how does your memory work”", "“explain exactly how your memory works internally”", shown="raw", direct=True, takes={},
     parts=("your memory", "your memories", "memory system", "memory pipeline", "memory runtime", "memory internals", "memory architecture", "memory recall",
            "recall and storage", "storage and recall", "retrieval pipeline", "rag pipeline", "knowledge graph", "faiss", "fts5", "fts", "hyde",
            "vector index", "vector store", "embedder", "your databases", "db tables"),
     whole=("explain memory runtime", "memory system", "memory internals", "memory architecture", "memory runtime"))
_add("Grounded introspection", "AWARENESS_STATUS", "What ELI is currently aware of", "“what are you aware of”", shown="quick",
     whole=tuple(f"{of} {what}" for of in ("awareness", "self awareness", "self-awareness") for what in ("status", "report", "check"))
           + tuple(f"{of} {what}" for of in ("capability", "capabilities") for what in ("changes", "updates", "diff")), takes={})
_add("Grounded introspection", "FRONTIER_STATUS", "Full system wiring matrix", "“run a full system wiring matrix”", shown="quick", takes={"question": "what is asked about it"},
     whole=_WHOLE_SYSTEM, reports={f"your {w}": {} for w in _WHOLE_SYSTEM}, runs={w: {} for w in _WHOLE_SYSTEM})
_add("Grounded introspection", "ELI_IDENTITY_AUDIT", "Audit ELI's identity provenance", "“audit your identity”", shown="quick",
     runs={f"{of}identity audit": {} for of in ("", "eli ", "full ", "verified ")}, whole=("identity audit", "eli identity audit", "classification audit"), takes={"question": "what is asked about it"})
_add("Grounded introspection", "CODE_CHANGES", "Recent code changes", "“what code has changed”", shown="quick",
     whole=tuple(f"{of} {what}" for of in ("code", "source") for what in ("changes", "diff", "modifications"))
           + tuple(f"what {how}" for how in ("code changed", "code has changed"))
           + tuple(f"what {how} in {of}" for how in ("changed", "has changed") for of in ("code", "source", "source code", "codebase", "repo")), takes={})
_add("Grounded introspection", "NAME_SOURCE_AUDIT", "Where ELI's knowledge of your name comes from", "“how do you know my name”", shown="quick", direct=True, takes={})
_add("Grounded introspection", "REASONING_MODE_STATUS", "Current reasoning mode", "“what reasoning mode are you in”", shown="always", direct=True, open=True,
     state_of={"reasoning mode": {}}, whole=("reasoning mode", "current reasoning mode"), takes={})
_add("Grounded introspection", "EXPLAIN_ALL_REASONING_MODES", "Describe all 5 reasoning modes", "“explain all your reasoning modes”", shown="quick", open=True,
     state_of={"reasoning modes": {}}, parts=("reasoning modes",), whole=("reasoning modes", "all reasoning modes"), takes={})
_add("Grounded introspection", "SELF_REPORT", "What ELI has recently done/worked on (code, commits, runtime)", "“what updates have you made recently”", shown="raw", direct=True, takes={})

_add("Memory & profile", "MEMORY_STORE", "Store a durable fact", "“remember that my sister's name is Anna”", shown="quick", effect="memory-write", takes={"text": "what to remember"}, needs=("text",))
_add("Memory & profile", "MEMORY_RECALL", "Recall stored facts", "“what do you remember about my car”", shown="quick",
     searches=("your memory", "your memories", "memory", "your records", "our conversations"), takes={"query": "what to recall"}, needs=("query",),
     whole={f"{do} neural archive": {"query": "recent memories"} for do in ("access", "query")})
_add("Memory & profile", "MEMORY_FORGET", "Delete matching memories and everything derived from them, after confirmation", "“forget that my locker is 212”", shown="always", explicit=True, takes={"query": "what to forget"}, needs=("query",))
_add("Memory & profile", "MEMORY_AUDIT", "Why ELI believes something: the memories and logged events behind it",
     "“memory audit for my car”", "“why did you think I moved house”", direct=True,
     takes={"query": "the belief"}, needs=("query",))
_add("Memory & profile", "PERSONAL_MEMORY_SUMMARY", "Summary of what ELI knows about you", "“what do you know about me”", shown="quick", direct=True, takes={})
_add("Memory & profile", "PERSONAL_MEMORY_DEEP_EXPLAIN", "Deep, sourced profile explanation", "“explain everything you know about me and where it's stored”", shown="quick", direct=True)
_add("Memory & profile", "USER_IDENTITY_SUMMARY", "Who the user is", "“who am I”", "“what's my nickname”", shown="quick", direct=True,
     reports={"my name": {}, "my nickname": {}, "my preferred name": {}}, takes={"question": "what is asked about it"})
_add("Memory & profile", "REFRESH_USER_INFO", "Re-extract the user profile", "“refresh my user info”", shown="quick", effect="memory-write", takes={})
_add("Memory & profile", "SET_USER_NAME", "Set/correct the user's name", "“my name is Alex”", "“call me Alex”", shown="quick", explicit=True, takes={"name": "the name"}, needs=("name",))

_add("Self-maintenance", "SELF_ANALYZE", "Analyse own failures/metrics", "“analyse your failures”", shown="always", direct=True,
     reports={**{f"your {w}": {} for w in ("failures", "recent failures", "own failures")}, "own errors": {}},
     whole={**{f"{how} {own}{what}": {} for how in ("analyse", "analyze") for own in ("", "own ") for what in ("performance", "metrics")},
            **{w: {} for w in ("analyse yourself", "analyze yourself", "self analysis", "self-analysis", "self analyse", "self analyze", "self-analyse", "self-analyze", "check yourself")},
            **{f"suggest {what}": {"suggest": True} for what in ("improvements", "optimisations", "optimizations")}}, takes={},
     runs={w: {} for w in ("self analysis", "self-analysis")})
_add("Self-maintenance", "SELF_IMPROVE", "Run a self-improvement patch cycle", "“improve yourself”", shown="always", direct=True, effect="self-modification",
     runs={w: {} for w in ("self-improvement", "self improvement", "improvement", "improvement cycle", "self-improvement cycle", "self improvement cycle")},
     whole={**{w: {} for w in ("improve yourself", "self improve", "self-improve", "make yourself better", "better yourself", "upgrade yourself")},
            **{f"{do} patch{of}": {"mode": "propose"} for do in ("generate", "create") for of in ("", " for eli")}, "patch eli": {"mode": "propose"},
            "patch system": {"mode": "propose"}}, takes={"mode": "propose, or nothing to apply"})
_add("Self-maintenance", "SELF_PATCH", "Propose fixes to ELI's own code, applied on your yes, or by itself once you said always", "“patch yourself”", shown="always", direct=True, explicit=True, effect="self-modification",
     runs={"patch cycle": {}}, whole=("self fix", "self-fix", "fix yourself", "patch yourself", "self patch", "self-patch", "fix your own code"), takes={})
_add("Self-maintenance", "APPROVE_CANDIDATE", "Approve or decline a proposed fix to ELI's own code", "“approve candidate 3”",
     "“decline candidate 3”", shown="always", direct=True, offered=False, effect="self-modification")
_add("Self-maintenance", "SELF_REPAIR_PLAYBOOK", "Grounded repair decision guide (self help)", "“self help”", "“repair playbook”", "“maintenance playbook”", shown="quick", direct=True,
     whole=("self help", "self-help", "repair playbook", "maintenance playbook", "fix playbook", "self maintenance help", "how do i fix eli", "how should i fix eli", "which self command", "what self command"))
_add("Self-maintenance", "AUTOPILOT_DEBUG", "Turn a failure into a plan: root cause, affected files from git history, rollback, patch and validation", "“debug this error: ValueError x in eli/core/paths.py”", "“autopilot debug this traceback”", shown="quick", effect="self-modification", takes={})
_add("Self-maintenance", "CODEBASE_GRAPH", "Import graph of ELI's own source: what depends on what", "“show the codebase graph”", shown="quick",
     whole=tuple(f"{of} {what}" for of in ("codebase", "code base", "component", "module", "dependency") for what in ("graph", "map", "diagram")),
     parts=("your codebase", "your code base", "your code"), takes={"question": "the module or what to find out"})
_add("Self-maintenance", "TIMESTAMP_DIAG", "Run real clock and timestamp diagnostics instead of guessing", "“check the timestamps”", "“investigate the timestamp problem”", shown="quick", takes={})
_add("Voice", "DESIGN_VOICE", "Build a custom style voice from a base voice with pitch, speed and effects", "“design a voice called Nova, deep and slow”", "“make a custom voice named Nova”", shown="quick", takes={"description": "how it should sound", "base": "the voice to start from", "name": "the voice's name"}, needs=("description",))
_add("Conversation & persona", "SET_AI_MODE", "Set the reasoning mode (Quick, Normal, Advanced, Research, Expert); reached through the intent resolver or the mode selector", "(no dedicated phrase)", explicit=True, takes={"mode": "quick, normal, advanced, research or expert"}, needs=("mode",))
_add("Memory & profile", "USER_INFO_REPORT", "Full report of the living user profile", "“show user info”", "“dump my profile”", shown="quick", takes={})
_add("Vision & screen", "IMAGE_STATUS", "Status of the latest image job", "“what is the latest image status”", takes={"question": "what is asked about it"})
_add("Generation (docs/code)", "DOC_GENERATE", "Alias of GENERATE_DOCUMENT", "“generate a document about tides”", "“save this as a document: …”", shown="quick", effect="local-file-write", takes={"text": "the text to save", "topic": "what it is about", "title": "its title", "format": "md, docx, pdf or txt", "path": "the file", "overwrite": "true to replace the file that is there"}, makes=("path",))
_add("Plugins", "PLUGIN_STATUS", "Status of one plugin; reached through the intent resolver (“list plugins” lists them all)", "(no dedicated phrase)", shown="quick", takes={})
_add("Plugins", "MCP_LIST", "List configured MCP servers", "“list mcp servers”", shown="quick", takes={})
_add("Plugins", "MCP_STATUS", "Status of MCP servers and their tools", "“mcp status”", shown="quick", takes={})
_add("Plugins", "MCP_TOOLS", "List the tools MCP servers expose", "“list mcp tools”", shown="quick", takes={"refresh": "true to ask the servers again"})
_add("Plugins", "MCP_CALL", "Call a tool on an MCP server (the server runs outside ELI's network guard)", "“call the mcp tool read_file”", shown="quick", explicit=True, takes={"tool": "server and tool", "arguments": "the tool's own arguments"}, many=("arguments",), needs=("tool",))
_add("Plugins", "MCP_ADD", "Add an MCP server (installed switched off until you enable it)", "“add an mcp server”", shown="quick", explicit=True, takes={"server": "the server"}, needs=("server",))
_add("Plugins", "MCP_REMOVE", "Remove an MCP server", "“remove the mcp server github”", shown="quick", explicit=True, takes={"server": "the server"}, needs=("server",))
_add("Plugins", "MCP_DOCTOR", "Check MCP servers: launch preflight and handshake", "“mcp doctor”", "“check my mcp servers”", shown="quick",
     runs={w: {} for w in ("mcp doctor", "mcp check")}, takes={})
_add("Self-maintenance", "SELF_IMPROVEMENT_LOG", "Show the self-improvement log", "“show your self-improvement log”", shown="always", direct=True,
     reports={f"your {w}": {"about": "learned"} for w in ("mistakes", "lessons", "improvements")},
     whole=("self-improvement log", "self improvement log", "improvement log"),
     changed={w: {"about": "learned"} for w in ("learned", "learnt", "improved", "improving", "getting better", "gotten better", "got better")},
     takes={"about": "learned, for what ELI has learned from it"})
_add("Self-maintenance", "SELF_UPGRADE", "git pull → deps → rebuild indexes", "“upgrade yourself”", shown="always", direct=True, explicit=True, effect="self-modification",
     runs={w: {} for w in ("upgrade", "self-upgrade", "self upgrade")}, whole=("self upgrade", "self-upgrade", "upgrade yourself", "upgrade eli", "upgrade system", "upgrade code", "upgrade own code", "update eli", "update the system"), takes={})
_add("Self-maintenance", "SELF_UPDATE", "Refresh what ELI holds about itself and you from live state", "“update yourself”", shown="always", direct=True, explicit=True, effect="self-modification",
     runs={"self update": {}, "self-update": {}}, whole=("self update", "self-update", "update yourself", "refresh yourself", "refresh all overlays"), takes={})
_add("Self-maintenance", "SELF_TEST", "Run internal self-tests", "“run a self test”", shown="always", direct=True,
     runs={w: {} for w in ("self test", "self-test", "self tests", "self-tests")}, whole=("self test", "self-test", "test yourself"), takes={})
_add("Self-maintenance", "RUN_TESTS", "Run the pytest suite and summarise the results document", "“run the test suite”", "“generate a test report”",
     runs={w: {} for w in ("tests", "test suite", "unit tests", "pytest", "claims suite")},
     whole=("test report", "generate test report", "how is test suite", "hows test suite", "how's test suite"), effect="self-modification", takes={"target": "the test file or folder"})
_add("Self-maintenance", "GENERATE_TESTS", "ELI writes + sandbox-verifies behavioural tests for its own functions (Phase 4)", "“generate tests for your code”", "“grow your test coverage”", shown="quick", effect="self-modification",
     whole=tuple(f"{make} {kind}tests" for make in ("generate", "write", "create") for kind in ("", "unit ", "behavioural ", "behavioral "))
           + ("grow test coverage", "grow coverage", "test generation"), takes={"limit": "how many functions"})
_add("Self-maintenance", "LORA_STATUS", "Report LoRA fine-tune readiness (preflight: modules, base model, reviewed data)", "“lora status”", "“is lora ready”", shown="quick", open=True,
     whole=("lora status", "lora readiness", "training status", "training readiness", "check lora", "is lora ready", "can you fine-tune yourself", "can you train yourself"), takes={})
_add("Self-maintenance", "LORA_TRAIN", "Run the LoRA training pipeline DAG (preflight→build→train→eval); dry-run from chat, real training via the overnight task", "“train a lora”", "“fine-tune yourself”", shown="quick", explicit=True,
     runs={w: {} for w in ("training", "lora training", "fine-tune", "fine-tuning", "fine tuning", "lora")}, effect="self-modification",
     whole=tuple(f"{how} {what}" for how in ("train", "fine-tune", "fine tune") for what in ("lora", "yourself", "model", "llm", "weights", "adapter", "own model")), takes={"target": "the model to train"})
_add("Self-maintenance", "ORCHESTRATION_STATUS", "Explain the agent DAG orchestrator: execution layers, dependencies, critical path, and last run", "“orchestration status”", "“show your agent dag”", shown="quick", open=True,
     parts=("agent dag", "orchestration", "orchestrator", "execution layers", "agent layers"), whole=("agent dag", "orchestration status", "orchestrator status"), takes={})
_add("Self-maintenance", "TEST_REVIEW", "Run the suite, back up the report + write an errors file, summarise results, and offer result-driven fix options", "“test review”", "“run the tests and tell me what to fix”", shown="quick",
     runs={w: {} for w in ("test review", "test summary", "project review", "project summary")},
     whole=("run tests and tell me what to fix", "run tests and tell me what failed", "test review", "review tests", "review test results", "review test suite",
            "run tests and review them", "run tests and summarise them", "run tests and tell me what's wrong"), effect="self-modification", takes={"target": "the test file or folder"})
_add("Voice", "SPEAKER_ENROLL", "Learn a person's voice, so ELI knows who is speaking on a shared machine", "“enroll speaker Robin”", shown="quick", offered="asked", takes={"name": "whose voice"}, needs=("name",))
_add("Voice", "LIST_SPEAKERS", "The people whose voices ELI knows, and who is speaking", "“list the speakers”", "“whose voices do you know?”", shown="quick", takes={})
_add("Voice", "WAKE_SET", "Set your own wake word (any phrase); ELI persists it and trains the detector on it", "“change the wake word to athena”", "“set my wake word to atlas”", shown="quick", explicit=True, takes={"phrase": "the wake word"}, needs=("phrase",))
_add("Voice", "WAKE_TRAIN", "Train the local, self-supervised wake-word model (ELI's own voices + noise/music augmentation; robust over background music)", "“train the wake word”", shown="quick", explicit=True,
     runs={w: {} for w in ("wake word training", "wake-word training")}, takes={})
_add("Voice", "WAKE_ENROLL", "Record your voice saying the wake word and retrain (personalisation, over music)", "“enroll my wake word”", shown="quick", explicit=True, takes={"samples": "how many recordings"})
_add("Voice", "TRAIN_VOICE", "Learn your voice + tone — pitch/energy/rate, happy/angry/excited, and question-vs-statement; ELI then adapts its delivery to how you sound", "“train my voice”", "“learn how I speak”", shown="quick", explicit=True,
     whole=("learn how i speak", "learn my voice"), takes={"samples": "how many recordings"})
_add("Voice", "STT_DIAGNOSTICS", "Mic/STT/TTS diagnostics (Whisper, wake word, ducking, the voice engine)", "“run voice diagnostics”", "“voice diagnostics”", "“check the microphone”", "“stt diagnostics”", shown="quick",
     runs={w: {} for w in ("voice diagnostics", "mic check", "microphone check", "stt diagnostics", "audio diagnostics")}, takes={},
     whole=("why can't you hear me", "why can you not hear me", "why aren't you hearing me", "why don't you hear me", "can't you hear me", "you can't hear me"))
_add("Conversation & persona", "MULTI_COMMAND", "Run several chained commands from one utterance, in order", "“close steam and set an alarm for 7am”", "“open spotify then play X”", shown="always", offered="asked", takes={"commands": "a list of commands, each as it would be said"}, many=("commands",), needs=("commands",))

_add("Tasks, time & planning", "SCHEDULE_TASK", "Schedule overnight/timed work (code/research/etc.)", "“research X overnight”", "“build Y at 2am”", shown="quick", offered="asked", takes={"request": "what to do", "when": "the time"}, needs=("request",))
_add("Tasks, time & planning", "SET_ALARM", "Set an alarm", "“set an alarm for 7am”", shown="always", direct=True, takes={"time": "the time", "day": "the day, when one is named", "label": "what it is for", "instead": "true when it replaces the one just set"}, needs=("time",))
_add("Tasks, time & planning", "SET_TIMER", "Set a timer", "“set a timer for 10 minutes”", shown="always", direct=True, takes={"duration": "how long", "label": "what it is for", "instead": "true when it replaces the one just set"}, needs=("duration",))
_add("Tasks, time & planning", "TIMER_STATUS", "How long the timers that are running have left", "“how long is left on the timer”", "“what timers are running”", shown="quick", direct=True, takes={})
_add("Tasks, time & planning", "ADD_EVENT", "Add a calendar event", "“add an event tomorrow at 3pm”", shown="always", takes={"text": "the event and its time"}, needs=("text",))
_add("Tasks, time & planning", "LIST_EVENTS", "List events", "“list my events”", shown="always", takes={"text": "the day or period"})
_add("Tasks, time & planning", "REMOVE_EVENT", "Remove a calendar event or reminder", "“cancel the dentist appointment”", shown="always", explicit=True, takes={"text": "the event"}, needs=("text",))
_add("Tasks, time & planning", "POMODORO_START", "Start a pomodoro", "“start a pomodoro”", shown="quick",
     runs={w: {} for w in ("pomodoro", "focus session")}, takes={"minutes": "how long"})
_add("Tasks, time & planning", "POMODORO_STOP", "Stop the pomodoro", "“stop the pomodoro”", shown="quick", takes={})
_add("Tasks, time & planning", "POMODORO_STATUS", "Pomodoro status", "“pomodoro status”", shown="quick", takes={})
_add("Tasks, time & planning", "BACKGROUND_JOBS", "List background/scheduled jobs", "“show background jobs”", shown="quick", takes={})
_add("Tasks, time & planning", "CHECK_JOB", "Check a specific job", "“check job 5”", shown="quick", takes={"job_id": "the job's number"}, needs=("job_id",))
_add("Tasks, time & planning", "HABIT_STATUS", "Show learned habits", "“show my habits”", shown="quick", direct=True,
     reports={"my habits": {}, "your habits": {}, "your habits table": {}}, takes={})
_add("Tasks, time & planning", "CONFIRM_HABIT", "Approve a proposed habit", "“yes” (to a habit offer)", shown="always", direct=True, offered=False, takes={})
_add("Tasks, time & planning", "DECLINE_HABIT", "Decline a proposed habit", "“no” (to a habit offer)", shown="always", direct=True, offered=False, takes={})
_add("Tasks, time & planning", "EXECUTE_GOAL", "Carry out a stored goal, or a new one in your words: its first step now, the rest by itself", "“execute goal X”", shown="always", offered="asked", takes={"goal": "the task"}, needs=("goal",))
_add("Tasks, time & planning", "GOAL_PROGRESS", "How far ELI is with the tasks it works through by itself, step by step", "“how is the task going?”", "“how are your tasks going?”",
     "“how far are you with the task?”", "“show your progress”", reports={"your goals": {}, "your tasks": {}, "your progress": {}}, offered="asked", takes={})
_add("Tasks, time & planning", "LIST_TASKS", "What is scheduled for later", "“list my scheduled tasks”", "“what is scheduled?”", shown="always", takes={}, whole=("what is scheduled", "what's scheduled", "what is queued", "what's queued", "what is pending", "what's pending", "what have you got scheduled", "what have you got planned", "what do you have scheduled"))
_add("Tasks, time & planning", "CANCEL_TASK", "Take a scheduled task off the list", "“cancel task 12”", shown="always", takes={"job_id": "the job's number"}, needs=("job_id",))
_add("Tasks, time & planning", "RESCHEDULE_TASK", "Move a scheduled task to another time", "“move task 12 to 14:00”", shown="always", takes={"job_id": "the job's number", "when": "the new time"}, needs=("job_id", "when"))
_add("Tasks, time & planning", "RESUME_TASK", "Recover a saved task record and state its real staleness", "“continue the ORBIT project”", "“resume the migration task”", shown="quick", offered="asked", takes={"topic": "the task"})

_add("Proactive", "PROACTIVE_START", "Start the proactive daemon", "“start proactive mode”", shown="quick", explicit=True,
     whole=tuple(f"{on} proactive{what}" for on in ("start", "launch", "enable", "turn on") for what in ("", " mode", " daemon")), takes={})
_add("Proactive", "PROACTIVE_STOP", "Stop the proactive daemon", "“stop proactive mode”", shown="quick", explicit=True,
     whole=tuple(f"{off} proactive{what}" for off in ("stop", "kill", "disable", "turn off", "shut down") for what in ("", " mode", " daemon")), takes={})
_add("Proactive", "PROACTIVE_STATUS", "Proactive daemon status", "“proactive status”", shown="quick", direct=True,
     whole=("proactive status", "status of proactive mode"), takes={})
_add("Proactive", "GET_PROPOSALS", "ELI's self-generated proposals/goals from observed signals", "“do you have any proposals for me”", "“what's on your agenda”", shown="quick",
     reports={f"your {w}": {} for w in ("proposals", "agenda", "suggestions", "own proposals")},
     whole=tuple(f"{ask}{what}{who}" for ask in ("", "any ", "got any ", "do you have any ", "have you got any ") for what in ("proposals", "suggestions", "recommendations", "ideas for me")
                 for who in ("", " for me", " for us") if ask or who) + ("what do you propose", "what are you proposing", "what's on agenda", "whats on agenda"), takes={})
_add("Proactive", "MORNING_REPORT", "Daily briefing (news/weather/agenda)", "“morning report”", "“give me my briefing”", shown="always", direct=True, takes={})

_add("Plugins", "PLUGIN_LIST", "List installed plugins", "“list plugins”", shown="quick", open=True, takes={"scope": "installed or available"})
_add("Plugins", "PLUGIN_SEARCH", "Search for plugins", "“search plugins for weather”", shown="quick",
     searches=("plugins", "the plugins", "plugin store", "the plugin store", "marketplace", "the marketplace"), effect="external-network", takes={"query": "what to look for"}, needs=("query",))
_add("Plugins", "PLUGIN_INSTALL", "Install a plugin", "“install the X plugin”", shown="quick", explicit=True, takes={"plugin": "the plugin"}, needs=("plugin",))
_add("Plugins", "PLUGIN_UNINSTALL", "Uninstall a plugin", "“uninstall the X plugin”", shown="quick", explicit=True, takes={"plugin": "the plugin"}, needs=("plugin",))
_add("Plugins", "PLUGIN_ENABLE", "Enable a plugin", "“enable the X plugin”", shown="quick", explicit=True, takes={"plugin": "the plugin"}, needs=("plugin",))
_add("Plugins", "PLUGIN_DISABLE", "Disable a plugin", "“disable the X plugin”", shown="quick", explicit=True, takes={"plugin": "the plugin"}, needs=("plugin",))

_add("Shell & advanced", "RUN_CMD", "Run one program with its arguments, no shell between (gated/confirmed)", explicit=True, takes={"cmd": "the program and its arguments", "cwd": "the folder to run it in"}, needs=("cmd",))
_add("Shell & advanced", "SHELL_EXEC", "Run a program, a script or any other command line, as at a prompt", "“run the command: ls -la”", "“execute: df -h”", shown="quick", explicit=True, takes={"cmd": "the line as it is typed at a prompt, with no shell in front of it"}, needs=("cmd",))
_add("Shell & advanced", "SEQUENCE", "Run a multi-step action sequence", "“do X then Y then Z”", shown="always", offered="asked", takes={"steps": "a list of {\"action\": ..., \"args\": {...}}"}, many=("steps",), needs=("steps",))
_add("Shell & advanced", "ROUTING_FAULT_EXPLAIN", "Explain why an input failed to route", "“why did that fail to route”", shown="raw", direct=True, takes={})
_add("Shell & advanced", "NOOP", "Internal no-op (ignored fragment guard)", "(internal — fragmentary input is dropped)", offered=False)


def _ways(way: str, things: str, **args) -> dict:
    """{"on gaze": {}, "on eye tracking": {}, ...}: one way of acting on a thing by each name it has (separated by commas)."""
    return {f"{way} {thing.strip()}": dict(args) for thing in things.split(",")}


_POMODORO, _PROACTIVE = "pomodoro, pomodoro timer", "proactive, proactive mode, proactive daemon, proactive loop, proactivity"
_GAZE, _DWELL = "gaze, gaze engine, gaze tracking, gaze tracker, gaze control, eye tracking, eye tracker, eye control", "dwell, dwell click, dwell clicking, gaze click, gaze clicking, eye click, eye clicking"
_SAID, _NAME, _TO, _NUMBER = "{said}", "{name}", "{to}", "{number}"

# What ELI has, and what can be done with each (routing/own_things.py reads every way of saying it).
for _action, _said in {
    "POMODORO_START": _ways("on", _POMODORO), "POMODORO_STOP": _ways("off", _POMODORO), "POMODORO_STATUS": _ways("state", _POMODORO),
    "PROACTIVE_START": _ways("on", _PROACTIVE), "PROACTIVE_STOP": _ways("off", _PROACTIVE), "PROACTIVE_STATUS": _ways("state", _PROACTIVE),
    "GAZE_ENABLE": {**_ways("on", _GAZE), **_ways("on", _DWELL, dwell=True)}, "GAZE_DISABLE": _ways("off", _GAZE),
    "GAZE_STATUS": {**_ways("state", _GAZE), **_ways("check", _GAZE)}, "GAZE_CALIBRATE": {**_ways("calibrate", _GAZE + ", eyes"), **_ways("recalibrate", _GAZE + ", eyes")},
    "AMBIENT_VISION": {**_ways("on", "ambient vision", enabled=True), **_ways("off", "ambient vision", enabled=False), **_ways("watch", "screen", enabled=True), **_ways("monitor", "screen", enabled=True), **_ways("off", "watching, watching screen, watching my screen, looking at my screen", enabled=False)},
    "DICTATE": {**_ways("on", "dictation, dictating", action="start"), **_ways("take", "dictation", action="start"), **_ways("off", "dictation, dictating", action="stop")},
    "PERSONA_LOCK_STATUS": {**_ways("state", "persona lock"), **_ways("check", "persona lock")},
    "PERSONA_LOCK_SET": {**_ways("lock", "persona"), **_ways("set", "persona lock"), **_ways("on", "persona lock")},
    "PERSONA_LOCK_CLEAR": {**_ways("remove", "persona lock"), **_ways("off", "persona lock"), **_ways("unlock", "persona")},
    "CLEAR_CHAT_HISTORY": _ways("remove", "chat, chat history, chat log, conversation, conversation history"),
    "PLUGIN_LIST": {**_ways("list", "plugins, available plugins", scope="all"), **_ways("state", "plugins", scope="installed"), **_ways("list", "installed plugins", scope="installed")},
    "PLUGIN_SEARCH": _ways("find", "plugins", query=_NAME),
    "PLUGIN_INSTALL": {**_ways("add", "plugins for {name}", query=_NAME), **_ways("add", "{name} plugin, plugin {name}", plugin=_NAME)},
    "PLUGIN_UNINSTALL": {**_ways("remove", "{name} plugin, plugin {name}", plugin=_NAME), **_ways("uninstall", "{name}", plugin=_NAME)},
    "PLUGIN_ENABLE": _ways("on", "{name} plugin, plugin {name}", plugin=_NAME), "PLUGIN_DISABLE": _ways("off", "{name} plugin, plugin {name}", plugin=_NAME),
    "MCP_LIST": _ways("list", "mcp servers"), "MCP_TOOLS": _ways("list", "mcp tools"), "MCP_STATUS": _ways("state", "mcp, mcp server, external tool"),
    "MCP_ADD": {**_ways("add", "mcp, mcp server"), **_ways("add", "mcp server {name}, mcp {name}", server=_NAME)},
    "MCP_REMOVE": _ways("remove", "mcp server {name}, mcp {name}", server=_NAME), "MCP_DOCTOR": _ways("check", "mcp, mcp servers"),
    "MCP_CALL": {k: v for way in ("call", "run", "use", "invoke") for k, v in _ways(way, "mcp tool {name}", tool=_NAME).items()},
    "LIST_NOTES": _ways("list", "notes, saved notes"), "SEARCH_NOTES": _ways("find", "notes", query=_NAME),
    "LIST_TASKS": _ways("list", "tasks, scheduled tasks, pending tasks, upcoming tasks, queued tasks, background tasks, scheduled jobs"),
    "CANCEL_TASK": {**_ways("remove", "task {number}, {name} task", job_id=_NUMBER, text=_SAID), **_ways("off", "task {number}, {name} task", job_id=_NUMBER, text=_SAID),
                    **_ways("remove", "task, scheduled task", text=_SAID),
                    **{f"{way} {kind}task {of} {{rest}}": {"text": _SAID} for way in ("remove", "off") for kind in ("", "background ", "scheduled ") for of in ("for", "at", "to", "about", "that", "called")}},
    "RESCHEDULE_TASK": _ways("change", "task {number}, {name} task", job_id=_NUMBER, when=_TO, text=_SAID),
    "BACKGROUND_JOBS": _ways("list", "jobs, background jobs, running jobs"),
    "CHECK_JOB": {**_ways("state", "job {number}", job_id=_NUMBER, text=_SAID), **_ways("notify", "job {number}", job_id=_NUMBER, notify=True, text=_SAID)},
    "HABIT_STATUS": {**_ways("list", "habits, learned habits, detected habits"), **_ways("state", "habits")},
    "LIST_VOICES": _ways("list", "voices, accents"),
    "DOWNLOAD_VOICE": {k: v for way in ("download", "get", "fetch", "install") for k, v in _ways(way, "voice, {name} voice, voice {name}, {name} accent", query=_SAID).items()},
    "WAKE_SET": _ways("change", "wake word", phrase=_TO), "WAKE_TRAIN": {**_ways("train", "wake word, wake word model"), **_ways("retrain", "wake word")},
    "WAKE_ENROLL": {k: v for way in ("enroll", "enrol", "record", "personalise") for k, v in _ways(way, "wake word, wake word samples").items()},
    "TRAIN_VOICE": {k: v for way in ("train", "learn", "study", "profile", "analyse", "analyze") for k, v in _ways(way, "voice, voice profile").items()},
    "STT_DIAGNOSTICS": {**_ways("check", "microphone, mic, voice, voice input, stt, speech recognition, whisper, hearing"), **_ways("state", "microphone, mic, stt, speech recognition, voice input")},
    "GET_CLIPBOARD": {**_ways("list", "clipboard, clipboard contents, paste board, paste board contents"), **_ways("holds", "clipboard")},
    "LIST_CAPABILITIES": _ways("list", "capabilities, skills, tools, actions"),
    "SYSTEM_STATS": _ways("list", "system stats, system statistics, resource usage"),
    "GPU_STATUS": {**_ways("state", "gpu, graphics card, vram, graphics memory, video memory", explain=True), **_ways("state", "hardware")},
    "LIST_EVENTS": _ways("list", "calendar, events, calendar events, appointments"),
    "CPU_USAGE": {**_ways("state", "cpu, processor"), **_ways("list", "cpu usage, processor usage, cpu temperature, cpu temp, processor temperature")}, "RAM_USAGE": _ways("list", "ram usage, memory usage"),
    "HARDWARE_PROFILE": _ways("list", "hardware, hardware profile, hardware specs, pc specs, computer specs, system specs, machine specs"),
    "STOP_GAME": _ways("off", "game"),
    "TIMER_STATUS": {**_ways("state", "timer, timers"), **_ways("list", "timers")},
    "MORNING_REPORT": {k: v for way in ("list", "on", "run", "do", "prepare", "generate", "create", "make") for k, v in _ways(way, "morning report, daily report, intelligence report").items()},
    "PERSONA_REFRESH": {k: v for way in ("refresh", "rebuild", "update", "clean", "prune", "purge") for k, v in _ways(way, "persona, active persona, profile, active profile, overlay, persona overlay, auto persona, stale persona, stale overlay, stale context, stale persona context", reason="user_request").items()},
    "REFRESH_USER_INFO": {k: v for way in ("refresh", "rebuild", "update") for k, v in _ways(way, "user info, profile report", force=True).items()},
}.items():
    _registry.declare(_action, ways=_said)


ABOUT_ELI = frozenset(("Conversation & persona", "Grounded introspection", "Proactive", "Self-maintenance"))
_CAT_ORDER = list(OrderedDict((c, None) for (c, _, _) in _C.values()))


def _load_manifest(path=None) -> Tuple[List[dict], set, set]:
    if path is None:
        from eli.tools.registry.capability_updater import current_manifest_path
        path = current_manifest_path()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    caps = data.get("capabilities", [])
    routable = {c["action"] for c in caps
                if c.get("routable") or c.get("in_supported_list")}
    plugin = {c["action"] for c in caps if c.get("plugin")}
    return caps, routable, plugin


def generate_capabilities_doc(manifest=None, to=None) -> Dict:
    """Render the capabilities table from the manifest (`manifest`, the one just written, else the
    install's current one) + curated map, to `to` (the blueprint is OUT) or out_path(). Returns
    {ok, total, documented, routable, needs_phrase, path}."""
    caps, routable, plugin = _load_manifest(manifest)
    all_actions = {c["action"] for c in caps}

    needs_phrase = sorted(c["action"] for c in caps if c.get("routable") and c["action"] not in _C)

    cats: "OrderedDict[str, list]" = OrderedDict((c, []) for c in _CAT_ORDER)
    for action, (cat, desc, phrases) in _C.items():
        cats.setdefault(cat, []).append((action, desc, phrases))
    if needs_phrase:
        cats["New / undocumented (add a phrase above)"] = [
            (a, "—", ["(needs activation phrase)"]) for a in needs_phrase]

    out: List[str] = []
    out.append("# ELI — Capabilities & Actions (with activation phrases)\n")
    out.append(f"*Auto-generated {datetime.date.today().isoformat()} from "
               f"`capability_manifest.json` ({len(all_actions)} capabilities; "
               f"{len(routable)} routable or executor-backed). Regenerated by "
               f"`eli/tools/registry/capabilities_doc.py` alongside the manifest.*\n")
    out.append(textwrap.dedent("""\
        **How to read this:** every row is a real action ELI can route to and
        execute. Activation phrases are **representative** — the router is
        paraphrase- and typo-tolerant; a phrase shows the *shape* that fires the
        action, not the only accepted wording. `Plugin` = backed by a plugin (rest
        are core executor+router). Voice users prefix with the wake word
        (“computer, …”). Generation actions (documents/scripts/projects) run the
        evidence-planner first (real code/web/memory analysis) before synthesising.
        """))

    for cat, rows in cats.items():
        if not rows:
            continue
        out.append(f"\n## {cat}\n")
        out.append("| Action | What it does | Example activation phrase(s) | Source |")
        out.append("|---|---|---|---|")
        for action, desc, phrases in rows:
            src = "Plugin" if action in plugin else "Core"
            out.append(f"| `{action}` | {desc} | {' · '.join(phrases)} | {src} |")

    aliases = sorted(all_actions - set(needs_phrase) - set(_C))
    if aliases:
        out.append("\n## Aliases & internal actions (not directly user-triggered)\n")
        out.append("Synonyms normalised to a routable action, post-actions, or "
                   "internal pipeline steps:\n")
        out.append(", ".join(f"`{a}`" for a in aliases) + "\n")

    out.append("\n## Coverage\n")
    out.append(f"- Routable actions documented: **{len(routable & set(_C))}/{len(routable)}**")
    if needs_phrase:
        out.append(f"- ⚠️ New/undocumented (need a curated phrase): {', '.join(needs_phrase)}")
    out.append("")

    text, path = "\n".join(out), Path(to) if to else out_path()
    if not _same_but_for_the_date(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return {
        "ok": True,
        "total": len(all_actions),
        "routable": len(routable),
        "documented": len(routable & set(_C)),
        "needs_phrase": needs_phrase,
        "path": str(path),
    }


if __name__ == "__main__":
    r = generate_capabilities_doc(to=OUT)
    print(f"Wrote {r['path']}")
    print(f"  documented {r['documented']}/{r['routable']} routable")
    if r["needs_phrase"]:
        print(f"  needs phrase: {', '.join(r['needs_phrase'])}")
