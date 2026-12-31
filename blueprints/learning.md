# How ELI learns

ELI learns in two ways. The first is always on and changes what it does with the model it has: it keeps
what happened, and uses it where the record shows it helps. The second is training: a new version of a
model, made only when you start it. Everything is kept on this computer.

## Learning from every request (`runtime/readings.py`, `runtime/ways.py`)

Separate from training a model, and always on: ELI learns how this user asks for things, whichever model
is loaded. One method covers every action; nothing in it names one.

1. **Kept.** Each request leaves a row: what was said, what came before it, the action it was read as and
   by which reader, whether that worked, and what the user made of it. A request put right by the next one
   counts as what the next one said.
2. **Read by experience.** A new sentence that no rule reads is held against the past ones, by likeness (the
   embedding model's, or shared words without one) and by whether the same thing came just before. How much
   each counts is not a set number: it is what would have read this user's own past best, each request left
   out in turn. The same test says how often a reading this sure was right.
3. **Trusted by its record.** Experience decides only where it is shown to do better than the loaded model
   on such sentences. Otherwise the model reads the sentence and is shown how the like of it went. So a
   small model is carried further than a strong one.
4. **Weighed when idle.** In its reflection ELI keeps the wording of what went right as a way to say it, if
   reading the past by that wording breaks nothing that was right (`ways.py` holds the wordings and the
   steps of tasks that worked). A kept wording is read at once, without the model.

What is learned belongs to one user, is kept in their own database, and goes when they ask ELI to forget
what it was made from.

## Learning from what became of it

| What is learned | Where | How it is used |
|---|---|---|
| whether an action works here, for this kind of target | `runtime/action_outcomes.py` | the chance it is given, and what is tried instead when it fails |
| a mistake ELI's replies keep making | `runtime/lessons.py` | named in the prompt, until the replies stop making it |
| how a task went, done or given up | `runtime/lessons.py` | shown when a like task is planned |
| a rule or a path that does worse than its peers | `runtime/lessons.py` | held off, or the parser asked first, and then judged again |
| how sure ELI may be of a reply, a claim or a reading | `cognition/epistemics.py` | its chances are corrected by how often such chances came true |
| how you took a reply | `cognition/learning_coordinator.py` | settles the reply before it as right or wrong |

A lesson is a guess and not a fact. It is held against what happens after it, by one statistical test
(`epistemics.compare`), kept while it is no worse than before, and dropped when it is shown to be
worse. `epistemic_dynamics.md` has the method.

`python tools/eval/run_eval.py --target learning` measures whether what is learned helps: the same
tasks in two fresh copies of ELI, one of which is not shown what it learned.

In the window: **Proactive ▸ Self-Improve**.

## Training a model

`eli/learning/` makes a small addition (a LoRA adapter) to a Hugging Face model, from exchanges you have read and
approved. It never changes the model ELI answers with: that takes the adapter merged into its base,
the result made into a GGUF, and your choice of it in Settings.

- For a person: `finetuning_guide.md`, from choosing the base to loading the result.
- How it is built: `lora_pipeline.md`.

Nothing is trained that a person has not approved, and exchanges that hold a key or a password are
left out. A nightly run happens when you ask for one. In the `goal_driven` operator mode ELI also
sets one itself, for a target you declared, when it has approved examples it was not trained on yet.
