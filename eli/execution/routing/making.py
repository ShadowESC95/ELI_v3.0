"""What ELI is asked to make or change in code: a script, a function, a project, made-up data, a program written and tested; its own source
patched; the changes shown; the editor opened. A script is a program unless it is one for people to speak ("a script for the wedding speech"),
and "the script", "your code" are ones that exist, so nothing new is asked for."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.app_aliases import role_of
from eli.execution.routing._helpers import _mk
from eli.execution.routing.command_parser import file_named

_VERBS = ("write", "create", "generate", "make", "build", "code", "develop", "produce", "draft", "implement", "scaffold", "program", "fabricate", "design", "prepare")
_ONE = r"(?:(?:me|us)\s+)?(?:(?:up|out)\s+)?(?:(?:a|an|some|another|one|my\s+own)\s+)?(?:(?:new|small|simple|little|quick|short|basic|tiny|complete|full|working|robust|proper|nice|good|single|multi-?file|reusable|clean|fast)[\s,]+)*"
_LANGUAGE = r"(?:python3?|bash|shell|sh|zsh|fish|javascript|js|typescript|ts|node(?:\.?js)?|ruby|perl|powershell|lua|go(?:lang)?|rust|c\+\+|cpp|c#|c|java|kotlin|swift|php|sql|r|julia|html|css|react|flask|django)"
_ABOUT_IT = r"(?=\s+(?:for|to|that|which|in|with|using|about|of|on|from|so|where|called|named|and|\w+ing)\b|\s*[:,]|[\s.!]*$)"
_MAKES = re.compile(rf"^(?P<verb>{'|'.join(_VERBS)}|(?:knock|whip|throw|put|cook)\s+(?:up|together))\s+(?P<one>{_ONE})(?P<rest>\S.*)$", re.I | re.S)
_PROJECT = re.compile(rf"^(?:{_LANGUAGE}\s+)?(?:(?:[\w-]+)\s+){{0,3}}?(?:project|codebase|code\s+base|scaffold)(?:\s+(?:skeleton|scaffold|template|structure))?{_ABOUT_IT}|^(?:folder|directory|file)\s+structure\s+for\s+(?:[\w-]+\s+){{1,4}}?project\b", re.I)
_DATA = re.compile(r"^(?:(?P<made_up>(?:fake|test|dummy|sample|synthetic|mock|made[\s-]?up|random|example)\s+)(?:\w+\s+)?(?:data(?:\s?set)?|records|rows|entries)|data(?:\s?set)?(?:\s+construct)?)\b(?:\s+(?:for|about|on|of)\s+(?:(?:a|an|the|my|some)\s+)?(?P<topic>\S.*))?", re.I | re.S)
_NOT_IN_A_NAME = r"(?!(?:for|to|that|which|in|with|about|of|on|from|and|saying|the|your|my|this|his|her|our|their)\b)"
_PROGRAM = re.compile(rf"^(?:(?P<language>{_LANGUAGE})\s+)?(?:{_NOT_IN_A_NAME}[\w/&+-]+\s+){{0,4}}?(?P<kind>scripts?|functions?|programs?|programmes?|code|class(?:es)?|modules?|tools?|apps?|cli|utilit(?:y|ies)|subroutines?|regex(?:es)?|snippets?|(?:sql\s+|database\s+)?quer(?:y|ies)|(?:web\s*)?pages?|web\s*sites?){_ABOUT_IT}", re.I)
_IN_A_LANGUAGE = re.compile(rf"\b(?:in|using)\s+{_LANGUAGE}(?=[\s.!]*$|\s*,|\s+(?:that|which|to|and|with|for)\b)|\b(?:in|using|with)\s+(?:python3?|javascript|typescript|c\+\+|c#|powershell|bash|html|sql|react|flask|django)\b", re.I)
_SPEECH = (r"(?:presentation|slides?|talk|speech|podcast|film|movie|play|theatre|theater|stage|show|drama|sketch|actors?|onboarding|marketing|campaign|video|youtube|event|ceremony|wedding|toast|"
           r"performance|audience|interview|screenplay|sermon|voice-?over)(?!\s+(?:players?|files?|folders?|downloader|converter|games?|servers?|api|data|apps?|sites?|website|systems?|pages?|tools?|links?|titles?)\b)")
_SPOKEN = re.compile(rf"\b(?:for|about|on|at|regarding)\s+(?!\w+ing\b)(?:(?:an?|the|my|our|his|her|their|this|some)\s+)?(?:[\w'-]+\s+){{0,3}}?{_SPEECH}\b|^(?:[\w-]+\s+){{0,3}}?{_SPEECH}\s+(?:script|programme?)\b", re.I)
_CHECKED = re.compile(r"\b(?:tested|verified|verify|unit[\s-]?tests?|(?:and|then|with|that)\b[^.?!]*\b(?:tests?|pass(?:es)?\s+(?:the\s+|its\s+)?tests?|make\s+sure\s+it\s+(?:works|passes|runs)|check\s+(?:that\s+)?it\s+works))\b", re.I)
_TO_SOLVE = re.compile(r"^(?:code[\s_-]?solve\b|solve\s+(?:(?:this|the|a|my)\s+)?(?:coding|programming|algorithm|leetcode|kata)|(?:use|ask|have|get)\s+(?:the\s+|your\s+)?coding\s+agent\b)", re.I)
_VERIFIED = re.compile(r"^(?:verified|tested|working)\s+(?:code|solution|implementation|program)\b", re.I)
_TESTS_FOR_IT = re.compile(r"^(?:[\w-]+\s+){0,3}?tests?\b", re.I)

_AN_EDITOR = r"(?:(?:code\s+|text\s+)?editor|ide|vs\s?code|visual\s+studio(?:\s+code)?|pycharm|intellij|sublime(?:\s+text)?|codium|vscodium|kate|gedit|notepad\+\+|nano|n?vim|emacs)"
_IN_AN_EDITOR = re.compile(rf"^(?:open|show|view|display|see|edit|load|put|bring\s+up)\s+(?:me\s+)?(?P<what>\S.*?)\s+(?:up\s+)?(?:in|with|using|inside)\s+(?:(?:the|my|an?|your|eli'?s)\s+)?(?P<editor>{_AN_EDITOR})[\s.!]*$", re.I)
_CHANGES = r"(?:diffs?|(?:code\s+|last\s+|latest\s+|recent\s+)*changes|what(?:\s+(?:you|was|has|have|you'?ve|been))+\s+(?:just\s+)?(?:changed|fixed|patched|edited|altered))"
_SHOW_CHANGES = re.compile(rf"^(?:show|open|view|display|see|give|print)\s+(?:me\s+)?(?:(?:the|your|a|its|those|these)\s+)?{_CHANGES}\b(?P<between>.*)$", re.I | re.S)
_A_PATH = re.compile(r"(?<![\w:/])(?:~|\.{1,2})?/?[\w./-]*[\w-]\.[A-Za-z0-9]{1,8}\b")

_HOW_IT_WAS_FIXED = re.compile(r"\bhow\s+(?:did|do)\s+you\s+(?:fix|change|patch|edit)\b(?:\s+(?:it|that|this|the|them|those)\b|\W*$)|\b(?:which|what)\s+(?:line|loc|lines?)\s+(?:did\s+you|was|were)\s+(?:fix|change|patch|edit)"
                               r"|\b(?:explain|tell\s+me)\s+(?:how|what)\s+you\s+(?:fix|change|patch)\w*\b|\b(?:is|was)\s+(?:that|it|the)\s+fix\s+(?:still\s+)?(?:there|gone|applied|in\s+place)\b", re.I)
_ITS_OWN = re.compile(r"^(?:fix|repair|patch|mend|sort\s+out|correct)\s+(?:yourself|(?:all\s+(?:of\s+)?)?(?:your|eli'?s)\s+(?:own\s+)?(?:code|errors?|issues?|bugs?|faults?|problems?|source(?:\s+code)?)|(?:all\s+(?:of\s+)?)?(?:those|the|these|them)\s+(?:errors?|issues?|bugs?|findings?|faults?|problems?))"
                      r"(?:\s+(?:in\s+(?:your|eli'?s)\s+(?:own\s+)?[\w-]+|for\s+me|please|now|then|too|as\s+well|again|you\s+found))*[\s.!]*$|^(?:run|do|start)\s+(?:a\s+|the\s+|your\s+)?self[\s-]?fix\b|^self[\s-]?fix\b", re.I)
_BETTER = re.compile(r"^(?:improve|better|enhance|evolve)\s+(?:yourself|your\s?self|your\s+(?:own\s+)?(?:code|source(?:\s+code)?|performance))\b", re.I)
_CANDIDATE = re.compile(r"^(?P<word>approve|apply|accept|decline|reject|discard)\s+(?:(?:the|that|this|those|these|your|its)\s+)?(?:self[- ]?improvement\s+|own\s+|proposed\s+)?"
                        r"(?:(?:fix\s+)?candidates?\s+(?P<which>\d+(?:\s*(?:,|and|&)?\s*\d+)*)|fix(?:es)?|patch(?:es)?|candidates?)[\s.!]*$", re.I)


_BY_THE_AGENT = {"use_gguf_only": True, "forbid_ollama": True}


def _written(raw: str) -> Dict[str, Any]:
    """The program a message describes, written now or at the time it says."""
    from eli.execution.portable_intent_contract import infer_script_language
    from eli.execution.routing.work_for_later import work_for_later
    return work_for_later(raw) or _mk("GENERATE_SCRIPT", {"description": raw, **_BY_THE_AGENT, "language": infer_script_language(raw)}, 0.97, matched_by="parser.write_program")


def _the_program(raw: str, told: str) -> Optional[Dict[str, Any]]:
    """What a "write me a …" makes, when it is code."""
    from eli.execution.portable_intent_contract import infer_script_language
    made = _MAKES.match(told)
    if not made:
        return None
    rest, one, verb = made.group("rest"), made.group("one"), made.group("verb").lower()
    if _PROJECT.match(rest):
        return _mk("GENERATE_PROJECT", {"description": raw, **_BY_THE_AGENT}, 0.95, matched_by="parser.new_project")
    data = _DATA.match(rest)
    if data and (verb == "fabricate" or data.group("made_up") or data.group("topic")):
        topic = str(data.group("topic") or "").strip(" .!")
        return _mk("DATA_FABRICATOR", {"topic": topic} if topic else {}, 0.95, matched_by="parser.made_up_data", entities={"topic": topic})
    program = _PROGRAM.match(rest)
    solves = _VERIFIED.match(rest) or (verb == "implement" and _CHECKED.search(rest)) or (program and _CHECKED.search(rest))
    if solves:
        language = infer_script_language(raw)
        return _mk("CODE_SOLVE", {"description": raw, "language": "python" if language in ("", "auto") else language}, 0.95, matched_by="parser.code_solve")
    codes = verb in ("code", "program") and one.strip() or verb in ("write", "code", "build", "make", "create", "generate", "develop", "program", "implement") and _IN_A_LANGUAGE.search(rest)
    tests = _TESTS_FOR_IT.match(rest)
    if tests and re.search(r"\b(?:your|yourself|eli)\b", rest, re.I) or not (tests and re.search(r"\sfor\s", rest) or program or codes):
        return None
    if tests or not program:
        return _written(raw)
    if program.group("kind").lower().startswith(("class", "module", "quer", "page", "web")) and not program.group("language") and verb not in ("write", "code", "implement", "program"):
        return None
    if program.group("kind").lower().startswith(("script", "program")) and not program.group("language") and _SPOKEN.search(rest):
        return None
    if not one.strip() and program.group("kind").lower() != "code" and re.fullmatch(r"\S+\W*", rest):
        return None  # "write scripts" is what it can do, not one asked for
    return _written(raw)


def made_in_code(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that asks for code to be made, solved, patched, shown or opened; None for any other."""
    from eli.execution.portable_intent_contract import infer_script_language
    from eli.execution.routing.command_parser import _instruction
    raw = str(text or "").strip()
    told = " ".join(_instruction(raw).split()).rstrip(" ?")
    if _HOW_IT_WAS_FIXED.search(raw):
        return _mk("EXAMINE_CODE", {"request": raw}, 0.95, matched_by="parser.how_it_was_fixed", allow_chat_without_evidence=False, meta_extra={"spoken_as_remark": True})
    if not told:
        return None
    candidate = _CANDIDATE.match(told)
    if candidate:
        which = {"candidate_ids": [int(n) for n in re.findall(r"\d+", candidate.group("which"))]} if candidate.group("which") else {}
        decided = "decline" if candidate.group("word").lower() in ("decline", "reject", "discard") else "approve"
        return _mk("APPROVE_CANDIDATE", {**which, "decision": decided}, 0.96, matched_by="parser.fix_candidate")
    if _ITS_OWN.match(told):
        return _mk("SELF_PATCH", {}, 0.96, matched_by="parser.fix_itself")
    if _BETTER.match(told):
        return _mk("SELF_IMPROVE", {"_raw_user_text": raw}, 0.95, matched_by="parser.improve_itself")
    if _TO_SOLVE.match(told):
        language = infer_script_language(raw)
        return _mk("CODE_SOLVE", {"description": raw, "language": "python" if language in ("", "auto") else language}, 0.95, matched_by="parser.code_solve")
    changes = _SHOW_CHANGES.match(told)
    if changes:
        two = _A_PATH.findall(changes.group("between"))
        return _mk("SHOW_DIFF", {"paths": two[:2]} if len(two) >= 2 else {}, 0.93, matched_by="parser.show_changes")
    opened = _IN_AN_EDITOR.match(told)
    if opened:
        what, editor = opened.group("what"), opened.group("editor").lower()
        path = (file_named(what) or next(iter(_A_PATH.findall(what)), "") or (what if re.search(r"[/~]", what) else "")).strip(" \"'")
        if path and not re.search(r"editor$", editor) and role_of(editor) != "ide":
            return _mk("OPEN_APP", {"name": editor, "file": path}, 0.93, matched_by="parser.open_in_editor", entities={"path": path})
        return _mk("OPEN_IN_IDE", {"path": path}, 0.93, matched_by="parser.open_in_editor", entities={"path": path})
    return _the_program(raw, told)
