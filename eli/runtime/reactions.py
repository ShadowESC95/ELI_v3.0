"""What the user's next message says of ELI's last reply, and everything that reply rested on settled by it: its figure, the
route its message was read as, the memories shown to it and the claims it used.

The word cues settle it at once, where they decide. The loaded model reads the message against the reply when nobody waits on
it, and its reading stands. Until then the message is a row of its own (learning_replay, event "reaction"), read in a pause of
this sitting or of a later one. They waited in a list that went when ELI was closed: an owner who answered every reply within
minutes lost 61 of them in two evenings, and ELI learned nothing of 23 replies.
"""
from __future__ import annotations

import contextvars
import json
import threading
import time
from typing import Any, Dict

from eli.utils.log import get_logger

log = get_logger(__name__)

REACTION = "reaction"
_reading = threading.Lock()   # the idle worker and ELI's reflection both read them


def read(user_input: str, reply: str = "", asked: str = "", *, ask: Any = None):
    """What the user's next message says of the last reply, as the settlement reads it: disputes,
    accepts or neither (eli/cognition/correction_patterns.judge_reply), a str carrying its
    `confidence`, `by` ("model" or "words") and the word cues (`words`). With `ask` (the local model,
    correction_patterns.local_judge) the model reads the message against `reply` and `asked`; without,
    the word cues decide. Everything settled here reads this."""
    from eli.cognition.correction_patterns import Judged, judge_reply
    return Judged(judge_reply(user_input, reply, asked, ask=ask))


def settle(memory: Any, user_id: str, pending: Dict[str, Any], user_input: str, verdict: Any, revising: Any = None) -> None:
    """Settle what the last reply rested on by the label of the user's next message (read).
    Disputes: the reply's figure wrong, the route it was read as wrong, the memories shown to it not of
    use, and wrong the claims the message speaks of. Accepts: all of them right, the memories of use.
    Neither (a new request, a change of subject, the user's news, a complaint about the doing):
    nothing is settled and no memory is counted as of use; a plain no that goes on to speak of a claim
    ("no, I live in Lisbon now") still corrects that claim. `revising` is the earlier reading this
    one replaces: the figures take the later verdict; the memories, already counted on a reading of
    their own, and a surprise already noted, are not counted again. The surprises of the turn the
    reply was given in (an action that defied its chance, a correction ELI took in that turn) are
    settled with it, right or wrong; a surprise this message raised is this turn's, and the next
    message settles it, unless a later reading finds the message was no correction: then it is undone."""
    from eli.cognition import epistemics, thoughts
    from eli.cognition.correction_patterns import ACCEPTS, DISPUTES
    from eli.kernel.request_context import request_id_var
    from eli.memory.salience import surprise_ref
    label = str(verdict or "")
    corrected, endorsed = label == DISPUTES, label == ACCEPTS
    how = "correction" if corrected else ("endorsement" if endorsed else "")
    if how and getattr(verdict, "by", "") == "model":
        how += f" (judged {float(getattr(verdict, 'confidence', 0.0) or 0.0):.2f})"
    counted_before = str(revising or "") in (ACCEPTS, DISPUTES)
    ids, request_id, route, claims = pending.get("ids"), pending.get("request_id"), pending.get("route"), pending.get("claims")
    asked, asked_p = str(pending.get("asked") or ""), pending.get("asked_p")
    if ids and how and memory is not None and not counted_before:
        try:
            memory.record_recall_outcome(ids, helped=endorsed)
        except Exception:
            log.debug("recall outcome not settled", exc_info=True)
    if request_id and how:
        if asked_p is not None:
            epistemics.settle(request_id, endorsed, how=how)
        epistemics.settle_open(epistemics.RECALL, f"recall:{request_id}:", endorsed, how=how)
        thoughts.settle_prefix(f"recall:{request_id}:", "right" if endorsed else "wrong", how=how)
        if corrected and not counted_before and asked_p is not None:
            try:
                from eli.cognition.scoring import tokenize as _tok
                from eli.memory.salience import note_surprise
                note_surprise("answer", float(asked_p), subjects=_tok(asked)[:3],
                              why=f"you corrected the reply to: {asked[:80]}", user_id=user_id)
            except (OSError, ValueError, TypeError, ImportError, AttributeError, KeyError, RuntimeError):
                log.debug("correction surprise not noted", exc_info=True)
    if route and how:
        try:
            epistemics.settle(f"route:{route[0]}", endorsed, how=how, kind=epistemics.ROUTE)
            thoughts.settle(f"route:{route[0]}", "right" if endorsed else "wrong", how=how)
            from eli.runtime import readings
            readings.reacted(route[0], endorsed, memory)
        except (OSError, ValueError, TypeError, ImportError, AttributeError, KeyError, RuntimeError):
            log.debug("route not settled", exc_info=True)
    turn_id = (route[0] if route else "") or request_id
    if turn_id and how:
        thoughts.settle_prefix(f"action:{turn_id}:", "done" if endorsed else "wrong", how=how)
        thoughts.settle_prefix(surprise_ref(turn_id), "right" if endorsed else "wrong", how=how)
    here = str(request_id_var.get() or "")
    if here and revising is not None and str(revising) == DISPUTES and not corrected:
        for kind in ("answer", "claim"):
            thoughts.settle_prefix(surprise_ref(here, kind), "undone", how=how or "read again as no correction")
    if claims:
        from eli.cognition.correction_patterns import denies
        from eli.cognition.scoring import tokenize
        from eli.execution.route_contracts import _same_word
        said = set(tokenize(user_input))
        denied = denies(user_input)

        def _speaks_of(claim: dict) -> bool:
            words = tokenize(f"{claim.get('relation', '')} {claim.get('value', '')}".replace("_", " "))
            return any(_same_word(w, s) for w in words for s in said)

        for claim in claims:
            rid = str(claim.get("request_id") or "")
            if not rid:
                continue
            if endorsed:
                epistemics.settle(rid, True, how=how, kind=epistemics.CLAIM)
                thoughts.settle(rid, "right", how=how)
            elif (corrected or denied) and _speaks_of(claim):
                epistemics.settle(rid, False, how=how or "correction", kind=epistemics.CLAIM)
                thoughts.settle(rid, "wrong", how=how or "correction")
                if revising is not None and (str(revising) == DISPUTES or denied):
                    continue
                if claim.get("id") and memory is not None:
                    try:
                        memory.contradict_claim(claim["id"], by="user_said")
                    except Exception:
                        log.debug("corrected claim not marked contested", exc_info=True)
                if claim.get("memory_id") and memory is not None:
                    try:
                        memory.record_recall_outcome([claim["memory_id"]], helped=False)
                    except Exception:
                        log.debug("claim source not counted against", exc_info=True)
                try:
                    from eli.memory.salience import note_surprise
                    note_surprise("claim", float(claim.get("p") or 0.5), subjects=[str(claim.get("value") or "")],
                                  why=f"you corrected {str(claim.get('relation') or '').replace('_', ' ')}: "
                                      f"{claim.get('value')}", user_id=user_id,
                                  about=str(claim.get("id") or claim.get("relation") or rid))
                except (OSError, ValueError, TypeError, ImportError, AttributeError, KeyError, RuntimeError):
                    log.debug("claim surprise not noted", exc_info=True)


def take(memory: Any, user_id: str, pending: Dict[str, Any], message: str) -> None:
    """The user's message after a reply: settled by the word cues now, and by the model when it is next free."""
    first = read(message)
    settle(memory, user_id, pending, message, first)
    from eli.cognition.correction_patterns import local_judge
    if memory is None or local_judge() is None:
        return
    from eli.cognition.inference_broker import when_idle
    from eli.kernel import request_context as rc
    memory.log_learning_event(REACTION, input_text=message, output_text=pending.get("reply") or "", outcome=str(first),
                              request_id=str(rc.request_id_var.get() or ""),
                              metadata={**{k: v for k, v in pending.items() if k != "reply"}, "user": user_id,
                                        "as": str(rc.user_id_var.get() or ""), "session": str(rc.session_id_var.get() or "")})
    when_idle(lambda: read_waiting(memory))


def read_waiting(memory: Any) -> int:
    """The model reads the reactions that wait, oldest first, until none is left or a person needs it: the rest wait on.
    How many it read."""
    from eli.cognition import gguf_inference
    from eli.cognition.correction_patterns import local_judge
    from eli.cognition.epistemics import DAYS
    from eli.cognition.inference_broker import held_back_for
    done = 0
    if not _reading.acquire(blocking=False):
        return done
    try:
        for row in memory.learning_events(REACTION, user_id=None, since=time.time() - DAYS * 86400.0):
            ask = local_judge()
            if ask is None or held_back_for()[0]:
                break
            verdict = contextvars.copy_context().run(_read_again, memory, row, ask)
            if verdict.by != "model" and gguf_inference.last_call_held_back():
                break
            memory.drop_learning_event(row["id"])
            done += 1
    finally:
        _reading.release()
    return done


def _read_again(memory: Any, row: Dict[str, Any], ask: Any):
    """The model's reading of a kept message, settled as of the turn it was said in when it is not the word cues' own."""
    from eli.kernel import request_context as rc
    of = json.loads(row["metadata"] or "{}")
    rc.request_id_var.set(row["request_id"])
    rc.user_id_var.set(of.get("as") or None)
    rc.session_id_var.set(of.get("session") or None)
    verdict = read(row["input_text"], row["output_text"], str(of.get("asked") or ""), ask=ask)
    if verdict.by == "model" and str(verdict) != row["outcome"]:
        settle(memory, str(of.get("user") or ""), of, row["input_text"], verdict, revising=row["outcome"])
    return verdict
