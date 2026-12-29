# Tool calling and computer use

Two capabilities that turn ELI from an assistant that *describes* actions into one that
takes them and can prove it. They share a single design commitment: **an action ELI
cannot actually perform must be impossible to claim**, not merely discouraged.

See `mcp.md` for the Model Context Protocol integration, which has its own page.

---

## 1. Grammar-constrained tool calling

`eli/cognition/llm_intent.py` resolves free text to one of ELI's real actions. It used
to ask the model for JSON and then salvage whatever came back — hence the markdown-fence
stripper and the `{.*}` regex still visible in its parsing path.

That salvage had three failure modes:

| Failure | What the model emitted | Old result |
|---|---|---|
| Fenced output | ` ```json {...} ``` ` | stripped by regex, usually recovered |
| Truncation | `{"action": "OPEN_APP", "args": {"path": "/very/long/…` | unparseable → CHAT |
| Invented action | `{"action": "ORDER_TAXI"}` | not in catalogue → CHAT |

Each collapse to CHAT is worse than it looks: the model, having decided it was going to
do the thing, then *narrates* doing it. That is the exact confabulation ELI is built to
prevent.

Now a GBNF grammar is built from the live catalogue and passed to the decoder:

```
root    ::= "{" ws "\"action\":" ws ( "\"CHAT\"" | call ws "," ws "\"confidence\":" ws sure ) ws "}"
call    ::= ( "\"DATE\"" | … ) ws "," ws "\"args\":" ws args1x | ( "\"OPEN_APP\"" | … ) …   (every real action)
```

An invented capability is now *unrepresentable* rather than rejected after the fact,
and the JSON cannot be malformed or truncated mid-object.

Notes:

* `CHAT` is admitted alongside the catalogue even though it is an internal action.
  Omitting it would make ordinary small talk unrepresentable and force every greeting
  to be answered as a command. It ends the answer, since nothing is read after it.
* The grammar is cached on a hash of the sorted action names, so it is built once per
  distinct catalogue rather than per turn.
* The answer is always the likeliest one, so the tokens are held to the grammar likeliest first
  (`cognition/held_answer.py`): llama.cpp holds the whole vocabulary to it at every token, which was
  most of the time a reading took. The answer is the same.
* How sure a reading is, is the chance the model gave the action's name (`gguf_inference.chance_written`),
  not the figure it writes about itself, which is about 0.95 for right and wrong ones. What became of earlier
  readings corrects that chance (`epistemics`, kind `route`), and one more likely wrong than right is not
  carried out.
* An action takes only the arguments its catalogue entry names (`takes`), each one value unless
  the entry says it holds `many`, so a small model cannot write a table where a file name goes.
* With an Ollama model the same rule is sent as a JSON schema, which Ollama holds the answer to.
* A file or folder in the answer is held to what the user said (`named_files.as_said`): a folder
  nobody named and an ending nobody said are left out, and a file nobody named is asked for.

---

## 2. Computer use — the closed loop

`eli/execution/effectors/computer_use.py`, action `COMPUTER_USE`.

Every primitive already existed: `SCREEN_READ_ANALYZE` (vision + OCR), `SCREEN_LOCATE`
(find a thing, get coordinates, optionally click), and `os_controller`'s mouse, keyboard
and clipboard. What was missing was the loop binding them, so a goal spanning several
steps could only ever be answered with one screenshot and a description.

```
observe ──► decide ──► gate ──► act ──► verify ──┐
   ▲                                             │
   └─────────────── repeat until ────────────────┘
        DONE · ABORT · budget · timeout · stuck
```

* **observe** — one honest look (`SCREEN_READ_ANALYZE`), reduced to a digest used to
  detect whether anything actually changed.
* **decide** — one step, grammar-constrained to a closed vocabulary:
  `LOCATE_AND_CLICK`, `TYPE_TEXT`, `PRESS_KEY`, `WAIT`, `DONE`, `ABORT`. An invented
  step degrades to `ABORT`.
* **gate** — every step passes `authority_gate.check()` before it happens; a gate that cannot decide refuses.
* **act** — through the existing, already-gated primitives.
* **verify** — re-observe. A step that neither succeeded nor changed the screen counts
  as no progress; three in a row stops the run.

Bounds: 12 steps by default (40 max), a 180-second wall clock, and the no-progress
detector. `ELI_COMPUTER_USE=0` disables it entirely.

The report lists what actually happened, step by step. A click that was attempted but
did not land is reported as failed — `SCREEN_LOCATE` distinguishes *found* from
*clicked*, and the loop never upgrades one to the other. A claimed click that never
landed leaves the user believing their machine is in a state it is not, which is the
most expensive form of confabulation ELI can commit.

---

## Failure reporting

A click that misses, a model that cannot be reached, a step budget that runs out — each
returns its real reason. Reporting an action as done when it was not is the failure mode
both of these features exist to make impossible.
