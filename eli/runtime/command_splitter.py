"""A message read as what it tells ELI to do and what it only says.

Two jobs, one vocabulary (`COMMAND_VERBS`, the verbs a command starts with):

  * `split_commands`  one utterance chaining several commands, into its parts;
  * `read_message`    a message of several sentences, into the ones that are instructions
                      and the rest, which is talk. `instruction` is its test of form.

    "close steam and set an alarm for 7am"   → ["close steam", "set an alarm for 7am"]
    "open spotify then play vincent's tale"   → ["open spotify", "play vincent's tale"]

Guards against false splits:
  • must start with an imperative verb (so questions / statements aren't split);
  • every segment must also start with an imperative verb, so "play tom and jerry",
    "open the file and folder manager", "set the volume and brightness" stay whole;
  • no "?" (compound questions are handled by the engine's question splitter);
  • 2–5 segments.

Pure and deterministic: no model, no I/O.
"""
from __future__ import annotations

import logging
import re
from typing import Callable, List, Optional

log = logging.getLogger(__name__)

_CONJ_RX = re.compile(
    r"\s+(?:and then|and also|;|,\s*then\s+|\bthen\b|\band\b)\s+", re.I)

_FILE_ENGAGE_VERBS = re.compile(r"^\s*(?:summari[sz]e|analyse|analyze|read|look\s+at)\b", re.I)

_SPLIT_VERBS = (
    r"open|launch|start|play|pause|stop|close|quit|kill|set|get|fetch|show"
    r"|check|run|remind|turn|mute|unmute|screenshot|take|send|search|find|read"
    r"|generate|create|write|compose|build|schedule|update|download|enable|disable|email"
    r"|message|post|analyse|analyze|examine|review|make|give me|tell me to"
    r"|do|add|cancel|clear|compare|confirm|convert|decline|design|diagnose|diff|dictate"
    r"|execute|exit|explain|fix|focus|help|hide|import|list|listen"
    r"|maximise|maximize|minimise|minimize|next|previous|prepare|refresh"
    r"|remove|rename|repeat|resolve|restore|resume|say|shuffle|skip|speak"
    r"|summarise|summarize|switch|test|tile|train|transcribe"
    r"|click|press|type|copy|paste|scroll|move|select|record|toggle"
    r"|install|uninstall|connect|disconnect|increase|decrease|lower|raise|purge|prune|rebuild|reset|wipe|erase"
)
_IMP_START = re.compile(r"^\s*(" + _SPLIT_VERBS + r")\b", re.I)
_ALSO_STARTS = ("call|delete|describe|forget|give|improve|look|remember|repair|save|store|tell|volume|go to|navigate|browse|visit"
                "|work out|work it out|figure out|figure it out|calculate|compute|draft"
                "|keep it in mind|keep that in mind|keep this in mind|don't forget it|don't forget that|don't forget this"
                "|reply|respond|forward|attach|upload|submit|fill in|fill out|sign in|log in|put|dim|brighten")
_COMMAND_START = re.compile(r"^\s*(" + _SPLIT_VERBS + "|" + _ALSO_STARTS + r")\b(?!-\w)", re.I)
COMMAND_VERBS = tuple(sorted({v for v in (_SPLIT_VERBS + "|" + _ALSO_STARTS).split("|") if " " not in v}))

_INSIDE_A_PHRASE = r"\b(?:with|that|which|to|can|could|using|supporting|implementing|including)\s+(?:[\w-]+,\s*)*"
_ENDS_ON_A_LISTED_VERB = re.compile(_INSIDE_A_PHRASE + r"(?:" + _SPLIT_VERBS + "|" + _ALSO_STARTS + r")\s*$", re.I)
_ENDS_ON_A_LISTED_WORD = re.compile(_INSIDE_A_PHRASE + r"[\w-]+\s*$", re.I)
_LISTED_VERB_GOES_ON = re.compile(r"^\s*(?:" + _SPLIT_VERBS + "|" + _ALSO_STARTS + r")\s*(?:,|and\b)", re.I)


def _same_list(before: str, after: str) -> bool:
    return bool(_ENDS_ON_A_LISTED_VERB.search(before)
                or (_ENDS_ON_A_LISTED_WORD.search(before) and _LISTED_VERB_GOES_ON.match(after)))


def _trim_trailing_chatter(seg: str) -> str:
    """Drop a conversational sentence fused onto the end of a command segment, e.g.
    'play evil by orlo. haha no, you already told me about that' →
    'play evil by orlo'. Without this the trailing banter became part of the media
    title and was searched verbatim.

    Conservative on purpose: only cut at a '. ' / '! ' / '? ' boundary when the tail is
    ≥3 words and is NOT itself imperative ("also set an alarm" is) — so short titles with internal punctuation
    ('play mr. brightside') and any genuinely chained command survive untouched."""
    for mt in re.finditer(r"[.!?]\s+", seg):
        head = seg[:mt.start()].strip(" ,.")
        tail = seg[mt.end():].strip()
        if not head or _IMP_START.search(tail) or starts_instruction(tail):
            continue
        if len(tail.split()) >= 3:
            return head
    return seg


def _asks_a_lookup(part: str) -> str:
    """The action of a part that is a request of its own though no command verb starts it ("what's the weather in Cork"), or ""."""
    from eli.execution.routing.lookups import looked_up
    return str((looked_up(part) or {}).get("action") or "")


_A_BARE_SEARCH = re.compile(r"^(?:\w+\s+)?(?:do|run|make|try)\s+(?:an?|another)\s+(?:\w+\s+)?search$", re.I)  # what comes after says for what


def split_commands(text: str, *, max_parts: int = 5) -> Optional[List[str]]:
    """The commands and lookups a message chains, when it chains two or more of them and nothing else, else None."""
    t = (text or "").strip()
    if not t:
        return None
    parts, start = [], 0
    for brk in _CONJ_RX.finditer(t):
        if not _same_list(t[start:brk.start()], t[brk.end():]):
            parts.append(t[start:brk.start()])
            start = brk.end()
    parts = [p.strip(" ,.") for p in parts + [t[start:]] if p.strip(" ,.")]
    listed = [(p, re.split(r"\s*,\s*", p)) for p in parts]
    parts = [q for p, held in listed for q in (held if len(held) > 1 and all(map(_asks_a_lookup, held)) else [p])]
    parts = [p for n, p in enumerate(parts) if n + 1 == len(parts) or not _A_BARE_SEARCH.match(p)]
    if not (2 <= len(parts) <= max_parts):
        return None
    asks = [_asks_a_lookup(p) for p in parts]
    tells = [_IMP_START.search(_REQUEST.sub("", p, count=1) if any(asks) else p) for p in parts]
    if "?" in t and not any(asks) or not all(a or b for a, b in zip(asks, tells)) or all(asks) and len(set(asks)) == 1:
        return None  # "what is the weather and should I take a coat?" asks one thing
    if all(_FILE_ENGAGE_VERBS.search(p) for p in parts):
        return None
    return [_trim_trailing_chatter(p) for p in parts]


_LEAD = re.compile(
    r"^\s*(?:(?:and|but|so|then|also|now|ok|okay|alright|right(?![\s-]+click)|well|hey|hi|hello|yo|eli|please|pls|kindly|"
    r"just|quickly|buddy|bud|mate|man|dude|bro|pal|damn(?:\s+(?:straight|right|it))?|good|great|nice|cool|thanks|thank you|cheers|yes|yeah|yep|yup|sure|fine|"
    r"go on|go ahead|come on|no+(?!\s+(?:more|web\s+search)\b)|nope|nah|wait|hold on|hang on|actually|sorry|oops|oh|hmm+|um+|uh+)\b[\s,.!:;-]*"
    r"|(?:see|look|listen)\s*[,.!:;-]+\s*|if\s+you(?:'re|\s+are)\s+so\s+\w+[\s,]+)*",
    re.I)
_REQUEST = re.compile(
    r"^(?:(?:can|could|would|will|won'?t) ?(?:you|u)(?: (?:please|kindly|just|now|also|quickly))*"
    r"|i(?:'d| would) (?:like|love)(?: (?:you|for you))? to|i (?:want|need)(?: you)? to|(?:i |do you |you )?wanna"
    r"|you (?:can|could|may)(?: (?:now|just|also))?|go ahead and|let'?s|time to"
    r"|why (?:don'?t|not) (?:you|u|we)(?: just)?|how about (?:you|u|we)(?: just)?)\s+", re.I)
_ABOUT = re.compile(
    r"^(?:you|u|i|it|he|she|they|we|that|this|these|those|there|someone|something|nothing|everything|"
    r"you'?re|you'?ve|you'?d|i'?m|i'?ve|i'?d|it'?s|that'?s|there'?s|"
    r"why|what(?:'?s)?|who(?:'?s)?|whose|where(?:'?s)?|when|which|how(?:'?s)?|"
    r"did|didn'?t|haven'?t|has|hasn'?t|hadn'?t|was|wasn'?t|were|weren'?t|is|isn'?t|are|aren'?t|am|does|doesn'?t|"
    r"(?:do|have|had) (?:you|u|i|we|they|it|he|she|that|this))\b(?![.-]\w)", re.I)
_NAMES_A_THING = re.compile(r"^(?:the|an?|any|each|every|all|both|some|another|no|my|your|our|its|their|with|without)\b(?![.-]\w)", re.I)
_KEEPS_FROM = re.compile(r"^(?:do\s+not|don['’]?t|never)\s+(?!forget\b)", re.I)
_CLAUSE_END = re.compile(
    r"[,;]\s+|\s+[-–—]\s+|\s*/\s*(?=[a-z])"
    r"|\s+(?=(?:can|could|would|will) (?:you|u)\b|i(?:'d| would) like you to\b|i (?:want|need) you to\b|please\s+\w)")
_SENTENCE_END = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][)\]\"'’”]))[\s]+(?=[^\s])|\n+")
_ABBREVIATION = re.compile(r"\b(?:mr|mrs|ms|dr|st|vs|feat|ft|vol|pt|jr|sr|inc|ltd|e\.g|i\.e|etc|[a-z])\.$", re.I)
_NUMBER_SIGN = re.compile(r"\bno\.$", re.I)


def sentences(text: str) -> List[str]:
    """The sentences of a message, in order. A title's full stop is not an end."""
    out: List[str] = []
    for piece in _SENTENCE_END.split(str(text or "").strip()):
        piece = piece.strip()
        if not piece:
            continue
        if out and (_ABBREVIATION.search(out[-1]) or (_NUMBER_SIGN.search(out[-1]) and piece[:1].isdigit())):
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return [part for sentence in out for part in _at_the_turn(sentence)]


_NEXT_INSTRUCTION = re.compile(r"\s*[,;]\s*(?:and\s+(?:then\s+)?|then\s+)?|\s+(?:and\s+then|and|then)\s+", re.I)


_ASIDE = re.compile(r"say\s+(?:about\s+|around\s+|roughly\s+|maybe\s+)?\d", re.I)


def starts_instruction(text: str) -> bool:
    text = _LEAD.sub("", text, count=1)
    return not _ASIDE.match(text) and bool(_REQUEST.match(text) or _COMMAND_START.match(text))


def tells_nothing_to_do(text: str) -> bool:
    """Whether a piece of a task is no instruction by its first word: the name of a thing ("the traces"), something said of
    one ("which is too long"), or what not to do."""
    text = _LEAD.sub("", text, count=1)
    return not starts_instruction(text) and bool(_ABOUT.match(text) or _NAMES_A_THING.match(text)) or bool(_KEEPS_FROM.match(text))


def instructions_in(sentence: str, of_its_own: Callable[[str, str], bool] = lambda before, after: False) -> List[str]:
    """An instruction sentence as the instructions it chains: "open steam, set an alarm for 30
    minutes, and tell me the meaning of life" is three. A comma or "and" divides only where what
    follows starts an instruction, so "open firefox, chrome and steam" and "play tom and jerry"
    stay whole. `of_its_own(before, after)` is asked where no known verb starts what follows. A phrase in front ("from the
    logs in ~/kite, work it out and write it down") belongs to the first."""
    parts: List[str] = []
    start = 0
    front = len(sentence) - len(after_phrase_in_front(sentence) or sentence)
    for brk in _NEXT_INSTRUCTION.finditer(sentence):
        if brk.end() <= front:
            continue
        before, after = sentence[start:brk.start()], sentence[brk.end():]
        known = (bool(parts) or starts_instruction(before[front:] if front > start else before)) and starts_instruction(after)
        nxt = _NEXT_INSTRUCTION.search(after)
        if before and not _same_list(before, after) and (known or of_its_own(before, after[:nxt.start()] if nxt else after)):
            parts.append(sentence[start:brk.start()])
            start = brk.end()
    parts.append(sentence[start:])
    return [p.strip(" ,;") for p in parts if p.strip(" ,;")]


POINTS_BACK_ONLY = re.compile(r"^\s*(?P<verb>[a-z]+(?:['’]t)?(?:\s+[a-z]+)?)\s+(?:that|this|it)(?P<down>\s+down|\s+in\s+mind)?[\s.!]*$", re.I)


def _at_the_turn(sentence: str) -> List[str]:
    """A sentence about something that goes on to tell ELI what to do, as its two parts. "my sister's name is Anna,
    remember that" is two as well: what to remember, and the instruction that points back at it."""
    breaks = list(_CLAUSE_END.finditer(sentence))
    if breaks and POINTS_BACK_ONLY.match(_LEAD.sub("", sentence[breaks[-1].end():], count=1)):
        cut = breaks[-1].start() + (1 if sentence[breaks[-1].start()] in ",;" else 0)
        if sentence[:cut].strip(" ,;/") and not starts_instruction(sentence[:cut]):
            return [sentence[:cut].strip(" /"), sentence[breaks[-1].end():].strip()]
    if instruction(sentence):
        return [sentence]
    for brk in _CLAUSE_END.finditer(sentence):
        rest = _LEAD.sub("", sentence[brk.end():], count=1)
        if _REQUEST.match(rest) or _COMMAND_START.match(rest):
            cut = brk.start() + (1 if sentence[brk.start()] in ",;" else 0)
            return [sentence[:cut].strip(" /"), sentence[brk.end():].strip()]
    return [sentence]


def starts_with_command(text: str, *, after_lead: bool = False) -> bool:
    """Whether the text starts with a verb a command starts with (the one list). With
    `after_lead`, a greeting or courtesy in front of it is passed over first."""
    said = str(text or "")
    return bool(_COMMAND_START.match(_LEAD.sub("", said, count=1) if after_lead else said))


_PHRASE_IN_FRONT = re.compile(
    r"^(?:using|from|with|in|on|for|by|after|before|given|based\s+on|according\s+to|out\s+of)\s[^,;]*[,;]\s*", re.I)


def after_phrase_in_front(sentence: str) -> str:
    """What follows a phrase in front of a sentence that says what to use or where ("using ~/kite/gate.txt, write a
    notice" -> "write a notice"); "" when no such phrase stands in front. The phrase stays part of what is asked: a
    command read without it would lose where ("in my downloads, open report.pdf")."""
    said = _LEAD.sub("", str(sentence or "").strip(), count=1)
    found = _PHRASE_IN_FRONT.match(said)
    return said[found.end():].strip() if found else ""


def after_lead(text: str) -> str:
    """The text from its command on when only a lead stands in front of a command's verb: "okay, well
    play x by y" -> "play x by y", "um play x" -> "play x". Otherwise the text as it was: a lead's words
    open titles too ("hey lantern by orlo", "no harbour no light"), so they go only before a verb."""
    said = str(text or "").strip()
    rest = _LEAD.sub("", said, count=1).strip()
    return rest if rest != said and _COMMAND_START.match(rest) else said


_ASKS_ELI = re.compile(
    r"^(?:(?:can|could|would|will|won'?t) (?:you|u)\b|i(?:'d| would) (?:like|love) (?:you|for you) to\b"
    r"|i (?:want|need) you to\b|go ahead and\b|why (?:don'?t|not) (?:you|u)\b|how about (?:you|u)\b)", re.I)


def is_request(sentence: str) -> bool:
    """Whether the sentence asks ELI for something by its frame: "could you ...", "i'd like you to ..."."""
    return bool(_ASKS_ELI.match(_LEAD.sub("", str(sentence or "").strip(), count=1)))


_SAYS = re.compile(r"^(?:i|i'm|i've|i'll|we|we're|you|you're|he|she|they|they're|it|it's|that|that's|there|there's|"
                   r"this|don't|dont|do not)\b"
                   r"|^(?:your|my|our|his|her|their|its|the)\s+(?:[\w/'’-]+\s+){0,3}?"
                   r"(?:is|are|was|were|has|have|had|seems?|seemed|looks?|looked)\b", re.I)
_SAYS_WHAT_THEY_WANT = re.compile(
    r"^(?:i|we)\s+(?:want|need|wonder|would\s+like|'d\s+like)\b|^i'd\s+like\b|^you\s+tell\b"
    r"|^(?:i\s+am|i'?m|we\s+are|we'?re)\s+(?:looking\s+for|after|trying\s+to\s+(?:find|get|see))\b"
    r"|^i\s+(?:said|asked|meant)\b(?!\s+(?:i|i'm|we|you|you're|he|she|they|it|it's|that)\b)", re.I)


def says_rather_than_asks(text: str) -> bool:
    """A message that states something and asks for nothing: no question in it, no instruction, and
    every sentence opens on who or what it is about. A word in it is not a request for that thing."""
    said = str(text or "").strip()
    if not said or "?" in said:
        return False
    for sentence in sentences(said):
        rest = _LEAD.sub("", sentence, count=1)
        if instruction(sentence) or is_request(sentence) or _SAYS_WHAT_THEY_WANT.match(rest) or not _SAYS.match(rest):
            return False
    return True


_ASKING_LEAD = re.compile(r"^(?:what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|could|will|"
                          r"would|should|have|has)\b", re.I)


def without_statements(text: str) -> str:
    """The message without its sentences that only say something: what a report or a request is read from. "You were
    patchy, your memories/databases were a mess last spring haha" asks for no report on them, and got one,
    in place of the instruction later in the same message."""
    kept = []
    for sentence in sentences(text):
        rest = _LEAD.sub("", sentence, count=1)
        if ("?" in sentence or _ASKING_LEAD.match(rest) or is_request(sentence) or tells_by_form(sentence)
                or not _SAYS.match(rest)):
            kept.append(sentence)
    return " ".join(kept)


def instruction(sentence: str) -> str:
    """What a sentence tells ELI to do, without what stands in front of it:
    "ok, could you open spotify please" -> "open spotify please". "" when the sentence is not
    telling ELI to do anything: it is about something ("you did not open spotify", "it stopped")
    or asks about it ("did you open spotify?", "why is nothing playing?")."""
    said = str(sentence or "").strip()
    rest = _LEAD.sub("", said, count=1)
    framed = _REQUEST.match(rest)
    if framed:
        rest = _LEAD.sub("", rest[framed.end():], count=1)
    elif _ABOUT.match(rest) or _about_after_a_remark(rest):
        return ""
    return rest.strip() or said


def _about_after_a_remark(said: str) -> bool:
    """"half right, you did not play the album": a remark in front ("half right", "not quite", "close") and then
    what the sentence is about. A first clause that is a command or a request ("open spotify, you know the one")
    tells ELI something."""
    brk = _CLAUSE_END.search(said)
    if not brk or brk.start() == 0:
        return False
    first, then = said[:brk.start()], _LEAD.sub("", said[brk.end():], count=1)
    return (not (_COMMAND_START.match(first) or _REQUEST.match(first))
            and bool(_ABOUT.match(then)) and not _REQUEST.match(then))


def read_message(text: str, *, chains: bool = False) -> List[dict]:
    """The message sentence by sentence: [{"said": the part, "tells": the instruction in it or ""}].
    With `chains`, an instruction sentence also comes apart into the instructions it chains ("open
    steam, set an alarm for 30 minutes"); the router asks for that only when one command took the
    whole message. Which instructions are commands ELI has is the router's to say; this is only the
    form. A message of one sentence comes back as one entry."""
    parts = [part for s in sentences(text)
             for part in (instructions_in(s) if chains and instruction(s) else [s])]
    alone = len(parts) == 1
    return [{"said": p, "tells": "" if _asks_rather_than_tells(p) or not (alone or tells_by_form(p)) else instruction(p)}
            for p in parts]


def tells_by_form(sentence: str) -> bool:
    """Whether a sentence among others is an instruction by how it is made: it asks ELI ("could you
    ..."), starts with what to do ("open ..."), or is made of command words only ("volume down",
    or cut short, "vol up").
    A message of one sentence is read whole; beside other sentences, one that only is not about "you"
    or "it" was taken for an instruction, so "Note: the red box is not the blue one." before a
    question wrote a note, and a rule about switches and a lamp was sent to the smart home."""
    said = _LEAD.sub("", str(sentence or "").strip(), count=1)
    if _REQUEST.match(said) or _COMMAND_START.match(said) or _COMMAND_START.match(re.sub(r"^go\s+(?:and\s+)?", "", said, flags=re.I)):
        return True
    words = re.findall(r"[a-z]+", said.lower())
    vocab = _command_words()
    return bool(words) and all(w in vocab or len(w) > 2 and any(c.startswith(w) for c in vocab) for w in words)


_HOW_TO_REPLY = re.compile(r"^(?:reply|respond|answer)\s+(?:(?:only|just)\s+)?(?:with|in|using)\b(?!.*\bto\s+(?:[A-Z]|(?:him|her|them|my|the|that|this|every\w*)\b))")
_TOLD_LATER = frozenset(("to", "when", "whenever", "once", "if", "as"))


def asks_to_be_told(instruction_said: str) -> bool:
    """Whether an instruction asks ELI to tell the person something ("tell me a story", "tell us about the
    tides"): the reply is the answer. "tell me to stretch at five" and "tell me when it is done" ask for
    something later. "Reply with only the number" says how the answer is to be given; "reply with thanks to Dana" does not."""
    said = _LEAD.sub("", str(instruction_said or "").strip(), count=1)
    if _HOW_TO_REPLY.match(said[:1].lower() + said[1:]):
        return True
    words = re.findall(r"[a-z']+", said.lower())
    return len(words) >= 3 and words[0] == "tell" and words[1] in ("me", "us") and words[2] not in _TOLD_LATER


def _asks_rather_than_tells(sentence: str) -> bool:
    """A question that is not a request: "who is that by the way?" asks, and a rule matching its words
    is no instruction to carry out. "can you open it?" asks for an act; "play some jazz?" starts with it."""
    said = _LEAD.sub("", str(sentence or "").strip(), count=1)
    return (said.rstrip(" )\"'’”").endswith("?")
            and not (_REQUEST.match(said) or is_request(said) or starts_with_command(said)))


_I_MEANT = r"i\s+(?:\w+ly\s+)?(?:meant|said|asked\s+(?:about|for))\b[\s,:-]*"
_CORRECTION_LEAD = re.compile(
    r"^\s*(?:(?:no+|nope|nah|not\s+(?:that|this|it)(?:\s+one)?|wrong)\b[\s,.!:-]*"
    r"(?:(?:dude|man|mate|bro|buddy|bud|pal|eli|mister|sir)\b[\s,.!:-]*)?"
    rf"(?:{_I_MEANT})?"
    rf"|{_I_MEANT})", re.I)


def correction(text: str) -> str:
    """What a correction names, without its lead: "no dude, ORBIT and Northwind" -> "ORBIT and
    Northwind". "" when the message does not start as a correction."""
    said = str(text or "").strip()
    m = _CORRECTION_LEAD.match(said)
    return said[m.end():].strip(" .!,") if m and m.end() > 0 else ""


def without_correction_lead(text: str) -> str:
    """The message without a correction's lead, or as it was."""
    return correction(text) or str(text or "").strip()


COMPLETERS = ("up", "down", "on", "off", "in", "out", "back", "forward", "next", "previous", "louder", "quieter",
               "higher", "lower", "more", "less", "again", "all", "full", "half")


def _command_words() -> frozenset:
    """Every word ELI's commands are made of: the verbs above, the words of each capability's
    example phrases (eli/tools/registry/capabilities_doc.py), and the completers."""
    global _COMMAND_WORDS
    if _COMMAND_WORDS is None:
        words = set(COMMAND_VERBS) | set(COMPLETERS)
        try:
            from eli.tools.registry.capabilities_doc import _C
            for action, (_cat, _desc, phrases) in _C.items():
                if action != "CHAT":
                    for phrase in phrases:
                        words.update(re.findall(r"[a-z]+", phrase.lower()))
        except Exception:
            log.debug("capability phrases unavailable", exc_info=True)
        _COMMAND_WORDS = frozenset(w for w in words if len(w) >= 2)
    return _COMMAND_WORDS


_COMMAND_WORDS: Optional[frozenset] = None


def one_edit_apart(a: str, b: str) -> bool:
    """One letter added, dropped, changed, or two neighbours swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1
                                  and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def misspelt_commands(text: str, *, max_words: int = 4) -> List[tuple]:
    """For a short message with a word one letter away from a command word ("vol don"), each
    reading with that word corrected, as (reading, the corrected word): ("vol down", "down"). The
    router keeps a reading that is a command and does not carry the corrected word as what the
    command acts on ("my name is listed" is not "my name is listen"). Empty for longer messages and
    for words that are command words already. A word of the language's own grammar ("not", "now",
    "the": route_contracts._GRAMMAR) is a word as written and is never read as a misspelt command
    word: "yes, not no" became a note ("not" read as "note"). Nor is any other word of the language, unless two of
    its letters are swapped ("paly") or the message opens with no ordinary word ("vol don"): "plan the garden party" played it,
    "clone the repo" closed an app, "none are queued" was stored as a note and "love your persona mate" muted the sound."""
    from eli.execution.route_contracts import _GRAMMAR
    from eli.perception.reply_language import is_an_english_word
    words = str(text or "").split()
    if not words or len(words) > max_words:
        return []
    vocab, opening = _command_words(), words[0].lower().strip(".,!?")
    readings: List[str] = []
    for i, word in enumerate(words):
        low = word.lower().strip(".,!?")
        if len(low) < 3 or low in vocab or low in _GRAMMAR or not low.isalpha():
            continue
        near_ones = sorted(w for w in vocab if w[0] == low[0] and one_edit_apart(low, w))
        if near_ones and is_an_english_word(low) and (i == 0 or (opening not in vocab and is_an_english_word(opening))):
            near_ones = [w for w in near_ones if sorted(w) == sorted(low)]
        for near in near_ones:
            readings.append((" ".join(words[:i] + [near] + words[i + 1:]), near))
    return readings


def command_words_spelt(text: str) -> str:
    """The message with a slip put right in the verb an instruction starts with, and in the "and" before one: "opem spotify amd plllay
    lanterns" is "open spotify and play lanterns". Only what is near one command verb alone, and no word of the language unless two of
    its letters are swapped ("paly"); a name or a title stays as it was said."""
    from eli.perception.reply_language import is_an_english_word

    def meant(word: str) -> str:
        low = word.lower()
        if len(low) < 3 or not low.isalpha() or low in COMMAND_VERBS or low[-1] in "sdr" and low[:-1] in COMMAND_VERBS:   # "runs", "saved"
            return ""
        near = {re.sub(r"(.)\1{2,}", held, low) for held in (r"\1", r"\1\1")} & set(COMMAND_VERBS) or \
            {v for v in COMMAND_VERBS if v[0] == low[0] and one_edit_apart(low, v) and (sorted(v) == sorted(low) or not is_an_english_word(low))}
        return near.pop() if len(near) == 1 else ""

    words = list(re.finditer(r"[^\W\d_]+", text))
    first = next((w.start() for w in words if w.start() >= _LEAD.match(text).end()), -1)
    out, at, starts = [], 0, False
    for n, w in enumerate(words):
        low, after = w[0].lower(), words[n + 1][0] if n + 1 < len(words) else ""
        if w.start() == first or starts or re.search(r"[,;.!?\n]\s*$", text[:w.start()]):
            right = meant(w[0])
        else:
            right = "and" if low != "and" and one_edit_apart(low, "and") and not is_an_english_word(low) and (after.lower() in COMMAND_VERBS or meant(after)) else ""
        starts = right == "and" or low in ("and", "then", "also", "please", "pls")
        if right:
            out += [text[at:w.start()], right]
            at = w.end()
    return "".join(out) + text[at:]


def tells_eli_to_do(text: str) -> bool:
    """Whether any sentence of the message tells ELI to do something: "you are making things up.
    look it up!" complains and instructs; "why did that take so long?" only asks."""
    return any(part["tells"] and starts_with_command(part["tells"]) for part in read_message(text))


def holds_more_than_one(value: str) -> bool:
    """Whether a command's target (an app, site, file or search) reads as more than one sentence
    or instruction: the command took the rest of the message as its target, as "open steam, set
    an alarm for 30 minutes, and tell me the meaning of life" opening an app by that whole name,
    a search for "ORBIT and tell me what you can see", or "open spotify. thanks a lot mate"
    looking for an app called "spotify. thanks a lot"."""
    value = str(value or "")
    if len(sentences(value)) >= 2:
        return True
    return any(brk.start() > 0 and starts_instruction(value[brk.end():]) for brk in _NEXT_INSTRUCTION.finditer(value))


def up_to_the_next(value: str) -> str:
    """The value as far as a second instruction starts in it: "git log and tell me what changed" is `git log`. A ";"
    joins commands of the shell's own."""
    value = str(value or "")
    return value[:next((brk.start() for brk in _NEXT_INSTRUCTION.finditer(value)
                        if brk.start() > 0 and ";" not in brk.group() and starts_instruction(value[brk.end():])), None)]


__all__ = ["split_commands", "sentences", "instruction", "read_message", "tells_by_form", "tells_eli_to_do", "holds_more_than_one", "up_to_the_next",
           "asks_to_be_told",
           "correction", "without_correction_lead", "misspelt_commands",
           "starts_with_command", "after_lead", "is_request", "COMMAND_VERBS"]
