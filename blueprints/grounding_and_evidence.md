# ELI Grounding & Evidence Layer

> Quick mode still returns verbatim for deterministic
> introspection; all CHAT modes now pass through the gradient orchestrator first.

The anti-confabulation system — a deterministic evidence scaffold wrapped around
the probabilistic model. This is ELI's most distinctive subsystem and the part
closest to genuinely frontier. Spans `eli/runtime/` and `eli/cognition/`.

## The core idea

For "grounded" actions (status, runtime, memory, identity, control), ELI does
**not** trust the LLM to state facts. It (1) gathers deterministic evidence from
the live system, (2) can answer directly from that evidence without the LLM at
all, and (3) when the LLM does generate, validates the output against the
evidence and rejects/repairs contradictions. The LLM becomes a phraser, not a
source.

> **Correction (2026-06-08): the "bypass" is PARTIAL and MODE-GATED — not a blanket
> bypass.** Earlier wording here and in `what_eli_is.md` ("bypasses the language model
> entirely", "without the LLM at all") overstated it. The running reality, verified
> against the engine: the deterministic verbatim return fires for a **subset** of
> actions and is **mode-gated** —
> - a small **`_verbatim_always_actions`** set (deep introspection like
>   `EXPLAIN_MEMORY_RUNTIME`) returns verbatim in **every** reasoning mode;
> - **`_deterministic_direct_payload_actions`** (status/reports + router-fast/command
>   actions: DATE/TIME, VOLUME, WRITE_NOTE, window/media/file ops, NEWS/MORNING_REPORT,
>   self-report …) return **verbatim in *quick* mode** and **synthesise in non-quick**
>   modes (`engine._bypass_persona` + `_is_grounded_control_nonquick`);
> - everything else is the model's to phrase.
>
> So the model IS in the loop for most conversational turns; the "phraser, not a source"
> principle holds where the deterministic path actually fires, not universally. A
> 2026-06-08 fix corrected the membership: the command actions were in the wrong set, so
> quick mode re-synthesised them, corrupting results ("Wrote note"→"Bought note") and
> adding latency. They are now verbatim in quick mode, synthesised in others.

## Components

### `runtime/deterministic_grounding_gate.py` (2.6k lines)
The deterministic renderer. `render_action(action, args, user_input, mode_label)`
produces a grounded answer for control/status actions directly from runtime data
(settings, runtime snapshot, DB counts, GPU line) — bypassing the model.
`install(CognitiveEngine)` wires it into the engine. `_eli_v14_runtime_data()`
assembles the live config block (model_path, n_ctx, gpu_layers, …).

> **Structure.** `render_action` is one explicit ordered pipeline: each layer is a function
> that takes the layer below it as an argument, composed by `_stack(...)` into
> `_RENDER_PIPELINE`. An action no layer handles returns a JSON surface
> `missing_deterministic_renderer` rather than a made-up answer. The layer order is pinned
> by a characterisation test that compares the rendered output of every audited action.
>
> **`_eli_last_response_confidence_v2()`** (called for "how confident are you in
> your last answer") used to return a fixed template string regardless of what
> the last response actually was — a confident-sounding self-assessment that
> inspected nothing. It now reuses `eli.runtime.last_trace.load_last_trace()` +
> `control_contracts._trace_text()`, the same real per-turn trace mechanism
> already used correctly for "what was your last message," and says plainly
> when no trace is available rather than fabricating an answer.

### `runtime/control_contracts.py` (1,426 lines)
The deterministic control path:
- `is_control_action` — whether an action is a control/status action. Which action a message asks for
  is the router's to say: nothing after routing puts another in its place (the control-contract override
  `route_control_text` was removed; a message that is only talk, and that no rule reads as a request,
  goes to chat as talk: `read_as_talk` in `eli/execution/routing/command_parser.py`).
- `build_control_evidence(engine, action, args, …)` — gather the evidence packet
  (runtime paths, DB state, bus result, trace).
- **`output_violates_evidence(text, evidence_text)`** — the gate that returns
  True when LLM output contradicts/omits the evidence; the engine uses this to
  reject a hallucinated answer. Seven concrete runtime terms (gpu layers,
  batch size, context size, cpu threads, model path, user/agent database)
  used to be blanket-exempted from this check, because evidence renders them
  under a machine-style key (`n_gpu_layers`, `model_path`...) while prose uses
  the human phrase — a plain substring match would reject a correct answer
  over spelling alone. That exemption also let the model state those exact
  values with *no* evidence backing at all. `_CONCRETE_TERM_ALIASES` now maps
  each term to every real spelling it appears under, closing the hole without
  reintroducing the false positives.
- `compact_evidence_answer` / `finalise_control_result` — assemble the final
  grounded response.

### Synthesis is validated against its evidence
`cognition/output_governor.validate_against_evidence` also rejects any figure or model designation
(`H100`, `512 GB`, `32K`) that the evidence does not contain, allowing for unit conversion; the
non-Quick compact synthesis path uses it and falls back to the deterministic evidence text.
`contracts/grounded_control.py` owns which actions never fall back to a clarifying question.

### `runtime/evidence_ledger.py` (914 lines)
A persistent SQLite ledger of evidence events: `record_event`, `recent_events`,
`actions_between` (what ELI executed in a period, per user, for the period log),
`repeated_event_signals` (detect recurring issues over N days), `status_evidence`,
`artifact_snapshot`. Gives ELI a durable, queryable record of what actually
happened.

### `cognition/epistemics.py`
A chance that means something. The reply's own figure is an index; the chance that the reply is
right is that figure calibrated on what earlier turns said of such figures (Platt scaling with a
prior toward "the score is the chance", so with nothing recorded the chance is the score). Figures
are put in the ledger when the turn meta is published (`answer_assessed`) and settled by the next
turn (`answer_outcome`: a correction → wrong, an endorsement → right). Brier score, expected
calibration error and reliability by band have one owner here; the ledger's tool-prediction report
uses them. The world's evidence confidence and uncertainty are the running means of the sitting's
chances. See `blueprints/epistemic_dynamics.md`.

### `runtime/evidence_arbitration.py` (74 lines)
`EvidenceItem` + `_score_tool_result`, used by the agent-bus confidence
aggregation: it scores a tool
result with no recorded `"ok"` field as unverified (same low score as a
confirmed failure) rather than defaulting a missing outcome to success.

### Retrieval provenance
Memory hits reach the prompt through the shared turn retrieval in `memory/retrieval.py`. Each
recalled line carries its event date and status (`memory_provenance.format_grounding_memory_line`)
and the orchestrator adds a retrieval diagnostics block (what was searched, how many items,
which time window) so ELI can say truthfully what its search did.

### `cognition/output_governor.py` (1,563 lines)
Post-generation governor: `govern_output(text, is_grounded)`,
`normalize_assistant_text`, `validate_against_evidence`, plus a family of
drift-repair functions — `strip_generic_ai_identity_drift` (kills "As an AI
language model…"), `repair_local_persona_drift`, `repair_self_user_confusion`
(fixes the model conflating itself with the user), `clean_response_style`. The
last line of defence before text reaches the user.

### `cognition/grounded_status.py` (565 lines)
`direct_grounded_answer(user_text)` — fully deterministic answers for identity /
memory-inventory / status questions, assembled from the DBs
(`format_user_identity`, `format_memory_inventory`, table distributions). No LLM.

### `runtime/grounded_remediation.py` (1.7k lines)
The failure→repair loop. When an action fails (app won't open, path missing,
browser/IDE absent), it: `diagnose_app/path/browser/ide` → `build_repair_plan`
→ `offer_for_result` ("want me to install X?") → `handle_confirmation` (consumes
yes/no) → `execute_pending_plan`. Stateful pending-repair tracking +
`explain_last_failure`. This is what makes failures conversational and
recoverable instead of dead ends. An install is offered only when a package source on the
machine has the thing (`build_install_candidates` asks each one). When none has it the reply
says so and, for a short name, asks whether to open its website instead: "open nasa" used to
end "Would you like me to download/install it?", and a yes ran the same lookups again. Words
with spaces between them name no package, so no package source is asked about them.

While an offer waits, "install X" / "download X" / "get X" answers it only when X is what was
offered (`names_the_offer`, which the router's pre-pass and `try_handle_query` share); "get the
news at 7am" or "install plugin notes" routes as itself. The orchestrator hands every chat
message to `try_handle_query(..., chat=True)` first: there, past the waiting offer, only what
names an application this machine has or a package source offers is answered, and never "get
..." or "open/run/launch/start ...", which the router reads itself ("get me a sense of how tides
work" was answered "Could not open me a sense of how tides work").

## How it fits the pipeline

1. Router classifies action. Control/grounded actions enter the deterministic
   path.
2. `build_control_evidence` gathers facts.
3. PHASE45 deterministic bypass: for many status actions `render_action` /
   `direct_grounded_answer` answer **without** the LLM.
4. If the LLM generates, `output_violates_evidence` + `validate_against_evidence`
   gate it; `govern_output` cleans drift.
5. `grounded_remediation` handles action failures with an offer/confirm loop.
6. `evidence_ledger` records the event for future `repeated_event_signals`.

## Honest assessment

- **Strong (genuinely):** very few local-LLM projects build a deterministic
  evidence layer at all, let alone one this thorough — direct-answer bypass,
  output-vs-evidence rejection, drift repair, a persistent ledger, and a
  conversational remediation loop. This is the subsystem that most justifies the
  "frontier" label.
- **Weak:**
  1. The gate file is still 2.6k lines with many version-named helpers (`_eli_v9_*`, `_eli_v14_*`);
     the layers are ordered explicitly now, but the helpers wait to be folded into fewer, named modules.
  2. **Overlapping surfaces** — `grounded_status`, `control_contracts`,
     `deterministic_grounding_gate`, and the `runtime/*_response` / `*_surface`
     modules all render grounded answers with partial overlap. The boundaries
     between "who renders the final grounded string" are blurry.
  3. Confidence/grounding is heuristic (additive score + threshold +
     `output_violates_evidence`), not a formal proof — fine, but it's a gate, not
     a guarantee.

---

## ELI's account of its own behaviour (`cognition/self_claims.py`, 2,534 lines)

Routing, retrieval and escalation run before the model is called and never reach it, so asked
"why did you search the web?" a model can only invent. Live, a 35B model blamed "vector search
drift", offered a `verbose_media_logging` setting and an `action_logs` table that do not
exist, and said "the audit trail is now active" for logging that was always on.

- **The turn record.** Each turn notes what the pipeline did (`request_context.note_turn_fact`):
  the rule that routed it, a downgrade to chat, what retrieval found, whether it escalated to
  the web and why, every action that ran (for a message of several commands, the words of each
  step, the action it became and the rule that matched it), how often the model ran and on how
  many prompt characters, how long retrieval took (`memory/retrieval.retrieve_for_turn`) and, for
  each model call, its prompt tokens and the seconds spent reading them, the tokens written and the
  seconds spent writing them, and any wait for the model behind other work (`gguf_inference._CallTiming`:
  llama.cpp's own counters where it keeps them, read while the call holds the model so another call's
  work is never counted as its own, measured otherwise; read before the call had the model, a
  background job's decode made a 12.6 s reply 97 s of reading, and the batch planner sizes from these; used only
  when they fit in the time the call held the model, as the first call after a load on two cards counted
  118 s of reading in a 50 s call). `describe_turn` writes that into the
  turn's signed audit row (`orchestrator_audit_ledger`), the timing before the longer parts since the row
  is cut to a fixed length, so the row answers "why did you do that" and "why did that take so long" later.
- **Asked about itself, ELI is handed the record.** For a question or complaint about its own
  behaviour (`asks_about_own_behaviour`), the orchestrator puts the recent audit rows, each
  paired with what the user asked, at the top of the context. Direct questions about the last
  turn ("why did that take so long", "what did you just do", "why did you search the web") are
  answered from those rows (`ROUTING_FAULT_EXPLAIN`): the model words the answer from the rows
  alone and is held to them, in every mode, and the rows themselves (or a diagnostic packet) are
  shown only when the person asks for the trace or the raw output (`control_contracts.EXPLAINED_IN_WORDS`,
  `asks_for_raw`). A request said outright in the same message ("what is wrong with you?? search
  for the new film!") is carried out: the router's route is what runs, and nothing after routing turns
  it into a diagnostic. None of these turns is ever escalated to a web search.
- **Asked about its own speed, model, hardware use or load** (`asks_about_own_runtime`: "how could that
  response take 2 minutes?", "why were none of the layers loaded?", "how many active parameters does
  your model have?"), the turn is about ELI as above, and the model is also given the loader's report of
  the load in force and the model file's own facts (`truth_report.load_record_lines`, through
  `live_reads.live_facts`): architecture, layers and the output head, parameters in all and, for a
  mixture of experts, the share each token goes through (`gguf_sizes.model_facts`, counted from the
  tensor table), where the layers went on each card and how much each card had free when the plan was
  made, the experts kept in RAM by layer and size, the context and batch with what was asked, and every
  note the load plan made (a context past the trained length, nothing fitting the memory free). GPU_STATUS
  (`system_intel.gpu_use_facts`) and the inference runtime report (`deterministic_grounding_gate._inference_runtime_lines`)
  give the same lines, and asked how long ELI took they also give the last turns' timing from the record
  (`self_claims.speed_record`). Live, without them, ELI said "20 billion active
  parameters" of a model with 3.45 billion per token, "41/48 layers" of 40 and the output head, "the 2
  minutes is your retrieval time" of a 248 ms retrieval, and that its cards "do not support more than one
  layer per GPU".
- **A question about something already said is about the conversation.** "When was that, in
  that conversation?", "your long response above", "the response from you"
  (`correction_patterns.refers_to_earlier_reply`) are never web-searched; the history block
  then gives ELI's earlier replies whole instead of cut to 280 characters, and a correction
  that asks one (`that is not true, what day is that from?`) leaves the correction shortcut,
  which only sees the last exchange, for the full pipeline.
- **A report from the record answers a sentence that asks for it.** The rules for ELI's records
  (the outcome log, the last response's trace and metrics, the voice list) read their words in one
  sentence that asks, tells or names what is wanted (`self_report._sentences_that_ask`); a sentence
  ends at a stop inside a closing bracket too (`command_splitter.sentences`). "your logs are still
  saying that you are speaking the reply, but i am not hearing anything" got the last-response dump,
  and a complaint about the wake word the outcome log; both are answered as what they are.
- **A question or an offer says nothing is so** (`_asks`): neither is cut as a cause the record does
  not carry; an offer that points back ("want me to run that now?") right after a sentence was cut goes
  with it. On 2026-12-01 a reply lost its offer and its own account of a dump this way, kept a false
  figure, and read as a stiff list.
- **The claim check** (`gate_stream` on streamed replies, `drop_invented_self_claims` in
  `govern_output`). A sentence is dropped when it reports a change nothing made ("logging is
  now active", when no action ran); promises a standing change a reply cannot make ("no web
  search from now on"); names a setting, table, module or file ELI does not have (checked
  against the real actions, settings, tunables, tables, modules and the filesystem); proposes
  a fix ELI has no action for; or, on a fault question, explains a cause the record does not
  carry (most of the sentence's content has to be written in the audit rows or the period
  log; an account of the conversation itself that names no part of ELI, "that's because I
  dumped the internal state to answer your question", is not held to it); or names a maker other than the one the shipped licence names (`license_info.made_by`,
  also given to the model as WHO MADE YOU). A sentence whose specifics (a file, a figure) are all
  in the live facts (the loaded model file, the load as the loader reported it) states what is true
  and is kept: "I am running on <the loaded model>" is not a claim to have done something. On a turn
  about ELI, and in any sentence that speaks of its own model or load, figures and causes are held to
  the load, the model file and the record's timing (`runtime_claim_fault`; a size holds only as a size
  the load or a reading states, number and unit, so "~32GB total VRAM" on two 8 GB cards goes even when
  "32" stands elsewhere in the evidence): a count of parameters,
  layers, experts, a context or a batch must be one of the load's (as rounded where it is written) or
  the user's own; a speed must be one the record timed; a time put on a part of the turn must be that
  part's time, and one put on a part nothing measured (disk, loading, the databases) is dropped; a part
  named as the bottleneck must be where the time went; a limit put on the hardware needs the record's
  own limit (what fitted the memory free when the plan was made); and upkeep advised as a cure
  (VACUUM, rebuilding indexes, clearing a cache) needs a basis in the record like any cause. A
  sentence that rests on a dropped one ("That is why...", "Want me to run that now?")
  goes with it, and a heading left with nothing under it is removed. ELI's own earlier
  replies are never counted as evidence. Code blocks are never touched. On every turn, not only
  when ELI is asked about itself, a sentence is also dropped when it says ELI wrote or put a file at
  a path, or that a file is at a path, and nothing is there (`_put_nowhere`; telling the person where
  to put something is not checked); when it says its answer comes from a search and no lookup ran
  this turn (`_FROM_A_LOOKUP`: a search or fetch among the actions carried out, or a search the grounding
  escalation made itself, which it notes as `escalation_looked_up`; that the turn escalated is not one, since
  offline the escalation answers from the model's own knowledge); when it sets out output as a search's or
  a tool's ("[SEARCH RESULTS]", "**Web search results:**", "Tool output:": a label naming a search, tool,
  lookup or retrieval and what it
  returned, in brackets or before a colon) and nothing ran this turn, with the lines under the label (to a
  heading, or to a paragraph that is not one more item or field of it) and a conclusion drawn from them
  ("Based on these results, ...") (`presents_output`); when it asks to be waited for ("Please allow me a
  moment.", "Give me a second.", "Bear with me while I pull that up.") with nothing running and no promise
  in the reply that the follow-through carries out (`asks_to_wait`: a wait that names its work, "give me
  a moment to verify that", is a promise, and `action_commitment` runs it or says nothing ran for it). The
  follow-through runs on a streamed reply only (the engine notes `stream` on the turn): in a reply returned
  whole a promise backs no wait, and a wait that names its work goes like any other; and
  when it places a weekday against now and the clock says
  otherwise ("a fresh Monday looming in six hours" late on a Monday: `query_planner.wrong_day_now`),
  except in writing the person asked for (a story, an example). A reply is judged once: what the
  check served, its own closing notes, and the reply shown at the end of the turn are settled
  (`self_claims.settle`), so the stored and the spoken copy take it as it is. Speech runs after the
  turn with no record of its own: judged again, "Playing ... on Spotify." after the song played was
  taken for a claim nothing backed, and the check's own note was read aloud instead. A new turn
  starts with nothing settled.
- **A reply that fails is said again.** When too little is left, it said it did what was asked and had
  not, or its answer was output nothing produced with too little kept after it (live: "I apologize for
  the delay in responding." was all that stood before "[SEARCH RESULTS]"), the model gets one more go
  from what actually happened (`gate_stream(rewrite=)`,
  `engine._say_in_own_words`), and the new text has to pass the same check. Only what it adds is
  served: told to go on from what it had said, the model wrote its last paragraph out again, and it
  was shown twice (`not_said_yet`). The record's own line is for
  when no model is loaded or the second reply fails too. Hedges go through the same wording. It is a wording
  of known facts, so it is written without reasoning first, whatever the Think button says. A reply that
  denied the record of a period and told it all the same stands as it is.
- **What an answer was written from counts as evidence.** A report told in words is held to that report
  (`note_evidence`): its causes, its terms and the counts in the load plan's own notes. So is what shell
  commands printed in this conversation, read from the ledger, where ELI's own words never go. The check runs before
  the reply is shown: for reports told in words it used to run only on the stored copy, so the screen kept
  sentences the check had cut.
- **What a message brings** (`cognition/supplied_in_message.py`). A question that holds its own facts
  skips the web and the intent model; text quoted or called material is never read for orders; sums and
  date offsets are worked out and handed to the model (`live_reads.live_facts`), which is not a calculator. A
  message about ELI's databases is given where this install keeps them, read from its paths at that moment.
- **What backs a claim** (`_Check._backed`). An action that ran backs a sentence only if it changes
  something, shares a word with the sentence, or the sentence is about reading. A memory lookup does
  not back "I am starting the job". Also dropped: saying it cannot read what it can (`_DENIES_A_READ`),
  saying it is changing its own code when nothing did (`_CHANGING_ITSELF`).
- **Turns that went wrong without an error** (`self_improvement.note_turn_anomalies`). A rejected reply,
  an action turned into chat, a dropped claim and an unkept promise go on the failure record, so
  self-analysis sees them; every one of those turns reads "ok" in the ledger. Each is written as its kind and the
  rule broken, never the turn's own words: every check that cuts a sentence gives its reason as a rule without this
  reply's names and figures (`self_claims.Reason`), so "says a file is at {path}, and nothing is there" is one failure
  counted each time it happens, whichever file it was. What was said, why it was cut and the turn are in the
  failure's context with what it takes to ask that reply again (`self_claims.replay_case`: the request, the system
  prompt and prompt it was asked with, the check's evidence and what ran); a rejection names the turn it rejects and
  keeps that turn with what the person said of it, an unkept promise the action it needed. A mistake made three times becomes a reply lesson, tried on a replay of those
  turns before it is shown (runtime_planning_world.md, Lessons). Forgetting a memory takes what was made from it out
  of the failure record too.
- **A reply cannot say it did something when nothing ran.** On a turn in which no action was
  carried out, a sentence is dropped when it reports an act on the machine: "I've opened ...",
  "Spotify is opening now", "Scanning `/path` ...", "(Waiting for system execution
  output...)", "Project `X` initialized.", "Queueing *X* and letting it rip." (a name in quotes,
  backticks or Markdown emphasis is pointed at alike) The verbs are the ones a command starts with, less
  the work a reply does in its own words ("I've summarised it below" is the reply doing what
  it says). A lone "Done." is judged by what follows it: before another such report, or with
  nothing after it, it goes; before something the reply wrote, it stays. The reply then ends
  "Nothing was carried out in this turn." When the user's own commands did run in the turn
  (a message of commands and talk), their results are in front of the model and it may refer
  to them. A fix said to have been made "so it won't happen again" is dropped on any turn.
- **Saying what ELI just did is a question about it.** "then you just stopped spotify", "you
  just maximised your GUI, not the browser", "what just happened?" are held to the record
  like "why did you ...": the last is answered from the ledger with no model call.
- **A day in a reply has to be a day with records.** For a question about a period, a sentence
  that puts something on a day with nothing recorded is dropped. "this morning", "earlier
  today", "yesterday" and "last night" are days too, and the message being answered does not
  count as a record of its own day: asked about the past week, ELI had put Thursday's songs
  down to "this morning" in the day's first conversation.
- **The self-model says so too.** The live self-model line states that logging is always on
  (every action in the evidence ledger, every turn in the audit chain) and is not something a
  reply can change.
- **ELI's diagnoses are not the user's facts.** A session summary's "current work" is stored as
  the user's project only if the user's own words carry it; text they quote back from ELI
  does not count, and work that is about ELI itself is not stored.

## Behaviours that keep answers grounded
- **Admin and persona actions are explicit only.** The LLM intent resolver cannot choose
  `SET_USER_NAME`, persona locks, tone and voice changes, memory deletion, plugin or MCP
  changes, self-patching, shell or training actions (`llm_intent._EXPLICIT_ONLY_ACTIONS`);
  only a router rule matching the user's words can. A guessed `PERSONA_LOCK_CLEAR` once ran
  before the turn was downgraded to chat.
- **A name is set only by a declaration.** One extractor
  (`identity_validation.extract_explicit_identity_facts`) is shared by the router, the
  knowledge graph, working memory and the executor; hypotheticals and negations ("if my name
  is listed as unknown...", "my name is not listed") set nothing.
- **Self-patch only patches what it can ground.** `generate_code_patch` extracts the target
  file from the error traceback; when a failure has no in-project file (e.g. an HTTP/connection
  error, "No commands to run"), it used to ask the model anyway, which **invented** a path
  (phantom `api_client.py`) that then failed to apply. It now returns `no_groundable_file` and
  routes the failure to goal-autogenesis / self-heal instead; when a file IS grounded it is
  **pinned** in the prompt so the model can't drift to a different path.
- **Talk never reaches the resolver:** every rule reads a message first ("what's new?" is the news,
  "thanks" has its own route); what they leave to the chat fallback, if it is a remark, a complaint or a
  greeting, is read as talk by the command parser (`read_as_talk` in
  `eli/execution/routing/command_parser.py`, at the end of `route()`, before the misspelt-word guess)
  and goes to chat, not to the `llm_intent` resolver. The engine takes the same route (the turn's one
  routing, `_route_once`); it has no greeting fast path of its own. What the resolver picks for a
  message that does tell ELI to do something is held to `route_contracts.fits` (an action that changes
  something needs a sentence telling ELI to do it).
- **Banter guard:** the `llm_intent` resolver occasionally maps playful input to a generative
  action; the engine now downgrades GENERATE_SCRIPT/PROJECT/DOCUMENT/CODE_SOLVE to CHAT when the
  text carries no create-intent keyword (real "write me a script" is preserved).
- **Compact grounded synthesis carries a VOICE primer** (pulled live from the canonical persona)
  so factual/introspection answers sound like ELI without losing the EXACT-FACTS contract that
  pins every number/path/table/DB to the evidence.
- **The clock and the calendar are facts in the prompt.** `evidence_format.time_facts` works
  out every clock time the user's message names against now ("7.30pm = 19:30 today, 10 h 24 min
  from now"), and `agenda.prompt_line` lists what is on the calendar for the next 36 hours. A
  question about either is never escalated to a web search
  (`grounding_escalation`: `asks_date_arithmetic` or `agenda.about_agenda`).
- **A compound time question is not answered with the clock alone.** "what time is it and how
  long until the presentation?" goes to the model with those facts instead of to `TIME`.
- **The profile holds what the user said about themselves.** `profile_extractor.
  purge_software_talk` runs at start and removes profile rows that are ELI's own
  troubleshooting stored as facts about the user ("currently frustrated with ELI's memory
  retrieval"), then rebuilds the user model from what is left.
- **A report about ELI answers a question about ELI.** "help me with my essay" is a request
  for help, not for the capability list (`HELP` needs a bare "help" or a question about
  commands). "what is a knowledge graph" and "how does memory work in the brain" are questions
  about the world, not about ELI's memory (`EXPLAIN_MEMORY_RUNTIME` needs ELI as the subject or
  an unmistakable reference to its own stores). "how do i improve my memory" is about the
  user's own. A duration ("in 20 minutes") is not a complaint about speed.
- **A word on its own is not the user's name.** A lone capitalised word set the name
  ("Dublin", "Tuesday"). It does so only when ELI's last message asked what to call them.
- **A day says what a request is about, not when to do it.** "plan a study session for
  tonight" and "check the weather for tomorrow" are answered now. A background job needs a
  clock time, a delay, "overnight", a named report, or a word that asks for it later
  (`_EXPLICIT_WHEN_RX`, `_DEFER_RX`); with one, "build me a script at 2am" and "run the test
  suite tonight" are queued instead of run on the spot.
- **Asked about tomorrow, the weather answer is tomorrow's.** `GET_WEATHER` returns the
  forecast for the day named, not the current conditions; with no place it asks "Where?" once
  and remembers the answer for the session.

## Deterministic reports are surfaced verbatim; examiner correctness
- **Verbatim guard for deterministic grounded reports.** `_get_chat_response` now returns the
  EXAMINE_CODE tiered report and the FILE_AUDIT file-count VERBATIM when they appear in the
  evidence, and surfaces the FIX_FILE success event as a real outcome — instead of letting the
  quick chat path re-narrate them. This killed three live confabulation classes: EXAMINE_CODE
  inventing "findings" that were actually existing code comments; FILE_AUDIT inventing
  files-with-bugs that don't exist; FIX_FILE narrating "I cannot fix" after it had already
  written the file.
- **Examiner correctness (`code_examiner.py`).** Tier-2 now drops pyflakes star-import noise
  ("may be undefined, or defined from star imports" — ~800 false positives on the GUI → 0).
  Tier-3 reviews the WHOLE file in line-correct windows (was only the first ~MAX_FILE_CHARS, so
  god-files were ~90% unreviewed), each source line prefixed with its REAL number, and rejects any
  finding citing a line outside the shown window (kills the "engine.py:132 undefined 'ov'"
  hallucination class — line 132 is `or result.get("error")`).
- **Routing:** "is there any issues with the files?" / "check the code for bugs" now route to
  EXAMINE_CODE (the real examiner), not FILE_AUDIT; fix-intent ("fix the bugs in foo.py") stays
  FIX_FILE.


## News topic deepen (grounded, not guessed)

After a `NEWS_FETCH` briefing, a follow-up like **“go deeper into the transformer
story”** must not route to open `CHAT` and let the model invent details. The briefing
is kept as a list ELI gave (`runtime/pending_proposal.py`); the follow-up is read for
the item it names (`action_commitment.extract_deepen_topic()`, or a pick by number or
title) and the list's own follow-up action is run on that item: the same live fetch
path as the original briefing.

A complaint that ELI guessed is recognised by `correction_patterns.is_news_fetch_complaint`.

---

## Challenging a grounded answer must re-check it, not confabulate a new one

After a grounded action (`RUNTIME_AUDIT`, `RUNTIME_STATUS`, `GPU_STATUS`, `MEMORY_STATUS`, and
~20 other status/diagnostic actions), a detail or challenge follow-up must rebind to the *same*
action for a fresh evidence pull, not fall through to open `CHAT` — that lets the model
free-associate over whatever it remembers saying, and a skeptical push ("you sure about that?")
can make it retract a correct answer and invent a wrong one instead
(`_eli_phase19_rebind_grounded_followup` in `engine.py`). Two ways this can silently not fire:

- the follow-up's wording doesn't match `_ELI_PHASE19_CHALLENGE_FOLLOWUP_RX` / `..._DETAIL_...RX`
  ("and you think the maths checks out??" wasn't covered until it was reproduced live — GPU_STATUS
  correctly explained requested-vs-effective GPU layers, then confabulated a different, wrong
  breakdown when challenged in exactly this phrasing);
- the prior action isn't in `_ELI_PHASE19_GROUNDED_FOLLOWUP_ACTIONS` — `GPU_STATUS` and most of its
  sibling status/diagnostic actions were missing from this set entirely, despite publishing
  `grounded=True, evidence_used=True` through the identical `_publish_last_response_meta` call site
  as the actions that were already covered.

`tests/test_phase19_grounded_followup_truth_lock.py` pins both the regex and the action set
against the live failure.

## History is not discarded before the budgeter sees it

The old memory-evidence module capped recent-history pulls silently; it was removed and shared
turn retrieval (`memory/retrieval.py`) replaced it. The user-facing setting
`cog.mem_recent_turns` (default 24, maximum 80) and `cognition/context_budget.py` now decide
how much history and memory enter the prompt, and a recall question keeps a floor of a third
of the window for memory context.

## The time is stated once, and the brief changes only where the turn does (3.0.199)

Four prompts each wrote the time in their own words: the brief, both closing blocks of
`_build_enhanced_system` and the greeting and correction prompts, so a reply prompt said it twice
and only one wording was held to the real parts of the day. `reflection.clock_line` is now the one
statement, built from `part_of_day`'s own table of hours, and each prompt carries it once in its
closing lines. The brief no longer repeats the message (it is the prompt's last turn): with the
message and the clock among its first lines, every turn's prompt parted from the previous one
there, and the model read again what had not changed. A brief cut to fit (`_cap_text`) ends at a
line (`context_budget.head_within`): cut at a character count on a 4096 window, it handed the
model a fragment and none of its facts. On 37 replayed turns at a 4096 window, 6% less of each
prompt is read again and every recall fact is still in the prompt. A persona head of a fixed
share of the window for small models was measured too, and dropped: it lost a recalled fact and
read more.

## Retrieved evidence can't be cut away by an oversized-prompt truncation

Getting evidence into `_build_enhanced_system`'s SITUATION BRIEF / CONVERSATION HISTORY blocks
is not enough — if the assembled system prompt then overflows the model's context window,
whatever truncates it back down to size has to know where the evidence lives, or it can cut the
one thing the whole grounding pipeline exists to protect.

`_get_chat_response`'s hard prompt-size guard used to slice the oversized prompt by raw
character position: keep the first half, keep the last half, drop the middle. Its own comment
claimed this kept "the grounded-evidence tail (appended last)" — wrong. `_build_enhanced_system`
actually writes SITUATION BRIEF and CONVERSATION HISTORY between the persona head and a closing
block of generic RESPONSE DISCIPLINE rules, so on a heavily-retrieved turn (a large brief plus a
large history) the blind slice could land past the evidence block on both ends, keeping only
persona boilerplate and rules with zero retrieved memory inside them. A chain-of-thought turn hit
this live: retrieval genuinely found real memory (11 items in the time window, 36 turns, 4575
chars assembled), but the truncated prompt handed to the model contained none of it, and the
final answer truthfully — from what it was shown — denied any relevant memory existed.

`_truncate_system_prompt_preserving_evidence` (`kernel/stages/generation.py`) fixes this by
finding the SITUATION BRIEF / CONVERSATION HISTORY span first and keeping it whole; only the
persona/rules head and the closing-rules tail around it get shrunk, and evidence itself is only
trimmed (head+tail, within itself) as a last resort. It's wired into both truncation sites in
`_get_chat_response` — the broker path and the no-broker direct-GGUF path — which is the only
place any of the four algorithmic reasoning modes (chain_of_thought, tree_of_thoughts,
constitutional_ai, self_consistency) generate text; `quick` mode's separate streaming path
(`_trim_enhanced_system_for_stream`) already trimmed history in place rather than blindly, so it
was never exposed to this. See `tests/test_evidence_survives_prompt_truncation.py`.
