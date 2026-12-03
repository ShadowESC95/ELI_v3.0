"""Effectors: the executor's action families, each module registering the handlers it owns (see registry.py)."""


def load_all() -> None:
    """Import every effector module once so each registers its handlers.

    A module that fails to import is logged as an error and kept in `failed()`; the others still load."""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True      # first: an effector that reads the registry while it imports must not start this again
    import importlib
    import logging
    import pkgutil
    for _m in pkgutil.iter_modules(__path__):
        try:
            importlib.import_module(f"{__name__}.{_m.name}")
        except Exception as exc:
            _FAILED[_m.name] = f"{type(exc).__name__}: {exc}"
            logging.getLogger(__name__).error("effector module %s did not load; its actions are missing",
                                              _m.name, exc_info=True)


def failed() -> dict:
    """The effector modules that did not import, each with why: {} when every action is there."""
    load_all()
    return dict(_FAILED)


_LOADED = False
_FAILED: dict = {}
