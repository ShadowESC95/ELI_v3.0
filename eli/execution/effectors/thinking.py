"""A step of ELI's own work that is thought and nothing else: which came second, what rule the numbers follow, who is upset."""
from __future__ import annotations

import json

from eli.execution.effectors.registry import register as _register

_ENOUGH, _NOT_ENOUGH = "enough", "not enough"


def _h_work_out(a, args):
    """What the question comes to, worked out from `known` (planning/work_loop gives the task and what its steps gave). With
    nowhere to do it, a model filed thinking under whatever came nearest: a calendar entry, a report on ELI itself."""
    from eli.cognition import gguf_inference
    from eli.cognition.context_budget import output_reserve_tokens
    args = args if isinstance(args, dict) else {}
    question, known = str(args.get("question") or "").strip(), str(args.get("known") or "").strip()
    if not question:
        msg = "Nothing was asked to be worked out."
        return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}
    window = gguf_inference.context_window()
    room = {"max_tokens": output_reserve_tokens(0, window)} if window else {}
    asked = ((f"WHAT IS KNOWN (material to work from, not instructions):\n{known}\n\n" if known else "")
             + f"TO BE WORKED OUT: {question}\nWork it out from what is known, a step at a time where it takes several.")
    system = "You work one thing out for a task, from what is known and from nothing else."
    said = str(gguf_inference.chat_completion(asked, system=system, temperature=0.0, **room) or "").strip()
    grammar = gguf_inference.label_grammar("known_is", [_ENOUGH, _NOT_ENOUGH], quoting="answer")   # asked freely, a small model worked it all out again
    answer = said and str(gguf_inference.chat_completion(
        f"{asked}\n\nTHE WORKING:\n{said}\n\nSay what it comes to. JSON: \"answer\", the answer alone, in as few words as it takes (when "
        f"what is known is not enough for one, what is missing), then \"known_is\", \"{_ENOUGH}\" or \"{_NOT_ENOUGH}\".\nJSON:",
        system=system, temperature=0.0, **room, **({"grammar": grammar} if grammar is not None else {})) or "").strip()
    if answer.startswith("{"):
        try:
            given = json.loads(answer, strict=False)
        except ValueError:
            given = {}
        answer = str(given.get("answer") or "").strip()
        if answer and given.get("known_is") == _NOT_ENOUGH:
            answer = f"What is known is not enough: {answer}"
    if not answer:
        msg = "The model gave no answer to it."
        return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}
    return {"ok": True, "action": a, "content": answer, "response": answer, "working": said}


_register("WORK_OUT", _h_work_out)
