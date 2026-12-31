# The action modules

What ELI can do is here, one module for each kind of thing: `media.py`, `file_ops.py`, `timers.py`, `shell.py` and so on.
Each holds its handlers and registers them.

- `registry.py`: the actions, their handlers, and what is declared of each (its top lists every facet).
- `_base.py`: what the modules share: running a program through the security gate, opening the browser,
  Full Control. It imports the standard library and the logger only.
- `failed()` names a module that did not load, with the reason.

## Adding an action

Put a handler in the module it belongs to, or in a new one, and register it with its catalogue entry:

```python
from eli.execution.effectors.registry import raised as _raised, register as _register


def _h_set_brightness(action, args):
    ...
    return {"ok": True, "action": action, "content": said, "response": said}


_register("SET_BRIGHTNESS", _h_set_brightness,
          about=("System", "Set the brightness of the screen.", ["set brightness to 60%"]),
          takes={"level": "how bright, 0 to 100"}, needs=("level",))
```

Nothing else has to be told: `load_all()` imports every module of this folder, and the list of actions
is read from the registry. `blueprints/EXTENDING_ELI.md` goes through it step by step, with the test.

A module here never imports the executor at its top, which would make a circle.

## What the executor still does itself

The executor looks an action up here first. A few are still in `executor_enhanced.py`: help, the
voice and tone actions, requests of several steps, setting a task for later and the list of
proposals. `tests/test_effector_dispatch_order.py` fails when an action registered here also has a
branch there.
