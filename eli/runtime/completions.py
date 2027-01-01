"""Another program's own question to the model ELI has loaded (/v1/chat/completions: an ELI product, or any program that
speaks that form). It is answered as it was asked: as long, as free and in the form the program set, in a context whose size it can
read, and a question that does not fit is refused, never cut. None of it is a turn of anyone's conversation with ELI, and no word of it is written in ELI's log."""
from __future__ import annotations

from contextlib import closing
from typing import Any, Dict, Iterator, List, Optional, Tuple


class DoesNotFit(ValueError):
    """The question is longer than the context the model is loaded with."""


def split_messages(messages: List[Any]) -> Tuple[str, List[Tuple[str, str]]]:
    """The program's own system text, and what was said: [(who, text)]."""
    said = [(str(m.role or "user").lower(), m.content) for m in messages if (m.content or "").strip()]
    return "\n".join(text for who, text in said if who == "system").strip(), [s for s in said if s[0] != "system"]


def as_prompt(turns: List[Tuple[str, str]]) -> str:
    if len(turns) == 1:
        return turns[0][1]
    return "\n".join(("Assistant: " if who == "assistant" else "User: ") + text for who, text in turns)


class Answer:
    """One answer: `pieces()` writes it, then `usage` and `finish_reason` say what it took and how it ended."""

    def __init__(self, messages: List[Any], *, max_tokens: Optional[int] = None, temperature: Optional[float] = None,
                 top_p: Optional[float] = None, stop: Any = None, form: Optional[Dict[str, Any]] = None):
        from eli.cognition import gguf_inference as model
        self._model = model
        self.system, turns = split_messages(messages)
        if not turns:
            raise ValueError("no message content")
        if not self.system:
            from eli.cognition.persona import get_persona
            self.system = get_persona()
        self.grammar = model.grammar_of(form)
        self.prompt, self.room = self._fitted(turns)
        self.most = min(int(max_tokens), self.room) if max_tokens and int(max_tokens) > 0 else self.room
        self.asked = {k: v for k, v in {"temperature": temperature, "top_p": top_p, "grammar": self.grammar,
                                        "stop": [stop] if isinstance(stop, str) else list(stop or []) or None}.items() if v is not None}
        self.written, self.ended = 0, ""

    def _fitted(self, turns: List[Tuple[str, str]]) -> Tuple[str, int]:
        """The conversation from as far back as fits, its last message whole, and the room left to answer in."""
        for first in range(len(turns)):
            prompt = as_prompt(turns[first:])
            room = self._model.available_generation_tokens(prompt, self.system)
            if room < 0:
                raise RuntimeError("ELI has no model loaded")
            if room > 0:
                return prompt, room
        raise DoesNotFit(f"the message and its instructions are {self._model.prompt_tokens(as_prompt(turns[-1:]), self.system)} tokens, and the "
                         f"context is {self._model.context_window()}")

    def pieces(self) -> Iterator[str]:
        from eli.kernel.request_context import turn_facts_var
        facts: Dict[str, Any] = {"another_program": True}
        before = turn_facts_var.get()
        turn_facts_var.set(facts)
        whole: List[str] = []
        try:
            with closing(self._model.generate(self.prompt, system=self.system, max_tokens=self.most, stream=True, **self.asked)) as said:
                for piece in said:
                    text = str((piece.get("response") if isinstance(piece, dict) else piece) or "")
                    if text:
                        whole.append(text)
                        yield text
        finally:
            turn_facts_var.set(before)
            timed = (facts.get("model_timing") or [{}])[-1]
            self.ended = str(timed.get("ended") or "")
            self.written = int(timed.get("generated") or 0) or self._model.text_tokens("".join(whole))

    @property
    def finish_reason(self) -> str:
        return self.ended or ("length" if self.written >= self.most else "stop")

    @property
    def usage(self) -> Dict[str, int]:
        read = self._model.prompt_tokens(self.prompt, self.system)
        return {"prompt_tokens": read, "completion_tokens": self.written, "total_tokens": read + self.written}


def models() -> List[Dict[str, Any]]:
    """The one model there is to ask, with the context it is (or will be) loaded with."""
    from eli.cognition import gguf_inference as model
    path = model.get_model_path()
    return [{"id": "eli-local", "object": "model", "created": 0, "owned_by": "eli", "name": path.name if path else "",
             "loaded": bool(model.is_loaded()), "context_window": int(model.context_window() or 0)}]
