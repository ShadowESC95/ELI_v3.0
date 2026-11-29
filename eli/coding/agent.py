"""CodeAgent — the orchestrator that composes ELI's coding capabilities.

solve(task) runs the full frontier-grade loop:

    plan  →  seed implementation  →  synthesize tests  →
    tree search (beam + UCB refinement, mandatory execution feedback,
                 bug-memory recall on failures, fix recording on success)  →
    best verified candidate + full provenance.

The LLM is reached through an injected `generate` callable; the default is the
local inference broker, so this is model-agnostic and the whole pipeline is
unit-testable with a stub generator.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from eli.coding.budget import Deadline, DEFAULT_SOLVE_BUDGET_S, _shutting_down
from eli.coding.planner import plan_task, implement
from eli.coding.verification import Candidate, verify_candidate, synthesize_tests, critique_candidate
from eli.coding.search import tree_search, SearchResult
from eli.coding.bug_memory import BugMemory, get_bug_memory
from eli.utils.log import get_logger

log = get_logger(__name__)

GenerateFn = Callable[..., str]


def _broker_generate(prompt: str, *, system: str = "", max_tokens: int = 2000,
                     temperature: float = 0.2) -> str:
    """Default generator backed by ELI's local inference broker (model-agnostic).

    Every call the coding loop makes is one ELI makes for itself, held to a shape (a plan as JSON, code
    and nothing else, a critique, a test file), so each asks the model to answer without reasoning
    first (gguf_inference.force_no_think: through the template's own switch where it has one). With
    reasoning on, a GENERATE_SCRIPT on a thinking model took 13 minutes: the plan came back as "Here's a
    thinking process: ..." and failed to parse, and three code passes of ~180 s each were thinking."""
    try:
        from eli.cognition.inference_broker import get_broker
        broker = get_broker()
    except Exception as exc:
        log.debug(f"[CODE_AGENT] broker unavailable: {exc}")
        return ""
    try:
        from eli.cognition.gguf_inference import force_no_think as _answer_only
    except Exception:
        log.debug("[CODE_AGENT] no thinking switch to set", exc_info=True)
        from contextlib import nullcontext as _answer_only
    with _answer_only():
        for kwargs in ({"system": system, "max_tokens": max_tokens, "temperature": temperature},
                       {"max_tokens": max_tokens, "temperature": temperature},
                       {}):
            try:
                return broker.infer(prompt, **kwargs) or ""
            except TypeError:
                continue
            except Exception as exc:
                log.debug(f"[CODE_AGENT] broker.infer failed: {exc}")
                return ""
    return ""


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except Exception:
        return default


@dataclass
class CodeResult:
    ok: bool
    solved: bool
    code: str
    language: str
    score: float
    plan: Dict[str, Any]
    tests: str
    search: Dict[str, Any]
    bug_class: Optional[str]
    message: str
    patch: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "ok": self.ok, "solved": self.solved, "code": self.code,
            "language": self.language, "score": round(self.score, 3),
            "plan": self.plan, "search": self.search, "bug_class": self.bug_class,
            "message": self.message,
        }
        if self.patch is not None:
            out["patch"] = self.patch
        return out


class CodeAgent:
    def __init__(self, generate: Optional[GenerateFn] = None,
                 bug_memory: Optional[BugMemory] = None):
        self.generate = generate or _broker_generate
        try:
            self.bug_memory = bug_memory or get_bug_memory()
        except Exception:
            self.bug_memory = None

    def solve(self, task: str, *, language: str = "python", use_tests: bool = True,
              beam: Optional[int] = None, max_iterations: Optional[int] = None,
              run_timeout: float = 20.0, target_score: float = 0.95,
              use_dag: Optional[bool] = None,
              deadline: "Deadline | float | None" = None,
              target_file: "str | os.PathLike | None" = None) -> CodeResult:
        """`run_timeout` is the SANDBOX subprocess timeout for executing candidate
        code. `deadline` is the wall-clock budget for the whole solve — one shared
        absolute instant threaded through the DAG, tree search and critique passes.

        Solving has no side effects on ELI's source. `target_file`, when the task asks for a
        new version of one file, makes the result carry the change as a proposal (`patch`,
        never applied here)."""
        if not (task or "").strip():
            return CodeResult(False, False, "", language, 0.0, {}, "", {}, None,
                              "empty task")
        deadline = Deadline.coerce(
            deadline if deadline is not None else DEFAULT_SOLVE_BUDGET_S, label="solve")
        # Subtask-DAG path for decomposable tasks (shared eli.core.dag engine).
        if use_dag is None:
            use_dag = os.environ.get("ELI_CODING_DAG", "1").strip().lower() not in ("0", "false", "no", "off")
        if use_dag and language == "python":
            dag_cr = self._try_dag_solve(task, use_tests=use_tests, run_timeout=run_timeout,
                                         target_score=target_score, deadline=deadline)
            if dag_cr is not None and dag_cr.code.strip() and (dag_cr.solved or dag_cr.score >= 0.5):
                if target_file is not None:
                    from eli.coding.patches import propose_file_patch
                    dag_cr.patch = propose_file_patch(target_file, dag_cr.code)
                return dag_cr   # else fall through to single-shot
            # A self-repair task rarely composes into a runnable module, so the
            # fall-through is the common case, not the exception — it must not run
            # a second full pass on an exhausted budget.
            if dag_cr is not None and deadline.expired():
                return dag_cr
        return self._solve_single(task, language=language, use_tests=use_tests, beam=beam,
                                   max_iterations=max_iterations, run_timeout=run_timeout,
                                   target_score=target_score, deadline=deadline,
                                   target_file=target_file)

    def _try_dag_solve(self, task: str, *, use_tests: bool, run_timeout: float,
                       target_score: float,
                       deadline: Optional[Deadline] = None) -> Optional[CodeResult]:
        """Decompose into a subtask DAG; solve nodes topologically; verify the
        composed module. Returns None when the task is a single node."""
        deadline = Deadline.coerce(deadline, label="dag_solve")
        try:
            from eli.coding.plan_graph import solve_dag
            from eli.coding.verification import Candidate, verify_candidate
            def _node_solver(node_task: str):
                return self._solve_single(node_task, language="python", use_tests=False,
                                          beam=2, max_iterations=2, run_timeout=run_timeout,
                                          target_score=target_score, deadline=deadline)
            dag_res = solve_dag(task, self.generate, language="python",
                                single_solver=_node_solver, deadline=deadline)
            if dag_res is None or not dag_res.combined_code.strip():
                return None
            cand = Candidate(code=dag_res.combined_code, language="python", origin="dag")
            tests = synthesize_tests(task, dag_res.combined_code, self.generate) if use_tests else ""
            verify_candidate(cand, tests=tests or None, run_timeout=run_timeout)
            if cand.syntax_ok is False:
                # Composition produced un-parseable code — don't ship it; let the
                # single-shot path try for one coherent module instead.
                log.debug("[CODE_AGENT] DAG composition failed syntax; falling back to single-shot")
                return None
            return CodeResult(
                ok=bool(cand.code.strip()), solved=cand.score >= target_score, code=cand.code,
                language="python", score=cand.score,
                plan={"approach": "subtask DAG", "steps": dag_res.order},
                tests=tests, search={"mode": "dag", **dag_res.to_dict(), "best": cand.summary()},
                bug_class=(cand.diagnosis.bug_class.value if cand.diagnosis else None),
                message=f"DAG solve over {len(dag_res.order)} nodes (score {cand.score:.2f})",
            )
        except Exception as exc:
            log.debug(f"[CODE_AGENT] DAG solve failed, using single-shot: {exc}")
            return None

    def _solve_single(self, task: str, *, language: str = "python", use_tests: bool = True,
                      beam: Optional[int] = None, max_iterations: Optional[int] = None,
                      run_timeout: float = 20.0, target_score: float = 0.95,
                      deadline: Optional[Deadline] = None,
                      target_file: "str | os.PathLike | None" = None) -> CodeResult:
        beam = beam if beam is not None else _env_int("ELI_CODING_BEAM", 3)
        max_iterations = (max_iterations if max_iterations is not None
                          else _env_int("ELI_CODING_MAX_ITERS", 6))
        deadline = Deadline.coerce(deadline, label="solve_single")

        def _aborted(stage: str) -> CodeResult:
            return CodeResult(False, False, "", language, 0.0, {}, "", {}, None,
                              f"halted at {stage}: {'shutdown' if _shutting_down() else 'deadline'}")

        # 0) Repo context — relevant EXISTING project code (named files' imports + the
        #    defs of symbols the task names) so the agent writes against real APIs/patterns
        #    instead of guessing (Advancement C; deterministic, offline, bounded).
        try:
            from eli.coding.repo_context import gather_repo_context
            ctx = gather_repo_context(task)
        except Exception:
            ctx = ""

        # Every model call below is gated on the shared deadline, checked BEFORE
        # the call — one generation can outlast the whole budget on a local model.
        # 1) Plan (structured decomposition; reasoning-native budget — see plan_task)
        if deadline.check("plan"):
            return _aborted("plan")
        plan = plan_task(task, self.generate, language=language, context=ctx)

        # 2) Seed implementation — used as concrete context for test synthesis
        if deadline.check("seed"):
            return _aborted("seed")
        seed_code = implement(task, plan, self.generate, language=language,
                              context=ctx, temperature=0.2)

        # 3) Synthesize tests (only meaningful for Python execution gating)
        tests = ""
        if use_tests and language == "python" and seed_code.strip() and not deadline.check("tests"):
            tests = synthesize_tests(task, seed_code, self.generate)

        # 4) Tree search with mandatory execution feedback + bug memory
        result: SearchResult = tree_search(
            task, self.generate, plan=plan, language=language, tests=tests or None,
            beam=beam, max_iterations=max_iterations, target_score=target_score,
            run_timeout=run_timeout, bug_memory=self.bug_memory, context=ctx,
            deadline=deadline,
        )
        best = result.best
        solved = result.solved

        # 5) Self-critique (Advancement D) — even a gate-passing candidate can carry an
        #    edge-case bug tests miss. One model review; if it names concrete issues, one
        #    more refinement, kept only if it scores at least as well. Off via ELI_CODING_CRITIQUE=0.
        if (best.code.strip() and self.generate is not None
                and _env_int("ELI_CODING_CRITIQUE", 1)
                and not deadline.check("critique")):
            try:
                issues = critique_candidate(task, best.code, self.generate,
                                            language=language, context=ctx)
                if issues and not deadline.check("critique_refine"):
                    refined = implement(task, plan, self.generate, language=language,
                                        context=ctx, prior_code=best.code,
                                        feedback="self-review found issues — fix these:\n" + issues)
                    rc = Candidate(code=refined, language=language, origin="critique")
                    verify_candidate(rc, tests=tests or None, run_timeout=run_timeout)
                    if rc.code.strip() and rc.score >= best.score:
                        best = rc
                        solved = best.score >= target_score
            except Exception as _crit_e:
                log.debug(f"[CODE_AGENT] critique pass skipped: {_crit_e}")

        msg = (f"solved (score {best.score:.2f})" if solved
               else f"best effort (score {best.score:.2f}, gate: {best.gate_failed or 'none'})")

        # Solving never writes. When the candidate was written as a new version of a named file,
        # what it would change there comes back as a proposal; applying it is the owner's call,
        # through the one gated applier (SelfImprovementEngine.apply_patch_set).
        patch_result: Optional[Dict[str, Any]] = None
        if target_file is not None and best.code.strip() and language == "python":
            from eli.coding.patches import propose_file_patch
            patch_result = propose_file_patch(target_file, best.code)

        return CodeResult(
            ok=bool(best.code.strip()), solved=solved, code=best.code,
            language=language, score=best.score, plan={"approach": plan.approach, "steps": plan.steps},
            tests=tests, search=result.to_dict(),
            bug_class=(best.diagnosis.bug_class.value if best.diagnosis else None),
            message=msg, patch=patch_result,
        )


def solve(task: str, **kwargs) -> Dict[str, Any]:
    """Convenience entry: run the default agent and return a plain dict."""
    return CodeAgent().solve(task, **kwargs).to_dict()
