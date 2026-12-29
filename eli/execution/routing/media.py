"""What is said to whatever plays music and video: play something somewhere, pause, stop, skip, go back, shuffle, repeat, move along in
it, and what is on now. The player is taken off the sentence wherever it stands; what is left is the command and what it is done to."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from eli.execution.routing._helpers import _mk
from eli.execution.routing.command_parser import (SAID_FOR, _FILLER, _MEDIA_NOUNS, _NOT_AN_OBJECT, _NOT_IN_A_NAME, _instruction, _starts_a_command, duration_seconds,
                                                  what_was_played)

_THING = r"(?:song|track|music|tune|album|band|artist|movie|film|show|episode|series|video|podcast)"
_ASKS = (r"(?:(?:do\s+you\s+know|can\s+you|could\s+you|tell\s+me|show\s+me|look\s+at|check)\b[^?.!\n]*?\s)")
_WHAT_IS_ON = re.compile(
    rf"(?:^|[,;]\s*|{_ASKS})\W*(?:"
    r"what(?:'?s|\s+is|\s+are\s+you)\s+(?:currently\s+)?playing\b(?!\s+(?:at|up|out)\b|[^?.!]*\b(?:tonight|tomorrow|tv|telly|cinema|weekend)\b)"
    rf"|(?:what|which)\s+{_THING}\s+(?:is|am)\s+(?:this|that|it|playing|on|i\s+(?:hearing|playing|watching|listening\s+to))\b"
    rf"|what(?:'?s|\s+is)\s+(?:this|that)\s+{_THING}(?:\s+(?:called|playing|now))*\s*(?:[?.!]|$)"
    rf"|who(?:'?s|\s+is)\s+(?:this|that)(?:\s+{_THING})?\s+by\s*(?:[?.!]|$)|who\s+(?:sings|made|plays)\s+(?:this|that)(?:\s+{_THING})?\s*(?:[?.!]|$)"
    r"|is\s+(?:anything|something|any\s+music)\s+playing\b"
    r"|what\s+am\s+i\s+(?:currently\s+)?(?:watching|playing|listening(?:\s+to)?)\b(?!\s+at\b)"
    r"|now\s+playing\s*(?:[?.!]|$))"
    rf"|(?:^|[\s,;]){_ASKS}what\s+i(?:'?m|\s+am)\s+(?:currently\s+)?(?:watching|playing|listening(?:\s+to)?)\b", re.I)

_HAVE_IT = re.compile(r"^(?:make|get|tell|ask|force|have|let)\s+(?P<who>\S+(?:\s+\S+)?)\s+(?:to\s+)?(?P<do>(?:play|pause|stop|resume|skip|shuffle|repeat|go|mute|unmute)\b.*)$", re.I)
_BUTTON = re.compile(r"^(?:click|tap|press|hit)\s+(?:on\s+)?(?:the\s+)?(?P<does>[a-z]+)(?:\s+button)?(?=\s|$)", re.I)
_PLACED = re.compile(r"(?:^|[\s,]+)(?P<how>on|in|at|from|using|with|via|through)\s+", re.I)
_OF_A_PLAYER = re.compile(r"\s+(?:app|player|tab|window|page|(?P<web>website|site|web))$|(?P<com>\.com|\s+com)$", re.I)
_IN_PASSING = re.compile(r"\s+(?:for\s+(?:a|one|me\s+a)\s+(?:second|sec|moment|minute|min|bit|while)|while|because|so\s+(?:that\s+)?i)\b.*$", re.I)
_OFF_OR_ON = re.compile(r"^(?P<verb>turn|switch|shut|put)\s+(?P<obj>\S.*?)\s+(?:back\s+)?(?P<way>off|on)$", re.I)


def _forms(*said: str) -> str:
    return "(?:" + "|".join(sorted((re.escape(s).replace(r"\ ", r"\s+") for s in said), key=len, reverse=True)) + ")"


_PLAY = _forms(*SAID_FOR["play"])
_CONTROLS: Tuple[Tuple[str, str, "re.Pattern", bool], ...] = tuple(
    (action, command, re.compile(rf"^{verb}(?:\s+(?P<obj>\S.*))?$", re.I), names_it) for action, command, verb, names_it in (
        ("PAUSE_MEDIA", "pause", _forms(*SAID_FOR["pause"]), False),
        ("STOP_MEDIA", "stop", _forms("stop", "stop playing"), False),
        ("STOP_MEDIA", "stop", _forms("end", "kill", "cut", "turn off", "switch off", "shut off"), True),
        ("NEXT_MEDIA", "next", _forms(*SAID_FOR["next"], "play the next", "play next", "skip to next"), False),
        ("NEXT_MEDIA", "next", _forms("change"), True),
        ("PREVIOUS_MEDIA", "previous", _forms(*SAID_FOR["previous"], "play the previous", "prev"), False),
        ("PLAY_MEDIA", "play", _forms("resume", "unpause", "continue playing", "keep playing", "carry on playing", "start playing"), False),
        ("PLAY_MEDIA", "play", _forms("play", "start", "turn on", "switch on", "put on", "continue"), True),
    ))
_WHOLE = frozenset(("pause", "stop", "stop playing", "next", "skip", "previous", "prev", "resume", "unpause", "continue playing",
                    "keep playing", "carry on playing", "start playing", "play next"))
_NOT_TOLD = re.compile(r"^\W*(?:let'?s|time\s+to|you\s+(?:can|could|may))\b", re.I)
_EVERY = frozenset(("all", "any", "everything", "whole", "entire", "some", "of", "back", "paused", "session", "from", "here"))
_THAT_PLAYS = re.compile(r"\b(?:stream|lesson|lecture|class|webinar|audiobook|radio|station|clip|trailer|recording|player|tab|"
                         + "|".join(_MEDIA_NOUNS) + r")$", re.I)
_SHUFFLE = re.compile(r"^(?:(?:(?:turn|switch|put|set)\s+)?(?:(?P<before>on|off)\s+)?(?:the\s+)?shuffle(?:\s+mode)?(?:\s+(?P<after>on|off))?"
                      r"(?:\s+(?P<obj>\S.*))?|(?P<stop>stop\s+shuffling)(?:\s+.*)?)$", re.I)
_REPEAT = re.compile(r"^(?:(?:(?:turn|switch|put|set)\s+)?(?:(?P<before>on|off)\s+)?(?:the\s+)?(?:repeat|loop)(?:\s+mode)?(?:\s+(?P<after>on|off))?"
                     r"(?:\s+(?P<obj>\S.*))?|(?:play|put)\s+(?P<it>\S.*)\s+on\s+(?:repeat|loop)|(?P<stop>stop\s+(?:repeating|looping))(?:\s+.*)?)$", re.I)
_ALONG = re.compile(r"^(?:(?P<on>(?:fast|skip|jump|go|move)\s+(?:forwards?|ahead)|forward)|(?:rewind|(?:skip|jump|go|move)\s+back(?:wards?)?))"
                    r"\s+(?:by\s+)?(?P<far>.+)$", re.I)
_SKIP_AD = re.compile(r"^(?:skip|bypass)\s+(?:(?:the|this|that|these|those)\s+)?(?:youtube\s+)?(?:ads?|adverts?|advertisements?)$", re.I)
_MUTE = re.compile(r"^(?P<un>un)?mute$", re.I)

_PUT_ON = re.compile(r"^(?:put|stick|throw)\s+on\b", re.I)
_SOUNDS_PLAYED = re.compile(r"\b(?:by|season|" + "|".join(f"{n}s?" for n in _MEDIA_NOUNS) + r")\b", re.I)
_UNFINISHED = re.compile(r"^(?:the|some|a|an|my)$|\s(?:by|on|from|with)$", re.I)
_OF_NOTHING = frozenset(("something", "anything", "whatever", "something else", "anything else"))
_LED_IN = re.compile(r"^(?:(?:me|us)\s+)?(?:(?:some|any)\s+)?", re.I)
_NOT_TO_BE_PLAYED = re.compile(
    r"^(?:it|that|this)\s+(?!again\b|back\b|now\b)\S|^(?:along|dead|fair|nice|safe|dumb|ball|host|truant|hard\s+to\s+get|catch(?:\s+up)?)$"
    r"|^(?:the\s+)?(?:devil'?s\s+advocate|(?:role|part)\s+of)\b|^(?:the\s+)?(?:first|second|third|fourth|fifth|other)(?:\s+one)?$|^number\s+\d+$"
    r"|\b(?:through|over|via|on|to)\s+(?:[\w'-]+\s+)*(?:speakers?|headphones?|headset|earbuds|earphones|soundbar|bluetooth)$|^(?:is|was|has|should|will)\s|^(?:a|the|this|that|another|one|some|with)?\s*(?:\w+\s+)?"
    r"(?:news|headlines|briefing|games?|rounds?|match|chess|hangman|charades|tic[\s-]tac[\s-]toe|twenty\s+questions|20\s+questions)\b", re.I)
_KIND = re.compile(r"^(?:the\s+|an?\s+|some\s+)?(?P<kind>album|track|song|artist|episode|film|movie|genre)\b"
                   r"|\b(?P<similar>similar\s+to|(?:songs?|music|tracks?|stuff)\s+like)\b", re.I)
_KINDS = {"song": "track", "movie": "film"}


def media_kind(query: str) -> Optional[str]:
    """The kind of thing a query asks for (track, album, artist, episode, film, genre, similar), or None."""
    m = _KIND.search(str(query or ""))
    if not m:
        return None
    return "similar" if m.group("similar") else _KINDS.get(m.group("kind").lower(), m.group("kind").lower())


def clean_query(query: str) -> str:
    """What to look for, as a player's search takes it: the case and the punctuation inside a name kept, what only separates words gone."""
    said = re.sub(r"[\"“”]+|(?:[;!?,]+|\.{2,}|…)(?=\s|$)", " ", str(query or ""))
    return re.sub(r"\s+", " ", said).strip(" .,!?:;")


def _player(where: str, how: str = "") -> Tuple[str, bool]:
    """(the player or site a phrase names, whether its website was asked for); ("", False) when it names none. `how` is the word
    in front: only after one of those is a name that is also a word ("max", "prime") a player, and an unknown name a site."""
    from eli.execution.media_runtime import also_a_word, player_named
    name = re.sub(r"^(?:the|my)\s+", "", str(where or "").strip(" .,!?:;"), flags=re.I)
    end = _OF_A_PLAYER.search(name)
    web = bool(end and (end.group("web") or end.group("com")))
    named = player_named(name) or (player_named(name[:end.start()]) if end else "")
    if named:
        if not how and also_a_word(name):
            return "", False
        return ("youtube website" if web and named == "youtube" else named), web
    if not how or not name:
        return "", False
    from eli.execution.portable_intent_contract import site_named
    if site_named(name) and ("." in name or how == "on"):
        return name.lower(), False
    from eli.perception.reply_language import is_an_english_word
    if how == "on" and re.fullmatch(r"[a-z][a-z0-9]+", name, re.I) and not is_an_english_word(name.lower()):
        return name.lower(), False
    return "", False


def _without_the_player(said: str) -> Tuple[str, str, bool, bool]:
    """(the sentence without the player it names, the player, its website asked for, said with "on", "in" …)."""
    for m in reversed(list(_PLACED.finditer(said))):
        named, web = _player(said[m.end():], m.group("how").lower())
        if named:
            rest = said[:m.start()].strip(" ,")
            if named == "browser" and rest:
                inner, player, _web, placed = _without_the_player(rest)
                if player:
                    return inner, "youtube website" if player == "youtube" else player, True, placed
            return rest, named, web, True
    first = re.match(rf"^(?P<how>on\s+)?(?P<name>\S+(?:\s+\S+)?)\s+(?P<rest>(?:{_PLAY}|pause|stop|resume|next|skip|previous|prev|back)\b.*)$", said, re.I)
    if first:
        named, web = _player(first.group("name"), "on" if first.group("how") else "")
        if named:
            return first.group("rest"), named, web, bool(first.group("how"))
    words = said.split()
    if len(words) > 1 and re.fullmatch(rf"{_PLAY}|pause|stop|resume|mute|unmute", words[0], re.I):
        named, web = _player(" ".join(words[1:]), "to")
        if named:
            return words[0], named, web, False
        named, web = _player(words[1])
        if named and words[0].lower() == "play":
            return " ".join((words[0], *words[2:])), named, web, False
    for n in (2, 1):
        named, web = _player(" ".join(words[-n:])) if len(words) > n else ("", False)
        if named:
            return " ".join(words[:-n]).strip(" ,"), named, web, False
    return said, "", False, False


def _about_what_plays(obj: str) -> Optional[bool]:
    """Whether an object is what is playing: True when it names music or a video, False when it only points ("it", "this one"), None when it
    is something else ("the server")."""
    words = [w for w in obj.lower().split() if w not in _FILLER and w not in _EVERY]
    if any(re.sub(r"s$", "", w) not in _MEDIA_NOUNS and w not in _MEDIA_NOUNS for w in words):
        return None
    return bool(words)


_A_THING_THEY_HAVE = re.compile(r"^(?:the|my|this|that|our|your|a|an)\s+", re.I)


_IN_A_TITLE = frozenset(("the", "in", "on", "to", "for", "with", "from", "about", "into", "and", "or", "who", "how", "what", "when", "where", "this", "that"))


def _named_to_a_player(name: str, command: str, players: Optional[list] = None) -> str:
    """What is named to be paused or resumed, or "". A word that is none of the language and one letter out from a word of
    what an open player holds is that word ("srtange" for "strange"). A name no title has is still a name: a site may show
    another title, and only Linux lists its players here, so a pause is tried and says itself when nothing plays. A resume in
    ordinary words needs something paused ("resume dune"), or it may be the user's own work. "the server" and "the meeting"
    are not names of what plays."""
    from eli.integrations.media.cross_platform import query_matches_track
    from eli.integrations.mpris.playerctl_backend import list_player_infos
    from eli.perception.reply_language import is_an_english_word, is_an_ordinary_word
    from eli.runtime.command_splitter import one_edit_apart
    players = list_player_infos() if players is None else players
    for held in players:
        artist, title = str(held.get("artist") or ""), str(held.get("title") or "")
        there = re.findall(r"\w+", f"{artist} {title}".lower())
        said = " ".join(w if w.lower() in there or is_an_english_word(w.lower()) else
                        next((t for t in there if len(t) > 3 and one_edit_apart(w.lower(), t)), w) for w in name.split())
        if query_matches_track(said, artist, title):
            return said
    words = re.findall(r"[a-z']+", name.lower())
    named = not _NOT_AN_OBJECT.match(name) and not set(words) & (_NOT_IN_A_NAME - _IN_A_TITLE) and words[:1] not in (["and"], ["or"]) and not (
        _A_THING_THEY_HAVE.match(name) and all(is_an_ordinary_word(w) for w in words))
    if command == "stop":   # "stop golden hour" while something else plays is not told to the player
        return ""
    if named and command != "pause" and all(is_an_english_word(w) for w in words):
        named = any(str(p.get("status")) == "paused" for p in players)
    return name if named else ""


def _control(told: str, player: str, placed: bool, raw: str) -> Optional[Dict[str, Any]]:
    """The route for a sentence that does something to what plays."""
    turned = _OFF_OR_ON.match(told)
    if turned:
        told = f"{turned.group('verb')} {turned.group('way')} {turned.group('obj')}"

    def go(action: str, command: str, by: str, **args: Any) -> Dict[str, Any]:
        if player and (placed or action == "MEDIA_CONTROL"):
            action, args = "MEDIA_CONTROL", {"command": command, "target": player, "type": "app", **args}
        elif player:
            args["target"] = player
        elif action == "MEDIA_CONTROL":
            args = {"command": command, **args}
        return _mk(action, args, 0.95, matched_by=f"parser.{by}", entities={"command": command, **({"target": player} if player else {})})

    if _SKIP_AD.match(told):
        return _mk("SKIP_YOUTUBE_AD", {}, 0.95, matched_by="parser.skip_ad")
    if player and _MUTE.match(told) and not re.search(r"\b(?:tv|television)\b", raw, re.I):
        return go("MEDIA_CONTROL", told.lower(), "mute_player")
    along = _ALONG.match(told)
    seconds = duration_seconds(along.group("far")) if along else None
    if seconds:
        return go("MEDIA_CONTROL", "seek", "seek", seconds=seconds if along.group("on") else -seconds)
    m = _SHUFFLE.match(told)
    if m and (not m.group("obj") or _about_what_plays(m.group("obj")) is not None):
        state = "off" if m.group("stop") else (m.group("before") or m.group("after") or ("on" if m.group("obj") else "")).lower()
        return go("SHUFFLE_MEDIA", "shuffle", "shuffle", **({"state": state} if state else {}))
    m = _REPEAT.match(told)
    it = (m.group("obj") or m.group("it") or "") if m else ""
    if m and (not it or _about_what_plays(it) is not None):
        off = m.group("stop") or "off" in (str(m.group("before")).lower(), str(m.group("after")).lower())
        whole = re.search(r"\b(?:playlist|album|all|everything)\b", it, re.I)
        state = "off" if off else "playlist" if whole else "track" if it or m.group("before") or m.group("after") else ""
        return go("REPEAT_MEDIA", "repeat", "repeat", **({"state": state} if state else {}))
    for action, command, pattern, names_it in _CONTROLS:
        m = pattern.match(told)
        if not m:
            continue
        obj = _IN_PASSING.sub("", f" {m.group('obj') or ''}").strip()
        if not obj:
            verb = " ".join(_IN_PASSING.sub("", told).lower().split())
            if player and not (command == "stop" and names_it) or verb in _WHOLE and not _NOT_TOLD.match(raw):
                return go(action, command, command)
            continue
        about = _about_what_plays(obj)
        if command == "play" and names_it and placed:
            continue
        if about or (about is False and not names_it):
            return go(action, command, command)
        by_title = not names_it and not player and command in ("pause", "play", "stop")
        held = _named_to_a_player(obj, command) if by_title else ""
        if held or by_title and _THAT_PLAYS.search(obj) and (command != "stop" or not re.search(r"\brecording$", obj, re.I)):   # "stop the recording" may be ELI's own
            what = re.sub(r"^(?:the|my|this|that)\s+", "", held or obj, flags=re.I).lower()
            return _mk("MEDIA_CONTROL", {"command": command, "target": what, "type": "dynamic"}, 0.9, matched_by=f"parser.{command}_named",
                       entities={"target": what, "command": command})
    return None


def _play(told: str, player: str, web: bool) -> Optional[Dict[str, Any]]:
    """The route for something named to be played."""
    m = re.match(rf"^{_PLAY}(?:\s+(?P<what>\S.*))?$", told, re.I)
    if not m:
        return None
    what = m.group("what") or ""
    if not player and (not what or _UNFINISHED.search(what)):
        return _mk("NOOP", {"message": "Incomplete command: tell me what to play and the artist name or service."}, 0.95,
                   matched_by="parser.play_unfinished") if told.lower().startswith("play") else None
    way = re.search(r"\s+on\s+(shuffle|repeat|loop)$", what, re.I)
    if way:
        first = f"play {what[:way.start()]}" + (f" on {player}" if player else "")
        then = "shuffle on" if way.group(1).lower() == "shuffle" else "repeat on"
        return _mk("MULTI_COMMAND", {"commands": [first, then], "raw": told}, 0.93, matched_by="parser.play_on_shuffle")
    query = clean_query(_LED_IN.sub("", what))
    if _PUT_ON.match(told) and not (player or re.match(r"(?:some|any)\s", what, re.I) or _SOUNDS_PLAYED.search(query)):
        return None
    if re.fullmatch(r"again|(?:it|that|this|(?:the|that|this)\s+(?:same\s+)?(?:one|song|track|video|album|playlist))(?:\s+(?:again|back|now))*", query, re.I):
        query = what_was_played("it")
    elif query.lower() in _OF_NOTHING or (query and _about_what_plays(query) and "." not in player):
        query = ""
    elif not player and " by " not in f" {query} " and _NOT_TO_BE_PLAYED.search(query) or re.search(r"\bby\s+ear$", query, re.I):
        return None
    if not player and re.search(r"\S\s+by\s+\S", query, re.I):
        player = "spotify"
    kind = media_kind(query)
    args = {**({"query": query} if query else {}), **({"target": player} if player else {}), **({"browser": True} if web else {}),
            **({"kind": kind} if kind else {})}
    return _mk("PLAY_MEDIA", args, 0.95, matched_by="parser.play", entities={k: args[k] for k in ("query", "target") if k in args})


_NOT_A_TITLE = re.compile(
    r"^(?:search|find|look|show|get|tell|what|how|why|when|where|which|who|is|are|was|were|will|can|could|should|would|do|does|did|"
    r"start|stop|open|close|pause|explain|describe|define|read|list|audit|check|scan|review|analy[sz]e|then|so|but|and|"
    r"playing|played|a\s+(?:book|novel|poem|painting|photo|picture|play|quote|film|movie)\b|(?:the\s+)?(?:book|novel|poem|painting)\b)"
    r"|\b(?:will|would|could|should|can|please|did|does|done|been|got|get|go|run|come|take|give|send|also|then|just|not|never|no|yes|ok|okay|now|"
    r"is|are|was|were|be|am|keeps?|keep)\b(?!\s+by\b)|\w(?:ed|ten|tten)$|^(?:held|left|made|sent|built|kept|led|run|read|sold|told|taught|caught|"
    r"bought|brought|won|lost|found|shot|drawn|sung|known|shown|given|taken|driven)$|[:;—]", re.I)
_NOT_AN_ARTIST = re.compile(
    r"^(?:the\s+)?(?:way|time|end|start|now|then|far|default|chance|accident|mistake|hand|heart|ear|email|phone|post|car|bus|"
    r"name|type|kind|size|date|day|week|month|year|colou?r|number|numbers|order|category|topic|author|artist|album)\b"
    r"|^(?:me|you|him|her|it|us|them|that|this|these|those|my|your|his|its|our|their|\w+(?:self|selves))\b"
    r"|^(?:today|tonight|tomorrow|noon|midnight|(?:mon|tues|wednes|thurs|fri|satur|sun)day|next\s+\w+|\d+(?:[:.]\d+)?\s*(?:am|pm|o'?clock|px|pixels?|%|percent|points?|steps?)?$)"
    r"|,", re.I)


def _title_by_an_artist(raw: str) -> str:
    """The query when a message is only "<title> by <artist>" ("bohemian rhapsody by queen"), or "". A sentence with "by" in it is none:
    one that tells ELI something ("sort these by type"), says what something was done by ("held by the call"), or where it is."""
    from eli.perception.reply_language import is_an_english_word
    from eli.runtime.command_splitter import after_lead, sentences
    said = clean_query(after_lead(raw))
    m = re.fullmatch(r"(?P<title>\S.*?)\s+by\s+(?P<artist>\S.*)", said, re.I)
    if not m or "?" in raw or len(sentences(raw)) > 1:
        return ""
    last = re.fullmatch(r"(?P<title>\S.*)\s+by\s+(?P<artist>\S.*)", said, re.I)
    title, artist = last.group("title"), last.group("artist")
    a_thing = re.match(r"^(?:the|a|an)\s+(?P<noun>[a-z]+)\b", artist, re.I)
    if (len(said.split()) < 4 or _NOT_A_TITLE.search(title) or _NOT_AN_ARTIST.search(artist) or _starts_a_command(title)
            or (a_thing and is_an_english_word(a_thing.group("noun").lower()))
            or re.search(r"\s(?:that|which|who|by|from|on|without|was|were|is|are|has|have|had)\s", f" {artist} ", re.I)):
        return ""
    return said


def media_said(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message to or about what plays music and video, or None."""
    from eli.runtime.command_splitter import sentences, without_correction_lead
    raw = str(text or "").strip()
    if any(_WHAT_IS_ON.search(s) for s in sentences(raw)):
        return _mk("NOW_PLAYING", {}, 0.95, matched_by="parser.now_playing", meta_extra={"spoken_as_remark": True})
    if len(sentences(raw)) != 1:
        return None
    told = " ".join((_instruction(raw) or _instruction(without_correction_lead(raw))).split()).strip(" .,!?")
    if not told:
        return None
    has = _HAVE_IT.match(told)
    if has and (its := _player(re.sub(r"\s+to$", "", has.group("who"), flags=re.I), "to"))[0]:
        told = f"{has.group('do')} on {its[0]}"
    rest, player, web, placed = _without_the_player(re.sub(r"^(change\s.+)\s+next$", r"\1", told, flags=re.I))
    pressed = _BUTTON.match(rest)
    if pressed:
        if not placed:
            return None
        rest = pressed.group("does") + rest[pressed.end():]
    found = _control(rest, player, placed, raw) or (None if re.match(r"\W*let'?s\s+play\s+again\b", raw, re.I) else _play(rest, player, web))
    if found or player:
        return found
    query = _title_by_an_artist(raw)
    return _mk("PLAY_MEDIA", {"query": query, "target": "spotify"}, 0.9, matched_by="parser.title_by_artist",
               entities={"query": query, "target": "spotify"}) if query else None
