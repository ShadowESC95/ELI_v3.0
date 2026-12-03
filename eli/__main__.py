"""Console entry point: `python -m eli`, which eli.sh, eli.bat and scripts/eli_launch.sh run, and the
`eli`, `eli-v3` and `eli-cli` commands (console_main).

Flags:
  --headless, -H   Run as a terminal REPL without any GUI.  Useful for
                   scripting, servers, and headless environments.
  --trust-agent <path> [--force]
                   Register a custom agent file as trusted (adds its SHA-256
                   hash to config/trusted_agents.json) then exit.
  --activate-key <key>
                   Activate a commercial ELI v3 license on this machine.
                   Add --force to replace a different active license.
  --license-status Show license activation status (JSON) and exit.
  --deactivate-license
                   Remove local license activation and exit.
  --start-trial    Start this install's 7-day trial and exit.
  --mcp-server     Run ELI as an MCP server on stdin/stdout, for other apps.
  --mcp-config [--allow-control]
                   Print the mcpServers entry to paste into another app's config.
  --license, --licence
                   Print the licence notice and the EULA ELI ships under,
                   then exit. Distinct from --license-status, which reports
                   this install's ACTIVATION state; this prints the TERMS.
  --bundles        List the bundles installed (separate ELI applications such as
                   ELI Legal and ELI VR that run on ELI v3's core).
  --bundle <id>    Open that bundle in its own window instead of ELI v3's.
  --choose         Ask at start-up whether to open ELI v3 or a bundle, even if a
                   choice was remembered. --no-bundles skips the question.
  --setup          Open the GUI with the model setup first.
  --help, -h       Print this, then exit.

Any other --option is refused and nothing starts: one this program does not read
opened ELI v3's window as if nothing had been asked.
"""
from __future__ import annotations
import sys

# Every --option `python -m eli` reads: here, in the window's start (--setup, eli/gui/app.py) and in
# the bundle chooser (eli/bundles/chooser.py), with the licence flags (eli/licensing/flags.py). Qt
# reads single-dash ones such as -platform itself.
_OPTIONS = frozenset({"--license", "--licence", "--mcp-server", "--mcp-config", "--allow-control",
                      "--trust-agent", "--force", "--bundles", "--bundle", "--headless", "--setup",
                      "--choose", "--no-bundles", "--help"})


def _own_args(args: list[str]) -> list[str]:
    """This program's arguments: what follows --bundle <id> is the bundle's own (eli.bundles.launch)."""
    return args[:args.index("--bundle") + 2] if "--bundle" in args else args


def _unknown_options(args: list[str]) -> list[str]:
    from eli.licensing.flags import LICENSE_FLAGS
    return [a for a in _own_args(args) if a.startswith("--") and a not in _OPTIONS | set(LICENSE_FLAGS)]


def _handle_license_flags(args: list[str]) -> int | None:
    """Delegate to the shared handler (also used by the frozen entry point)."""
    from eli.licensing.flags import handle_license_flags

    return handle_license_flags(args)


def main() -> int:
    args = sys.argv[1:]

    if "--help" in _own_args(args) or "-h" in _own_args(args):
        print(__doc__)
        return 0
    unknown = _unknown_options(args)
    if unknown:
        print(f"ELI v3 does not take {', '.join(unknown)}; nothing was started. "
              f"Its options are listed by --help.", file=sys.stderr)
        return 2

    license_rc = _handle_license_flags(args)
    if license_rc is not None:
        return license_rc

    # ── Licence TERMS ─────────────────────────────────────────────────────────
    # Runs after the activation flags above (they match exact strings, so
    # "--license" and "--license-status" cannot collide) and before anything
    # heavy is imported: asking for the terms must work on a broken install.
    if "--license" in args or "--licence" in args:
        from eli.runtime.license_info import print_license
        return print_license()

    # ── ELI as an MCP server ──────────────────────────────────────────────────
    # Before any GUI/engine import: the protocol owns stdout. Behind the licence gate like
    # every other way in, with no prompt, since the protocol owns stdin too.
    if "--mcp-server" in args:
        from eli.licensing.launch_gate import launch_allowed
        if not launch_allowed(allow_gui_prompt=False):
            return 1
        from eli.integrations.mcp.server import main as _mcp_main
        return _mcp_main()
    if "--mcp-config" in args:
        import json
        from eli.integrations.mcp.server import connection_config
        if "--allow-control" in args:
            print("--allow-control no longer grants anything: choose what MCP clients may do under "
                  "Extensions ▸ Settings ▸ What MCP clients may do.", file=sys.stderr)
        print(json.dumps(connection_config(), indent=2))
        return 0

    # ── Trust-agent utility ───────────────────────────────────────────────────
    if "--trust-agent" in args:
        idx = args.index("--trust-agent")
        if idx + 1 < len(args):
            from pathlib import Path
            from eli.cognition import agent_trust
            target = Path(args[idx + 1]).expanduser().resolve()
            if not target.exists():
                print(f"Error: file not found: {target}", file=sys.stderr)
                return 1
            # Goes through agent_trust so the CLI and the GUI write the SAME
            # provenance-carrying grant. It also scans first: approving code
            # without looking at it is what the old path did.
            force = "--force" in args
            result = agent_trust.grant(target, approved_by="cli", force=force)
            if not result.get("ok"):
                print(f"Refused to approve {target.name}:", file=sys.stderr)
                for problem in result.get("problems", []):
                    print(f"  - {problem}", file=sys.stderr)
                print("\nRe-run with --force if you wrote this code and understand "
                      "the findings.", file=sys.stderr)
                return 1
            scan = result.get("scan") or {}
            print(result.get("response", f"{target.name} approved."))
            print(f"  scan: {scan.get('verdict', '?')} (score {scan.get('score', 0)}/100)"
                  + ("" if scan.get("complete") else " — coverage partial"))
            return 0
        else:
            print("Error: --trust-agent requires a file path argument", file=sys.stderr)
            return 1

    # ── Commercial license gate (retail / ELI_REQUIRE_LICENSE builds) ────────
    from eli.licensing.launch_gate import launch_allowed
    if not launch_allowed(allow_gui_prompt=True):
        return 1

    # ELI's console in a file of its own, which it can read back (eli/utils/log.py)
    try:
        from eli.utils.log import keep_console_log
        keep_console_log()
    except Exception:
        import logging
        logging.getLogger("eli.boot").debug("console log not kept", exc_info=True)

    # ── First-run/boot DB + machine-inventory bootstrap (idempotent) ─────────
    # Ensures the full schema exists and the app index is populated even when ELI
    # was not launched via install.sh (copied tree / portable bundle / bare run).
    try:
        from eli.core.init_data import bootstrap_once
        bootstrap_once()
    except Exception:
        import logging
        logging.getLogger("eli.boot").debug("boot bootstrap skipped", exc_info=True)

    # ── Bundles: a separate ELI application in place of ELI v3's window ──────
    # `eli --bundles` lists them; `eli --bundle legal` opens ELI Legal on ELI v3's core,
    # `eli --bundle vr` ELI VR.
    if "--bundles" in args:
        from eli.bundles import discover, entitled

        bundles = discover()
        if not bundles:
            print("No bundles are installed.")
        for b in bundles.values():
            ok, why = entitled(b)
            print(f"{b.id:12} {b.title} {b.version}  [{b.kind}; {'allowed' if ok else 'not licensed'}]  {b.origin}")
        return 0
    if "--bundle" in args:
        idx = args.index("--bundle")
        if idx + 1 >= len(args):
            print("Error: --bundle needs a bundle id (see --bundles)", file=sys.stderr)
            return 1
        from eli.bundles import launch as _launch_bundle

        return _launch_bundle(args[idx + 1], args[idx + 2:])

    # ── Headless REPL ────────────────────────────────────────────────────────
    if "--headless" in args or "-H" in args:
        from eli.cli.headless import run_headless
        return int(run_headless() or 0)

    # ── GUI (default) ────────────────────────────────────────────────────────
    from eli.gui.app import main as _gui_main
    return int(_gui_main() or 0)


def console_main() -> int:
    """The `eli`, `eli-v3` and `eli-cli` commands (pyproject [project.scripts]): this install's root
    pinned first, as the window's own entry pins it (eli.gui.app.pin_this_install), then every option
    read as `python -m eli` reads it. Pointed at the window, they ignored all but --setup, --choose and
    --no-bundles."""
    from eli.gui.app import pin_this_install
    pin_this_install()
    return main()


if __name__ == "__main__":
    raise SystemExit(main())
