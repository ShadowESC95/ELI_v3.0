# The claims suite

These tests hold what the project says of itself against what it is. Most are made from the project's
own files, one per action, module or name, so their number grows with it.

Run it with `pytest tests/claims -q`. It needs no model and takes a minute or two.

| File | What it holds |
|---|---|
| `test_modules_compile.py` | every file of `eli/` compiles, and the core modules import |
| `test_capability_manifest.py` | every action in `capability_manifest.json` is whole and matches the live list of actions |
| `test_supported_actions.py` | every action is in the manifest and something carries it out |
| `test_documented_actions.py` | every action in `blueprints/capabilities_and_actions.md` exists |
| `test_activation_phrases.py` | an action's example sentences reach it |
| `test_agents_contract.py` | what every agent must be and return |
| `test_blueprint_refs.py` | every file and module the blueprints name exists |
| `test_structural_claims.py` | the numbers said of ELI (agents, stages, tabs, databases) and its main promises |
| `test_public_marketing_claims.py` | what the README and the persona say ELI does |
| `test_readme_counts.py` | the figures in the README and the guides (`tools/refresh_doc_metrics.py` writes them) |
| `test_runtime_dependencies.py` | what ELI imports is among what it installs |
| `test_release_assets.py` | the files a release promises are the files it builds |
| `test_license_reachable.py` | the licence and the agreement can be read inside ELI |
| `test_no_silent_swallow.py` | an error is not dropped without a word |

`test_activation_phrases.py` leaves out the actions no single sentence reaches: a yes or no to
something ELI asked, a step of ELI's own work, a sentence that needs a real file. `_EXEMPT` gives
the reason for each, and `_ACCEPTABLE` the actions that stand for one another.

The router's cases of `tools/eval/cases.yaml` run in `tests/test_eval_cases.py`. The cases that need a model
do not run with the tests: `python tools/eval/run_eval.py --target engine`.
