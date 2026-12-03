"""Resolved runtime paths, voice/clone management and voice downloads."""
from __future__ import annotations

import re

from eli.utils.log import get_logger

from eli.execution.routing.intents._sentinel import ROUTE_NONE
from eli.execution.routing._helpers import _tone_is_negated
from eli.execution.routing._helpers import (
    _mk,
)


log = get_logger(__name__)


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


def route_runtime_voice(text: str, raw: str, low: str, text_l: str):
    if re.search(r"\b(show me the resolved runtime paths|resolved runtime paths|runtime paths for every critical file|critical file you depend on)\b", low):
        return _mk("CHAT", {"message": raw}, 0.95, matched_by="router.runtime_paths_to_chat")

    if re.search(r"\b(audit your gui file|gui runtime audit|gui file.*wired incorrectly)\b", low):
        return _mk("GUI_RUNTIME_AUDIT", {}, 0.99, matched_by="gui.runtime.preempt")

    # Voice/STT diagnostics before RUNTIME_AUDIT, whose bare "diagnostics" would take them.
    if re.search(r"\b(voice|stt|speech[- ]to[- ]text|whisper|microphone|mic)\s+"
                 r"(diagnostic|diagnostics|status|test|check|health)\b"
                 r"|\b(diagnostic|diagnostics|status|test|check|health)\s+(voice|stt|speech|whisper|mic)\b"
                 r"|\bcheck\s+(the\s+)?(microphone|mic)\b"
                 r"|\bstt\s+diagnostics?\b",
                 low):
        return _mk("STT_DIAGNOSTICS", {}, 0.93, matched_by="voice.diagnostics.preempt")

    # Wake word and voice profile: WAKE_SET, WAKE_TRAIN, WAKE_ENROLL, TRAIN_VOICE.
    if re.search(r"\b(wake[\s-]*word|wakeword)\b", low):
        m = re.search(r"\b(?:change|set|update|make|rename)\b.*\bwake[\s-]*word\b\s*(?:to|is|as|=)?\s*(.*)$",
                      raw, re.I)
        if re.search(r"\b(?:change|set|update|make|rename|pick|choose|customi[sz]e)\b", low) and \
           not re.search(r"\b(train|enroll|enrol|teach|record|personali[sz]e|tune)\b", low):
            phrase = (m.group(1).strip().strip('."\'') if m and m.group(1) else "")
            return _mk("WAKE_SET", {"phrase": phrase, "_raw_user_text": raw}, 0.95,
                       matched_by="wake.set", entities={"phrase": phrase})
        if re.search(r"\b(enroll|enrol|personali[sz]e|tune|record)\b", low):
            return _mk("WAKE_ENROLL", {}, 0.95, matched_by="wake.enroll")
        if re.search(r"\b(train|build|retrain|rebuild|create)\b", low):
            return _mk("WAKE_TRAIN", {}, 0.95, matched_by="wake.train")
    if re.search(r"\b(train|learn|teach|profile|study|analyse|analyze)\b.*\b(my\s+)?voice\b", low) or \
       re.search(r"\b(my\s+)?voice\b.*\b(train|profile|baseline|tone|emotion)\b", low):
        if "wake" not in low:
            return _mk("TRAIN_VOICE", {}, 0.93, matched_by="voice.train_profile")

    # Voice library (persona tone is SET_COMMUNICATION_STYLE); CLEAR first, and "are you back to normal yet?" is chat.
    if re.search(r"\b(back to (normal|yourself)|be yourself|normal tone|drop the (tone|act|voice)"
                 r"|stop (that|the tone|acting)|reset your tone|clear (the )?tone)\b", low):
        _tone_status_q = (
            re.search(r"\b(?:are you|is it|have you)\b.*\bback to (?:normal|yourself)\b", low)
            or (
                re.search(r"\bback to (?:normal|yourself)\b", low)
                and ("?" in (raw or "") or re.search(r"\b(?:yet|or not)\b", low))
            )
        )
        if not _tone_status_q:
            return _mk("CLEAR_TONE", {}, 0.9, matched_by="tone.clear")
    # SET: a tone-setting verb addressed to ELI, followed by a phrase naming a real tone.
    for _tone_m in re.finditer(
            r"(?:^|[.,;:!?]\s*|\b(?:please|just|you|and|then|now|eli|always|also|you to|can you|could you|will you)\s+)"
            r"(?:be|sound|talk|speak|act|use|make it|keep it)\s+((?:[\w'-]+[ \t]*){1,5})", low):
        try:
            from eli.cognition.emotion_palette import resolve_tone as _rt
            _tone = _rt(_tone_m.group(1))
            if _tone and _tone != "neutral" and not _tone_is_negated(low, _tone):
                return _mk("SET_TONE", {"tone": _tone}, 0.9, matched_by="tone.set")
        except Exception:
            log.debug("tone.set resolve failed", exc_info=True)

    # CREATE / clone a voice from a recording, before the download/set routes.
    if re.search(r"\b(voice|clone)\b", low) and re.search(
            r"\b(creat|make|build|clone|generat|record)\w*\b", low) and (
            re.search(r"\.(wav|mp3|mp4|m4a|ogg|flac|aac|webm)\b", low)
            or re.search(r"\b(from|using|out of|with)\b.*\b(recording|audio|clip|sample|file|voice)\b", low)
            or re.search(r"\b(my|this|the)\s+(recording|audio|clip|sample|voice)\b", low)):
        # read with its quotes on: a quoted name with a space ("my clip.mp4") is one file only while they are there
        _args = {"query": raw, **_voice_clip_args(raw)}
        return _mk("CREATE_VOICE", _args, 0.9, matched_by="voice.create")

    # DESIGN_VOICE: a voice from a base + pitch/speed, after voice.create so a named audio file still clones.
    if (re.search(r"\b(design|make|create|build|set\s*up)\b", low)
            and re.search(r"\bvoice\b", low)
            and re.search(r"\b(?:called|named|name it)\s+[A-Za-z0-9_-]", raw, re.I)):
        _dm = re.search(r"\b(?:called|named|name it)\s+([A-Za-z0-9_ -]{1,40})", raw, re.I)
        _dargs = {"query": raw}
        if _dm:
            _dargs["name"] = _dm.group(1).strip().rstrip(",.")
        _p = re.search(r"\bpitch\s*([+-]?\d+(?:\.\d+)?)", low)
        _sp = re.search(r"\bspeed\s*(\d+(?:\.\d+)?)", low)
        if _p:
            _dargs["pitch"] = _p.group(1)
        if _sp:
            _dargs["speed"] = _sp.group(1)
        # plain-English shaping
        if re.search(r"\b(deep|low|lower)\b", low) and not _p:
            _dargs["pitch"] = -2.0
        if re.search(r"\b(high|higher|bright)\b", low) and not _p:
            _dargs["pitch"] = 2.0
        if re.search(r"\b(slow|slower)\b", low) and not _sp:
            _dargs["speed"] = 0.9
        if re.search(r"\b(fast|faster|quick)\b", low) and not _sp:
            _dargs["speed"] = 1.1
        return _mk("DESIGN_VOICE", _dargs, 0.9, matched_by="voice.design")

    if re.search(r"\bvoices?\b|\baccents?\b", low):
        _has_dl = bool(re.search(r"\b(download|install|fetch|add|grab)\b", low))
        # LIST: asking what's available, in the sentence that asks about voices.
        from eli.execution.routing.intents.self_report import _sentences_that_ask
        if (any(re.search(r"\bvoices?\b|\baccents?\b", asked) and re.search(r"\b(what|which|list|show|available)\b", asked)
                for asked in _sentences_that_ask(raw))
                and not _has_dl
                and not re.search(r"\b(use|switch|change|set|make)\b", low)):
            return _mk("LIST_VOICES", {}, 0.9, matched_by="voice.list")
        # DOWNLOAD — explicit fetch ("download a British voice", "get me a Scottish accent")
        if _has_dl or re.search(r"\bget\s+(?:me\s+)?(?:a|an|the|some)\b.*\b(voice|accent)\b", low):
            return _mk("DOWNLOAD_VOICE", {"query": raw}, 0.92, matched_by="voice.download")
        # SET only when it resolves to a real voice; "change your voice to sarcastic" falls to persona tone.
        if re.search(r"\b(use|switch|change|set|make)\b", low):
            try:
                from eli.runtime.voice_assets import resolve_voice_query
                if resolve_voice_query(raw).get("voice"):
                    return _mk("SET_VOICE", {"query": raw}, 0.9, matched_by="voice.set")
            except Exception:
                log.debug("voice.set resolve failed", exc_info=True)
        return ROUTE_NONE  # mentions "voice/accent" but no actionable verb → let CHAT handle

    # A bare install/download of a named catalogue voice, the verb first and the voice after it.
    _dl_ask = re.search(r"(?:^|[.!?]\s+)(?:(?:please|can\s+you|could\s+you)\s+)?(?:download|install|fetch|add|get)\b[^.!?]*",
                        low)
    if _dl_ask and not re.search(r"\bnews\b", low):
        try:
            from eli.runtime.voice_assets import resolve_voice_query
            _vr = resolve_voice_query(_dl_ask.group(0))
            if _vr.get("voice") and _vr.get("kind") in ("id", "name", "accent"):
                return _mk("DOWNLOAD_VOICE", {"query": raw}, 0.9, matched_by="voice.download.byid")
        except Exception:
            log.debug("voice.download.byid resolve failed", exc_info=True)

    # Gaze engine control, before RUNTIME_AUDIT so "gaze status" is not absorbed.
    if re.search(
        r"\b(gaze\s*(engine|tracker|tracking|system)?\s*(status|diagnostics?|check|health|info))\b"
        r"|\b(is\s+gaze\s+(running|active|on|enabled))\b"
        r"|\b(gaze\s+engine\s+status)\b",
        low,
    ):
        return _mk("GAZE_STATUS", {}, 0.95, matched_by="gaze.status.preempt")

    # Dwell-click: starts the gaze engine with look-and-hold clicking; checked before plain gaze-enable.
    if re.search(
        r"\b(enable|start|turn\s+on|activate|switch\s+on)\s+(the\s+)?"
        r"(dwell[\s-]?click(ing)?|gaze[\s-]?click(ing)?|eye[\s-]?click(ing)?|click(ing)?\s+by\s+(gaze|eye|looking))\b"
        r"|\b(dwell[\s-]?click(ing)?|gaze[\s-]?click(ing)?)\s+(on|enable)\b",
        low,
    ):
        return _mk("GAZE_ENABLE", {"dwell": True}, 0.97, matched_by="gaze.dwell.enable.preempt")

    if re.search(
        r"\b(enable|start|turn\s+on|activate|switch\s+on)\s+(the\s+)?(gaze|gaze\s+engine|gaze\s+track(er|ing))\b"
        r"|\bgaze\s+(engine\s+)?(on|enable|start|activate)\b",
        low,
    ):
        return _mk("GAZE_ENABLE", {}, 0.96, matched_by="gaze.enable.preempt")

    if re.search(
        r"\b(disable|stop|turn\s+off|deactivate|switch\s+off)\s+(the\s+)?(gaze|gaze\s+engine|gaze\s+track(er|ing))\b"
        r"|\bgaze\s+(engine\s+)?(off|disable|stop|deactivate)\b",
        low,
    ):
        return _mk("GAZE_DISABLE", {}, 0.96, matched_by="gaze.disable.preempt")

    if re.search(
        r"\b(calibrate\s+gaze|gaze\s+calibr|run\s+gaze\s+calibr|gaze\s+setup)"
        r"|\b(calibrate\s+(the\s+)?gaze\s+engine)",
        low,
    ):
        return _mk("GAZE_CALIBRATE", {}, 0.95, matched_by="gaze.calibrate.preempt")

    # Gaze-cursor click: explicit click commands always; "open it" / "click that" only when gaze tracking is on.
    if re.search(r"\bright[\s-]?click\b", low):
        return _mk("GAZE_CLICK", {"button": "right"}, 0.95, matched_by="gaze.click.right")
    return None
