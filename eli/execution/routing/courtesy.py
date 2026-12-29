"""What is said around a command: the please, thanks and name beside it, and a scrap of speech that is no message at all."""
from __future__ import annotations

import re

from eli.execution.routing._helpers import _mk

_COURTESY_TAIL = re.compile(
    r"(?:[\s,.!]+(?:please|pls|plz|thanks|thank\s+you|thx|cheers|mate|pal|bud|buddy|for\s+me|"
    r"right\s+now|now|eli))+[\s,.!?]*$", re.I)
_COURTESY_HEAD = re.compile(
    r"^\s*(?:(?:good|great|nice|cool|ok|okay|right|alright|perfect|lovely|grand|brilliant|sweet|cheers|thanks|"
    r"thank\s+you)(?:\s+(?:mate|pal|bud|buddy|man|dude|eli|again|a\s+lot|so\s+much|very\s+much))*"
    r"\s*[,.!;:]+\s*)+(?=\w)", re.I)
ADDRESSED = re.compile(r"^(?P<cmd>.*\w)\s*,\s*(?P<to>[^\W\d_][\w'’-]*(?:\s+[^\W\d_][\w'’-]*)?)[\s.!?]*$")
A_WORD_THAT_SAYS_IT_ALL = re.compile(
    r"^(?:elaborate|continue|expand|explain|why|how|what|where|when|who|okay|ok|yes|no|nope|yep|yeah|sure|agreed|correct|exactly|right|fair|nice|cool|great|perfect|"
    r"good|understood|alright|indeed|true|false|hi|hello|hey|howya|hiya|yo|sup|afternoon|morning|evening|night|fucksake|jesus|jaysus|seriously|thanks|ta|cheers|bye|goodbye|sorry|please|wow|lol|haha|hmm+)$", re.I)


def without_courtesy(text: str) -> str:
    """`text` without the please / thanks / for me / now / mate after it, or the "good." / "ok," before
    it, when what is left still names something (a bare "play" is kept as said: "play thank you" is a song)."""
    stripped = _COURTESY_TAIL.sub("", _COURTESY_HEAD.sub("", str(text or ""))).strip()
    if (stripped == str(text or "").strip() or len(stripped.split()) < 2
            or re.search(r"\b(?:and|or|about|on|for|to|of|with|by|called|named|look\s+up)$", stripped, re.I)):  # "a search on kites and ELI"
        return str(text or "")
    return stripped


def half_heard(raw, result):
    """A scrap of speech that is no command ("ply", "here i wi-") is asked for again, unless it answers what ELI asked. Typed words are what was meant."""
    from eli.kernel.request_context import input_channel_var
    from eli.runtime.pending_proposal import get_follow_up
    heard = str(raw or "").strip()
    if (input_channel_var.get() == "typed" or not isinstance(result, dict) or str(result.get("action") or "").upper() != "CHAT"
            or re.search(r"[.?!]\s*$", heard) or (len(re.findall(r"[\w']+", heard)) > 1 and not heard.endswith("-"))
            or A_WORD_THAT_SAYS_IT_ALL.match(heard.strip(" ,:;-"))
            or str((result.get("meta") or {}).get("matched_by") or "").startswith("pending_proposal.") or get_follow_up()):
        return result
    msg = f"I only caught \u201c{heard}\u201d \u2014 could you say that again?" if heard else "I didn't catch that \u2014 could you say it again?"
    return _mk("NOOP", {"message": msg, "response": msg, "content": msg,
                        "diagnostic": {"event": "input_fragment_guard", "heard": heard, "routed_to_cognition": False, "reason": "fragmentary_input"}},
               0.999, matched_by="eli.tiny_chat_fragment_guard")


__all__ = ["ADDRESSED", "A_WORD_THAT_SAYS_IT_ALL", "half_heard", "without_courtesy"]
