"""ELI's voice and tone: a voice made from a recording or designed, fetched or put on, and how ELI is to sound ("be more formal",
"back to normal"). A tone is asked for by the whole of what is said: "talk to me about calm waters" sets none."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_VOICE_CLIP_EXT = r"\.(?:wav|mp3|mp4|m4a|ogg|flac|aac|webm)\b"


def _voice_clip_args(raw: str) -> dict:
    """The clip's path and the voice's name in a request to make a voice from a recording: "create a
    voice called Nova from clip.mp4", "make a voice from ~/Music/take two.wav called Orbit", "clone
    my voice from rec.wav and call it Atlas".

    The path is quoted, or starts at a path root (~, /, ./, a drive letter) and runs to its
    extension, spaces and all, or else is the one word that ends in the extension. The name follows
    called / named / call it / name it (or "as") and ends at the next joining word or the end, read
    with the path taken out."""
    out: dict = {}
    f = (re.search(r"[\"'“‘]([^\"'“”‘’]+?" + _VOICE_CLIP_EXT + r")[\"'”’]", raw, re.I)
         or re.search(r"(?:(?<=\s)|^)((?:~|\.{1,2}[\\/]|[A-Za-z]:[\\/]|[\\/])[^\"'\n]*?" + _VOICE_CLIP_EXT + r")",
                      raw, re.I)
         or re.search(r"([^\s\"'“”‘’]+" + _VOICE_CLIP_EXT + r")", raw, re.I))
    rest = raw
    if f:
        out["file"] = f.group(1).strip()
        rest = raw[:f.start()] + " " + raw[f.end():]
    _end = r"(?=\s+(?:from|using|with|out\s+of|based\s+on|via|and|then|please)\b|\s*[,.;:!?]|\s*$)"
    m = (re.search(r"\b(?:called|named|call\s+it|name\s+it)\s+([A-Za-z0-9][\w'’ -]*?)" + _end, rest, re.I)
         or re.search(r"\bas\s+([A-Za-z0-9][\w'’ -]*?)" + _end, rest, re.I))
    if m and m.group(1).strip(" -'’"):
        out["name"] = m.group(1).strip(" -'’")
    return out


_A_VOICE = re.compile(r"\b(?:voices?|accents?)\b", re.I)
_FROM_A_RECORDING = re.compile(rf"{_VOICE_CLIP_EXT}|\b(?:from|using|out\s+of|with|based\s+on)\b.*\b(?:recordings?|audio|clips?|samples?|files?|my\s+(?:own\s+)?voice)\b"
                               r"|\bsounds?\s+(?:just\s+|exactly\s+)?like\s+(?:me|my\s+(?:own\s+)?voice|mine)\b|\b(?:my|this|the)\s+(?:recording|clip|sample)\b", re.I)
_CLONES = re.compile(r"^clone\b.*\bvoice\b", re.I)
_MAKES_ONE = re.compile(r"^(?:design|make|create|build|generate|record|invent|set\s*up)\s+(?:me\s+)?(?!(?:the|your|my)\s+voice\b)(?:[\w-]+,?\s+){0,6}?voice\b", re.I)
_FETCHES = re.compile(r"^(?:(?P<sure>download|install|fetch|add|grab)|get)\b", re.I)
_PUTS_ON = re.compile(r"^(?:use|try|switch|change|set|put\s+on|go\s+(?:back\s+)?(?:to|with)|speak|talk|make|give)\b", re.I)
_LISTENS = re.compile(r"^(?:(?:start|begin)\s+listening|listen\s+for\s+(?:a\s+|my\s+|the\s+)?(?:commands?|speech|voice)|activate\s+(?:the\s+)?(?:voice|speech)\s+input|listen(?=\s+for\s+\d))(?:\s+for\s+(?P<seconds>\d+)\s*(?:seconds?|secs?|s)\b)?[\s.!]*$", re.I)

_FOR_HOW_LONG = r"(?:\s+(?:with\s+me|to\s+me|for\s+me|please|from\s+now\s+on|for\s+(?:a\s+|the\s+)?(?:bit|while|moment|minute|second|sec|change|now|today|rest\s+of\s+.*)|today|tonight|now|again|instead|then|always|mate|eli|ok(?:ay)?))*[\s.!]*$"
_BACK_TO_ITSELF = re.compile(r"^(?:(?:(?:go|get|come|be|switch|change)\s+)?back\s+to\s+(?:(?:your|being)\s+)?(?:normal|yourself|usual|old\s+self|normal\s+self)(?:\s+(?:tone|voice|self|way))?|(?:be|just\s+be)\s+(?:yourself|normal|your\s+(?:normal|usual)\s+self)|(?:your\s+)?normal\s+tone"
                             rf"|(?:drop|stop|quit|lose|clear|reset|forget)\s+(?:with\s+)?(?:(?:the|that|your|this)\s+)?(?:(?:[\w-]+\s+)?tone|act|acting|voice|accent)|stop\s+acting(?:\s+(?:like\s+that|up|[\w-]+))?){_FOR_HOW_LONG}", re.I)
_TONE_WORD = r"(?!(?:about|of|to|on|at|for|from|by|in|the|is|with|and|or)\b)[\w'-]+"
_TONE = re.compile(rf"^(?:(?:be|sound|talk|speak|act|go|reply|answer|respond)\s+(?:to\s+me\s+)?|(?:make|keep)\s+(?:it|things|your\s+(?:tone|replies|answers))\s+|(?P<puts_on>use|adopt|take|try|put\s+on)\s+|(?:switch\s+to|change\s+to)\s+|(?:set|change|switch)\s+(?:your|the)\s+tone\s+to\s+)"
                   rf"(?P<less>(?:a\s+(?:bit|little)\s+)?(?:less|not\s+so|not\s+as)\s+)?(?:(?:a|an|the|your|more|much|even|bit|little|lot|very|really|super|extra|all|in|with|like|so|nice\s+and|most|kind\s+of|sort\s+of)\s+)*"
                   rf"(?P<tone>{_TONE_WORD}(?:\s+{_TONE_WORD}){{0,2}}?)(?P<so_called>\s+(?:tone|voice|way|manner|style|mood|person|mode))?{_FOR_HOW_LONG}", re.I)
_BOTH_OF_US = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|now|well|right|eli)\W+)*let'?s\b", re.I)   # "let's be serious for a second" asks for no tone
_STOPS_BEING = re.compile(rf"^(?:stop|quit|don'?t)\s+(?:being|sounding|talking|acting|be|sound|talk|act)\s+(?:so\s+|too\s+|all\s+)?(?P<tone>{_TONE_WORD}(?:\s+{_TONE_WORD})?){_FOR_HOW_LONG}", re.I)


def _designed(raw: str) -> Dict[str, Any]:
    """The name, pitch and speed a described voice asks for."""
    low, out = raw.lower(), {"query": raw}
    named = re.search(r"\b(?:called|named|name\s+it|call\s+it)\s+([A-Za-z0-9_ -]{1,40})", raw, re.I)
    if named:
        out["name"] = re.split(r"\s+(?:with|that|and|from|which)\b", named.group(1).strip(), maxsplit=1)[0].rstrip(",. ")
    for what, down, up, by in (("pitch", r"deep|deeper|low|lower", r"high|higher|bright|squeaky", 2.0), ("speed", r"slow|slower", r"fast|faster|quick", 0.1)):
        said = re.search(rf"\b{what}\s*([+-]?\d+(?:\.\d+)?)", low)
        middle = 0.0 if what == "pitch" else 1.0
        if said:
            out[what] = said.group(1)
        elif re.search(rf"\b(?:{up})\b", low):
            out[what] = round(middle + by, 2)
        elif re.search(rf"\b(?:{down})\b", low):
            out[what] = round(middle - by, 2)
    return out


def _the_voice(raw: str, told: str) -> Optional[Dict[str, Any]]:
    from eli.runtime.voice_assets import resolve_voice_query
    if _CLONES.match(told) or (_MAKES_ONE.match(told) and _FROM_A_RECORDING.search(told)):
        return _mk("CREATE_VOICE", {"query": raw, **_voice_clip_args(raw)}, 0.93, matched_by="parser.voice_from_recording")
    if _MAKES_ONE.match(told):
        return _mk("DESIGN_VOICE", _designed(raw), 0.93, matched_by="parser.design_voice")
    fetched = _FETCHES.match(told)
    if fetched and _A_VOICE.search(told):
        return _mk("DOWNLOAD_VOICE", {"query": raw}, 0.93, matched_by="parser.fetch_voice")
    if fetched and fetched.group("sure") and len(told.split()) <= 4:
        found = resolve_voice_query(told)
        if found.get("voice") and found.get("kind") in ("id", "name", "accent"):
            return _mk("DOWNLOAD_VOICE", {"query": raw}, 0.9, matched_by="parser.fetch_voice")
    if _PUTS_ON.match(told) and _A_VOICE.search(told) and resolve_voice_query(told).get("voice"):
        return _mk("SET_VOICE", {"query": raw}, 0.92, matched_by="parser.put_on_voice")
    return None


def voice_told(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that makes, fetches or puts on a voice, sets or drops a tone, or asks ELI to listen; None for any other."""
    from eli.cognition.emotion_palette import resolve_tone
    from eli.execution.routing.command_parser import _instruction
    raw = str(text or "").strip()
    told = " ".join(_instruction(raw).split()).rstrip(" ?")
    if not told or len(told.split()) > 40:
        return None
    listens = _LISTENS.match(told)
    if listens:
        return _mk("LISTEN_FOR_COMMAND", {"timeout": float(listens.group("seconds"))} if listens.group("seconds") else {}, 0.92, matched_by="parser.listen")
    if _BACK_TO_ITSELF.match(told) and not raw.endswith("?"):
        return _mk("CLEAR_TONE", {}, 0.92, matched_by="parser.own_tone")
    asked = _TONE.match(told)
    dropped = _STOPS_BEING.match(told)
    if dropped and resolve_tone(dropped.group("tone")):
        return _mk("CLEAR_TONE", {}, 0.9, matched_by="parser.own_tone")
    tone = resolve_tone(asked.group("tone")) if asked and (asked.group("so_called") or not asked.group("puts_on")) else None
    if asked and asked.group("puts_on") and _A_VOICE.search(told) and (put_on := _the_voice(raw, told)):
        return put_on   # "use the calm voice" is one of the voices; "speak in a calm voice" is how to sound
    if tone and tone != "neutral" and not _BOTH_OF_US.match(raw):
        return _mk("CLEAR_TONE", {}, 0.9, matched_by="parser.own_tone") if asked.group("less") else _mk("SET_TONE", {"tone": tone}, 0.92, matched_by="parser.tone")
    return _the_voice(raw, told)


_MANNER = r"(?:as(?!\s+(?:\w+\s+)?as\b)(?!\s+(?:well|much|many|long|soon|far|if\s+i)\b)|like)"   # "answer as soon as you can" asks for speed
_KINDS = r"(?:funny|funnier|blunt|blunter|formal|casual|serious|sarcastic|playful|concise|verbose|warm|friendly|professional|direct|witty|humorous|relaxed)"
_TO_ME = (r"\s*(?:(?:with|for|to)\s+(?:me|us)|when\s+(?:you\s+)?(?:talk|speak|answer|reply|respond)(?:\s+to\s+(?:me|us))?|in\s+(?:your\s+)?(?:answers|replies|responses)"
          r"|from\s+now\s+on|for\s+now|please|thanks|again|instead|[\s,.!?])*$")
_SPEAKS_SO = tuple(re.compile(said, re.I) for said in (
    r"(?:i\s+want\s+you\s+to\s+)?(?:speak|talk)\s+to\s+me\s+(?:like|as|more|in\s+a\s+way\s+that'?s?|in)\s+(?P<style>.{2,80})",
    rf"(?:respond|reply|answer|talk)\s+(?:to\s+me\s+)?{_MANNER}\s+(?P<style>.{{2,80}})",
    r"(?:change|set|update|make)\s+your\s+(?:tone|persona|voice|style|character|way\s+you\s+(?:speak|talk))\s+(?:to|into)?\s*(?P<style>.{2,80})",
    rf"(?:be|talk|speak)\s+(?:more\s+|less\s+)?(?P<style>{_KINDS}(?:\s+and\s+[\w ]+)?)",
    rf"(?:use|with)\s+(?:a\s+)?(?P<style>.{{2,60}}?)\s+(?:tone|voice|humou?r|style)\b{_TO_ME}"))
_WANTS_IT_SO = re.compile(r"\bi\s+want\s+you\s+to\s+(?:speak|talk|respond|be)\s+(?P<style>.{2,80})", re.I)
_FOR_A_MOMENT = re.compile(r"\bfor\s+(?:a|one)\s+(?:sec(?:ond)?|moment|minute|bit|while|tick)\b", re.I)


def way_of_speaking(text: str) -> Optional[Dict[str, Any]]:
    """A standing change to how ELI speaks ("speak to me like a pirate"), told to ELI in a sentence of its own: what the two of them do for a
    moment, a style asked of something else ("use the apa style for citations") and a manner of doing are none."""
    from eli.cognition.emotion_palette import resolve_tone
    from eli.runtime.command_splitter import instruction, sentences
    from eli.runtime.voice_assets import resolve_voice_query
    raw = str(text or "").strip()
    told = [said for one in sentences(raw) if not _BOTH_OF_US.match(one) and not _FOR_A_MOMENT.search(one) and (said := instruction(one))]
    found = next((m for shape in _SPEAKS_SO for said in told if (m := shape.match(said))), None) or (None if _FOR_A_MOMENT.search(raw) else _WANTS_IT_SO.search(raw))
    style = found.group("style").strip().strip(".\"'!?,").strip() if found else ""
    if len(style) < 2:
        return None
    if re.search(r"\bvoice\b", raw, re.I) and resolve_voice_query(raw).get("voice"):
        return _mk("SET_VOICE", {"query": raw}, 0.95, matched_by="parser.put_on_voice")
    tone = resolve_tone(style) or resolve_tone(raw)
    if tone:
        return _mk("SET_TONE", {"tone": tone}, 0.94, matched_by="parser.tone")
    return _mk("SET_COMMUNICATION_STYLE", {"style": style}, 0.95, matched_by="parser.way_of_speaking")
