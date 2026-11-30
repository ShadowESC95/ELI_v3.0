#!/usr/bin/env python3
"""
ELI Proactive Daemon - Self-Improvement & Intelligence System
==============================================================

Option B (TWO DBs):
- Reads user-facing memories/conversations from USER DB
- Writes proactive observations/improvements/errors to AGENT DB
"""

import hashlib
import os
import re
import sys
import time
import json

# Logger for safety-wrapper suppressed-exception reporting (used before the
# module's main logger exists; must be defined at the top of the file).
import logging as _swlog_logging
_SWLOG = _swlog_logging.getLogger(__name__)

import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Any, Dict, List, Optional
import threading
import queue
from eli.core.paths import get_paths
from eli.runtime.self_model_refresh import refresh_all_overlays_nonfatal
from eli.planning.proposal_memory_bridge import drain_proposals_to_agent_memory

# IMPORTANT: don't force sys.path unless you're running this file directly.
# In normal package use, PYTHONPATH/src handles it.
if __name__ == "__main__":
    # Add the parent of the package root so `import eli` works in both flat and src layouts.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from eli.memory import (
    get_memory,
    get_agent_memory,
    resolve_db_paths,
)

from eli.utils.log import get_logger
log = get_logger(__name__)

# The owner's pace (how long chores wait after one of their turns) is measured by the inference
# broker, which every background model call asks (eli/cognition/inference_broker.OwnerPace).
from eli.cognition.inference_broker import BASE_WINDOW_S, OwnerPace as _OwnerPace, owner_pace  # noqa: E402,F401

_PACE = owner_pace()


def _foreground_busy(window: Optional[float] = None) -> bool:
    """True when a user turn is running, or ran recently enough to defer chores: within the owner's
    usual pause between turns this session (_OwnerPace), unless `window` says otherwise.

    Re-queried at EVERY guard rather than snapshotted once per tick. The blocks
    this gates each run multi-minute LLM work, so a reading taken at the top of
    the tick is already stale by the time the later guards consult it. Observed
    live on a CPU-offloaded 27B: one foreground turn waited behind BOTH a 241s
    news synthesis and a 156s self-improvement pass, which started from a single
    reading taken seconds before the user typed. The in-flight abort can yield a
    generation already running; only a fresh reading stops the NEXT one starting.
    """
    try:
        from eli.cognition.inference_broker import foreground_recently_active as _fra
        return bool(_fra(_PACE.usual() if window is None else window))
    except Exception:
        return False


def _owner_away() -> bool:
    """Quiet for longer than any pause the owner has taken between turns this session: the only time
    a job of many model calls (self-repair) starts, so it is not caught mid-call by their next turn."""
    return not _foreground_busy(_PACE.longest())


class ProactiveDaemon:
    """
    Self-improving proactive intelligence daemon
    - READS: user DB
    - WRITES: agent DB
    """

    def __init__(self):
        self.paths = get_paths()
        self.project_root = self.paths.project_root
        self.package_root = Path(__file__).resolve().parents[2]
        self.running = False
        self.paused = False
        self.suggestion_queue = queue.Queue()

        # Two DB handles
        self.user_mem = get_memory()
        self.agent_mem = get_agent_memory()

        # Keep db_path attribute for legacy code paths that still use sqlite3 directly
        # (but this should always refer to AGENT DB in Option B)
        self.db_path = Path(self.agent_mem.db_path)

        # Cross-tick suggestion dedup: normalised text -> last-emitted epoch. analyze_user_patterns()
        # re-derives the same stable signals every 10-minute cycle (user_goal, time_habit, topic_focus),
        # so without this the proactive tab fills with repeats. Persisted so a restart doesn't replay
        # the backlog.
        self._emitted_suggestions: Dict[str, float] = {}
        self._emitted_path = Path(self.user_mem.db_path).parent.parent / "proactive" / "emitted_suggestions.json"
        try:
            if self._emitted_path.exists():
                self._emitted_suggestions = {
                    str(k): float(v)
                    for k, v in json.loads(self._emitted_path.read_text(encoding="utf-8")).items()
                }
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        log.debug("[PROACTIVE] Daemon initialized")
        log.debug(f"[PROACTIVE] USER DB  : {self.user_mem.db_path}")
        log.debug(f"[PROACTIVE] AGENT DB : {self.agent_mem.db_path}")

    def _should_emit(self, kind: str, text: str, ttl_sec: float = 24 * 3600) -> bool:
        """True when this (kind, text) suggestion hasn't been surfaced within
        ttl_sec. A changed text (e.g. a new focus topic) always passes — dedup
        is on content, so evolving signals still come through."""
        norm = " ".join(str(text or "").lower().split())
        if not norm:
            return False

        # Hold non-urgent initiative when the user is frustrated or low. This is the
        # single choke point for unprompted suggestions ("pattern", "improvement",
        # "home"), so gating here covers all of them. The emotional check-in does NOT
        # pass through here — it queues directly — which is deliberate: a low mood is
        # the reason to ask how someone is, and the reason not to pitch them a tip.
        try:
            from eli.cognition.affect_policy import should_defer_proactive
            defer, why = should_defer_proactive()
            if defer:
                log.debug("[PROACTIVE] holding '%s' suggestion — %s", kind, why)
                return False
        except Exception:
            log.debug("[PROACTIVE] affect gate unavailable", exc_info=True)

        key = f"{kind}|{hashlib.sha1(norm.encode()).hexdigest()}"
        now = time.time()
        # purge expired entries so the state file stays small
        self._emitted_suggestions = {
            k: v for k, v in self._emitted_suggestions.items() if now - v < ttl_sec
        }
        if key in self._emitted_suggestions:
            return False
        self._emitted_suggestions[key] = now
        try:
            self._emitted_path.parent.mkdir(parents=True, exist_ok=True)
            self._emitted_path.write_text(
                json.dumps(self._emitted_suggestions), encoding="utf-8")
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)
        return True

    # ------------------------------
    # Low-level helpers (agent DB)
    # ------------------------------

    def _safe_execute_query(self, query, params=(), fetch_all=True):
        """
        Executes query against AGENT DB (proactive/internal).
        Missing tables -> empty result.
        """
        try:
            con = sqlite3.connect(str(self.db_path))
            cur = con.cursor()
            cur.execute(query, params)
            result = cur.fetchall() if fetch_all else cur.fetchone()
            con.close()
            return result
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                return [] if fetch_all else None
            raise

    # Reads: USER DB. Writes: AGENT DB.

    def _frequent_behaviour_patterns(self) -> List[Dict[str, Any]]:
        """Things the user does a lot that never become time-scheduled rules (screenshots, media, news)
        make ELI offer to streamline them: 'frequent_behavior' signals for goal autogenesis. The bar is
        eli.planning.habits.offer_threshold, from how the owner answered such offers before (it was a
        fixed 8). An action that fails more often than it works is not a routine but something broken:
        it goes to repair as a recurring error, and is never offered to be done faster."""
        mem = self.user_mem
        if not hasattr(mem, "get_detected_habits"):
            return []
        from eli.planning.habits import offer_threshold
        bar = offer_threshold(mem)
        out: List[Dict[str, Any]] = []
        # Every habit of the window: the user's own counts below decide what is offered or repaired.
        # The first five by use were all that was looked at, so a sixth that failed more often than it
        # worked never reached repair.
        for hb in mem.get_detected_habits(min_count=1, limit=sys.maxsize) or []:
            if not isinstance(hb, dict):
                continue
            name = str(hb.get("name") or hb.get("command") or "").strip()
            worked, failed = int(hb.get("count", 0) or 0), int(hb.get("failed", 0) or 0)
            if not name:
                continue
            label = name.replace("_", " ").lower()
            if failed > worked:
                out.append({"type": "recurring_error", "error": f"{name} fails more often than it works",
                            "count": failed,
                            "suggestion": f"Broken, not a routine: {label} failed {failed} of its "
                                          f"{failed + worked} recent uses"})
            elif worked >= bar:
                out.append({"type": "frequent_behavior", "behavior": name, "count": worked, "offer_at": bar,
                            "suggestion": f"Frequent behaviour: {label} (×{worked}) — offer to streamline"})
        return out

    def analyze_user_patterns(self) -> List[Dict[str, Any]]:
        """
        Analyze user-facing memories for MEANINGFUL patterns (READ USER DB).
        Produces at most ~5 concise signals per cycle — no bi-gram spam.
        """
        patterns: List[Dict[str, Any]] = []

        user_db = Path(self.user_mem.db_path)
        if not user_db.exists():
            return patterns

        try:
            con = sqlite3.connect(str(user_db))
            cur = con.cursor()
            rows: List[tuple] = []
            try:
                cur.execute(
                    "SELECT ts, text, tags FROM memories "
                    "WHERE kind NOT IN ('reflection','assistant_insight','session_summary','conversation') "
                    "ORDER BY ts DESC LIMIT 300"
                )
                rows = cur.fetchall()
            except Exception:
                _SWLOG.debug("suppressed exception", exc_info=True)
            try:
                cur.execute(
                    "SELECT timestamp, content, '' FROM conversation_turns "
                    "WHERE role='user' ORDER BY timestamp DESC LIMIT 200"
                )
                rows += cur.fetchall()
            except Exception:
                _SWLOG.debug("suppressed exception", exc_info=True)
            con.close()
        except sqlite3.OperationalError:
            return patterns

        if not rows:
            return patterns

        # Pattern 1: peak activity hour (single result). Robust hour extraction: the old
        # fromtimestamp(float(ts)).hour counted rows with ts=0/NULL/default (common in `memories`) as
        # hour 0 and produced a permanent fake "Peak activity at 00:00". Skip non-real timestamps;
        # accept epoch seconds, epoch ms and ISO strings.
        def _real_hour(_ts):
            # numeric epoch (seconds or ms)
            try:
                _v = float(_ts)
                if _v >= 1_000_000_000_000:      # epoch milliseconds
                    return datetime.fromtimestamp(_v / 1000.0).hour
                if _v >= 1_000_000_000:          # epoch seconds (≥ 2001)
                    return datetime.fromtimestamp(_v).hour
                return None                      # 0 / tiny / default → not real activity
            except (TypeError, ValueError):
                _SWLOG.debug("suppressed exception", exc_info=True)
            # ISO-ish datetime string fallback
            _s = str(_ts).strip()
            for _fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S",
                         "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
                try:
                    return datetime.strptime(_s[:26], _fmt).hour
                except Exception:
                    continue
            return None

        # Peak activity reflects when the user actually talks to ELI: only genuine user conversation
        # turns, de-noised. Auto-generated memories, STT-echo fragments, [filtered]/repeated-char
        # junk and exact prompt replays (test sessions) must not skew it.
        hour_counts: Dict[float, float] = {}
        try:
            _pc = sqlite3.connect(str(user_db))
            _seen_norm: set = set()
            # Window to RECENT activity (default 30 days) and weight the last week 2x, so
            # the "most active hour" tracks the user's CURRENT routine instead of a frozen
            # all-time peak (an ancient pile of 08:00 sessions used to dominate forever).
            _now_ts = time.time()
            _win_days = float(os.environ.get("ELI_HABIT_WINDOW_DAYS", "30") or 30)
            _cutoff = _now_ts - _win_days * 24 * 3600
            _recent_cut = _now_ts - 7 * 24 * 3600
            for _uts, _utext in _pc.execute(
                "SELECT timestamp, content FROM conversation_turns "
                "WHERE role='user' AND timestamp > ? ORDER BY timestamp DESC LIMIT 1500",
                (_cutoff,),
            ).fetchall():
                _h = _real_hour(_uts)
                if _h is None:
                    continue
                _t = str(_utext or "").strip()
                _low = _t.lower()
                if len(_t) < 4:
                    continue
                if "[filtered]" in _low or len(set(_t)) <= 2:
                    continue  # filtered junk / "xxxx" / repeated-char noise
                _norm = (_h, _low[:48])
                if _norm in _seen_norm:
                    continue  # dedupe identical prompts (test replays)
                _seen_norm.add(_norm)
                # Recency weight: turns in the last 7 days count double, so a shift in the
                # user's routine surfaces within days rather than being outvoted by weeks of
                # history.
                _w = 2.0 if (_uts and float(_uts) >= _recent_cut) else 1.0
                hour_counts[_h] = hour_counts.get(_h, 0.0) + _w
            _pc.close()
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)
        if hour_counts and sum(hour_counts.values()) > 5:
            _ranked = sorted(hour_counts.items(), key=lambda kv: kv[1], reverse=True)
            peak, _peak_n = _ranked[0]
            _second = _ranked[1][1] if len(_ranked) > 1 else 0
            # Only claim a single peak when it's a clear winner; otherwise report
            # the active window honestly instead of a misleading single hour.
            if _peak_n >= max(3, int(_second * 1.3) + 1):
                patterns.append({
                    "type": "time_habit",
                    "peak_hour": peak,
                    "suggestion": f"Most active around {peak:02d}:00 "
                                  f"(recent {int(_win_days)}d, recency-weighted)",
                })
            else:
                _top = ", ".join(f"{h:02d}:00" for h, _ in _ranked[:3])
                patterns.append({
                    "type": "time_habit",
                    "peak_hour": peak,
                    "suggestion": f"Activity spread across {_top}",
                })

        # Pattern 2: the user's focus, from the one estimator of their interests (eli/memory/interest.py):
        # each topic's base-level activation over their own mentions, on the time scale of days and only
        # once it came up on more than one day, so ten mentions over months and one yesterday are told
        # apart; the share is of their whole attention. A second counter here (its own stopword list,
        # "at least three mentions") disagreed with it, and nothing is reported when it cannot be read.
        try:
            from eli.memory.interest import focus as _focus
            top = [(w, s) for w, s in _focus(5) if s > 0.0]
        except Exception:
            _SWLOG.debug("interest unreadable", exc_info=True)
            top = []
        topics = ", ".join(f"{w} ({s:.0%} of your attention)" for w, s in top)
        if top:
            patterns.append({
                "type": "topic_focus",
                "topics": [w for w, _ in top],
                "suggestion": f"Current focus areas: {topics}"
            })

        # ── Pattern 3: PDF analysis usage ───────────────────────────────────
        try:
            con = sqlite3.connect(str(user_db))
            cur = con.cursor()
            cur.execute(
                "SELECT COUNT(*) FROM memories WHERE tags LIKE '%pdf_analysis%' AND ts > ?",
                (time.time() - 30 * 24 * 3600,),
            )
            pdf_row = cur.fetchone()
            con.close()
            if pdf_row and pdf_row[0] and int(pdf_row[0]) > 5:
                patterns.append({
                    "type": "high_pdf_usage",
                    "count": int(pdf_row[0]),
                    "suggestion": f"Heavy PDF usage ({pdf_row[0]} in 30d) — pipeline automation may help"
                })
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        # Pattern 4: recurring errors from the agent DB. Filter out world-awareness metric strings
        # (repair_pressure=X.XX, memory_confidence=X.XX): they're state readings, not errors, and
        # must not surface as recurring failure patterns.
        _AWARENESS_METRIC_RE = re.compile(
            r"\b(?:repair_pressure|memory_confidence|evidence_confidence|"
            r"uncertainty|autonomy_pressure|reflection_depth|tool_activity|"
            r"curiosity|focus|cognitive_load)\s*=\s*\d",
            re.IGNORECASE,
        )
        try:
            con = sqlite3.connect(str(self.db_path))
            cur = con.cursor()
            # Only surface current recurring errors. Without a recency window an old open failure (a
            # one-off LIST_DIR misroute days ago) replayed as "recurring" every tick and re-raised
            # repair_pressure. Window to the last 48h using whichever timestamp the row carries.
            _recent_cutoff = time.time() - float(
                os.environ.get("ELI_RECURRING_ERROR_WINDOW_S", str(48 * 3600))
            )
            # Rows noted from turns that went wrong without anything raising (source 'anomaly': the
            # person rejected a reply, a claim was dropped, a promise was not kept, a job failed) are
            # evidence for calibration, held with the person's own words: never a recurring failure to
            # fix. Read as one, an angry sentence of the owner's became a self-repair goal.
            cur.execute(
                "SELECT error, occurrence_count FROM failures "
                "WHERE occurrence_count >= 2 "
                "AND COALESCE(source, '') <> 'anomaly' "
                "AND COALESCE(status, 'open') NOT IN ('resolved', 'closed') "
                "AND COALESCE(last_seen, timestamp, ts, 0) >= ? "
                "ORDER BY COALESCE(last_seen, timestamp, ts, 0) DESC LIMIT 10",
                (_recent_cutoff,),
            )
            _added = 0
            for err, cnt in (cur.fetchall() or []):
                err_str = str(err or "").strip()
                # Skip awareness metric entries — they pollute recurring_error
                # pattern detection and falsely raise repair_pressure again.
                if _AWARENESS_METRIC_RE.search(err_str):
                    continue
                if _added >= 3:
                    break
                patterns.append({
                    "type": "recurring_error",
                    "error": err_str[:80],
                    "count": int(cnt or 1),
                    "suggestion": f"Recurring error (×{cnt}): {err_str[:80]}"
                })
                _added += 1
            con.close()
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        # ── Pattern 5: Active project signals from user_patterns table ───────
        try:
            con = sqlite3.connect(str(user_db))
            cur = con.cursor()
            # Read only the dynamic project signal (project.current, from the LLM session summary's
            # CURRENT WORK) and genuinely dynamic project rows, never the legacy hard-coded 'project.eli*'
            # rows (frozen "developing ELI" canned facts). They're no longer written, and this also
            # neutralises any left in an existing DB.
            cur.execute(
                "SELECT pattern_data, COALESCE(timestamp, ts) FROM user_patterns "
                "WHERE pattern_type LIKE 'project%' "
                "AND pattern_type NOT LIKE 'project.eli%' "
                "ORDER BY COALESCE(timestamp, ts, id) DESC LIMIT 3"
            )
            proj_rows = cur.fetchall()
            con.close()
            if proj_rows:
                proj = (proj_rows[0][0] or "").strip()[:120]
                proj_ts = proj_rows[0][1]
                if proj:
                    import time as _time
                    age_hours = (_time.time() - proj_ts) / 3600 if proj_ts else None
                    # Staleness ceiling for project notes. A note is a current-work line from a past session, and
                    # once it ages out it isn't current (a 13h-old "executing a full audit" got asserted as fact).
                    # Past the ceiling drop it; between 4h and the ceiling frame it as a possibly stale note.
                    # ELI_PROJECT_STALE_H, default 12.
                    try:
                        _stale_h = float(os.environ.get("ELI_PROJECT_STALE_H", "12"))
                    except Exception:
                        _stale_h = 12.0
                    _emit = True
                    if age_hours is None:
                        suggestion = f"Active project signal: {proj}"
                    elif age_hours >= _stale_h:
                        _emit = False  # too old to be "current" — do not surface
                    elif age_hours >= 4:
                        age_days = age_hours / 24
                        age_label = (f"{age_days:.0f}d ago" if age_days >= 2
                                     else f"{age_hours:.0f}h ago")
                        suggestion = (f"Earlier project note ({age_label}, may be stale — "
                                      f"NOT necessarily current activity): {proj}")
                    else:
                        suggestion = f"Active project signal: {proj}"
                    if _emit:
                        patterns.append({
                            "type": "active_project",
                            "suggestion": suggestion
                        })
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        # ── User Model: goal-aligned signal (tailor proposals to stated goals) ──
        try:
            from eli.runtime.user_model import read_user_model
            _um = read_user_model()
            from eli.onboarding.interview import NONCOMMITTAL_FOCUS
            _goals = [g for g in (_um.get("goals") or []) if NONCOMMITTAL_FOCUS.lower() not in str(g).lower()]
            if _goals:
                patterns.append({"type": "user_goal",
                                 "suggestion": f"User goal to support: {_goals[0]}"})
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        # Pattern 6: frequent behaviours -> proactive proposals, and broken ones -> repair.
        try:
            patterns.extend(self._frequent_behaviour_patterns())
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        # Store a single compact observation (not per-pattern spam)
        if patterns:
            try:
                self.agent_mem.add_observation(
                    category="proactive_patterns",
                    observation="pattern_summary",
                    content=json.dumps({
                        "count": len(patterns),
                        "types": [p["type"] for p in patterns]
                    })[:1000],
                )
            except Exception:
                _SWLOG.debug("suppressed exception", exc_info=True)

        # --- Trend detection: compare against the previous tick's focus ---
        self._trend_patterns(patterns)

        # Persist current patterns as an observation for future trend comparison
        try:
            _obs_payload = json.dumps({
                "patterns": [{"type": p.get("type"), "topics": p.get("topics", [])} for p in patterns],
                "ts": time.time(),
            })
            _obs_mem = self.agent_mem or self.user_mem
            if _obs_mem:
                _obs_mem.add_observation("proactive_pattern_tick", _obs_payload)
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        log.debug(f"[PROACTIVE] Pattern analysis: {len(patterns)} signals ({', '.join(p['type'] for p in patterns)})")
        return patterns

    def _trend_patterns(self, patterns: List[Dict[str, Any]]) -> None:
        """Topics that came into or left the user's focus since the previous tick, added to `patterns`."""
        # --- Trend detection: compare against last stored observation ---
        # This closes the loop: patterns are not just logged once, they're
        # compared to past patterns to surface rising/falling trends.
        try:
            # The previous tick's focus, kept by this daemon. Read back from the newest observations
            # it was not found at all: this tick writes others first (the pattern summary, habits),
            # so the same five topics were "not seen in prior ticks" tick after tick. Only the first
            # tick after a start reads the stored rows, and with no prior focus found nothing is
            # called emerging or fading.
            _prior = getattr(self, "_last_focus", None)
            _last_obs = [] if _prior is not None else (
                self.agent_mem.get_recent_observations(limit=5) if self.agent_mem else [])
            _past_topics: set = set(_prior or ())
            for _obs in _last_obs:
                _obs_content = str(_obs.get("content") or _obs.get("notes") or "")
                if "topic_focus" in _obs_content:
                    try:
                        _obs_data = json.loads(_obs_content) if _obs_content.startswith("{") else {}
                        # The payload written below nests topics inside `patterns[]`, so reading a top-level "topics"
                        # key found nothing. _past_topics stayed empty, every topic looked new each tick (the same five
                        # words "not seen in prior ticks" all night) and trend_fading, gated on _past_topics, could
                        # never fire.
                        for _p in _obs_data.get("patterns", []) or []:
                            if str((_p or {}).get("type") or "") != "topic_focus":
                                continue
                            for _t in (_p or {}).get("topics", []) or []:
                                _past_topics.add(str(_t).lower())
                        # Tolerate the flat shape in case an older row is read.
                        for _t in _obs_data.get("topics", []) or []:
                            _past_topics.add(str(_t).lower())
                    except Exception:
                        _SWLOG.debug("suppressed exception", exc_info=True)
            # Rows written before the filler-word filter still carry "haha", "well", "high" as topics.
            try:
                from eli.runtime.reflection import topic_words as _topic_words
                _past_topics = {t for t in _past_topics if _topic_words(t)}
            except Exception:
                _SWLOG.debug("legacy topics not filtered", exc_info=True)
            for _pat in patterns:
                if _pat.get("type") == "topic_focus":
                    _cur_topics = set(str(t).lower() for t in _pat.get("topics", []))
                    self._last_focus = set(_cur_topics)
                    _new_topics = _cur_topics - _past_topics
                    _dropped = _past_topics - _cur_topics
                    if _new_topics and _past_topics:
                        patterns.append({
                            "type": "trend_emerging",
                            "topics": list(_new_topics),
                            "suggestion": f"Emerging focus: {', '.join(_new_topics)} (not seen in prior ticks)",
                        })
                    if _dropped and _past_topics:
                        patterns.append({
                            "type": "trend_fading",
                            "topics": list(_dropped),
                            "suggestion": f"Fading interest: {', '.join(_dropped)} (seen before, gone now)",
                        })
                    break
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)


    def analyze_code_quality(self) -> List[Dict[str, Any]]:
        """
        Analyze ELI's own code for improvements (WRITE to AGENT DB)
        """
        improvements: List[Dict[str, Any]] = []
        unread: List[str] = []

        code_files = [
            self.package_root / "execution" / "executor_enhanced.py",
            self.package_root / "execution" / "router_enhanced.py",
            self.package_root / "kernel" / "engine.py",
        ]

        for file_path in code_files:
            if not file_path.exists():
                continue

            try:
                content = file_path.read_text()
                lines = content.split("\n")

                # Duplicate lines heuristic
                line_counts: Dict[str, int] = {}
                for line in lines:
                    stripped = line.strip()
                    if len(stripped) > 20:
                        line_counts[stripped] = line_counts.get(stripped, 0) + 1
                duplicates = {k: v for k, v in line_counts.items() if v > 2}
                if duplicates:
                    improvements.append({
                        "file": file_path.name,
                        "type": "duplicate_code",
                        "count": len(duplicates),
                        "priority": 2,
                        "suggestion": f"Found {len(duplicates)} duplicate code blocks - consider refactoring"
                    })

                # Long functions heuristic
                in_function = False
                function_line_count = 0
                function_name = ""

                for line in lines:
                    if line.strip().startswith("def "):
                        if function_line_count > 100:
                            improvements.append({
                                "file": file_path.name,
                                "type": "long_function",
                                "function": function_name,
                                "lines": function_line_count,
                                "priority": 3,
                                "suggestion": f"Function '{function_name}' is {function_line_count} lines - consider splitting"
                            })
                        in_function = True
                        function_line_count = 0
                        function_name = line.strip().split("(")[0].replace("def ", "")
                    elif in_function:
                        function_line_count += 1

                # TODO/FIXME comments
                todos = [line for line in lines if "TODO" in line or "FIXME" in line]
                if todos:
                    improvements.append({
                        "file": file_path.name,
                        "type": "todos",
                        "count": len(todos),
                        "priority": 4,
                        "suggestion": f"Found {len(todos)} TODO/FIXME comments"
                    })

            except Exception as e:
                unread.append(file_path.name)
                log.debug(f"[PROACTIVE] Code analysis error for {file_path.name}: {e}")

        found = [json.dumps(item)[:4000] for item in improvements]
        for told in found:
            try:
                self.agent_mem.log_improvement("code_quality", told)
            except Exception:
                _SWLOG.debug("suppressed exception", exc_info=True)
        # What this rescan no longer finds is closed (and opened again if a later scan finds it); a
        # scan that could not read every file says nothing of what it did not read.
        if not unread:
            try:
                self.agent_mem.close_improvements("code_quality", found)
            except (sqlite3.Error, AttributeError, TypeError, ValueError):
                _SWLOG.debug("code-quality items not closed", exc_info=True)

        # Primary self-maintenance: the failure analysis only (analyze_and_improve's read-mostly
        # pass). The tick never starts the coding agent: with a model loaded it started tens of model
        # calls of self-repair every ten minutes on its own; proposals are made when the owner asks
        # for them (SELF_IMPROVE, a background job), and applied only on their yes.
        if not _owner_away():
            log.debug("[PROACTIVE] self-maintenance held: the owner is within their own pause between turns")
            return improvements
        try:
            from eli.runtime.self_improvement import get_self_improvement
            get_self_improvement().analyze_and_improve(repair=False)
        except Exception as _si_err:
            log.debug(f"[PROACTIVE] unified self-maintenance tick skipped: {_si_err}")

        return improvements

    def _note_tick_failures(self, ticks: dict) -> None:
        """A tick that failed says why, at warning: the daemon logged only its ok flag, and the
        scheduler raised on every run for five days unseen. The same failure on the next tick as on
        this one is an attention item too, so a tick that keeps failing is not left in the log."""
        seen = getattr(self, "_tick_failures", {})
        for name, result in ticks.items():
            error = str((result or {}).get("error") or "") if not (result or {}).get("ok") else ""
            if not error:
                seen.pop(name, None)
                continue
            log.warning("[PROACTIVE] the %s failed: %s", name, error)
            if seen.get(name) == error:
                try:
                    from eli.planning.attention_queue import append_attention
                    append_attention(kind="autonomy_tick_failing", title=f"The {name} keeps failing: {error[:160]}",
                                     state="failed", severity="high", source="proactive_daemon",
                                     metadata={"tick": name, "error": error[:2000]},
                                     suppression_key=f"tick_failing:{name}")
                except Exception:
                    log.warning("[PROACTIVE] the %s failure could not be filed for attention", name, exc_info=True)
            seen[name] = error
        self._tick_failures = seen

    def track_error(self, error_type: str, error_message: str, context: str):
        """
        Track recurring errors (WRITE AGENT DB).
        """
        try:
            # Use Memory’s failure logger (dedup + occurrence_count)
            self.agent_mem.log_failure(
                user_input=context or error_message,
                error=f"{error_type}: {error_message}",
                confidence=1.0,
                context={"context": context},
                command=error_type,
            )
        except Exception as e:
            log.debug(f"[PROACTIVE] Error tracking failed: {e}")

    def generate_morning_report(self) -> str:
        """
        Morning report should read:
          - USER DB: conversations/memories
          - AGENT DB: improvements/errors/observations
        """
        # Same boundaries as the report header, from one place, so the greeting
        # and the title can never disagree about what time of day it is.
        try:
            from eli.runtime.reflection import part_of_day as _part_of_day
            # "Good night" is a farewell, not a greeting -- so the night band
            # cannot be dropped into this template the way the other three can.
            _pod = _part_of_day()
            greeting = "Hello" if _pod == "night" else f"Good {_pod}"
        except Exception:
            hour = datetime.now().hour
            greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"

        user_db = Path(self.user_mem.db_path)
        agent_db = Path(self.agent_mem.db_path)
        window = time.time() - (24 * 60 * 60)

        def fetch_all(db: Path, query: str, params=()):
            try:
                con = sqlite3.connect(str(db))
                cur = con.cursor()
                cur.execute(query, params)
                rows = cur.fetchall()
                con.close()
                return rows
            except sqlite3.OperationalError:
                return []

        def fetch_one(db: Path, query: str, params=()):
            try:
                con = sqlite3.connect(str(db))
                cur = con.cursor()
                cur.execute(query, params)
                row = cur.fetchone()
                con.close()
                return row
            except sqlite3.OperationalError:
                return None

        # USER DB: interactions/convs/memories
        interaction_count = 0
        count_row = fetch_one(user_db, "SELECT COUNT(*) FROM conversations WHERE timestamp > ?", (window,))
        if count_row:
            interaction_count = int(count_row[0])

        recent_convs = fetch_all(
            user_db,
            "SELECT role, content FROM conversations WHERE timestamp > ? ORDER BY timestamp DESC LIMIT 20",
            (window,),
        )
        recent_mems = fetch_all(
            user_db,
            "SELECT text, tags FROM memories ORDER BY ts DESC LIMIT 30",
        )

        # AGENT DB: failures/improvements/observations
        errors = fetch_all(
            agent_db,
            "SELECT user_input, error, occurrence_count FROM failures ORDER BY timestamp DESC LIMIT 5",
        )
        improvements = fetch_all(
            agent_db,
            "SELECT category, description FROM improvements ORDER BY timestamp DESC LIMIT 5",
        )

        ctx_parts = []
        if recent_convs:
            conv_text = "\n".join([f"{r}: {c[:120]}" for r, c in recent_convs[:10]])
            ctx_parts.append(f"Recent conversations:\n{conv_text}")
        if recent_mems:
            mem_text = "\n".join([f"[{t}] {m[:100]}" for m, t in recent_mems[:15]])
            ctx_parts.append(f"Knowledge base:\n{mem_text}")
        if errors:
            ctx_parts.append("Recent failures (agent):\n" + "\n".join([f"{e[:80]} (x{n})" for _, e, n in errors]))
        if improvements:
            ctx_parts.append("Recent improvements (agent):\n" + "\n".join([f"[{c}] {d[:100]}" for c, d in improvements]))

        # ── 24h news digest: eight 3-hour reflections compiled together ──
        news_digest = ""
        news_meta = {}
        try:
            from eli.tools.news.news_synthesis import build_morning_digest
            # Mark this call as background so its LLM synthesis is token-capped, preemptible and deferred
            # while a foreground turn is live. The shared news module also serves the user-facing
            # NEWS_FETCH, so flag the caller's thread, not the module. Save and restore so a thread the
            # daemon loop already marked isn't clobbered.
            from eli.cognition.gguf_inference import (
                set_background_inference as _setbg, is_background_inference as _isbg)
            _prev_bg = _isbg()
            _setbg(True)
            try:
                news_meta = build_morning_digest(hours=24) or {}
            finally:
                _setbg(_prev_bg)
            if news_meta.get("digest"):
                ctx_parts.append(
                    f"24h news digest ({news_meta.get('reflection_count',0)} "
                    f"3h reflections, {news_meta.get('article_count',0)} articles):\n"
                    f"{news_meta['digest']}"
                )
        except Exception as _nde:
            log.debug(f"[PROACTIVE] Morning news digest error: {_nde}")

        # ── Include active habit rules in briefing context ──
        try:
            from eli.planning.habits import detect_habits
            _mem_h = self.user_mem or self.agent_mem
            if _mem_h and hasattr(_mem_h, 'get_habit_rules'):
                _rules = _mem_h.get_habit_rules(enabled_only=True) or []
                if _rules:
                    _rule_lines = []
                    for _r in _rules:
                        if not isinstance(_r, dict):
                            try: _r = dict(_r)
                            except: continue
                        _rname = _r.get("name", "?")
                        _rcmd = _r.get("command", "?")
                        _rh = _r.get("hour", 0)
                        _rm = _r.get("minute", 0)
                        _rule_lines.append(f"  {_rname} ({_rcmd}) at {_rh:02d}:{_rm:02d}")
                    if _rule_lines:
                        ctx_parts.append("Detected user habits:\n" + "\n".join(_rule_lines))
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        context = "\n\n".join(ctx_parts) if ctx_parts else "No recent activity."

        # Morning prompt: synthesise across the 8 news reflections, then
        # expand load-bearing items, then ask 3 targeted follow-up questions.
        followup_directive = (
            "After your briefing, expand on the most consequential news "
            "item from the 24h digest above (with the depth a researcher would "
            "expect), then ask the user one or two pointed follow-up questions "
            "(just one unless there are genuinely distinct threads worth "
            "pursuing) tied to specific reflection windows or items, and offer "
            "to go deeper if they want to discuss something at length. Cite "
            "reflection windows as [HH:MM-HH:MM] and never invent stories.\n"
            if news_meta.get("digest") else ""
        )

        prompt = f"""You are ELI. Generate a specific, data-driven briefing based ONLY on the actual content below.
No generic openers. No filler. Reference specific topics, files, errors, or patterns from the data.
Be direct and analytical. Flag anything that needs attention.
Date: {datetime.now().strftime("%A %B %d %H:%M")} | Interactions last 24h: {interaction_count}

{context}

{followup_directive}3-5 specific actionable points. No fluff."""

        try:
            from eli.cognition.inference_broker import get_broker as _pro_broker; chat_completion = lambda prompt, system=None, max_tokens=512, temperature=0.7, **kw: _pro_broker().infer(prompt, system=system, max_tokens=max_tokens, temperature=temperature)
            import concurrent.futures as _cf

            with _cf.ThreadPoolExecutor(max_workers=1) as _ex:
                _fut = _ex.submit(
                    chat_completion,
                    prompt,
                    system="You are ELI. Reference actual data only. Write 5 detailed points, "
                           "each 3-4 sentences with full reasoning. No one-liners.",
                    max_tokens=1500,
                    temperature=0.3,
                )
                briefing = _fut.result(timeout=120)

            return f"🌅 {greeting}\n\n{briefing.strip()}"
        except Exception:
            # fallback summary
            lines_out = [f"🌅 {greeting} — {datetime.now().strftime('%A %B %d')}"]
            lines_out.append(f"📊 {interaction_count} interactions in last 24h")
            if errors:
                lines_out.append(f"⚠️  {len(errors)} recent failures — top: {errors[0][1][:60]}")
            if improvements:
                lines_out.append(f"💡 {len(improvements)} recent improvements — top: {improvements[0][1][:60]}")
            if recent_mems:
                lines_out.append(f"🧠 Last memory: {recent_mems[0][0][:80]}")
            return "\n".join(lines_out)

    def _handle_high_priority_world_suggestion(self, action: str, reason: str, priority: float) -> None:
        """A world-awareness signal strong enough to matter (priority >= 0.70) — but strong
        signal alone isn't permission to interrupt. Defer if the user is mid-turn, and don't
        re-raise the same suggestion inside its cooldown window (attention_queue's own
        suppression, reused rather than a second cooldown store). Nothing here executes the
        suggested action — say so; a "[AUTO] ... triggered" label on a suggestion nobody ran
        is a confabulation: ELI stating an operation happened when it didn't."""
        try:
            if _foreground_busy():
                return
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        try:
            from eli.planning.attention_queue import append_attention
            rec = append_attention(
                kind="world_suggestion",
                title=f"{action}: {reason[:120]}",
                severity="high",
                source="proactive_daemon.world_awareness",
                metadata={"action": action, "reason": reason, "priority": priority},
                suppression_key=f"world_action:{action}",
                suppression_window_sec=1800,
            )
            if rec.get("suppressed"):
                return
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)
            return   # no cooldown signal available — err toward not interrupting

        self.suggestion_queue.put(("world_action", {
            "type": "world_driven_action",
            "action": action,
            "reason": reason,
            "priority": priority,
            "suggestion": f"[suggested] {action}: {reason[:120]}",
        }))
        try:
            _obs_mem = self.agent_mem or self.user_mem
            if _obs_mem:
                _obs_mem.store_memory(
                    f"ELI noticed a pattern worth mentioning: {action} — {reason[:120]}",
                    tags=["eli_autonomy", "world_action", "suggested"],
                    kind="insight",
                    source="eli_world",
                    importance=0.72,
                )
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

    def run(self):
        """
        Main proactive daemon loop
        """
        self.running = True
        log.debug("[PROACTIVE] Daemon started - continuous learning active")

        # Mark THIS daemon thread as background: every generation it triggers (insight, the 3h
        # news synthesis, the morning report) then installs a cooperative abort, so a foreground
        # user turn preempts it on the shared model lock instead of queuing behind it for minutes.
        try:
            from eli.cognition.gguf_inference import set_background_inference as _set_bg
            _set_bg(True)
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

        last_analysis = time.time()
        last_report = datetime.now().date()
        last_news_fetch = 0.0
        last_autonomy = 0.0
        last_model_seen = None

        while self.running:
            try:
                _PACE.observe()
                if self.paused:
                    time.sleep(5)
                    continue

                # A model the owner chose has just come up: the hand-off notes an earlier close left to
                # write from their stored turns are queued for the owner's next pause.
                try:
                    from eli.cognition import gguf_inference as _gi_up
                    _up = id(_gi_up._llm) if _gi_up.is_loaded() else None
                    if _up is not None and _up != last_model_seen:
                        self._queue_pending_notes()
                    last_model_seen = _up
                except (ImportError, AttributeError, OSError, ValueError) as _notes_err:
                    log.debug(f"[PROACTIVE] hand-off notes not queued: {_notes_err}")

                # While the user's request is generating, hold back the daemon's LLM-heavy work (insights,
                # news synthesis, autonomy tick, morning report). On a slow model they wedged multi-minute
                # generations between turns. The blocks below are time-gated and retry on the next 5s tick.

                # Autonomy / self-awareness tick (every 30 min). Watches its own code changes, refreshes the
                # self-model and advances goals to proposals. approval_engine caps it to observe-only /
                # memory-write and proposals still need approval, so nothing destructive runs unattended.
                # Kill switch ELI_AUTONOMY_TICK=0.
                if (not _foreground_busy()
                        and time.time() - last_autonomy > 1800
                        and os.environ.get("ELI_AUTONOMY_TICK", "1").strip().lower()
                        not in ("0", "false", "no", "off")):
                    last_autonomy = time.time()
                    try:
                        from eli.planning.autonomy_controller import (
                            safe_tick, safe_goal_tick, safe_scheduler_tick)
                        _at = safe_tick(reason="proactive_daemon")
                        _gt = safe_goal_tick(limit=3)
                        _st = safe_scheduler_tick(limit=3, cooldown_sec=60)
                        log.debug(
                            "[PROACTIVE] autonomy tick: source files changed since last check=%s goal_ok=%s sched_ok=%s",
                            (_at.get("code_monitor") or {}).get("has_changes"),
                            _gt.get("ok"), _st.get("ok"))
                        self._note_tick_failures({"goal tick": _gt, "scheduler tick": _st})
                    except Exception as _auto_err:
                        log.debug(f"[PROACTIVE] autonomy tick skipped: {_auto_err}")

                # Run analysis every 10 minutes (deferred while the user is mid-request — this
                # block contains refresh_insight AND the 3h news synthesis, both LLM-heavy).
                if not _foreground_busy() and time.time() - last_analysis > 600:
                    patterns = self.analyze_user_patterns()
                    improvements = self.analyze_code_quality()

                    # ELI's changes to its own parts: each lever on trial judged, kept ones checked, at
                    # most one new lesson opened for the part its outcomes flag most strongly
                    try:
                        from eli.runtime import lessons as _lessons
                        _reviewed = _lessons.review()
                        if any(_reviewed.get(k) for k in ("opened", "kept", "reverted", "lifted", "released", "closed")):
                            log.info("[PROACTIVE] lessons reviewed: %s", _reviewed)
                    except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError,
                            RuntimeError, sqlite3.Error) as _lessons_err:
                        log.warning(f"[PROACTIVE] lessons review failed: {_lessons_err}")

                    # Background-synthesise the reflection insight (gated on a resident
                    # model + throttled to 30 min inside refresh_insight) so the reflection
                    # + proactive agents surface real synthesis with zero per-turn latency.
                    try:
                        if not _foreground_busy():
                            from eli.planning.insight_synthesis import refresh_insight
                            refresh_insight(self.user_mem)
                    except Exception:
                        _SWLOG.debug("suppressed exception", exc_info=True)

                    # A moment of ELI's own (an insight, a goal, an ambition) may become something
                    # in its own room. Only with a model already in memory, never while the user is
                    # mid-request, and not when their mood asks ELI to hold back (eli/world/urges.py).
                    try:
                        if not _foreground_busy():
                            from eli.world.urges import act_when_free
                            act_when_free()
                    except Exception:
                        _SWLOG.debug("suppressed exception", exc_info=True)

                    for pattern in patterns:
                        if self._should_emit("pattern", pattern.get("suggestion", "")):
                            self.suggestion_queue.put(("pattern", pattern))
                    for improvement in improvements:
                        _imp_txt = (improvement.get("detail") or improvement.get("description")
                                    or improvement.get("suggestion") or "")
                        if self._should_emit("improvement", _imp_txt):
                            self.suggestion_queue.put(("improvement", improvement))

                    # ── Home automation suggestions (from device usage) ─────
                    try:
                        from eli.runtime.home_intel import suggestions as _home_sugg
                        for _hs in _home_sugg():
                            if not self._should_emit("home", _hs.get("text") or ""):
                                continue
                            self.suggestion_queue.put(("home", {
                                "type": "home",
                                "suggestion": _hs.get("text"),
                                "device": _hs.get("device"),
                                "hour": _hs.get("hour"),
                            }))
                    except Exception:
                        _SWLOG.debug("suppressed exception", exc_info=True)

                    # ── Habit detection + execution ────────────────────────
                    try:
                        from eli.planning.habits import detect_habits
                        detect_habits(days=14, min_occurrences=3)

                        # Proactively offer newly detected habits. detect_habits creates suggestions disabled; pitch
                        # one per cycle (a specific app at a specific hour), let the user say yes/no, never silently
                        # activate, and don't re-pitch the same rule.
                        try:
                            from eli.planning.habits import (
                                get_pending_habit, set_pending_habit,
                                was_offered, mark_offered,
                            )
                            _hmem = self.user_mem or self.agent_mem
                            if _hmem and hasattr(_hmem, "get_habit_rules") and not get_pending_habit():
                                for _r in (_hmem.get_habit_rules(enabled_only=False) or []):
                                    if not isinstance(_r, dict):
                                        try:
                                            _r = dict(_r)
                                        except Exception:
                                            continue
                                    if _r.get("enabled"):
                                        continue  # already active
                                    _rid = int(_r.get("id", -1))
                                    if _rid < 0 or was_offered(_rid):
                                        continue
                                    # Skip legacy/corrupt suggestions: a real learned habit has a concrete time and a command
                                    # distinct from its bare name. NULL-time or command==name rows are legacy corruption that
                                    # surfaced as a bogus "run it around 00:00" offer.
                                    _hraw, _mraw = _r.get("hour"), _r.get("minute")
                                    _cmd = str(_r.get("command") or "").strip()
                                    _nm = str(_r.get("name") or "a recurring action").strip()
                                    if _hraw is None or _mraw is None or str(_hraw) == "" or str(_mraw) == "":
                                        continue
                                    if _cmd and _cmd.lower() == _nm.lower():
                                        continue
                                    try:
                                        _hh, _mm = int(_hraw), int(_mraw)
                                    except (TypeError, ValueError):
                                        continue
                                    if not (0 <= _hh <= 23 and 0 <= _mm <= 59):
                                        continue
                                    offer = (f"I've noticed a pattern — “{_nm}”. Want me to add it "
                                             f"as a habit and run it around {_hh:02d}:{_mm:02d}? (yes/no)")
                                    set_pending_habit(_rid, _nm, _hh, _mm, _cmd)
                                    mark_offered(_rid)
                                    self.suggestion_queue.put(("habit_suggestion", {
                                        "rule_id": _rid, "name": _nm,
                                        "hour": _hh, "minute": _mm, "suggestion": offer,
                                    }))
                                    break  # one offer per cycle
                        except Exception as _ho:
                            log.debug(f"[PROACTIVE] habit offer skipped: {_ho}")

                        # Enabled habits are fired by HabitScheduler alone, once, at their minute and
                        # through the engine (eli/planning/habits_scheduler.py). This loop also ran each
                        # one within five minutes of its time as a raw shell line, with no routing, no
                        # approval and no shell gate: an app opened twice, a sentence ran as a command.
                    except Exception as _he:
                        log.debug(f"[PROACTIVE] Habit detection error: {_he}")

                    try:
                        drain_proposals_to_agent_memory(self.agent_mem, max_items=32, archive=True)
                    except Exception as _pq_exc:
                        log.debug(f"[PROACTIVE] Proposal drain error: {_pq_exc}")

                    try:
                        refresh_all_overlays_nonfatal(reason="proactive_tick")
                    except Exception as _rf_exc:
                        log.debug(f"[PROACTIVE] Overlay refresh error: {_rf_exc}")

                    # ── World awareness: fire reflection event on each tick ──
                    try:
                        from eli.world.world_event_bus import fire_world_event as _wfe
                        _pat_count = len([p for p in patterns if p.get("suggestion")])
                        _imp_count = len([i for i in improvements if i.get("suggestion")])
                        _wfe(
                            "reflection",
                            "proactive_daemon",
                            f"Proactive tick: {_pat_count} patterns, {_imp_count} improvements analysed.",
                            {
                                "pattern_count": _pat_count,
                                "improvement_count": _imp_count,
                                "reflection_depth": min(1.0, (_pat_count + _imp_count) * 0.1),
                            },
                        )
                    except Exception:
                        _SWLOG.debug("suppressed exception", exc_info=True)

                    # World -> runtime feedback loop: read AwarenessState-driven suggestions from
                    # the world engine and merge high-priority ones into the self-improvement memory
                    # so they surface as proactive proposals in later ticks.
                    try:
                        from eli.world.local_world_bridge import get_awareness_driven_suggestions as _gads
                        _world_suggs = _gads()
                        for _ws in _world_suggs:
                            _ws_priority = float(_ws.get("priority", 0.0))
                            _ws_action = str(_ws.get("action") or "")
                            if _ws_priority >= 0.55:
                                # Record as an observation, not a failure, so it surfaces as a
                                # proposal without incrementing the failure count, which would raise
                                # repair_pressure and create a feedback loop.
                                try:
                                    _obs_target = self.agent_mem or self.user_mem
                                    if _obs_target:
                                        _obs_target.add_observation(
                                            source="world_autonomy",
                                            category="world_suggestion",
                                            observation=f"[world_suggestion] {_ws_action}",
                                            content=_ws.get("reason", "world awareness threshold exceeded"),
                                        )
                                except Exception:
                                    _SWLOG.debug("suppressed exception", exc_info=True)

                            if _ws_priority >= 0.70 and _ws_action:
                                self._handle_high_priority_world_suggestion(
                                    _ws_action, _ws.get("reason", ""), _ws_priority)

                            if _ws_priority >= 0.55:
                                log.debug(
                                    f"[PROACTIVE] World suggestion: "
                                    f"action={_ws_action} priority={_ws_priority:.2f} "
                                    f"reason={_ws.get('reason','')[:80]}"
                                )
                    except Exception as _world_loop_err:
                        log.debug(f"[PROACTIVE] World→runtime feedback failed: {_world_loop_err}")

                    # Goal autogenesis: turn ELI's own signals into goals. The goal store was always empty because
                    # create_goal was operator-only. Recurring failures, repeated behaviour and findings about its own
                    # code become proposal_only goals that need approval; a world-model reading names nothing
                    # observed and makes none. Deduped and capped, so safe every tick.
                    try:
                        from eli.planning.goal_autogenesis import propose_goals_from_signals
                        _new_goals = propose_goals_from_signals(
                            patterns=patterns,
                            improvements=improvements,
                            memory=self.agent_mem or self.user_mem,
                        )
                        if _new_goals:
                            log.info(
                                "[PROACTIVE] goal autogenesis: %d new goal(s) — %s",
                                len(_new_goals), ", ".join(_new_goals),
                            )
                    except Exception as _goal_gen_err:
                        log.debug(f"[PROACTIVE] goal autogenesis failed: {_goal_gen_err}")

                    last_analysis = time.time()

                    # 3-hour news cycle: every 3 hours fetch new articles, compile a synthesis of
                    # the window and store it as a news_reflection. The morning report later
                    # compiles 8 such reflections per 24h.
                    _news_net_ok = False
                    try:
                        from eli.core.config import network_allowed as _net_ok
                        _news_net_ok = _net_ok()
                    except Exception:
                        _SWLOG.debug("suppressed exception", exc_info=True)
                    if (
                        _news_net_ok
                        and not _foreground_busy()
                        and time.time() - last_news_fetch > 10800
                    ):  # 3 hours
                        try:
                            from eli.tools.news.news_fetcher import fetch_news as _fetch_news
                            _nr = _fetch_news(sources=["hn", "reddit"])
                            stored_new = int(_nr.get("stored_new", 0) or 0)

                            if _foreground_busy():
                                log.debug("[PROACTIVE] news synthesis deferred — user turn active")
                                raise RuntimeError("foreground busy")

                            from eli.tools.news.news_synthesis import synthesise_window
                            # Flag background (save/restore) — capped, preemptible, deferred under
                            # a live foreground turn; foreground NEWS_FETCH path is unaffected.
                            from eli.cognition.gguf_inference import (
                                set_background_inference as _setbg2, is_background_inference as _isbg2)
                            _prev_bg2 = _isbg2()
                            _setbg2(True)
                            try:
                                _sr = synthesise_window()
                            finally:
                                _setbg2(_prev_bg2)

                            if not _sr.get("skipped"):
                                self.suggestion_queue.put(("news", {
                                    "type": "news_synthesis",
                                    "suggestion": (
                                        f"3h news synthesis: "
                                        f"{stored_new} new articles, "
                                        f"{_sr.get('article_count', 0)} in window."
                                    ),
                                }))
                            last_news_fetch = time.time()
                        except Exception as _ne:
                            log.debug(f"[PROACTIVE] News synthesis error: {_ne}")

                    # Emotional check-in, proactive rather than reactive. The engine records an emotional read
                    # every turn and the daemon acts on the trend. Gated hard in assess(): a sustained run, confident
                    # reads, outside the user's own baseline, outside the cooldown. The model writes the wording;
                    # with no model resident it says nothing rather than a canned line.
                    try:
                        from eli.cognition import emotion_timeline as _et
                        _ea = _et.assess()
                        if _ea.get("should_checkin") and not _foreground_busy():
                            _facts = [f"They have read as {_ea['dominant']} across the last "
                                      f"{_ea['run_length']} exchanges."]
                            if _ea.get("unusual"):
                                _facts.append(
                                    f"That is unusual for them — they normally read "
                                    f"{_ea['baseline'].get('dominant', 'neutral')}.")
                            if _ea.get("transition"):
                                _facts.append(f"The shift was "
                                              f"{_ea['transition']['from']} → {_ea['transition']['to']}.")
                            if _ea.get("trigger_action"):
                                _facts.append(f"It turned right after you ran "
                                              f"{_ea['trigger_action']}.")
                            if _ea.get("trigger_text"):
                                _facts.append(f"They said: \"{_ea['trigger_text']}\"")

                            from eli.cognition.inference_broker import get_broker as _eb
                            from eli.cognition.gguf_inference import (
                                set_background_inference as _setbg3,
                                is_background_inference as _isbg3)
                            _prev_bg3 = _isbg3()
                            _setbg3(True)
                            try:
                                _line = _eb().infer(
                                    "Evidence about the person you are talking to:\n"
                                    + "\n".join(f"- {f}" for f in _facts)
                                    + "\n\nOpen the conversation yourself in ONE or TWO "
                                      "sentences: name what you have noticed in your own "
                                      "words and offer something genuinely useful — if they "
                                      "seem negative, check whether something you did landed "
                                      "badly; if positive, build on it. Speak directly to "
                                      "them. Do not quote these facts, do not mention "
                                      "measuring anything, and do not apologise reflexively.",
                                    system=("You are ELI, speaking to the user unprompted. "
                                            "Warm, direct, no filler, no preamble."),
                                    max_tokens=120, temperature=0.7)
                            finally:
                                _setbg3(_prev_bg3)

                            _line = str(_line or "").strip()
                            if _line:
                                self.suggestion_queue.put(("emotion_checkin", {
                                    "type": "emotion_checkin",
                                    "state": _ea.get("state", ""),
                                    "detected": _ea.get("dominant", ""),
                                    "run_length": _ea.get("run_length", 0),
                                    "suggestion": _line,
                                }))
                                # So a plain "yes" after the offer routes properly
                                # instead of being swallowed as chat.
                                try:
                                    from eli.runtime.pending_proposal import set_pending_proposal
                                    set_pending_proposal(_line, summary="emotional check-in")
                                except Exception:
                                    log.debug("[PROACTIVE] check-in proposal store skipped")
                                _et.note_checkin(_ea.get("state", ""), _ea.get("dominant", ""))
                                log.debug(f"[PROACTIVE] emotional check-in raised: "
                                          f"{_ea.get('reason', '')}")
                    except Exception as _ece:
                        log.debug(f"[PROACTIVE] emotional check-in skipped: {_ece}")

                    # ── Write artifact files for agent bus (do NOT drain queue) ──
                    try:
                        from eli.core.paths import get_paths as _gp
                        _pro_dir = _gp().artifacts_dir / "proactive"
                        _pro_dir.mkdir(parents=True, exist_ok=True)
                        _ctx_lines = [f"[{p['type']}] {p.get('suggestion','')}" for p in patterns if p.get('suggestion')]
                        _action_lines = [f"[improvement] {i.get('suggestion','')}" for i in improvements if i.get('suggestion')]
                        if _ctx_lines:
                            (_pro_dir / "latest_context.txt").write_text(
                                "\n".join(_ctx_lines[-8:]), encoding="utf-8")
                        if _action_lines:
                            (_pro_dir / "latest_action.txt").write_text(
                                "\n".join(_action_lines[-4:]), encoding="utf-8")
                    except Exception as _pe:
                        log.debug(f"[PROACTIVE] artifact flush error: {_pe}")

                # Generate morning report once per day between 6-10
                current_date = datetime.now().date()
                current_hour = datetime.now().hour
                if not _foreground_busy() and current_date > last_report and 6 <= current_hour <= 10:
                    report = self.generate_morning_report()
                    if report:
                        # Print to CLI
                        print(f"\n[PROACTIVE] Morning report:\n{report}\n")
                        # Push to GUI summary tab via queue
                        self.suggestion_queue.put(("morning_report", {
                            "type": "morning_report",
                            "suggestion": report,
                        }))
                        # Store in user DB
                        if hasattr(self, 'user_mem') and self.user_mem:
                            try:
                                self.user_mem.store_memory(
                                    report[:500],
                                    tags=["morning_report", "proactive", "briefing"],
                                    source="proactive_daemon",
                                    kind="briefing",
                                )
                            except Exception as _store_err:
                                log.debug(f"[PROACTIVE] Failed to store morning report: {_store_err}")
                    last_report = current_date

                _maybe_update_persona_from_db()
                time.sleep(60)

            except KeyboardInterrupt:
                break
            except Exception as e:
                log.debug(f"[PROACTIVE] Daemon error: {e}")
                time.sleep(60)

        log.debug("[PROACTIVE] Daemon stopped")

    def tell_job_ended(self, job: Dict[str, Any], record: str) -> str:
        """A job the person asked to hear about has ended: said in the conversation that asked for
        it, as ELI's own turn. The words are the model's, from the job manager's record of how it
        ended (held to that record before they are kept), the way the check-in is worded; with no
        model resident, or nothing the record bears, the record's own line is what is said. It is
        kept as ELI's turn of that conversation and put on the queue the window shows in the chat.
        Before, it reached only the reminder queue, so the conversation had no trace of it and a
        later "how did it go?" had nothing to read. Returns what was said."""
        said = record
        try:
            from eli.cognition.inference_broker import get_broker
            worded = get_broker().infer(
                "The job manager's record of a job the person asked you to tell them about:\n- "
                + record + "\n\nTell them it has ended and what came of it, in your own words, saying "
                "only what the record says.",
                system="You are ELI, telling the user something they asked to be told.", background=True)
            worded = str(worded or "").strip()
            if worded:
                from eli.cognition.output_governor import govern_output
                said = str(govern_output(worded, is_grounded=True, evidence=record) or "").strip() or record
        except Exception:
            log.debug("[PROACTIVE] the ended job was not worded by the model", exc_info=True)
        meta = dict(job.get("meta") or {})
        user_id, session_id = meta.get("user_id"), meta.get("session_id")
        if not (user_id and session_id):
            # asked from the window, whose turns carry the engine's own ids
            from eli.kernel import engine as _engine_mod
            running = getattr(_engine_mod, "_engine", None)
            user_id = user_id or (str(getattr(running, "user_id", "") or "") or None)
            session_id = session_id or (str(getattr(running, "session_id", "") or "") or None)
        try:
            from eli.memory import get_memory as _get_memory
            _get_memory().add_conversation_turn("assistant", said, session_id=session_id, user_id=user_id)
        except Exception:
            log.warning("[PROACTIVE] the ended job was not kept in the conversation", exc_info=True)
        self.suggestion_queue.put(("reminder", {"suggestion": said, "title": job.get("name"), "at": time.time(),
                                                "job": job.get("id")}))
        return said

    def _queue_pending_notes(self, again: bool = True) -> None:
        """Queue the hand-off notes still to write (profile_extractor.write_pending_session_summaries) on
        ELI's idle worker, which runs them at the owner's pause. Cut short by a turn, they are queued
        once more; the next model load queues them again after that."""
        from eli.runtime.profile_extractor import pending_session_summaries, write_pending_session_summaries
        if getattr(self, "_notes_queued", False) or not pending_session_summaries():
            return
        self._notes_queued = True

        def _write() -> None:
            try:
                left = write_pending_session_summaries().get("left")
            finally:
                self._notes_queued = False
            if left and again:
                self._queue_pending_notes(again=False)

        from eli.cognition.inference_broker import when_idle
        when_idle(_write)

    def stop(self):
        self.running = False

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False


# Singleton instance
_daemon = None
_daemon_started = False
_daemon_thread = None
_daemon_start_lock = threading.Lock()


def is_running() -> dict:
    """Whether a proactive daemon is live IN THIS PROCESS.

    The GUI starts the daemon as a thread inside its own process, so no pid file is
    ever written. `frontier_status` only checked `proactive/daemon.pid`, and
    therefore reported `daemon_running=False pid=0` while the daemon was demonstrably
    working — in the same session it produced world suggestions, a news digest and a
    pattern analysis. ELI disowning a capability it is actively using is the same
    class of fault as fabricating one.

    Deliberately does NOT call get_daemon(): that constructs an instance on demand,
    so a status check would create the very thing it is reporting on.
    """
    daemon = _daemon
    if daemon is None:
        return {"running": False, "mode": "none", "thread_alive": False, "paused": False}
    thread = _daemon_thread
    alive = bool(thread.is_alive()) if thread is not None else False
    paused = bool(getattr(daemon, "paused", False))
    return {
        # The flag alone is not enough: it stays True if the thread died without
        # calling stop(). Both must hold, and a paused daemon (stop_daemon) does no work.
        "running": bool(getattr(daemon, "running", False)) and (alive or thread is None) and not paused,
        "mode": "in_process",
        "thread_alive": alive,
        "flag": bool(getattr(daemon, "running", False)),
        "paused": paused,
    }


# An earlier "start proactive mode" started `python -m eli.proactive.proactive_daemon`, a module that
# does not exist, and recorded the child's PID here; the child ended at once, and "stop proactive mode"
# then sent a signal to that PID, which on Windows is TerminateProcess on whatever program had been
# given the number since. The daemon runs in ELI's own process now; a recorded PID is acted on only
# while it is still ELI's daemon (its command line names this module).
_PID_FILE_NAME = "daemon.pid"


def _pid_file() -> Path:
    from eli.core.paths import proactive_dir
    return proactive_dir() / _PID_FILE_NAME


def recorded_daemon_process():
    """The process an earlier ELI recorded in proactive/daemon.pid, while it is still ELI's proactive
    daemon (psutil.Process); None when there is no record, the PID has gone, or the number now belongs
    to another program."""
    try:
        pid = int(_pid_file().read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return None
    if pid <= 0:
        return None
    try:
        import psutil
        proc = psutil.Process(pid)
        if any("proactive_daemon" in part for part in proc.cmdline()):
            return proc
    except Exception:
        log.debug("the recorded proactive PID %s is not ELI's daemon", pid, exc_info=True)
    return None


def daemon_status() -> dict:
    """Whether the proactive daemon runs: the one in this process (is_running), or a process an earlier
    ELI recorded that is still ELI's daemon. A recorded PID that is alive was taken as the daemon's, so
    a number reused by another program read as the daemon running."""
    live = is_running()
    proc = recorded_daemon_process() if not live["running"] else None
    return {**live, "running": bool(live["running"] or proc is not None),
            "detected_via": "in_process" if live["running"] else ("pid_file" if proc is not None else live["mode"]),
            "pid": proc.pid if proc is not None else 0, "pid_file": str(_pid_file())}


def stop_daemon() -> dict:
    """Stop the daemon's work: the one in this process is paused (start_daemon resumes it), and a process
    an earlier ELI recorded is ended only while it is still ELI's daemon; the record goes either way."""
    stopped = []
    daemon = _daemon
    if daemon is not None and is_running()["running"]:
        daemon.pause()
        stopped.append("in_process")
    proc = recorded_daemon_process()
    if proc is not None:
        try:
            proc.terminate()
            stopped.append(f"pid {proc.pid}")
        except Exception:
            log.warning("[PROACTIVE] the recorded daemon process %s could not be ended", proc.pid, exc_info=True)
    try:
        _pid_file().unlink(missing_ok=True)
    except OSError:
        log.warning("[PROACTIVE] the daemon's old PID record could not be removed", exc_info=True)
    return {"stopped": stopped, **daemon_status()}

def get_daemon() -> ProactiveDaemon:
    global _daemon
    if _daemon is None:
        _daemon = ProactiveDaemon()
    return _daemon

def _guarded_daemon_run(daemon) -> None:
    """Run the daemon with a crash guard.

    On unhandled exception, writes the traceback to
    artifacts/proactive_daemon_down.flag so the GUI can surface a warning
    and offer a restart button.
    """
    try:
        daemon.run()
    except Exception as _exc:
        import traceback as _tb
        _crash_text = _tb.format_exc()
        try:
            _flag = get_paths().artifacts_dir / "proactive_daemon_down.flag"
            _flag.parent.mkdir(parents=True, exist_ok=True)
            _flag.write_text(str(_exc)[:500], encoding="utf-8")
            # Full traceback goes to the crash log for debugging
            _crash_log = get_paths().artifacts_dir / "proactive_daemon_crash.txt"
            _crash_log.write_text(_crash_text, encoding="utf-8")
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)
        log.debug(f"[PROACTIVE_DAEMON] Crashed: {_exc}")


def start_daemon():
    """The daemon, running in this process: a paused one (stop_daemon) resumes, and one whose thread has
    ended (crashed past the guard) gets a new thread. It started once per process and returned the same
    daemon ever after, so the window's restart after a crash did nothing."""
    global _daemon_started, _daemon_thread
    with _daemon_start_lock:
        daemon = get_daemon()
        _daemon_started = True
        daemon.resume()
        if _daemon_thread is not None and _daemon_thread.is_alive():
            return daemon
        daemon.running = True        # run() sets it too; set first, so a status read right after is true
        thread = threading.Thread(
            target=_guarded_daemon_run, args=(daemon,),
            daemon=True, name="eli-proactive-daemon",
        )
        _daemon_thread = thread
        thread.start()
    return daemon


# _ELI_PERSONA_DB_AUTOUPDATE_HOOK_V1
_LAST_PERSONA_UPDATE = 0.0

def _maybe_update_persona_from_db():
    global _LAST_PERSONA_UPDATE
    now = time.time()
    if now - _LAST_PERSONA_UPDATE < 60.0:
        return
    _LAST_PERSONA_UPDATE = now

    try:
        from eli.cognition.persona_updater import update_persona_overlay
        from eli.memory.memory import get_memory
        update_persona_overlay(memory=get_memory())
    except Exception as _e:
        try:
            log.debug(f"[PROACTIVE] persona overlay update failed: {_e}")
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)


if __name__ == "__main__":
    daemon = ProactiveDaemon()

    print("\n" + "=" * 70)
    print("Testing Proactive Daemon")
    print("=" * 70 + "\n")

    print("Analyzing user patterns...")
    patterns = daemon.analyze_user_patterns()
    print(f"Found {len(patterns)} patterns:")
    for p in patterns:
        print(f"  • {p}")

    print("\nAnalyzing code quality...")
    improvements = daemon.analyze_code_quality()
    print(f"Found {len(improvements)} improvements:")
    for i in improvements[:5]:
        print(f"  • {i}")

    print("\nGenerating morning report...")
    report = daemon.generate_morning_report()
    print(report)

    print("\n" + "=" * 70)
    print("Proactive Daemon Test Complete")
    print("=" * 70)
