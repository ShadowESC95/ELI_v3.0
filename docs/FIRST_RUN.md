# The first run

What happens the first time ELI v3 opens, and how to get there from a source checkout.

## What you see, in order

1. **The licence.** A new install runs as a 7-day trial; enter a bought key at any time (or
   `eli --activate-key YOUR-KEY`). When the trial ends, ELI asks for a key. The check happens on your
   machine; nothing goes online. See [COMMERCIAL_LICENSING.md](COMMERCIAL_LICENSING.md).
2. **The data folder.** ELI checks it can write its data folder (`~/.local/share/ELI_v3` on Linux,
   `%LOCALAPPDATA%\ELI_v3` on Windows, `~/Library/Application Support/ELI_v3` on macOS) and says so
   plainly if it can't (a `sudo` install, for instance).
3. **Bundles.** With a separate ELI application installed (ELI Legal, ELI VR, …), ELI asks which to
   open, unless you told it to remember.
4. **The GPU pack.** On a computer with a supported GPU, ELI fetches llama.cpp built for that card
   the first time (the installers do not carry it), checks it and uses it from then on. Where Windows'
   Smart App Control refuses it, ELI says so instead of quietly falling back to the processor.
5. **The model chooser.** With no model yet, ELI offers the models for your hardware: a tab each for
   the chat model, vision and memory, each model marked fast, normal or large with where it would run
   on this computer, and one recommended. Download any number; you can switch at any time.
6. **The start-up window**, in two steps. **Your models**: where ELI's model comes from (this computer, a
   download, or Ollama), the chat model, ELI's voice, and the model of each other job (vision, pictures,
   speech to text, memory's search). **Fit to this computer**: in plain words, what loading it will take on
   each card and in memory; what matters most (Balanced, Fast replies, Long texts), whether it runs on the
   graphics card or the processor only, how much it reads at once (the context) and in one go (the batch). Everything else is under **Advanced**.
   Start works from either step, and the first step is also Settings → Models.
7. **A blank slate.** ELI knows nothing about you yet. A short interview asks your name, what you do,
   how you like answers and your main focus; say "skip" at any step, and a real first message goes
   straight through.

## From a source checkout (Linux / macOS)

```bash
git clone https://github.com/ShadowESC95/ELI_v3.0.git
cd ELI_v3.0
bash install.sh                     # report → plan → install → choose models
./scripts/eli_launch.sh             # the desktop app
```

`install.sh --yes --no-model` installs the environment and the databases only: no chat model, and no
memory embedder or voice either (a deliberately offline install; fetch them later with
`python -m eli.core.model_download --choose` and `python -m eli.runtime.voice_assets`). Other flags:
`--cpu-only`, `--install-cuda`, `--choose`, `--auto`, `--model=<key>` (for example
`--model=qwen3.5-9b`), `--latest`.

## From the Linux portable package

Download `ELI_v3.0-<version>-linux-portable.tar.gz` from the
[Releases page](https://github.com/ShadowESC95/ELI_v3.0/releases), then:

```bash
tar -xzf ELI_v3.0-*-linux-portable.tar.gz && cd ELI_v3.0-*-linux-portable
./ELI_Setup.sh                      # the hardware-aware setup wizard
./RUN_ELI.sh                        # start ELI
```

## For maintainers: the capability documents

After changing executor actions or plugins, regenerate `capability_manifest.json` and
`blueprints/capabilities_and_actions.md`:

```bash
.venv/bin/python -m eli.tools.registry.capability_updater
```

## Environment overrides

Most installs need none. `.env.example` lists the ones that exist; copy it to `.env` only for an
override you need.
