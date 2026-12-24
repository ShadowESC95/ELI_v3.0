"""Entry: python -m eli.setup [--launch] [--status] [--full-install]

With a desktop session and a PySide6 that loads, the installer opens in a window; anywhere else (a server, a
phone's terminal, a machine whose display libraries are missing) it runs in the terminal, the same steps."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def main() -> int:
    from eli.gui.branding import APP_NAME

    parser = argparse.ArgumentParser(description=f"{APP_NAME} installer and setup status")
    parser.add_argument("--wizard", action="store_true", help="Open the installer (the default)")
    parser.add_argument("--run-remaining", action="store_true", help="Finish the setup stages still to do (the default)")
    parser.add_argument("--full-install", action="store_true", help="Install, set up and launch (the default)")
    parser.add_argument("--launch", action="store_true", help="Launch ELI when setup completes")
    parser.add_argument("--status", action="store_true", help="Print setup stage status and exit")
    args = parser.parse_args()

    if args.status:
        from eli.setup.status import main as status_main
        return status_main()

    from eli.setup.terminal_installer import qt_python, run_terminal_installer, window_possible
    python = qt_python() if window_possible() else ""
    if not python:
        return run_terminal_installer(launch_after=args.launch)
    if Path(python).resolve() != Path(sys.executable).resolve():
        return subprocess.call([python, "-m", "eli.setup", *sys.argv[1:]])
    from eli.setup.unified_installer import run_unified_installer
    return run_unified_installer(launch_after=args.launch)


if __name__ == "__main__":
    raise SystemExit(main())
