# ELI Runtime Surfaces, Planning, World, Tools & Plugins

> S12 learning via `learning_coordinator.py`; goal
> autogenesis feeds the proactive stack. Task records gained an explicit resume path
> and a World bridge (ported from v2); habit learning is now gated against ELI's own
> automated actions.

The remaining subsystems: the `runtime/` response/introspection surfaces, the
proactive planning layer, the "world"/autonomy model, and the tools + plugin
system.

## Runtime surfaces (`eli/runtime/`, the response/introspection group)

Beyond the grounding/evidence core (`grounding_and_evidence.md`), `runtime/`
holds a large family of modules that render user-visible answers and introspect
the live system:

- **Introspection**: `runtime_snapshot.py` (what the model in use was loaded with), `last_trace.py`,
  `routing_explanation.py` (why a request was read as it was).
- **Response assembly**: `final_response_provider.py`,
  `response_contracts.py`,
  `user_visible_response_surface.py`.
- **Personal memory surfaces**: `personal_memory_clean_response.py`,
  `profile_extractor.py`.
- **Status**: `frontier_status.py`, `reasoning_status.py`, `truth_report.py`,
  `reflection.py`.
- **Operator feed**: `operator_feed.py`,
  `operator_state.py`.

> **Over-fragmentation flag (the headline weakness for this group):** there are
> ~15 closely-related modules here doing "render a grounded user-visible
> answer / introspect runtime" with overlapping responsibilities (three
> `personal_memory_*` renderers alongside the response-contract and
> user-visible-surface modules).
> This is the clearest "added beside, not folded in" cluster in the codebase and
> the prime consolidation target — it should collapse to a handful of well-named
> modules with clear ownership of "who produces the final string."

## Planning / proactive (`eli/planning/`, 5.2k LOC)

Background cognition + goal/queue machinery:
- `proactive_daemon.py` (1.6k) — the **self-improvement / proactive** loop. Uses
  a two-DB split: reads user-facing memory/conversation from the **user DB**,
  writes proactive observations/improvements/errors to the **agent DB** (keeps
  ELI's own machinations out of user recall). Background thread.
- `autonomy_scheduler.py` — one tick: the goals that fell due are asked about or worked on, what waits for the
  owner is filed for attention, and in `goal_driven` mode ELI decides whether to update or train itself. No
  clock drives it. The daemon ticks after the owner's turns, in the pause that follows, and when a goal falls due
  (`goal_store.next_due`). A newer release is looked up once in a run of ELI and scheduled once for each release.
  Training is scheduled when a target has reviewed examples it was not trained on yet, told by a hash of its
  example file: "ready" used to mean only that the programs and the base model were there. Both go through
  `schedule_request(kind=...)`, with the same gates as when the owner asks.
- **Notices are told once** (`attention_queue.append_attention(about=, news=)`): the same thing is not filed again
  until what it says changes, or it stopped being so in between (`no_longer`). Time windows used to decide this.
- `goal_store.py`, `proposal_queue.py`, `proposal_adapters.py`,
  `attention_queue.py`, `jobqueue.py`, `operator_goal_actions.py`, `habits.py` —
  goal persistence, capability-proposal queue, attention prioritisation, a job
  queue, and habit scheduling.
- **Routine detection** (`habits.py`, `routine_stats.py`): app launches are clustered on the
  clock as a circle (neighbours within 30 minutes join, across midnight too), so 08:58 and 09:02
  are one routine. A routine needs launches on at least three distinct days. `detect_shift` flags a
  routine whose recent times sit an hour or more from the earlier ones, and `detect_lapse` flags one
  that stopped, judged against the days the person was active at all; each is recorded once as an
  observation and never changes a rule you enabled. `detect_habits` returns
  `{suggested, shifts, lapsed}`. The scheduler keeps its run keys on disk so a restart in the same
  minute does not run a habit twice, and a plain-text reply from the engine is reported as unverified
  rather than as success.
- **Lessons** (`runtime/lessons.py`): changes to how ELI works, each with a trigger, evidence, proposed change,
  predicted outcome and an expiry, kept only while the record bears it out. Each is shown only where it can change
  what is done, checked only by what it was shown for, and judged against how that went before it by the one test
  (`epistemics.compare`): shown worse, it is retired; shown no worse, it is renewed when it expires; shown neither,
  it expires. Three kinds come from what ELI did:
  - **Action lessons**: a failure that recurs (same action, same error, three or more times). The planner choosing a
    step of ELI's own work among actions is shown the lessons of those actions (`for_choosing`, in `next_step`'s
    action question), and the step's outcome checks those it was shown for the action it chose (`observe_step`). A
    lesson is scoped to the argument names all its failures shared, and one learned on a sibling action with the
    same failure category is shown too and counted apart, so `transfers()` says whether the advice held elsewhere.
  - **Reply lessons** (`REPLY`): a mistake the reply checks keep catching, three or more times (one failure per
    rule broken, `note_turn_anomalies`). Each time it is made, the failure keeps what it takes to ask that reply
    again: the request, the system prompt and prompt the reply was asked with (`reply_prompt`), where the reply
    lessons go in it, and what the check was given; the last five are kept. Before a lesson is kept it is tried in
    ELI's idle time with the model (`try_reply_lesson`): each of those turns is asked again as it was asked, greedily,
    without the lesson and with it, and judged by the same check. Two wordings are tried, the model's own general
    instruction and the check's wording of the rule, and the first that makes the replayed turns make the mistake
    less often is kept. When no turn could be replayed, or the replay made no mistake without the lesson either,
    nothing was tested, and the rule's wording goes to the live check; when no wording helped, the lesson is kept
    retired and never shown. A lesson in force goes in the part of the system prompt that stays the same from turn to
    turn (`reply_brief`), and each turn it was shown for is checked by that turn's own reply check
    (`observe_reply`). Its baseline is the share of turns that did not make the mistake.
    A reply the person rejects in their next message (`correction_patterns.rejects_reply`) is a reply mistake too.
    Each conversation's last turn is kept until its next message (`self_improvement._LAST_TURN`), so the rejection
    keeps that turn's request, prompt and reply with what they said of it. No check has a rule for it, so its lesson
    is the model's wording or none; on the replay the model judges each new reply against what they said (SAME or
    FIXED, with a quote from the reply that must be in it, or it is not counted). When no wording comes, it is tried
    again once they reject another reply. Such a lesson is checked by the message after each reply it was shown
    for: helped when that message does not reject it (`observe_rejection`).
  - **Task lessons** (`TASK`): every task ELI finished or gave up by itself, how each thing it asked for was done or
    why it stopped and what was tried (`from_finished_task`). The planner of a later task that shares words with it
    is shown it (`for_task`), and how that task ends checks it, against the share of tasks that were done.
  `ELI_LESSONS=0` holds every lesson back while they are still learned, kept and judged: the eval's learning
  comparison runs a copy of ELI that way beside one that is shown them. The Self-Improve tab lists each lesson
  with how it has done (`lessons.lines`).
- **Reliability and calibration** (`evidence_ledger.py`): `action_reliability` and `predict_success`
  give a recency-weighted success rate per action from the recorded tool runs; each run stores the
  prediction made before it, and `epistemics.report` scores them (Brier score and predicted versus
  observed by band). The awareness block lists actions that have been failing lately.
- **Task records** (`goal_store.py`): a task is a goal the scheduler does not tick, carrying
  constraints, decisions, finished steps, artifacts and open questions. `capture_task_events` reads
  clear phrasings from the user's messages ("we decided to", "we still need to", "let's work on"),
  and `task_brief` puts unfinished work into the next session's awareness block while it comes to mind
  (`tasks_in_mind`): by the rule ELI's memories fade by, so a task with much recorded in it stays for months and
  one that was only opened goes after a day. `find_task(query)` finds any unfinished task on an explicit ask
  ("continue the greenhouse project" routes to `RESUME_TASK`), and the answer says when it was last touched.
  `close_task(goal_id)` is the explicit completion path, never inferred. Opening or closing a task also notifies
  the World system (below).
- **Habit-learning integrity** (2026-09-30, ported from v2): `_learn_from_result`'s writes into
  `habit_events` — the table `detect_habits` mines for recurring routines — are gated on whether
  the triggering call actually came from the user (`_is_autonomous_source()`, shared by
  `eli/kernel/engine.py` and `eli/kernel/stages/memory_commit.py`'s `MemoryCommitMixin` via
  `eli/kernel/stages/_common.py`). `habits_scheduler.py` firing an approved rule calls
  `engine.process(source="habit")`; without the gate, that automated firing would land back in
  `habit_events` and let ELI's own automation reinforce itself as fresh evidence of a routine.
- **World events.** `review_completed` eases repair pressure after any review;
  `repair_completed` fires only for a verified repair.
- `goal_autogenesis.py` — ELI's own signals become goals. `propose_goals_from_signals` reads what the proactive
  daemon computes anyway (failures that recur, findings about ELI's own code) and suggests the strongest of each
  kind, one at a time: the next comes when that one is finished, turned down or retired. Each goal carries the
  action that serves it, so a yes does something. A goal rests on something observed: a world-model reading
  (autonomy pressure, reflection depth) names nothing to address, so it makes none. One whose signal does not come
  again within its own cadence is retired, and one turned down is not suggested again. They are always
  `proposal_only`: ELI suggests what it thought of itself, and works on it after a yes.

### ELI finishes a task by itself (`work_loop.py`, `goal_execution.py`, `cognition/llm_intent.next_step`)

A goal is worked one step at a time until each thing it asks for has been shown to be done.

**A message becomes one** (`EXECUTE_GOAL`) without being called a goal, in two cases (`execution/route_contracts.py`):

- One of its instructions can only be carried out on what an earlier one finds (`goes_by_what_was_found`): "list the
  files in ~/kite and delete the empty ones", "find my notes about the garden and open them". These had only their first
  part done. Instructions that stand by themselves ("open firefox and play some jazz") are run one after the other, and
  "and tell me what it says" is answered in the reply.
- No action takes it as it stands, and it tells ELI to do something to a file or folder it names
  (`asks_for_work_here`): "delete every .tmp file in ~/kite, in its subfolders too".

```
goal ─► the things it asks for ─► next step ─► may it? ─► do it ─► what it gave ─► is each thing done?
              (read once)            ▲            │                                   │
                                     │            └─ needs a yes: ask, go on with the other goals
                                     └──────────── not yet ◄───────────────────────────┘
```

1. **What is asked for.** The objective is read once as the things it asks for, in its own words ("run it, mend it
   so that it adds up, and run it again" is three). Where no verb ELI knows starts a part, the model says whether
   it is a thing of its own or describes the last one. A sentence that only tells how things are goes with the
   instruction beside it.
2. **The next step** (`next_step`) is two short questions: which action, chosen from what each one does and how often it
   has worked here, then its arguments. The decoder is held to actions that exist and to the arguments each one takes.
   All actions with their arguments filled the 4,096 tokens a fresh install loads a model with, and the answer was cut.
   What ELI can do to itself is one entry until it is picked, and working another app by hand comes last. The model
   reads what every earlier step gave, the newest in most detail, and which files of a folder no step has opened.
   A step can also be to **think** (`WORK_OUT`, `effectors/thinking.py`): an order, a rule, which one is meant. The answer
   is kept without its working, held to that form, with whether what is known was enough for it, and the next steps use it. A number it comes to is still checked (3).
3. **Checks before it runs.** A number in neither the task nor the steps' results has to be worked out, and ELI does
   the sum itself. A step identical to an earlier one, with nothing changed since, is refused, and so is thinking twice
   in a row: the planner is shown what each such step gave, or how it failed, and asked for another. If it keeps to the
   same one, that action is not among the choices. While a file the task names is not there,
   an action that writes somewhere it can't be told (ELI's notes) is not among the choices. A command the shell gate
   refuses whatever the owner says is refused here too.
4. **May it?** See "When ELI asks" below. A step ELI doubts (under an even chance) also waits for the owner, when it changes
   something. How sure it is comes from how its own steps turned out (`goal_execution.step_turned_out`): one in a finished task,
   or that did a thing asked for, was right; one that failed, was refused or only repeated was not. Making a file the task names,
   where there is none yet, is what was asked for and does not wait.
5. **It is done and kept undoable** (`runtime/undo.py`): before anything on disk is written over, moved or deleted,
   what was there is kept. "Undo that" takes back the last turn's changes, or all that a goal did.
6. **Is it done?** Each thing is judged by itself. The model quotes the words that show it, and ELI checks that those
   words are in what a step gave or in what is on disk at that moment. A thing to be made also needs its file to be
   there, and a thing to be read needs every file it names to have been read, by a step or by ELI while it thought: the
   first of three is not the three. A thing only to be found out ("work it out and write it to a file") is looked at once
   more when what comes after it has been made, since the file may be what shows it. A
   thing that makes, changes or removes something is done only by a step that changed something on disk: what the
   record of changes kept for it, or a file the task names that is no longer as it was (a program ELI ran may have
   written it). A thing that runs something is done only by a step whose line runs what it names, as the program or as
   the script an interpreter is given (`chmod +x cost.py` names the program and runs chmod); "run it again" means what
   was run before. A thing that finds something out is done by a step that changed nothing, where one can be: a write
   that reads back the code it was given did not find the code. What one sentence asks for is done in its order, each
   part by a later step than the part before, so one run is not "run it", "repair it" and "run it again". The model's
   word alone finishes nothing.
7. **It stops** when every thing is done, when the same step failed twice in a row for the same reason and the next
   one, looked for without that action, failed too, or when more of its steps failed or gave nothing new than it has
   things to do. There is no fixed number of attempts. The report
   says what was done, the step that shows it, what was not done and why.

8. **What it learned before.** The planner is shown how tasks that share words with this one went, and what went
   wrong before with the actions it chooses among (Lessons, above). When the task ends, done or given up, it is a
   lesson for the next one like it.

Steps run in the owner's pauses on the idle worker and give way when they speak. The record is in the goal, so a
restart goes on where it was. A step that was cut off is marked so, and a step that starts a background job ends
when the job does.

### When ELI asks

| The step | What happens |
|---|---|
| only reads | done |
| changes something that can be put back | done, and kept undoable |
| looks something up on the web | done while the net toggle is on, waits while it is off |
| runs a command | judged by its line (`shell_gate.classify`): reads are run, changes that can be put back are done, anything else is asked about |
| cannot be put back (sends, installs, runs a program ELI cannot read ahead of time) | asked about once; "always" keeps that one thing allowed (`own_work` in the settings, listed in the Tasks tab) |
| of a kind the owner put back more often than they let stand | asked about again |

The owner's own goals are worked once approved, or straight away when the operator policy is `goal_driven`.
`observe_only` stops all of it, as does `ELI_AUTONOMY_TICK=0`. A goal cannot approve itself.

**Measured** (`tools/eval/run_eval.py --target task`): fourteen tasks made new from a seed (reading, finding, not
making up, gathering files, using what it was told before, repairing, deleting only what was asked, reasoning, learning a rule, reading who is upset, writing),
finished without help and judged by what their folder holds. See `tools/eval/README.md` for the results so far.

## World / autonomy model (`eli/world/`, 7.9k LOC)

The substrate behind ELI's emergent self-state (autonomy pressure, awareness,
"anomaly room" — intended behaviour, see memory `eli-emergent-voice`):
- **Who the feed is for** (`spatial_feed.py`): the message the local server gives a body is made
  for its caller. The owner's carries ELI's records (`shown.items`, the thoughts on its mind, what
  is coming up, the evidence, the books, what happened lately and the log). A caller who is not
  the owner (a member under the server's roles) gets the house, the models and their own
  thoughts; `/v1/world/picture/N` and `/v1/world/book/ID` are not found for them. A client that
  says it keeps the records it was sent (capability `kept-records`) gets each record whole once
  and as `{"id", "kept": true}` while it is unchanged on that link (`spatial_feed.lighten`);
  `tests/fixtures/world_feed_v2_contract.json` holds the message's shape.
- **Thoughts in the feed** (2026-11-04): the world feed carries ELI's thoughts lately
  (`eli/cognition/thoughts.py`: what it recalled, believed, read a sentence as, made, tried and
  proposed, each with why, how sure, what it decided and what became of it), under `thoughts` with
  the capability `thoughts`, and `GET /v1/world/thoughts?room=&kinds=` serves them by room; a body
  shows them on the screens of the room they belong to (`shown.kept`, read as often as the other
  records).
- **Acts as figures** (`urges.py`): the moment ELI acts on is the one it is most curious about
  (`eli/cognition/curiosity.py`), not the oldest; an act that made something is a figure (kind `act`)
  settled wrong when the user takes it back (`building.apply` undo → `urges.undone`) and right when it
  stood a day; a kind of moment whose acts keep being taken back is let go of, and the thought says so.
- **Moments from thoughts, and notes** (2026-11-05, `urges.thought_moments`): ELI's thoughts of the last
  day that are moments too (a surprise, a conflict, a proposal, a diagnosis, a memory let go, a recall
  that proved wrong) join the event moments in `waiting()`, each acted on once (`acted_thoughts` in the
  own-room space). Unasked, the composer offers op `note` (`composer.ALL_OPS`, grammar rule `note`): the
  text goes in the journal and `building._pin_note` keeps it as a thought of kind `note` (room
  evidence_wall), so a body hangs it up.
- **Thought sheets** (`shown._thought_notes`): the newest `NOTES_PER_ROOM` (6) thoughts of each room are
  records of kind `thought` in the feed, with `lines` (`shown.thought_lines`: the thought, decision and
  reason, chance and outcome, why, when), the thought's own measures under `thought`, and a paper colour
  by kind (`THOUGHT_COLOURS`). ELI VR pins them in six rooms and lets the user pick one up.
- **A record in the hand** (`embodiment.held`, `held_record`): a scene may carry `holding` ({id, kind,
  name, lines}); the prompt then says what is in the user's hand and what is on record behind it (a
  thought by `thoughts.by_id`: why, decision, chance, outcome, when; a belief: `claims.describe`, `basis`,
  calibrated chance, contested; a memory: `Memory.memory_facts`, when kept, importance, helped and corrected
  counts; a finding: its lines), with the instruction to answer from that record and say what it does not
  hold. `routing/intents/world_held.route_world_held` (before `self_report`) keeps a question about the
  held sheet in conversation (`router.held_note_chat`).
- **Games set at once; the range** (`games.py`): a game is no longer the model's layout. `quick` builds the
  spec by rules (`rules_for`: `FIRST` for the first of a kind, then a step `STEP` harder when the last of
  that kind went two in three or better, kinder at one in three or worse, from the last game's own count
  and pace; the shape the user named; the room's light as colour), `compose` sets it immediately, and
  ELI's words (`words_prompt`, `words_grammar`: say, name, goal, four lines) come from the model in a
  background thread (`words_after`) and are put on the game object (`apply_words`), or at once from a
  `generate` a caller brings; with no mind loaded there are no words. Kind `range`: `ARMS` (pistol, rifle,
  shotgun: shots; bolt: a flying bolt; beam: a held beam; rail: a charged shot through everything on its
  line, each with its own measures), `RINGS` (3, 2, 1) by how far from a target's middle a line passes,
  layout with the gun table a step ahead-right and targets further ahead turned to face the user; pieces
  keep their laid-out spot (`building._carry_out` skips `_free_spot` for pieces); the result carries
  `hits`, `shots` and each arm's part. `_kind_for`: the kind named, the last kind when asked "again", else
  the least played. `building.SHAPES` gained `target` and `arm`.
- **Awareness measured** (`agency/autonomy_engine.py`): evidence confidence and uncertainty are the
  sitting's mean reply chances; repair pressure is the share of the sitting's tool runs that failed;
  curiosity is the mean size of the sitting's surprises. The rest still ease by event.
- `agency/autonomy_engine.py` — `EliWorldAutonomyEngine`: ingests world events,
  maintains awareness/autonomy state. `_apply_action` handles `CREATE_OBJECT` and
  (2026-09-30, ported from v2) `RETIRE_OBJECT` — previously declared in the schema
  with zero handler, the only way a `WorldObject.retired` flag ever gets set.
  Opening a task creates a per-task workbench object (`_create_task_object_action`,
  linked via `WorldObject.links` so it's distinct from the shared template+room-keyed
  object every other `project_workbench` trigger reuses); closing a task retires it.
- `local_world_bridge.py` — `append_event`, `get_world_state`. Its own suggestions, and the
  daemon's handler for them, were removed in 3.0.195: they repeated what ELI's goals already
  propose (`goal_autogenesis`), from awareness readings nothing grounded.
- `world_event_bus.py` — `fire_confidence_event(...)` etc.; the engine feeds
  bus-dispatch confidence here (non-blocking world-awareness feed).
- `core/schemas.py` — `WorldEvent`, `AwarenessState`.
- `renderers/pyside6/world_scene.py` + `world_panel.py` — a **visual** "ELI's
  World" panel.
- `persistence/storage.py` — world-state persistence. Three properties were added
  after live faults (2026-08-09/10) and are load-bearing:
  * **Absolute paths.** `world_dir()` resolves through `get_paths()`. The journal,
    provenance ledger and snapshot modules previously kept relative
    `Path("artifacts/world/...")` constants and wrote wherever ELI was launched
    from — a different place from `~` than from the project directory, and in a
    packaged build a failed write to `/artifacts`.
  * **Schema-tolerant load.** `_fit()` builds each dataclass from the saved dict
    while ignoring fields it no longer declares. Before it, one unknown key made
    `AwarenessState(**data)` raise, `load()` caught it, filed the state as
    `.corrupt_*` and returned a fresh default world — so a single renamed field
    would silently wipe the user's rooms, objects, goals and habits on upgrade.
    Two of the five corrupt backups on the dev machine parse as valid JSON; they
    were condemned by exactly this and nothing else.
  * **Bounded logs.** `actions.jsonl` reached 41 MB / 80,576 lines because nothing
    rotated it. `_trim_jsonl` keeps the newest 20,000 lines (counted, not
    size-capped, so a trim never splits a JSON record) and checks on the first
    append of each process plus every 250 thereafter — the per-process counter
    alone meant a short session never trimmed at all.

## Tools (`eli/tools/`, 6.1k LOC)

- `image_engine/` (the package under `eli/tools/image_engine/image_engine/`: `service.py`,
  `visual_core.py`, `plotting.py`, `prompt_compiler.py`, `quality.py`, `project_analyzer.py`,
  `memory.py`): Pillow/numpy base image generation with an optional diffusers path, the
  bundled fallback.
- **Weak / watch:**
  1. **`runtime/` over-fragmentation** — ~15 overlapping response/introspection
     modules. Highest-value consolidation in the project after the god-files.
  2. **Image-engine duplication — RESOLVED** — the shadowed standalone module was
     deleted; only the `tools/image_engine/` package remains.
  3. The planning queues (`goal_store`/`proposal_queue`/`attention_queue`/
     `jobqueue`) overlap conceptually and could likely unify into one
     work-queue abstraction.
  4. Plugin registry points at an `eli-plugins/registry` GitHub URL — fine as
     opt-in, but ensure it degrades cleanly offline (the bundled fallback
     exists; verify it's always used when the network is absent).
  5. **Self-upgrade/LoRA were pull-only — RESOLVED 2026-09-18** —
     `autonomy_scheduler.py` decides on its own, in `goal_driven` mode,
     when to schedule a `self_upgrade` check or a `lora` retrain, instead of
     requiring an explicit human ask or pre-schedule every time.
