import os
import re
from pathlib import Path
from typing import Set, Optional, Tuple, List
import logging

logger = logging.getLogger(__name__)


def _sec_full_control() -> bool:
    """ELI Full Control (the GUI toggle / `full_control` setting) — single source
    of truth, no environment variable. Never raises."""
    try:
        from eli.core.full_control import is_full_control
        return bool(is_full_control())
    except Exception:
        return False

class SecurityManager:
    """Centralized security and sandboxing"""
    
    def __init__(self):
        self.project_root = self._get_project_root()
        self.allowed_roots = self._get_allowed_roots()
        self.allowed_commands = self._get_allowed_commands()
        self.allowed_apps = self._get_allowed_apps()
        if not self.allowed_commands and not _sec_full_control():
            logger.warning(
                "SecurityManager: ELI_ALLOWED_CMDS is unset — shell commands are BLOCKED (fail-closed). "
                "Enable the ELI Full Control toggle to allow all commands, or set ELI_ALLOWED_CMDS=cmd1,cmd2 to whitelist specific ones."
            )
        
    def _get_project_root(self) -> Path:
        """Get ELI project root"""
        root = os.environ.get("ELI_ROOT")
        if root:
            return Path(root).resolve()
        
        return Path(__file__).resolve().parents[2]
    
    def _get_allowed_roots(self) -> List[Path]:
        """Get allowed filesystem roots"""
        roots = [self.project_root, Path.home().resolve()]
        
        extra = os.environ.get("ELI_ALLOW_ROOTS", "")
        for p in extra.split(":"):
            if p.strip():
                try:
                    roots.append(Path(p).expanduser().resolve())
                except Exception as e:
                    logger.warning(f"Invalid allowed root {p}: {e}")
        
        return roots
    
    def _get_allowed_commands(self) -> Set[str]:
        """Parse allowed commands with normalization"""
        raw = os.environ.get("ELI_ALLOWED_CMDS", "").strip()
        if not raw:
            return set()
        
        allowed = set()
        
        parts = [p.strip() for p in re.split(r'[,\s]+', raw) if p.strip()]
        
        for cmd in parts:
            if cmd == "*":
                return {"*"}
            
            normalized = os.path.normpath(cmd)
            allowed.add(normalized)
            
            if normalized.startswith("./"):
                allowed.add(normalized[2:])
            else:
                allowed.add(f"./{normalized}")
        
        venv_py = self.project_root / ".venv" / "bin" / "python"
        if venv_py.exists():
            allowed.add(str(venv_py))
            allowed.add("./.venv/bin/python")
        
        return allowed
    
    def _get_allowed_apps(self) -> Set[str]:
        """Parse allowed applications"""
        raw = os.environ.get("ELI_ALLOWED_APPS", "").strip()
        if not raw:
            return set()
        
        apps = {a.strip().lower() for a in raw.split(",") if a.strip()}
        return apps
    
    def is_path_allowed(self, path_str: str) -> Tuple[bool, Optional[Path]]:
        """Check if a path is within allowed roots"""
        try:
            path = Path(path_str).expanduser().resolve()
            
            for root in self.allowed_roots:
                try:
                    path.relative_to(root)
                    return True, path
                except ValueError:
                    continue
            
            return False, path
            
        except Exception as e:
            logger.error(f"Path validation error for {path_str}: {e}")
            return False, None
    
    def is_command_allowed(self, command: str) -> bool:
        """Check if command is allowed to execute"""
        try:
            from eli.core.full_control import is_full_control
            if is_full_control():
                return True
        except Exception:
            pass

        if "*" in self.allowed_commands:
            return True

        if not self.allowed_commands:
            return False
        
        normalized = os.path.normpath(command)
        return normalized in self.allowed_commands
    
    def is_app_allowed(self, *names: str) -> bool:
        """Whether ELI may open an app said as any of `names` (its name, the role it stands for): every app, unless
        ELI_ALLOWED_APPS names the ones it may; ELI Full Control lifts that list."""
        if not self.allowed_apps or _sec_full_control():
            return True
        return any(" ".join(str(n or "").lower().split()) in self.allowed_apps for n in names)
