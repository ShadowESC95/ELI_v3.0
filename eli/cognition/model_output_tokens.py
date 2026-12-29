"""Canonical special tokens, stop sequences, and persona drift patterns for all GGUF families.

Single source of truth for output cleaning across gguf_inference, engine, and
correction paths. Every supported chat template family (ChatML/Qwen, Llama-3,
Mistral, Gemma, Phi, GLM/ChatGLM, …) registers its turn-boundary tokens here
so redistribution users never see leaked scaffolding regardless of which model
they load.
"""
from __future__ import annotations

import re
import weakref
from typing import Callable, List, Optional, Tuple

SPECIAL_OUTPUT_TOKENS: Tuple[str, ...] = (
    "<|im_start|>",
    "<|im_end|>",
    "<|im_sep|>",
    "<|begin_of_text|>",
    "<|start_header_id|>",
    "<|end_header_id|>",
    "<|eot_id|>",
    "<|end_of_text|>",
    "<|end|>",
    "<|assistant|>",
    "<|user|>",
    "<|system|>",
    "<start_of_turn>",
    "</start_of_turn>",
    "<end_of_turn>",
    "<|end_of_turn|>",
    "<end_of_turn>",
    "<image|>",
    "<|image|>",
    "<|image|",
    "</image|>",
    "<|eoi|>",
    "<eoi>",
    "<|media|>",
    "<media|>",
    "<|audio|>",
    "<audio|>",
    "</think>",
    "<think>",
    "[gMASK]",
    "<sop>",
    "<|observation|>",
    "<|endoftext|>",
    "<tool_response>",
    "</tool_response>",
    "[INST]",
    "[/INST]",
    "<<SYS>>",
    "<</SYS>>",
    "<s>",
    "</s>",
    "<|endoftext|>",
    "<|end_of_text|>",
    "<|end_of_turn|>",
    "<|pad|>",
    "<|unk|>",
    "<|bos|>",
    "<|eos|>",
)

_SPECIAL_OUTPUT_RES: Tuple[re.Pattern[str], ...] = (
    re.compile(r"<\|end_of_turn\|>", re.I),
    re.compile(r"</?start_of_turn>", re.I),
    re.compile(r"</?end_of_turn>", re.I),
    re.compile(r"<\|im_(?:start|end)\|>", re.I),
    re.compile(r"<\|(?:redacted_)?(?:start|end)_header_id\|>", re.I),
    re.compile(r"</?(?:image|media|audio)\|?>", re.I),
    re.compile(r"<\|(?:image|media|audio|eoi)\|?>", re.I),
    re.compile(r"</?think>", re.I),
)

_HARD_CUT_MARKERS: Tuple[str, ...] = (
    "<image|>",
    "<|image|>",
    "<|image|",
    "</image|>",
    "<|eoi|>",
    "<eoi>",
    "<|media|>",
    "<media|>",
    "<|audio|>",
    "<audio|>",
    "</think>",
)

UNIVERSAL_STOP_TOKENS: Tuple[str, ...] = (
    "<|im_start|>",
    "<|im_end|>",
    "<|user|>",
    "<|assistant|>",
    "<|system|>",
    "<|endoftext|>",
    "<|end_of_text|>",
    "<|eot_id|>",
    "<|end|>",
)

FAMILY_STOP_TOKENS: dict[str, Tuple[str, ...]] = {
    "chatml": ("<|im_end|>",),
    "llama": ("<|eot_id|>", "<|end_of_text|>", "<|start_header_id|>"),
    "mistral": ("</s>", "[INST]", "[/INST]"),
    "gemma": (
        "<end_of_turn>",
        "<start_of_turn>",
        "<image|>",
        "<|image|>",
        "<|eoi|>",
        "<eoi>",
        "</think>",
    ),
    "phi": ("<|end|>",),
    "glm": ("<|observation|>", "[gMASK]", "<|endoftext|>"),
}

LABEL_STOP_TOKENS: Tuple[str, ...] = (
    "User:", "USER:", "\nUser:", "\nUSER:", "\n\nUser:", "\n\nUSER:",
    "Assistant:", "ASSISTANT:", "\nAssistant:", "\nASSISTANT:",
    "\n\nAssistant:", "\n\nASSISTANT:",
    "ELI:", "\nELI:", "\n\nELI:",
)

PERSONA_DRIFT_PREFIXES: Tuple[str, ...] = (
    "i'm an ai",
    "i am an ai",
    "as an ai",
    "i'm just an ai",
    "i am just an ai",
    "i don't have a head",
    "i do not have a head",
    "i don't have personal memories",
    "i do not have personal memories",
    "i can't retain information",
    "i cannot retain information",
    "i don't have a memory like humans",
    "i do not have a memory like humans",
    "i don't store information between",
    "i do not store information between",
    "unlike humans, i don't",
    "as a language model",
    "as an llm",
    "as a large language model",
    "i'm just a large language model",
    "i am just a large language model",
    "i'm an artificial intelligence",
    "i am an artificial intelligence",
    "how can you help me today",
    "how can i help you today",
    "how may i assist you today",
    "hello! i'm an ai",
    "hello, i am an ai",
)

def detect_template_family_from_embedded(template: str) -> Optional[str]:
    tmpl = str(template or "")
    if not tmpl:
        return None
    low = tmpl.lower()
    if "[gmask]" in low or "<|observation|>" in tmpl:
        return "glm"
    if "<|im_start|>" in tmpl:
        return "chatml"
    if "<|start_header_id|>" in tmpl or "<|eot_id|>" in tmpl:
        return "llama"
    if "<start_of_turn>" in tmpl:
        return "gemma"
    if "[inst]" in low:
        return "mistral"
    if "<|assistant|>" in tmpl or "<|user|>" in tmpl:
        return "phi"
    return None


_LOADED_MODEL_TOKENS: Tuple[str, ...] = ()
_learnt_from: Callable[[], object] = lambda: None
_CONTROL_ATTR = 1 << 3


def learn_control_tokens(llm) -> None:
    """The loaded model's own control tokens, read from its vocabulary once: walking 150,000 entries for every prompt took
    most of a short call. The lists above can only hold the families that existed when they were written; these keep a new
    family's scaffolding out of the reply too."""
    global _LOADED_MODEL_TOKENS, _learnt_from
    if _learnt_from() is llm:
        return
    _read_control_tokens(llm)
    _learnt_from = weakref.ref(llm)


def _read_control_tokens(llm) -> None:
    global _LOADED_MODEL_TOKENS
    if hasattr(llm, "control_tokens"):
        _LOADED_MODEL_TOKENS = tuple(sorted({t for t in llm.control_tokens() if len(t) > 2}, key=len, reverse=True))
        return
    found = set()
    model = getattr(llm, "_model", None)
    if model is None or not hasattr(model, "token_get_attr"):
        _LOADED_MODEL_TOKENS = ()
        return
    for token in range(int(llm.n_vocab())):
        if int(model.token_get_attr(token)) & _CONTROL_ATTR:
            text = model.token_get_text(token)
            text = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text or "")
            if len(text) > 2 and not text[0].isalnum():
                found.add(text)
    _LOADED_MODEL_TOKENS = tuple(sorted(found, key=len, reverse=True))


CODE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]+`", re.S)


def outside_code(text: str, clean: Callable[[str], str]) -> str:
    """`clean` done to a reply's words, with its code (blocks, one still open, and `spans`) taken out first and put back
    as the model wrote it: a rule for prose took the "()" out of a function call and the indentation out of its body."""
    held: List[str] = []

    def hold(m: "re.Match[str]") -> str:
        held.append(m.group(0))
        return f"\ue000{len(held) - 1}\ue001"
    return re.sub("\ue000(\\d+)\ue001", lambda m: held[int(m.group(1))], clean(CODE.sub(hold, str(text or ""))))


def tidy_spaces(text: str) -> str:
    """Runs of blanks between words to one, and of empty lines to one. Lines, and what a line is indented by, stay."""
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", str(text or "")))


def strip_special_tokens(text: str, *, strip_edges: bool = True) -> str:
    """Remove chat-template scaffolding from model output (all families).

    ``strip_edges=False`` keeps leading/trailing whitespace — required when
    cleaning individual streamed BPE chunks so a lone ``" "`` or ``" word"``
    is not destroyed by ``.strip()``.
    """
    t = str(text or "")
    if not t:
        return ""
    for token in _LOADED_MODEL_TOKENS:
        if token in t:
            t = t.replace(token, "")
    cut_at = -1
    for marker in _HARD_CUT_MARKERS:
        idx = t.find(marker)
        if idx >= 0 and (cut_at < 0 or idx < cut_at):
            cut_at = idx
    if cut_at >= 0:
        t = t[:cut_at]
    for marker in ("<|user|>", "<|system|>", "<|observation|>",
                   "<|im_start|>", "<start_of_turn>", "[INST]"):
        if marker in t:
            t = t.split(marker)[0]
    if "<|assistant|>" in t:
        t = t.split("<|assistant|>")[-1]
    for tok in SPECIAL_OUTPUT_TOKENS:
        t = t.replace(tok, "")
    from eli.cognition.chat_template import scaffold_markers
    for tok in scaffold_markers():
        t = t.replace(tok, "")
    for rx in _SPECIAL_OUTPUT_RES:
        t = rx.sub("", t)
    if "[/INST]" in t:
        t = t.split("[/INST]")[-1]
    if "<|im_end|>" in t:
        parts = t.split("<|im_end|>")
        t = next((p for p in reversed(parts) if p.strip()), t)
    t = re.sub(r"^(?:system|user|assistant)\n", "", t, flags=re.I)
    return t.strip() if strip_edges else t


def contains_hard_cut_marker(text: str) -> bool:
    """True when text contains a multimodal/thinking channel leak marker."""
    t = str(text or "")
    if not t:
        return False
    return any(m in t for m in _HARD_CUT_MARKERS)


def stop_tokens_for_family(
    family: Optional[str],
    *,
    include_label_stops: bool = True,
) -> list[str]:
    """Ordered, deduplicated stop list for a template family."""
    out: list[str] = list(UNIVERSAL_STOP_TOKENS)
    if family and family in FAMILY_STOP_TOKENS:
        out.extend(FAMILY_STOP_TOKENS[family])
    else:
        out.extend(("<|end|>", "<|eot_id|>"))
    if include_label_stops:
        out.extend(LABEL_STOP_TOKENS)
    seen: set[str] = set()
    deduped: list[str] = []
    for s in out:
        if s not in seen:
            seen.add(s)
            deduped.append(s)
    return deduped


def is_persona_drift(text: str) -> bool:
    """True when the reply is ONLY generic model-speak (prefix match)."""
    low = str(text or "").strip().lower()
    if not low:
        return False
    return any(low.startswith(p) for p in PERSONA_DRIFT_PREFIXES)


def strip_persona_drift_prefix(text: str) -> str:
    """Remove a leading generic-LLM disclaimer; salvage remainder if any."""
    t = str(text or "").strip()
    if not t:
        return ""
    low = t.lower()
    if not any(low.startswith(p) for p in PERSONA_DRIFT_PREFIXES):
        return t
    rest = re.sub(r"^[^.!?]*[.!?]\s*", "", t, count=1).strip()
    if len(rest) >= 2 and not is_persona_drift(rest):
        return rest
    return ""
