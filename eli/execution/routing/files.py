"""What is said to a file, a folder or a document: read it, list it, summarise it, find it, make one, mend it, convert it, write one about
something. What a sentence names is found once (`_named`): a path, a file name, a folder everyone has, or the one just spoken of. What kind of
thing it is says which action reads it, so a table is not opened as text, nor a picture, nor a folder."""
from __future__ import annotations

import os
import re
import shlex
from typing import Any, Dict, List, Optional, Tuple

from eli.execution.portable_intent_contract import _FILE_EXTENSIONS
from eli.execution.routing._helpers import _mk
from eli.system.named_files import folders_by_place
from eli.execution.routing.command_parser import missing_place

_PDF, _TABLE = (".pdf",), (".csv", ".tsv")
_IMAGE = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".tif")

_ATTACHED = re.compile(r"\[\s*Attached\s+(?:image|file)\s*:[^\]]*?\bpath\s*:\s*(?P<path>[^\]]+?)\s*\]", re.I)
_PATH_START = re.compile(r"(?<![\w/~.§])(?:~/|~(?=\s|$)|\.{1,2}/|[A-Za-z]:[\\/]|/(?=\w))")
_AN_EXTENSION = rf"\.(?:{'|'.join(sorted(_FILE_EXTENSIONS, key=len, reverse=True))})"
_TO_AN_EXTENSION = re.compile(rf"[^\n\"'<>,;|*?]*?{_AN_EXTENSION}(?![\w/]|\.\w)", re.I)
_A_NAME = re.compile(rf"[\"“'‘](?P<quoted>[^\"”'’\n]{{1,120}}{_AN_EXTENSION})[\"”'’]|(?<![\w@/\\.~§-])(?P<bare>\w[\w()&+-]*(?:\.[\w-]+)*{_AN_EXTENSION})(?![\w/]|\.\w)", re.I)
_NOT_OF_A_NAME = r"(?!(?:called|named|titled|and|with|containing|to|as|in|into|inside|is|was|that|then|for|from|or|of|on|at)\s)"
_A_SPACED_NAME = re.compile(rf"(?P<led>\b(?:called|named|titled|file|document|spreadsheet)\s+)(?P<name>{_NOT_OF_A_NAME}\w[\w()&+'-]*(?:\s{_NOT_OF_A_NAME}[\w()&+'-]+){{1,5}}{_AN_EXTENSION})(?![\w/]|\.\w)", re.I)
_GOES_ON = re.compile(r"\s(?:called|named|and|with|containing|to|as|in|into|is|was|that|then|for|from)\s|(?:\S+\s+){6}", re.I)
_MARK = re.compile(r"§(\d+)§")


def attached_path(text: str) -> Optional[str]:
    """The path in the marker the window puts in a message for a file handed over with it."""
    held = _ATTACHED.search(str(text or ""))
    return (held.group("path").strip() or None) if held else None


def _a_path_at(line: str, at: int) -> str:
    """The path that starts at `at`: the longest stretch that is there, as names hold spaces and brackets; else up to the end of a file name; else one word."""
    words = line[at:].split(" ")
    for n in range(len(words), 0, -1):
        tried = " ".join(words[:n]).rstrip(" ,;:!?")
        for name in dict.fromkeys((tried, tried.rstrip("]})>\"'`.,;"))):
            if name and os.path.exists(os.path.expanduser(name)):
                return name
    named = _TO_AN_EXTENSION.match(line, at)
    if named and not _PATH_START.search(line, at + 1, named.end()) and not _GOES_ON.search(named.group(0)):
        return named.group(0)
    return missing_place(line, at).rstrip(" ,;:!?.)]}\"'`>")


def _named(text: str) -> Tuple[str, List[str]]:
    """The text with each path and file name in it replaced by §n§, and those names as they were said."""
    names: List[str] = []

    def _mark(name: str) -> str:
        names.append(name)
        return f"§{len(names) - 1}§"

    text = _ATTACHED.sub(lambda m: _mark(m.group("path").strip()), str(text or ""))
    for start, end, path in reversed(folders_by_place(text)):
        text = f"{text[:start]}{_mark(path)}{text[end:]}"
    lines = []
    for line in text.split("\n"):
        out, at = "", 0
        while (start := _PATH_START.search(line, at)):
            path = _a_path_at(line, start.start())
            quoted = line[start.start() - 1:start.start()] in ('"', "'", "`", "“", "‘")
            out += line[at:start.start() - quoted] + _mark(path)
            at = start.start() + len(path) + (1 if quoted and line[start.start() + len(path):][:1] in ('"', "'", "`", "”", "’") else 0)
        lines.append(out + line[at:])
    text = _A_SPACED_NAME.sub(lambda m: m.group("led") + _mark(m.group("name")), "\n".join(lines))  # "a file called harbour plans.txt"
    return _A_NAME.sub(lambda m: _mark(m.group("quoted") or m.group("bare")), text), names


def own_file(phrase: str) -> Optional[str]:
    """The real path of one of ELI's own files said by name ("your settings file", "persona.auto.txt")."""
    from eli.core.paths import persona_auto_path, persona_path
    from eli.core.runtime_settings import _settings_file
    from eli.tools.registry.capability_updater import current_manifest_path
    said = " ".join(re.sub(r"[._-]+", " ", str(phrase or "").lower()).split())
    for name, where in ((r"persona auto(?: txt)?|auto persona|persona overlay", persona_auto_path), (r"persona(?: txt| file)", persona_path),
                        (r"settings (?:file|json)", _settings_file), (r"capability manifest(?: json)?", current_manifest_path)):
        if re.fullmatch(rf"(?:(?:your|the|eli'?s|my|own|active)\s+)*(?:{name})(?:\s+file)?", said):
            return str(where())
    return None


_LOOK = (r"(?:summari[sz]e|sum\s+up|analy[sz]e|evaluate|assess|digest|study|process|parse|index|describe|check|review|learn|go\s+(?:through|over)|(?:have\s+a\s+(?:quick\s+|good\s+)?)?look\s+(?:at|through|over|into)|"
         r"give\s+me\s+(?:a|the)\s+(?:quick\s+|short\s+|brief\s+)?(?:summary|overview|gist|breakdown)\s+of|(?:write|make|do)\s+(?:me\s+)?(?:a|an)\s+(?:\w+\s+)?(?:summary|report|analysis|overview)\s+(?:of|on|about))")
_READ = r"(?:read(?:\s+(?:me|us|out|through))*|show(?:\s+(?:me|us))?|display|print\s+out|cat|see|get\s+me|let\s+me\s+see)"
_LIST = r"(?:list|ls|show(?:\s+(?:me|us))?|display|print|give\s+me|tell\s+me|read(?:\s+out)?|see)"
_IS_IT = (r"(?:(?:the|a|an|my|our|this|that|these|those|each|every|all|of|both|following|attached|whole|entire|full|actual|own|your|its|csv|pdfs?|text|word|"
          r"files?|folders?|director(?:y|ies)|documents?|docs?|spreadsheets?|tables?|images?|photos?|pictures?|screenshots?|papers?|scripts?|code|contents?|at|in|inside|"
          r"called|named|located|from|path)\s+)*")
_A_WORD_OF_THE_NAME = (r"(?:(?!(?:how|to|why|what|when|where|who|if|that|this|about|can|could|should|is|are|was|with|without|and|or|for|by|than|like|as|from|me|on|not|"
                       r"diff|difference|changes?|words?|lines?|bugs?|errors?)\b)[\w'’()&+-]+\s+){0,3}?")
_THINGS = rf"(?P<things>{_IS_IT}(?P<extra>{_A_WORD_OF_THE_NAME})§\d+§(?:(?:\s*,\s*(?:and\s+)?|\s*\n\s*|\s+and\s+(?:also\s+)?|\s+){_IS_IT}§\d+§)*)"
_LOOKS = re.compile(rf"^{_LOOK}(?:[,\s]+(?:and\s+)?{_LOOK})*[,:\s]+{_THINGS}", re.I)
_READS = re.compile(rf"^{_READ}[:\s]+{_THINGS}", re.I)
_AND_THEN = re.compile(r"^[\s,;.]*(?:and\s+then|and|then)\s+(?:also\s+)?(?P<more>\S.*)$", re.I | re.S)
_OF_THEM = re.compile(r"\b(?:them|they|both|each|the\s+two|these|those)\b", re.I)
_TO_BE_ANSWERED = re.compile(r"^(?:explain|summari[sz]e|sum\s+up|describe|check|see\s+(?:if|whether)|(?:tell|show|give|remind)\s+(?:me|us)\s+"
                             r"(?!(?:what(?:'?s|\s+is)?\s+(?:in\s+(?:it|there)|it\s+says|there)|it|what\s+it\s+says)[\s.?!]*$))", re.I)
_LS = re.compile(r"^(?:ls|dir)\s+§(?P<at>\d+)§[\s.!]*$", re.I)
_WHATS_IN = re.compile(r"^(?:(?:tell|show|give)\s+(?:me|us)\s+)?(?:what(?:'?s|\s+is|\s+are)?|which)\s+(?:(?:the\s+)?(?:files?|documents?|folders?|things?|stuff)\s+)?"
                       r"(?:(?:is|are|do\s+(?:i|we|you)\s+have|have\s+(?:i|we)\s+got|did\s+i\s+(?:put|save))\s+)?(?:there\s+)?(?:in|inside|on(?=\s+(?:(?:the|my|our)\s+)?desktop\b))\s+(?P<of>.+?)[\s.?!]*$", re.I)
_WHAT_IT_SAYS = re.compile(rf"^(?:(?:tell|show)\s+me\s+)?what\s+(?:does\s+)?{_THINGS}\s+(?:says?|contains?|holds?|has\s+in\s+it|have\s+in\s+it)(?P<about>\s+about\s+.+?)?[\s.?!]*$", re.I)
_ABOUT = re.compile(r"\s+(?:about|on|regarding)\s", re.I)
_CONTENTS = re.compile(rf"^(?:{_LIST}\s+)(?:out\s+)?(?:the\s+)?(?:contents?|text)\s+(?:of|in|inside)\s+(?P<of>.+?)[\s.?!]*$", re.I)
_LISTS = re.compile(rf"^{_LIST}\s+(?:(?:all|every|each|out|the|my|of)\s+)*(?:files?|folders?|contents?|documents?|everything|directory|dir)\s+(?:(?:is|are)\s+)?"
                    r"(?:in|inside|of|under|within|from|at|on(?=\s+(?:(?:the|my|our)\s+)?desktop\b))\s+(?P<of>.+?)[\s.?!]*$", re.I)
_LISTS_IT = re.compile(rf"^{_LIST}\s+(?P<of>.+?)[\s.?!]*$", re.I)
_READS_MINE = re.compile(rf"^(?:{_LIST}|{_LOOK}|open)\s+(?P<of>.+?)[\s.?!]*$", re.I)
_UP_TO_DATE = re.compile(r"^is\s+(?P<of>.+?)\s+(?:still\s+)?up[\s-]?to[\s-]?date\b", re.I)
_HERE = re.compile(r"^(?:the\s+|this\s+|my\s+|your\s+)?(?:(?:current|working|present)\s+(?:folder|directory|dir|files?)|project(?:\s+files?)?|folder\s+we'?re\s+in|director(?:y|ies)|files?\s+here|here)$", re.I)

_MY_PLACE = re.compile(r"^(?:(?:all\s+)?(?:of\s+)?my\s+(?:files|(?:home|downloads?|documents|desktop|pictures|videos|music)(?:\s+(?:folder|directory))?)|the\s+\w+\s+(?:folder|directory)|files)$", re.I)

_DOCUMENTS = r"(?:pdf'?s?|documents?|docs?|files?|papers?|folders?|director(?:y|ies)|spreadsheets?|attachments?)"
_ASKS_TO_READ = re.compile(rf"^(?:(?:please|can\s+you|could\s+you|eli)[,\s]+)*(?:{_LOOK}|{_READ})\b", re.I)
_POINTED = re.compile(rf"^(?P<verb>{_LOOK}|{_READ}|do)(?:[,\s]+(?:and\s+)?{_LOOK})*\s+(?P<it>(?:(?:the|this|that|these|those|my|our|all|every|each|both|of|other|rest|\d+|"
                      rf"remaining|last|latest|same|bloody|damn|fucking|new|pdf)\s+)+(?:others?|rest|{_DOCUMENTS})|it|them|this|that|these|those|both)(?P<rest>\b.*)$", re.I | re.S)
_A_FOLDER_POINTED = re.compile(r"\b(?:that|this|the|same)\s+(?:same\s+)?(?:folder|directory)\b", re.I)
_WHAT_IT_HOLDS = re.compile(rf"^{_LOOK}\s+what(?:'?s|\s+is)?\s+(?:in\s+)?(?P<of>(?:that|this|the)\s+(?:folder|directory|file|document))(?:\s+(?:contains|holds|says|has))?[\s.?!]*$", re.I)
_REMAINING = re.compile(r"\b(?:remaining|the\s+rest|the\s+others?|other\s+\d*\s*(?:pdf|file|folder|document|paper))", re.I)
_WORDS_GIVEN = re.compile(rf"^(?:{_LOOK}|{_READ})\s+(?:this|these|the\s+following)\b[^:\n]{{0,40}}[:\n]\s*\S", re.I)
_WHAT_WAS_SAID = re.compile(rf"^(?:{_LOOK}|{_READ})\s+(?:(?:my|your|the|that|our)\s+(?:(?:last|previous|latest)\s+)*(?:reply|message|response|answer|comment)|"
                            r"what\s+i\s+(?:just\s+)?(?:said|wrote|asked)|the\s+(?:last\s+)?thing\s+i\s+(?:just\s+)?said)[\s.!?]*$", re.I)
_A_SCREENSHOT = re.compile(rf"^(?:{_LOOK}|{_READ}|open)\s+(?:(?:the|my|your|that|this)\s+)*(?:(?:latest|last|recent|newest|most)\s+)*screenshot\b", re.I)

_EACH_ON_ITS_OWN = re.compile(rf"\b(?:each|every|per[\s-]?file|individual(?:ly)?|one[\s-]by[\s-]one)\b(?=.*\b(?:{_DOCUMENTS}|summar\w+))|\bsummar\w+\s+(?:for\s+|of\s+)?(?:each|every|all)\b", re.I)
_INTO_A_DOCUMENT = re.compile(r"\b(?:put|save|export|turn|compile|write)\s+(?:it|them|that|those|these|the\s+\w+|all\s+\w+)(?:\s+\w+)?\s+(?:in|into|to|as)\s+(?:an?\s+)?(?:\w+\s+)?(?:document|docx|doc|word|markdown|md)\b"
                              r"|^(?:(?:as|in|an?|make|it|them|to|please|the)\s+)*(?:docx|word\s+doc(?:ument)?|markdown)(?:\s+(?:file|format|please))*[\s.!]*$", re.I)

_KIND_OF_FILE = r"(?:(?:new|empty|blank|text|plain|markdown|python|simple|small|short|csv|json|word|log)\s+)*"
_MAKES = re.compile(rf"^(?:(?:create|make|write|save|generate|start|add)\s+(?:me\s+)?(?:(?:a|an|the|another)\s+)?{_KIND_OF_FILE}(?:file|document)\b(?!s)|(?P<over>overwrite|replace)\s+(?:the\s+)?(?:file\s+)?(?=§)|"
                    r"(?P<over_file>overwrite|replace)\s+(?:the\s+)?file\b)(?P<rest>.*)$", re.I | re.S)
_WRITES_WORDS = re.compile(r"^(?:write|put|save)\s+[\"“'‘](?P<words>[^\"”]+)[\"”'’]\s+(?:to|in|into|as)\s+(?:a\s+|the\s+)?(?:new\s+)?(?:file\s+)?(?:called\s+|named\s+)?§(?P<at>\d+)§[\s.!]*$", re.I | re.S)
_ITS_WORDS = re.compile(r"(?:\bcontaining|\bthat\s+says|\bsaying|\bwith)(?:(?:\s+(?:the|a|just|only|these|this|following))*\s+(?:text|contents?|words?|line)\b)?\s*:?\s+(?P<words>.+?)(?:\s+(?:in|inside)\s+it)?"
                        r"(?:,?\s*(?:\bthen\b|\band\s+(?:then\s+)?read\b).*)?$", re.I | re.S)
_TO_BE_WRITTEN = re.compile(r"^(?:an?|some|your|the)\s+(?:[\w-]+\s+){0,3}(?:poem|story|joke|list|summary|essay|letter|haiku|limerick|recipe|plan|description|explanation|review|report|"
                            r"script|program|song|outline|overview|table|schedule|speech)\b", re.I)

_MAKES_A_FOLDER = re.compile(r"^(?:(?:create|make|add|start|set\s+up)\s+(?:me\s+)?(?:(?:a|an|the|another)\s+)?(?:(?:new|empty)\s+)*(?:folder|directory|dir)\b(?!\s+(?:structure|tree|layout|system)\b)|new\s+(?:folder|directory)\b|mkdir\b(?:\s+-p\b)?)(?P<rest>.*)$", re.I)
_WHERE_IT_GOES = re.compile(r"\s*\b(?:in|inside|under|on|at|within)\s+(?P<place>(?P<said>(?:my|the|a)\s+)?[\w ]+?|§\d+§)(?=\s+(?:called|named)\b|[\s.!]*$)", re.I)

_AND_ANOTHER = re.compile(r"(?:\band|,)\s+(?:a|an|another|one|two|three|some)\s+(?:[\w-]+\s+){0,2}?(?:files?|folders?|director(?:y|ies)|documents?|notes?)\b", re.I)

_BUGS = r"(?:(?:(?:the|any|all|some|every|its|my|this|that)\s+)*(?:bugs?|errors?|issues?|problems?|typos?|mistakes?|crash(?:es)?)\s+(?:in|with|of|from)\s+)?"
_FIX = r"(?:fix|debug|repair|correct|patch|mend)"
_FIXES = re.compile(rf"^{_FIX}\s+(?P<thing>{_BUGS}{_IS_IT}§(?P<at>\d+)§|(?:it|this|that)(?:\s+(?:file|script|program|code))?(?=\s+(?:so|to)\s))", re.I)
_WORD = re.compile(r"[^\W\d_]")

_FORMATS = r"(?P<format>pdf|docx?|word|html?|markdown|md|txt|plain\s+text|tex|latex|lualatex|odt|rtf|epub)"
_CONVERTS = tuple(re.compile(rf"^{said}(?:\s+(?:file|document|doc|format))?(?:\s+please)?[\s.!?]*$", re.I) for said in (
    rf"(?:convert|turn|export|change|save|make)\s+(?P<source>.+?)\s+(?:in)?to\s+(?:an?\s+)?{_FORMATS}", rf"(?:export|convert|save)\s+(?P<source>.+?)\s+as\s+(?:an?\s+)?{_FORMATS}",
    rf"(?:make|create)\s+(?:me\s+)?(?:an?\s+)?{_FORMATS}(?:\s+version)?\s+(?:of|from|out\s+of)\s+(?P<source>.+?)", rf"(?:export|convert)(?P<source>)\s+(?:to|as)\s+(?:an?\s+)?{_FORMATS}",
    rf"(?:run|compile|build)\s+(?P<source>.+?)\s+(?:with|using)\s+{_FORMATS}",
    rf"(?:make|turn)\s+(?P<source>it|this|that)\s+(?:into\s+)?(?:an?\s+)?{_FORMATS}"))

_WRITTEN = r"(?P<kind>report|guide|tutorial|essay|article|blog\s*post|document|doc|manual|handbook|specification|spec|proposal|white\s*paper|brief)"
_WRITES = re.compile(rf"^(?:(?:write|create|generate|draft|make|produce|prepare|raise|compose|compile|put\s+together)\s+(?:me\s+|us\s+)?)(?:(?:a|an|another|the)\s+)?(?:(?!(?:about|on|for)\b)[\w-]+\s+){{0,3}}?{_WRITTEN}(?:\s+for\s+[^.?!]+?(?=\s+(?:about|on)\s))?"
                     r"\s+(?:about|on|for|regarding|concerning|covering|explaining|describing|with|to|of)\s+(?P<topic>.+?)[\s.!?]*$", re.I | re.S)

_I_NEED = re.compile(r"^(?:(?:hey|hi|ok|eli|so|now)[,\s]+)*i(?:'d|\s+would)?\s+(?:need|want|like)\s+(?=an?\s)", re.I)

_SIZE = re.compile(r"^(?:how\s+(?:big|large)\s+(?:is|are)|(?:what(?:'?s|\s+is)\s+the\s+)?(?:disk\s+usage|size)\s+(?:of|for)|how\s+much\s+(?:disk\s+)?(?:space|room)\s+(?:does|do|is|are))\s+(?P<of>.+?)"
                   r"(?:\s+(?:take(?:s|n)?(?:\s+up)?|us(?:e|es|ing)|taking(?:\s+up)?))?[\s.?!]*$", re.I)
_ROOM_LEFT = re.compile(r"^(?:(?:show\s+me\s+|check\s+)?(?:the\s+|my\s+)?(?:disk|storage)\s+(?:usage|space)|how\s+much\s+(?:(?:free|disk|storage)\s+)*(?:space|storage|room)\s+(?:do\s+(?:i|we)\s+have|is\s+(?:there|left|free))"
                        r"(?:\s+(?:left|free|on\s+.+?))*)[\s.?!]*$", re.I)
_FINDS = re.compile(rf"^(?:(?:find|locate|look\s+for|search\s+for)\s+(?:me\s+)?|where(?:'?s|\s+is|\s+did\s+(?:i|you)\s+(?:put|save|leave))\s+){_IS_IT}{_A_WORD_OF_THE_NAME}§(?P<at>\d+)§(?:\s+(?:in|on|under|inside)\s+(?P<of>.+?))?[\s.?!]*$", re.I)
_TRANSCRIBES = re.compile(r"^(?:transcribe|(?:get|make|give\s+me|write)\s+(?:me\s+)?(?:a|the)\s+transcript\s+(?:of|for|from))(?:\s+(?P<of>.+?))?[\s.!?]*$", re.I)


_ITS_NAME = re.compile(r"^((?:(?!(?:it|that|this|them)\b)\w+\s+){1,3})(?:it|that|this)(?:\s+(?:file|document))?(?=\s|$)", re.I)


def _last_place() -> str:
    """The file or folder this conversation last named, kept for the conversation: another person's "that folder" is another folder."""
    from eli.kernel.request_context import conversation_value
    return str(conversation_value("last_used_path") or "")


def _keep_place(path: str) -> None:
    from eli.kernel.request_context import keep_for_conversation
    if os.path.exists(path):
        keep_for_conversation("last_used_path", path)


def _whole(name: str) -> str:
    """A path in full; a bare file name as it was said, for the action to find (system/named_files)."""
    from eli.utils.platform_compat import known_user_dir
    if _PATH_START.match(name) or "/" in name or "\\" in name:
        first, _, rest = name.replace("\\", "/").partition("/")
        start = known_user_dir(re.sub(r"^(?:my|the)\s+", "", first.lower())) if rest and first not in ("", "~", ".", "..") else ""
        return os.path.abspath(os.path.expanduser(os.path.join(start, rest) if start else name))
    return own_file(name) or name


def _folder(said: str, names: List[str]) -> Optional[str]:
    """The folder a phrase names: a path, one everyone has ("my downloads"), the one ELI works in, or the one just spoken of; "" when it
    points at one and there is none to mean; None when it names no folder."""
    from eli.execution.routing.command_parser import folder_named, place_referred_to
    said = re.sub(r"\s+(?:folder|directory|dir)$", "", said.strip(" .,!?")) if not _HERE.match(said.strip(" .,!?")) else said.strip(" .,!?")
    marked = re.match(rf"^{_IS_IT}§(\d+)§", said, re.I)
    if marked:
        return _whole(names[int(marked.group(1))])
    if _HERE.match(said):
        return "."
    if not said.startswith(("~", "/", ".")) and "/" in said and os.path.isabs(within := _whole(said)):
        return within
    pointed = place_referred_to(said) if not re.match(r"^(?:that|this|the)$", said, re.I) else place_referred_to(f"{said} folder")
    return pointed if pointed is not None else folder_named(said)


def _holds_only_pdfs(path: str) -> bool:
    try:
        inside = [n for n in os.listdir(path) if not n.startswith(".") and os.path.isfile(os.path.join(path, n))]
    except OSError:
        return False
    return bool(inside) and all(n.lower().endswith(_PDF) for n in inside)


def _holds_a_pdf(path: str) -> bool:
    return path.lower().endswith(_PDF) if os.path.isfile(path) else any(n.lower().endswith(_PDF) for _, _, inside in os.walk(path) for n in inside)


def _looked_at(paths: List[str], text: str, *, pdfs: bool = False, asks: str = "", by: str = "parser.look_at_file", then: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """The action that reads and sums up a thing, by what kind of thing it is. `asks`: what the sentence wants to know of a picture;
    `then`: another command told beside several things."""
    path = paths[0]
    _keep_place(paths[-1])
    if len(paths) > 1:
        if then:
            return _mk("MULTI_COMMAND", {"commands": [*(f"summarise {p}" for p in paths), *then], "raw": text}, 0.92, matched_by=by)
        if all(p.lower().endswith(_PDF) for p in paths):
            return _mk("ANALYZE_PDF", {"path": path, "paths": paths, "instruction": text}, 0.95, matched_by=by, entities={"paths": paths})
        if all(os.path.exists(p) and _holds_a_pdf(p) for p in paths):
            return _mk("ANALYZE_PDF_FOLDER", {"folders": paths, "recursive": True, "instruction": text}, 0.95, matched_by=by)
        return _mk("MULTI_COMMAND", {"commands": [f"summarise {p}" for p in paths], "raw": text}, 0.92, matched_by=by)
    low, about = path.lower(), {"path": path}
    if low.endswith(_PDF):
        return _mk("ANALYZE_PDF", {"path": path, "paths": [path], "instruction": text}, 0.95, matched_by=by, entities=about)
    if low.endswith(_TABLE):
        return _mk("ANALYZE_CSV", {"path": path}, 0.95, matched_by=by, entities=about)
    if low.endswith(_IMAGE):
        return _mk("ANALYZE_IMAGE", {"path": path, **({"prompt": text} if len(asks.split()) > 2 else {})}, 0.95, matched_by=by, entities=about)
    if os.path.isdir(path) and (pdfs or _holds_only_pdfs(path)):
        return _mk("ANALYZE_PDF_FOLDER", {"folder": path, "recursive": True, "instruction": text}, 0.92, matched_by=by, entities={"folder": path})
    return _mk("SUMMARIZE_FILE", {"path": path, "instruction": text}, 0.92, matched_by=by, entities=about)


def _read_out(paths: List[str], text: str, *, by: str = "parser.read_file", said: str = "", then: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """The action that shows what a thing holds: the names in a folder, what is in a picture, the text of anything else. `said`: the
    words, when some before a bare file name may be part of it ("read orbit notes.txt")."""
    path = paths[0]
    _keep_place(paths[-1])
    if len(paths) > 1:
        return _mk("MULTI_COMMAND", {"commands": [*(f"read {p}" for p in paths), *then], "raw": text}, 0.92, matched_by=by)
    if path.lower().endswith(_IMAGE):
        return _looked_at(paths, text, by=by)
    a_file = os.path.isfile(path) or not os.path.isdir(path) and bool(re.search(r"\.[A-Za-z][A-Za-z0-9]{0,7}$", path))
    return _mk("READ_FILE", {"path": path, **({"said": said} if said and "/" not in path else {})}, 0.93, matched_by=by, entities={"path": path}) if a_file else \
        _mk("LIST_DIR", {"path": path}, 0.93, matched_by=by, entities={"path": path})


def _the_work_in_hand(it: str, text: str) -> Optional[Dict[str, Any]]:
    """"Them", "the 3 remaining folders": the files or folders of the job in hand, when there are any. The rest of a job that
    finished has nothing to run, so that is talked through."""
    from eli.runtime.background_tasks import work_targets
    remaining = bool(_REMAINING.search(it))
    targets = [t for t in work_targets(unfinished_only=remaining) if os.path.exists(os.path.expanduser(str(t)))]
    if targets:
        return _mk("ANALYZE_PDF_FOLDER", {"folders": targets, "recursive": True, "instruction": text, "_force_background": True}, 0.9,
                   matched_by="parser.work_in_hand")
    return _mk("CHAT", {"message": text}, 0.85, matched_by="parser.nothing_remaining") if remaining and work_targets() else None


def _pointed_at(told: str, text: str) -> Optional[Dict[str, Any]]:
    """What is asked of a thing pointed at: "read this folder", "analyse the pdfs in that directory", "summarise it"."""
    from eli.execution.routing.command_parser import place_referred_to
    from eli.perception.os_controller import latest_screenshot
    holds = _WHAT_IT_HOLDS.match(told)
    asked = holds or _POINTED.match(told)
    if not asked or _MARK.search(told):
        return None
    it = holds.group("of") if holds else asked.group("it")
    rest = "" if holds else asked.group("rest")
    verb = "" if holds else asked.group("verb").lower()
    pdfs = bool(re.search(r"\bpdf", told, re.I))
    if verb == "do" and not pdfs or re.match(r"(?:show|see|get|let|display|describe|check)", verb) and not re.search(_DOCUMENTS, it, re.I):
        return None
    if rest.strip(" .!?,") and not re.match(r"[\s,]*(?:for\s+(?:me|us)|please|now|again|then|as\s+a\s+background\s+(?:task|job)|in\s+(?:the\s+)?background|in\s+detail|and\s+(?:tell|let|give|explain|say)\b|(?:in|from|of)\s+(?:that|this|the|there)\b|there\b|:)",
                                             rest, re.I):
        return None
    inside = _A_FOLDER_POINTED.search(rest)
    if not re.search(r"\bfiles?\b.*\b(?:remaining|rest)|\bremaining|\bthe\s+(?:rest|others?)", it, re.I):
        place = place_referred_to(inside.group(0) if inside else it) or (_last_place() if inside or re.search(r"\b(?:that|this|the)\s+(?:folder|directory)\b|\bthose\b|\bthere\b", it + rest, re.I) else "")
        if place and os.path.exists(place):
            if verb in ("read", "show", "display") and os.path.isfile(place):
                return _read_out([place], text)
            return _looked_at([place], text, pdfs=pdfs, by="parser.look_at_that")
    if re.search(r"\bscreenshot\b", text, re.I) and (shot := latest_screenshot()):
        return _looked_at([shot], text, by="parser.look_at_that")
    work = _the_work_in_hand(it, text)
    if work is not None:
        return work
    if pdfs:
        several = re.search(r"\bpdfs\b|\b(?:folder|directory)\b", told, re.I)
        return _mk("ANALYZE_PDF_FOLDER" if several else "ANALYZE_PDF", {**({} if several else {"path": ""}), "instruction": text}, 0.85, matched_by="parser.which_pdf")
    if len(text.split()) > 2 * len(told.split()):
        return None  # the rest of the message may say which: the model reads it
    return _mk("CHAT", {"message": text}, 0.6, matched_by="parser.which_file")


def _made(told: str, text: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """A file to make, with its place and its words, or a folder."""
    given = _WRITES_WORDS.match(told)
    if given:
        return _mk("CREATE_FILE", {"path": names[int(given.group("at"))], "content": given.group("words")}, 0.96, matched_by="parser.create_file")
    folder = _MAKES_A_FOLDER.match(told)
    if folder:
        rest = folder.group("rest")
        if _AND_ANOTHER.search(rest):  # "a folder called blue boat and a file called tide tables.txt": two things to make
            return _mk("EXECUTE_GOAL", {"goal": text}, 0.92, matched_by="parser.make_several")
        at = _WHERE_IT_GOES.search(rest)
        while at and not (at.group("said") or _MARK.fullmatch(at.group("place"))) and not _folder(at.group("place"), names):
            at = _WHERE_IT_GOES.search(rest, at.start("place"))  # "a folder called made in japan": no folder of that name
        place = _folder(at.group("place"), names) if at else None
        name = re.sub(r"^\s*(?:called|named|:)\s+", "", (rest[:at.start()] + rest[at.end():]) if place else rest).strip(" .!\"'“”")
        name = re.sub(r"^(?:called|named)\s+", "", name, flags=re.I)
        if re.match(r"(?:for|to|of|with|that|where|please|structure)\b", name, re.I) or not name and at and _MARK.fullmatch(at.group("place")) is None and not place:
            name, place = "", place
        said = _MARK.sub(lambda m: names[int(m.group(1))], name)
        if place and not said and _MARK.fullmatch(at.group("place")):   # "at ~/boats/blue boat": that is the folder
            place, said = os.path.split(place)
        if said and not (_PATH_START.match(said) or place):
            place = os.path.expanduser("~")
        whole = os.path.join(place, said) if place and said and not _PATH_START.match(said) else os.path.expanduser(said) if said else ""
        return _mk("CREATE_FOLDER", {"name": whole}, 0.95, matched_by="parser.create_folder", entities={"name": whole})
    made = _MAKES.match(told)
    if not made:
        return None
    rest = made.group("rest")
    marks = list(_MARK.finditer(rest))
    words = _ITS_WORDS.search(rest[marks[0].end():]) if marks else None
    is_file = [m for m in marks if re.search(rf"{_AN_EXTENSION}$", names[int(m.group(1))], re.I)]
    if not marks:
        return None if rest.strip(" .!?") and not re.match(r"\s*(?:for\s+me|please)[\s.!?]*$", rest, re.I) or not re.match(r"(?:create|make|start|add)\b", told, re.I) else \
            _mk("CREATE_FILE", {}, 0.9, matched_by="parser.create_file")
    if not is_file or re.match(r"\s+as\s", rest, re.I) or (not words and re.match(r"(?:save)\b", told, re.I)):
        return None
    name = names[int(is_file[0].group(1))]
    if "/" not in name and "\\" not in name:
        other = next((names[int(m.group(1))] for m in marks if m is not is_file[0] and _PATH_START.match(names[int(m.group(1))])), None)
        at = re.search(r"\b(?:in|inside|into|under|on)\s+(?P<place>(?:(?:my|the)\s+)?[\w -]+?)(?=\s+(?:called|named|with|containing|that)\b|[\s.!]*$)", rest, re.I)
        place = _whole(other) if other else _folder(at.group("place"), names) if at else None
        name = os.path.join(place, name) if place else name
    content = _MARK.sub(lambda m: names[int(m.group(1))], words.group("words")).strip() if words else ""
    if _TO_BE_WRITTEN.match(content):  # "a short poem" is what to write, not the words of it
        return _mk("EXECUTE_GOAL", {"goal": text}, 0.92, matched_by="parser.write_file")
    args = {"path": name, "content": content}
    if made.group("over") or made.group("over_file"):
        args["overwrite"] = True
    return _mk("CREATE_FILE", args, 0.96, matched_by="parser.create_file", entities={"path": name})


def _converted(told: str, names: List[str]) -> Optional[Dict[str, Any]]:
    from eli.execution.routing.command_parser import place_referred_to
    asked = next((m for shape in _CONVERTS if (m := shape.match(told))), None)
    if not asked:
        return None
    said = asked.group("source").strip()
    marked = re.fullmatch(rf"{_IS_IT}{_A_WORD_OF_THE_NAME}§(\d+)§", said, re.I)
    pointed = place_referred_to(said) if said and not marked else None
    if said and not marked and pointed is None:
        return None
    kind = {"word": "docx", "plain text": "txt"}.get(" ".join(asked.group("format").lower().split()), asked.group("format").lower())
    if pointed == "" and not re.match(r"(?:convert|export)\b", told, re.I):   # no file was spoken of: what ELI last wrote
        return _mk("DOC_GENERATE", {"referent": "last_reply", "format": kind}, 0.93, matched_by="parser.save_reply")
    if pointed and os.path.isdir(pointed):
        return None
    source = _whole(names[int(marked.group(1))]) if marked else pointed or ""
    return _mk("CONVERT_DOCUMENT", {"source": source, "format": kind}, 0.95, matched_by="parser.convert", entities={"source": source, "format": kind})


def _written_about(told: str, text: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """A document to write, by its kind and what it is about."""
    asked = _WRITES.match(told)
    if not asked:
        return None
    if re.match(r"(?:me|us|you|it|them|that|this|school|work)\b[\s.!?]*$", asked.group("topic"), re.I):
        return None
    topic = _MARK.sub(lambda m: names[int(m.group(1))], re.sub(r"^(?:(?:the|a|an)\s+)", "", asked.group("topic").strip(), flags=re.I))
    kind = " ".join(asked.group("kind").lower().split())
    return _mk("GENERATE_DOCUMENT", {"topic": topic, "format": "md", "_raw_user_text": text, **({} if kind in ("document", "doc") else {"doc_type": kind})}, 0.95,
               matched_by="parser.write_document", entities={"topic": topic})


def _sized(asked: str, names: List[str]) -> Optional[Dict[str, Any]]:
    size = _SIZE.match(asked)
    where = _folder(size.group("of"), names) if size else None
    line = "df -h" if _ROOM_LEFT.match(asked) else f"du -sh {shlex.quote(where)}" if where else ""
    if line and os.name == "nt":
        line = "wmic logicaldisk get caption,freespace,size" if not where else f'dir /s /-c "{where}"'
    return _mk("SHELL_EXEC", {"cmd": line}, 0.95, matched_by="parser.size", entities={"cmd": line}, meta_extra={"spoken_as_remark": True}) if line else None


def _found(asked: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """Where a file said by name is: looked for under the home folder, never in a browser."""
    sought = _FINDS.match(asked)
    name = names[int(sought.group("at"))] if sought else ""
    if not name or "/" in name or "\\" in name:
        return None
    where = _folder(sought.group("of"), names) if sought.group("of") else os.path.expanduser("~")
    if not where:
        return None
    line = f'where /r "{where}" "{name}"' if os.name == "nt" else f"find {shlex.quote(where)} -not -path '*/.*' -iname {shlex.quote(name)}"
    return _mk("SHELL_EXEC", {"cmd": line}, 0.92, matched_by="parser.find_file", entities={"name": name})


def _of_each_file(told: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """The folder just read again, for a document on each file in it or in the format asked for."""
    last = _last_place()
    if names or not last or not os.path.isdir(last) or not (_EACH_ON_ITS_OWN.search(told) or _INTO_A_DOCUMENT.search(told)):
        return None
    if re.search(r"\b(?:about|regarding|explaining|describing)\b", told, re.I):
        return None
    return _mk("ANALYZE_PDF_FOLDER", {"folder": last, "recursive": True, "per_file": True, "_force_background": True,
                                      "format": "md" if re.search(r"\b(?:mark\s?down|md)\b", told, re.I) else "docx"}, 0.9, matched_by="parser.each_file")


def _said_in(sentence: str, text: str, names: List[str], spoken_of: Optional[int]) -> Optional[Dict[str, Any]]:
    from eli.execution.routing.command_parser import _instruction
    from eli.runtime.command_splitter import _LEAD, starts_with_command
    told = _instruction(_I_NEED.sub("write ", sentence))
    asked = sentence[_LEAD.match(sentence).end():].strip()
    if not told:
        told = asked if re.match(r"(?:new\s+(?:folder|directory)|mkdir|ls\s)", asked, re.I) else ""
    in_full = lambda held: [_whole(names[int(n)]) for n in dict.fromkeys(_MARK.findall(held))]
    if (current := _UP_TO_DATE.match(asked)) and (mine := own_file(_MARK.sub(lambda m: names[int(m.group(1))], current.group("of")))):
        return _looked_at([mine], text)
    for said in dict.fromkeys(filter(None, (told, asked))):
        if spoken_of is not None:
            said = re.sub(rf"^((?:{_LOOK}|{_READ})\s+)(?:it|that|this|that\s+file|the\s+file)\b", rf"\g<1>§{spoken_of}§", said, flags=re.I)
        contents = _WHATS_IN.match(said) or _CONTENTS.match(said) or _LISTS.match(said)
        if contents:
            if marked := re.match(rf"^{_IS_IT}{_A_WORD_OF_THE_NAME}§\d+§", contents.group("of"), re.I):
                return (_looked_at if _ABOUT.match(contents.group("of")[marked.end():]) else _read_out)(in_full(marked.group(0)), text)
            place = own_file(contents.group("of")) or _folder(contents.group("of"), names)
            if place and place != "trash":
                return _read_out([place], text) if not _LISTS.match(said) else _mk("LIST_DIR", {"path": place}, 0.95, matched_by="parser.list_files", entities={"path": place})
        if says := _WHAT_IT_SAYS.match(said):
            return (_looked_at if says.group("about") else _read_out)(in_full(says.group("things")), text)
        if found := _sized(said, names) or _found(said, names):
            return found
    if not told:
        return None
    from eli.execution.routing.files_moved import moved
    if made := _made(told, text, names) or _converted(told, names) or moved(told if spoken_of is None else _ITS_NAME.sub(rf"\g<1>§{spoken_of}§", told), names):
        return made
    if spoken_of is not None:
        told = re.sub(rf"^((?:{_LOOK}|{_READ}|{_FIX})\s+)(?:(?:it|that|this)(?:\s+(?:file|script|program|code))?|the\s+file)\b",
                      rf"\g<1>§{spoken_of}§", told, flags=re.I)
    if fixes := _FIXES.match(told):
        path = _whole(names[int(fixes.group("at"))]) if fixes.group("at") else ""
        so = {"instruction": _MARK.sub(lambda m: names[int(m.group(1))], told)} if _WORD.search(told, fixes.end("thing")) else {}
        return _mk("FIX_FILE", {"path": path, **so}, 0.95 if path else 0.9, matched_by="parser.fix_file", entities={"path": path} if path else None)
    if (listed := _LS.match(asked)):
        return _read_out(in_full(listed.group(0)), text)
    looks = _LOOKS.match(told)
    if hit := looks or _READS.match(told):
        paths, rest = in_full(hit.group("things")), told[hit.end():]
        more = _AND_THEN.match(rest)
        more = _MARK.sub(lambda m: names[int(m.group(1))], more.group("more")) if more else ""
        answers = bool(_TO_BE_ANSWERED.match(more))
        then = (more,) if len(paths) > 1 and not answers and starts_with_command(more) else ()
        if len(paths) > 1 and (answers and not all(p.lower().endswith(_PDF) for p in paths) or then and _OF_THEM.search(more)):
            return _mk("EXECUTE_GOAL", {"goal": text}, 0.92, matched_by="parser.work_on_files")
        if looks or answers:
            return _looked_at(paths, text, asks=rest, pdfs=bool(re.search(r"\bpdf", _MARK.sub("", hit.group("things")), re.I)), then=then)
        return _read_out(paths, text, said=text if hit.group("extra") else "", then=then)
    if written := _written_about(told, text, names):
        return written
    if (mine := _READS_MINE.match(told)) and (path := own_file(mine.group("of"))):
        return _looked_at([path], text)
    if (listed := _LISTS_IT.match(told)) and (_HERE.match(listed.group("of")) or _MY_PLACE.match(listed.group("of"))):
        place = _folder(listed.group("of"), names)
        return _mk("LIST_DIR", {"path": place}, 0.92, matched_by="parser.list_files", entities={"path": place}) if place else None
    if _WORDS_GIVEN.match(told) or _WHAT_WAS_SAID.match(told):
        return _mk("CHAT", {"message": text}, 0.9, matched_by="parser.words_given")
    if _A_SCREENSHOT.match(told):
        from eli.perception.os_controller import latest_screenshot
        shot = latest_screenshot()
        return _looked_at([shot], text) if shot else None
    if transcribed := _TRANSCRIBES.match(told):
        from eli.execution.routing.command_parser import place_referred_to
        of = str(transcribed.group("of") or "")
        source = next(iter(in_full(of)), "") or place_referred_to(of) or ""
        return _mk("TRANSCRIBE", {"source": source} if source else {}, 0.95, matched_by="parser.transcribe") if source or not of or place_referred_to(of) is not None else None
    return _of_each_file(told, names) or _pointed_at(told, text)


def file_work(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that asks something of a file, a folder or a document; None for any other. "Read it" after a sentence that
    names a file reads that file."""
    from eli.cognition.supplied_in_message import supplied_as_data
    from eli.runtime.command_splitter import sentences
    text = str(text or "").strip()
    if not text:
        return None
    if supplied_as_data(text):
        return _mk("CHAT", {"message": text}, 0.97, matched_by="parser.supplied_text") if _ASKS_TO_READ.match(text) else None
    marked, names = _named(text.replace("’", "'"))
    marked = re.sub(r"\s*\n+\s*(?=§)", " ", marked)
    spoken_of = None
    for sentence in sentences(marked):
        hit = _said_in(sentence, text, names, spoken_of)
        if hit is not None:
            return hit
        spoken_of = next((int(n) for n in reversed(_MARK.findall(sentence))), spoken_of)
    return None
