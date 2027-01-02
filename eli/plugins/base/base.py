"""
The base class of ELI's plugins. Each plugin should define a class that inherits from `Plugin` and implement:
- `name`: str – unique plugin identifier
- `description`: str – human‑readable description
- `actions`: dict – mapping from action name to handler method

eli.plugins.manager finds, checks and loads them.
"""
from typing import Any, Callable, Dict

class Plugin:
    """Base class for all ELI plugins."""
    name: str = None
    description: str = ""
    actions: Dict[str, Callable] = {}

    def __init__(self):
        if self.name is None:
            raise ValueError("Plugin must define a 'name' attribute.")
        self._validate_actions()

    def _validate_actions(self):
        for action_name, handler in self.actions.items():
            if not callable(handler):
                raise ValueError(f"Action '{action_name}' handler is not callable.")

    def register(self, registry: Dict[str, Dict[str, Any]]):
        """Register this plugin's actions with the capability registry."""
        from eli.tools.registry.capability_registry import register
        for action_name, handler in self.actions.items():
            full_action = f"{self.name.upper()}_{action_name.upper()}"
            bound_handler = handler.__get__(self, type(self))
            register(full_action, {"description": f"{self.description}: {action_name}", "handler": bound_handler})

    def execute(self, action: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a plugin action by name."""
        if action not in self.actions:
            return {"ok": False, "error": f"Unknown action '{action}' for plugin {self.name}"}
        handler = self.actions[action].__get__(self, type(self))
        return handler(args)
