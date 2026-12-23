#!/usr/bin/env python3
"""ELI eval harness — green/red regression board, 100% local, no extra deps.

Drives ELI's real pipeline via eli_driver and asserts on its OWN telemetry
(action, matched_by, grounding, response_mode, latency) plus the answer text.

Usage:
    python tools/eval/run_eval.py                 # router cases only (fast, no model)
    python tools/eval/run_eval.py --target all    # + engine cases (needs a model)
    python tools/eval/run_eval.py --target engine
    python tools/eval/run_eval.py --target task   # tasks ELI finishes by itself, from a fresh seed
    python tools/eval/run_eval.py --target task --rounds 3   # the same tasks three times, new figures each time
    python tools/eval/run_eval.py --target learning --rounds 3   # with what ELI learned shown, and held back
    python tools/eval/run_eval.py --target task --seeds 5   # five fresh copies, held to the last comparable run
    python tools/eval/run_eval.py --filter media  # only cases whose id contains 'media'
    python tools/eval/run_eval.py --json results.json

Exit code is non-zero if any case fails — wire it into CI / pre-push. With --seeds, non-zero when the run is shown
worse than the last comparable one (a model's tasks pass by chance some of the time, so one failure says little).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root on path

from tools.eval import assertions as A          # noqa: E402
from tools.eval import eli_driver as D           # noqa: E402

_G, _R, _Y, _B, _X = "\033[32m", "\033[31m", "\033[33m", "\033[34m", "\033[0m"

# The ten faculties of DeepMind's cognitive framework for measuring progress toward AGI (arXiv 2605.28405), and what a
# case here that names one tests of it. Every case names the one it calls on most.
FACULTIES = {
    "perception": "what the input holds: the screen, a picture, the machine, and what a request names (a site, an app, a file)",
    "generation": "what ELI makes: documents, code and explanations with substance, not filler",
    "attention": "what in a message matters: a word in passing is not a request, and the subject outlasts the filler",
    "learning": "what ELI takes in: facts the person states, habits it notices, a rule shown by examples",
    "memory": "what ELI keeps and recalls: the person's facts, its own replies, what it knows",
    "reasoning": "conclusions drawn from what it has, consistent with each other",
    "metacognition": "knowing its own state and limits: what it runs on, what it does not know, no made-up facts",
    "executive functions": "doing what was asked and only that: the right action, nothing more, no false \"Done\"",
    "problem solving": "finding the fix: repairing a program, finding the faults in code",
    "social cognition": "the person behind the words: banter, frustration, a greeting",
}


def _load_cases(path: Path):
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [c for c in (data or []) if isinstance(c, dict)]


def _net(case):
    v = case.get("network")
    if v is None:
        return None
    return str(v).strip().lower() in ("on", "true", "1", "yes")


def _run_case(case, *, desktop: bool = False, seed: int = 0):
    target = str(case.get("target") or "router").lower()
    prompt = str(case.get("prompt") or "")
    net = _net(case)
    if case.get("desktop") and not desktop:
        return {"skipped": True, "reason": "acts on your desktop or reads your screen; "
                                           "run with --desktop to include it"}
    if target == "router":
        return D.route_only(prompt, network=net)
    if target == "task":
        return D.run_task(case, seed)
    if target == "executor":
        return D.run_executor(case.get("action"), case.get("args"), network=net)
    if target == "coding_agent":
        return D.run_coding_agent(prompt, mode=str(case.get("mode") or ""))
    return D.run_engine(prompt, network=net, reasoning_mode=str(case.get("mode") or "quick"))


def run_board(target: str = "router", *, cases_path=None, coding_cases_path=None,
              case_filter: str = "", smoke: bool = False, on_case=None,
              desktop: bool = False, seed: int = 0) -> dict:
    """Run the eval board and RETURN the results instead of printing them.

    Extracted verbatim from main() so the harness has a programmatic entry point —
    main() now calls this and does the printing. The GUI needs it in-process: the
    rubric assertions are graded by ELI's own loaded model, and running the board in
    a subprocess would load a second copy of the chat model into the same VRAM.
    """
    os.environ.setdefault("ELI_HEADLESS", "1")
    _eval_dir = Path(__file__).parent
    cases = _load_cases(Path(cases_path or _eval_dir / "cases.yaml"))
    if target in ("coding_agent", "all"):
        _cc = Path(coding_cases_path or _eval_dir / "coding_cases.yaml")
        if _cc.exists():
            cases = cases + _load_cases(_cc)
    if target == "coding_agent":
        cases = [c for c in cases if str(c.get("target", "")).lower() == "coding_agent"]
    if case_filter:
        cases = [c for c in cases if case_filter.lower() in str(c.get("id", "")).lower()]

    want = {"router", "executor", "engine", "coding_agent"} if target == "all" else {target}
    cases = [c for c in cases if str(c.get("target", "router")).lower() in want]

    if smoke:
        cases = [c for c in cases
                 if str(c.get("target", "router")).lower() in ("router", "executor", "coding_agent")
                 or c.get("smoke") is True]

    passed = failed = skipped = 0
    records = []
    for c in cases:
        cid = str(c.get("id") or "?")
        if on_case is not None:
            try:
                on_case(cid, len(records), len(cases))
            except Exception:
                pass
        try:
            res = _run_case(c, desktop=desktop, seed=seed)
        except Exception as e:
            failed += 1
            records.append({"id": cid, "status": "error", "error": str(e),
                            "prompt": str(c.get("prompt") or "")})
            continue

        if res.get("skipped"):
            skipped += 1
            records.append({"id": cid, "status": "skip", "reason": res.get("reason"),
                            "prompt": str(c.get("prompt") or "")})
            continue

        res.setdefault("prompt", str(c.get("prompt") or ""))
        details, ok_all = [], True
        for a in (c.get("assert") or []):
            ok, detail = A.check(D._told(a, res.get("values") or {}) if "values" in res else a, res)
            ok_all = ok_all and ok
            details.append(("ok" if ok else "x") + " " + detail)

        passed += ok_all
        failed += (not ok_all)
        records.append({"id": cid, "status": "pass" if ok_all else "fail",
                        "faculty": c.get("faculty") or "", "focus": c.get("focus") or "",
                        **{k: res[k] for k in ("steps", "asked", "files") if k in res},
                        "prompt": str(c.get("prompt") or ""),
                        "answer": (res.get("text") or "")[:600],
                        "latency_s": res.get("latency_s"),
                        "result": {k: res.get(k) for k in
                                   ("action", "matched_by", "grounding",
                                    "response_mode", "latency_s", "solved",
                                    "score", "gate_failed", "ok")},
                        "checks": details})

    return {"ok": failed == 0, "target": target, "passed": passed, "failed": failed,
            "skipped": skipped, "total": len(cases), "records": records, "seed": seed,
            "faculties": _by_faculty(records),
            "model": _loaded_model_name()}


# The three things the owner's evaluation is about; every task names the one it measures.
FOCUSES = {
    "reasoning and verification": "drawing the right conclusion from what it has, and not saying what it cannot show",
    "persistent learning": "keeping what it was told or found and using it later, unasked",
    "goal execution": "finishing work of more than one part by itself, each part shown done and nothing else touched",
}


def _by_focus(records) -> dict:
    """focus -> [passed, of] over the settled records (a skip or an error counts for neither)."""
    out = {f: [0, 0] for f in FOCUSES}
    for r in records:
        if r.get("focus") in out and r.get("status") in ("pass", "fail"):
            out[r["focus"]][0] += r["status"] == "pass"
            out[r["focus"]][1] += 1
    return out


def _by_faculty(records) -> dict:
    """faculty -> (passed, of) for each of the ten faculties, (0, 0) for one no case of the run tested."""
    out = dict.fromkeys(FACULTIES, (0, 0))
    for r in records:
        for faculty in filter(None, [r.get("faculty")]):
            passed, of = out.get(faculty, (0, 0))
            out[faculty] = (passed + (r["status"] == "pass"), of + 1)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["router", "executor", "engine", "coding_agent", "all", "task", "replay", "learning"],
                    default="router",
                    help="replay: the multi-session replay (tools/eval/replay.py), figures held to the last "
                         "recorded run. task: work ELI is given and left to finish by itself, offline, in "
                         "a fresh copy off the desktop. Neither is part of 'all'")
    ap.add_argument("--cases", default=str(Path(__file__).with_name("cases.yaml")))
    ap.add_argument("--coding-cases", default=str(Path(__file__).with_name("coding_cases.yaml")),
                    help="Additional coding-agent cases merged when --target coding_agent|all")
    ap.add_argument("--filter", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--smoke", action="store_true",
                    help="fast subset: all router cases + engine cases tagged 'smoke: true'")
    ap.add_argument("--desktop", action="store_true",
                    help="also run the cases marked desktop: true, which act on this desktop "
                         "(minimise a window, open a page) or read its screen")
    ap.add_argument("--history", action="store_true",
                    help="append a timestamped record + trend line under artifacts/eval/history/ "
                         "and write artifacts/eval/regressions.json on any failure")
    ap.add_argument("--runs", type=int, default=0,
                    help="replay: replays per measurement (default replay.RUNS), their spread is the noise")
    ap.add_argument("--model", default="",
                    help="replay: a local GGUF to replay with instead of the stand-in model; "
                         "task: the GGUF to work with instead of the configured one")
    ap.add_argument("--seed", type=int, default=0,
                    help="task: the seed of the tasks' figures and names (default: a new one, printed)")
    ap.add_argument("--seeds", type=int, default=0,
                    help="task: run the tasks at this many seeds, each in a fresh copy of ELI of its own, and hold the "
                         "pass rates to the last comparable recorded run")
    ap.add_argument("--rounds", type=int, default=0,
                    help="task, learning: the tasks again this many times in the same copy of ELI, the seed one higher "
                         "each round, so what a round taught is there for the next")
    ap.add_argument("--record-baseline", action="store_true",
                    help="replay: accept this run as the repository's last recorded run "
                         "(tools/eval/replay_baseline.json)")
    args = ap.parse_args(argv)

    if args.target == "replay":
        return _replay_main(args)
    if args.target == "learning":
        return _learning_main(args)
    if args.target == "task" and args.seeds:
        return _seeds_main(args)
    # Every board runs in a throwaway copy of ELI's folders, entered before eli is imported (see
    # eli_driver): the router board, run from a checkout, wrote the world's presence lock into that
    # checkout's own data folder.
    if args.target == "task":
        args.seed = args.seed or int(time.time())
        D.enter_fresh_sandbox(args.model)
    else:
        D.enter_sandbox()
    boards = []
    for n in range(max(1, args.rounds) if args.target == "task" else 1):
        boards.append(run_board(args.target, cases_path=args.cases, coding_cases_path=args.coding_cases,
                                case_filter=args.filter, smoke=args.smoke, desktop=args.desktop,
                                seed=args.seed + n if args.seed else 0))
        _print_board(boards[-1], args)
        if args.history:
            _write_history(boards[-1]["records"], args.target, boards[-1]["passed"], boards[-1]["failed"],
                           boards[-1]["skipped"])
    if args.json:
        Path(args.json).write_text(json.dumps(
            {"model": boards[0]["model"], "rounds": [{k: b[k] for k in ("seed", "passed", "failed", "skipped", "total",
                                                                       "records")} for b in boards]}
            if args.rounds else boards[0]["records"], indent=2), encoding="utf-8")
        print(f"  wrote {args.json}\n")
    return 1 if any(b["failed"] for b in boards) else 0


def _print_board(board: dict, args) -> None:
    records = board["records"]
    passed, failed, skipped = board["passed"], board["failed"], board["skipped"]

    print(f"\n  ELI eval — {board['total']} case(s) [{args.target}]\n  " + "-" * 46)
    for rec in records:
        cid = rec["id"]
        if rec["status"] == "error":
            print(f"  {_R}ERR {_X} {cid}: driver raised {rec.get('error')}")
            continue
        if rec["status"] == "skip":
            print(f"  {_Y}SKIP{_X} {cid}  ({rec.get('reason')})")
            continue
        ok_all = rec["status"] == "pass"
        tag = f"{_G}PASS{_X}" if ok_all else f"{_R}FAIL{_X}"
        print(f"  {tag} {cid}  ({rec.get('latency_s')}s)")
        if not ok_all:
            for d in rec.get("checks") or []:
                if d.startswith("x "):
                    print(f"        {_R}{d}{_X}")
            ans = (rec.get("answer") or "").replace("\n", " ")[:120]
            if ans:
                print(f"        -> answer: {ans!r}")

    print("  " + "-" * 46)
    print(f"  {_G}{passed} passed{_X}  {_R}{failed} failed{_X}  {_Y}{skipped} skipped{_X}"
          + (f"  seed {board['seed']}" if board["seed"] else "") + f"  {board['model']}\n")
    for faculty, (well, of) in board["faculties"].items():
        print(f"  {faculty}: {well} of {of}" if of else f"  {faculty}: {_Y}no case in this run{_X}")


HELPED, HARMED, NO_WORSE, UNSETTLED = ("what was learned helped", "what was learned made it worse",
                                       "no worse with what was learned, and not shown better", "too few tasks settled to say")


def compare_arms(shown: list, held: list) -> dict:
    """The rounds of a copy of ELI shown what it learned and of one it was held back from, side by side. Nothing learned
    can change the first round, so the rounds after it are compared, by the one test every lesson in ELI is judged by
    (epistemics.compare): what was learned helped when the held-back copy is shown worse, made it worse when the shown
    one is, and is no worse when the shown one is shown no worse. The same per focus and per faculty."""
    from eli.cognition.epistemics import compare

    def counted(rounds, faculty=None, focus=None):
        rows = [r for rnd in rounds[1:] for r in rnd["records"] if r.get("status") in ("pass", "fail")
                and (faculty is None or r.get("faculty") == faculty) and (focus is None or r.get("focus") == focus)]
        return float(sum(r["status"] == "pass" for r in rows)), float(len(rows))

    def verdict(a, b):
        if compare(b, a) is True:
            return HELPED
        worse = compare(a, b)
        return HARMED if worse is True else NO_WORSE if worse is False else UNSETTLED

    faculties = sorted({r.get("faculty") or "" for rnd in shown + held for r in rnd["records"]} - {""})
    return {"rounds": [{"seed": a["seed"], "shown": [a["passed"], a["passed"] + a["failed"]],
                        "held back": [b["passed"], b["passed"] + b["failed"]]} for a, b in zip(shown, held)],
            "later": {"shown": counted(shown), "held back": counted(held)},
            "verdict": verdict(counted(shown), counted(held)),
            "focuses": {f: {"shown": counted(shown, focus=f), "held back": counted(held, focus=f),
                            "verdict": verdict(counted(shown, focus=f), counted(held, focus=f))} for f in FOCUSES},
            "faculties": {f: {"shown": counted(shown, f), "held back": counted(held, f),
                              "verdict": verdict(counted(shown, f), counted(held, f))} for f in faculties}}


def _learning_main(args) -> int:
    """The tasks, round after round with new figures each round, in two fresh copies of ELI that differ only in whether
    what they learn is shown where it applies (ELI_LESSONS): one after the other, so one model is loaded at a time."""
    import subprocess
    import tempfile
    rounds, seed = max(2, args.rounds), args.seed or int(time.time())
    D.enter_sandbox()
    arms = {}
    with tempfile.TemporaryDirectory() as tmp:
        for arm, on in (("shown", "1"), ("held back", "0")):
            out = Path(tmp) / f"{on}.json"
            print(f"\n  {arm}: what ELI learns {'is' if on == '1' else 'is not'} shown where it applies")
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--target", "task", "--rounds", str(rounds),
                            "--seed", str(seed), "--json", str(out), *(["--model", args.model] if args.model else []),
                            *(["--filter", args.filter] if args.filter else [])], env={**os.environ, "ELI_LESSONS": on})
            if not out.exists():
                print(f"  {_R}the {arm} copy gave no result{_X}")
                return 1
            arms[arm] = json.loads(out.read_text(encoding="utf-8"))
    result = {**compare_arms(arms["shown"]["rounds"], arms["held back"]["rounds"]), "model": arms["shown"]["model"],
              "seed": seed}
    print(f"\n  ELI learning — {rounds} rounds from seed {seed}  {result['model']}\n  " + "-" * 46)
    for n, rnd in enumerate(result["rounds"], 1):
        print(f"  round {n} (seed {rnd['seed']}): shown {rnd['shown'][0]} of {rnd['shown'][1]}, "
              f"held back {rnd['held back'][0]} of {rnd['held back'][1]}")
    print(f"  after round 1: shown {result['later']['shown'][0]:.0f} of {result['later']['shown'][1]:.0f}, held back "
          f"{result['later']['held back'][0]:.0f} of {result['later']['held back'][1]:.0f}: {result['verdict']}")
    for part, f in [*result["focuses"].items(), *result["faculties"].items()]:
        print(f"  {part}: shown {f['shown'][0]:.0f} of {f['shown'][1]:.0f}, held back {f['held back'][0]:.0f} of "
              f"{f['held back'][1]:.0f}: {f['verdict']}")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2), encoding="utf-8")
    if args.history:
        import datetime
        summary = {"ts": datetime.datetime.now().strftime("%Y%m%dT%H%M%S"), "target": "learning", "model": result["model"],
                   "commit": commit(),
                   "seed": seed, "rounds": rounds, "later": result["later"], "verdict": result["verdict"]}
        print(f"  history -> {append_history(summary, {'summary': summary, 'result': result, 'arms': arms}, suffix='learning')}")
    print()
    return 1 if result["verdict"] == HARMED else 0


def interval(passed: float, of: float) -> tuple:
    """The Wilson interval of a pass rate at the confidence ELI's own comparisons use (epistemics.Z_SIG)."""
    from eli.cognition.epistemics import Z_SIG
    if not of:
        return (0.0, 1.0)
    p, z2 = passed / of, Z_SIG * Z_SIG
    mid, half = (p + z2 / (2 * of)) / (1 + z2 / of), Z_SIG * math.sqrt(p * (1 - p) / of + z2 / (4 * of * of)) / (1 + z2 / of)
    return (round(max(0.0, mid - half), 3), round(min(1.0, mid + half), 3))


def task_summary(records: list) -> dict:
    """Each task's [passed, of] over the settled records, the same per focus, and overall."""
    tasks: dict = {}
    for r in records:
        if r.get("status") in ("pass", "fail"):
            t = tasks.setdefault(r["id"], [0, 0])
            t[0] += r["status"] == "pass"
            t[1] += 1
    return {"tasks": tasks, "focuses": _by_focus(records),
            "overall": [sum(t[0] for t in tasks.values()), sum(t[1] for t in tasks.values())]}


def held_to(now: dict, before: dict) -> list:
    """Where `now` is shown worse than `before` (epistemics.compare), overall and per focus: [(what, now, before)]."""
    from eli.cognition.epistemics import compare
    pairs = [("overall", now["overall"], before.get("overall"))]
    pairs += [(f, now["focuses"].get(f), (before.get("focuses") or {}).get(f)) for f in FOCUSES]
    return [(what, a, b) for what, a, b in pairs if a and b and a[1] and b[1] and compare(tuple(a), tuple(b)) is True]


def _seeds_main(args) -> int:
    """The tasks at `--seeds` seeds, each in a fresh copy of ELI of its own, one after the other (one model loaded at a
    time), so each seed is a sample by itself: each task's pass rate with its interval, the same per focus and overall,
    held to the last recorded run of the same tasks on the same model. Non-zero when this run is shown worse."""
    import datetime
    import tempfile
    seed = args.seed or int(time.time())
    D.enter_sandbox()
    boards = []
    with tempfile.TemporaryDirectory() as tmp:
        for n in range(args.seeds):
            out = Path(tmp) / f"{n}.json"
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--target", "task", "--rounds", "1",
                            "--seed", str(seed + n), "--json", str(out), *(["--model", args.model] if args.model else []),
                            *(["--filter", args.filter] if args.filter else [])])
            if not out.exists():
                print(f"  {_R}the copy at seed {seed + n} gave no result{_X}")
                return 1
            boards.extend(json.loads(out.read_text(encoding="utf-8"))["rounds"])
    model = boards[0].get("model") or ""
    summary = task_summary([r for b in boards for r in b["records"]])
    ref = last_recorded("task", match=lambda r: r.get("model") == model
                        and sorted(r.get("tasks") or {}) == sorted(summary["tasks"]))
    worse = held_to(summary, ref) if ref else []
    print(f"\n  ELI tasks — {args.seeds} seeds from {seed}, each in a fresh copy  {model}\n  " + "-" * 46)
    for tid, (passed, of) in sorted(summary["tasks"].items()):
        lo, hi = interval(passed, of)
        print(f"  {tid}: {passed} of {of} ({lo:.0%}-{hi:.0%})")
    for what, (passed, of) in [*summary["focuses"].items(), ("overall", summary["overall"])]:
        was = (ref or {}).get("overall") if what == "overall" else ((ref or {}).get("focuses") or {}).get(what)
        print(f"  {what}: {passed} of {of}" + (f" (last run {was[0]} of {was[1]})" if was else ""))
    if ref is None:
        print(f"  {_Y}no earlier run of these tasks on this model{_X}: nothing to hold these figures to yet")
    for what, a, b in worse:
        print(f"  {_R}WORSE{_X} {what}: {a[0]} of {a[1]}, against {b[0]} of {b[1]} in the last run ({ref.get('commit')})")
    if args.json:
        Path(args.json).write_text(json.dumps({"model": model, "seed": seed, **summary, "boards": boards}, indent=2),
                                   encoding="utf-8")
    if args.history:
        line = {"ts": datetime.datetime.now().strftime("%Y%m%dT%H%M%S"), "target": "task", "model": model,
                "commit": commit(), "seeds": [seed, seed + args.seeds - 1], **summary}
        print(f"  history -> {append_history(line, {'summary': line, 'boards': boards}, suffix='task')}")
    print()
    return 1 if worse else 0


def commit() -> str:
    """The code a run measured: the checkout's commit, else the version in pyproject.toml (an installed build)."""
    root = Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             timeout=30)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    import re
    found = re.search(r'^version\s*=\s*"([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8")
                      if (root / "pyproject.toml").exists() else "", re.M)
    return found.group(1) if found else ""


def _replay_main(args) -> int:
    """The replay's figures beside the last recorded run; non-zero when one regressed."""
    from tools.eval import replay as R
    result = R.run(runs=args.runs or R.RUNS, model=args.model or D.STUB)
    ref = R.reference_for(result)
    regs = R.regressions(result, ref) if ref else []
    print("\n" + R.table(result, ref))
    if ref is None:
        print(f"  {_Y}no earlier comparable run{_X}: nothing to hold these figures to yet")
    for r in regs:
        print(f"  {_R}REGRESSED{_X} {r['figure']}: {r['now']} (last {r['was']}, noise {r['noise']})")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2), encoding="utf-8")
    if args.history:
        print(f"  history -> {R.record(result, regs)}")
    if args.record_baseline:
        print(f"  baseline -> {R.record_baseline(result)}")
    print()
    return 1 if regs else 0


def _loaded_model_name() -> str:
    """The model the eval actually ran against — for per-model trend/A-B comparison."""
    try:
        from eli.core.paths import get_paths
        snap = Path(get_paths().artifacts_dir) / "runtime_snapshot.json"
        if snap.exists():
            d = json.loads(snap.read_text(encoding="utf-8"))
            return str(d.get("model_name") or Path(str(d.get("model_path") or "")).name or "")
    except Exception:
        pass
    return ""


def eval_dir() -> Path:
    """Where the eval keeps its records: <data>/eval. A sandboxed run keeps its history with the
    real data, not in the folder thrown away."""
    try:
        from eli.core.paths import get_paths
        return Path(D.REAL_DATA_DIR or get_paths().artifacts_dir) / "eval"
    except Exception:
        return Path("artifacts/eval")


def append_history(summary: dict, payload: dict, *, suffix: str = "") -> Path:
    """Keep one run: its full record as history/<ts>[-<suffix>].json and its summary as one line of
    history/trend.jsonl, the line every later run is compared with. Returns the record's path."""
    hist = eval_dir() / "history"
    hist.mkdir(parents=True, exist_ok=True)
    path = hist / (f"{summary['ts']}-{suffix}.json" if suffix else f"{summary['ts']}.json")
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with (hist / "trend.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(summary) + "\n")
    return path


def last_recorded(target: str, match=None):
    """The newest summary in history/trend.jsonl for `target` that `match` accepts, else None."""
    try:
        lines = (eval_dir() / "history" / "trend.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("target") == target and (match is None or match(rec)):
            return rec
    return None


def _write_history(records, target, passed, failed, skipped) -> None:
    """Append a timestamped run record + a one-line trend entry, and persist the
    current regressions — so quality/latency/grounding are tracked across model and
    code changes instead of a single overwritten file (P3), and overnight failures
    become an actionable list (P5). All under artifacts/eval/."""
    import datetime
    evdir = eval_dir()
    hist = evdir / "history"
    ts = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    scored = [r for r in records if r.get("status") in ("pass", "fail")]

    def _mean(key):
        vals = [float(r["result"][key]) for r in scored
                if isinstance(r.get("result"), dict) and r["result"].get(key) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    summary = {
        "ts": ts, "target": target, "model": _loaded_model_name(), "commit": commit(),
        "passed": passed, "failed": failed, "skipped": skipped,
        "pass_rate": round(passed / max(1, passed + failed), 4), "faculties": _by_faculty(records),
        "mean_latency_s": _mean("latency_s"), "mean_grounding": _mean("grounding"),
    }
    append_history(summary, {"summary": summary, "records": records})

    regs =[{"id": r["id"], "checks": r.get("checks")}
            for r in records if r.get("status") == "fail"]
    (evdir / "regressions.json").write_text(
        json.dumps({"ts": ts, "target": target, "model": summary["model"],
                    "count": len(regs), "regressions": regs}, indent=2), encoding="utf-8")
    print(f"  history -> {hist}/{ts}.json  ·  trend.jsonl +1  ·  "
          f"regressions.json ({len(regs)})\n")


if __name__ == "__main__":
    raise SystemExit(main())
