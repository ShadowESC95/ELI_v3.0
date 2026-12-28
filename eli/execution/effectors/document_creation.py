"""Documents: GENERATE_DOCUMENT drafts one on a topic (CREATE_DOCUMENT, CREATE_DOC and WRITE_DOCUMENT are other
names for it, DOC_GENERATE saves and opens), and text already written, given with any of them, is saved as written
(save_written_document). Every one is saved by _where and _write: .docx and .pdf laid out, the rest as text."""
from __future__ import annotations

import json
import re
from pathlib import Path

from eli.utils.log import get_logger
from eli.core.paths import documents_dir

log = get_logger(__name__)

_TOPIC_KEYS = ("topic", "description", "prompt", "name", "target", "title", "query")


def _not_written(a, topic, why):
    msg = f"No document on {topic} was written: {why}."
    return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}


def _h_generate_document(a, args):
    """A document drafted by the loaded model on the topic asked for, grounded in what ELI gathers on it; text
    given to be saved (written_text) is saved as written instead."""
    args = args if isinstance(args, dict) else {}
    if written_text(args):
        return save_written_document(a, args)
    topic = next((str(args[k]).strip() for k in _TOPIC_KEYS if str(args.get(k) or "").strip()), "")
    if not topic:
        from eli.execution.effectors._base import asked_for
        return asked_for(a, "What should the document be about?", "write a document about {answer}", "topic")
    from eli.cognition import gguf_inference as _gguf
    try:
        model = _gguf.load_model()
    except Exception as exc:
        return _not_written(a, topic, f"the language model could not be loaded ({exc})")
    if model is None:
        return _not_written(a, topic, "no language model is loaded")

    _doc_evidence = str(args.get("_evidence") or "")
    _doc_sources = list(args.get("_evidence_sources") or [])
    if args.get("_evidence") is None:
        try:
            from eli.runtime.evidence_planner import plan_and_gather as _pag
            _doc_evidence, _doc_sources = _pag(
                "GENERATE_DOCUMENT",
                str(args.get("_raw_user_text") or args.get("raw") or topic),
                session_id=str(args.get("session_id") or ""),
                user_id=str(args.get("user_id") or ""))
        except Exception:
            _doc_evidence, _doc_sources = "", []

    import os as _os
    _topic_low = topic.lower()
    _requested_doc_type = str(
        args.get("doc_type")
        or args.get("document_type")
        or args.get("report_type")
        or ""
    ).strip()
    _doc_type_low = (_requested_doc_type or _topic_low).lower()
    _is_thesis = any(w in _doc_type_low for w in ["phd", "dissertation", "master", "thesis"])
    _is_research = any(w in _doc_type_low for w in ["research", "peer-review", "peer review", "literature"])
    _is_report = any(w in _doc_type_low for w in ["report", "analysis", "review", "assessment", "evaluation"])
    _is_guide = any(w in _doc_type_low for w in ["guide", "tutorial", "how to", "howto", "handbook", "manual"])
    _is_essay = any(w in _doc_type_low for w in ["essay", "article", "blog", "post", "opinion", "argument"])
    _is_plan = any(w in _doc_type_low for w in ["plan", "proposal", "strategy", "roadmap", "specification"])
    _is_summary = any(w in _doc_type_low for w in ["summary", "summarize", "summarise", "overview", "brief"])

    if _requested_doc_type:
        doc_type = _requested_doc_type
    elif _is_summary:
        doc_type = "summary"
    elif _is_thesis:
        doc_type = "thesis/dissertation"
    elif _is_research:
        doc_type = "research article"
    elif _is_report:
        doc_type = "report"
    elif _is_guide:
        doc_type = "guide"
    elif _is_essay:
        doc_type = "essay/article"
    elif _is_plan:
        doc_type = "plan"
    else:
        doc_type = "document"

    if _is_summary:
        style_instruction = "Use a compact abstract, key findings, caveats, and concise implications."
        target_tokens = 1200
    elif _is_thesis:
        style_instruction = "Use academic thesis structure: abstract, research question, literature context, method, analysis, limitations, and future work."
        target_tokens = 5000
    elif _is_research:
        style_instruction = "Use scholarly article structure: abstract, introduction, background, method or argument, findings, limitations, and references-needed notes."
        target_tokens = 4200
    elif _is_report:
        style_instruction = "Use report structure: executive summary, scope, evidence, analysis, risks, recommendations, and conclusion."
        target_tokens = 3600
    elif _is_guide:
        style_instruction = "Use guide structure: prerequisites, steps, examples, validation checks, and troubleshooting."
        target_tokens = 2500
    elif _is_essay:
        style_instruction = "Use article structure: thesis, developed argument, evidence, counterpoints, and conclusion."
        target_tokens = 2500
    elif _is_plan:
        style_instruction = "Use plan structure: objectives, milestones, resources, risks, dependencies, and acceptance checks."
        target_tokens = 2500
    else:
        style_instruction = "Use a complete document structure with clear sections, specific claims, caveats, and a defensible conclusion."
        target_tokens = 2500
    try:
        from eli.runtime.runtime_policy import budget as _eli_budget
        target_tokens = _eli_budget("document_tokens", target_tokens, floor=target_tokens, ceiling=7000)
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    system_prompt = (
        "You are ELI's local document generation engine. Produce a finished artifact, not a scaffold. "
        f"Document type: {doc_type}. {style_instruction} "
        "Use markdown with meaningful headings, complete paragraphs, and source discipline. "
        "Do not output blank sections, TODOs, placeholders, invented citations, fake file paths, "
        "or promises to expand later. If evidence is missing for a factual claim, mark it [source needed] "
        "or state the assumption explicitly. Every section must carry real content, concrete reasoning, "
        "and a defensible conclusion. "
        "When EVIDENCE is provided below, tie every section to specific items in it — name the real "
        "components, findings, files, or results it contains — and do NOT substitute generic domain "
        "or business-plan filler for what the evidence actually says."
    )

    user_prompt = (
        f"Write a complete {doc_type} about: {topic}\n\n"
        + (("EVIDENCE — gathered by ELI's own agents for THIS task"
            + (f" (sources: {', '.join(_doc_sources)})" if _doc_sources else "")
            + ". Ground every claim and proposal in the specifics below; refer to "
            "them directly (real subsystems, real findings, real results). Do NOT "
            "pad with generic advice. Where the evidence is thin for a point, say so "
            "honestly rather than inventing:\n\n"
            f"{_doc_evidence}\n\n")
           if _doc_evidence else
           ("No external evidence could be gathered for this topic (e.g. the network "
            "is off, or nothing relevant is on file). Rely only on well-established "
            "knowledge, state assumptions explicitly, and do not fabricate specifics, "
            "citations, or file paths.\n\n"))
        + "Acceptance criteria:\n"
        "- The result is a usable document, not a template.\n"
        "- The opening states the purpose and scope.\n"
        "- The body develops the topic with specific claims, caveats, and implications.\n"
        "- The ending gives a concrete conclusion or next action.\n"
        "- No placeholder headings, no filler, no fake references."
    )

    content = ""
    try:
        from eli.runtime import report_pipeline as _rp
        if _rp.enabled():
            def _doc_ask(prompt, system=None, max_tokens=1500, temperature=0.4):
                return _gguf.chat_completion(prompt, system=system,
                    max_tokens=max_tokens, temperature=temperature, top_p=0.85)
            def _doc_deepen():
                from eli.runtime.evidence_planner import plan_and_gather as _pag
                return _pag(a, str(args.get("_raw_user_text") or topic),
                            "tree_of_thoughts",
                            session_id=str(args.get("session_id") or ""),
                            user_id=str(args.get("user_id") or ""))
            _pi = _rp.generate_document(
                topic, ask=_doc_ask, evidence=_doc_evidence,
                sources=_doc_sources, doc_type=doc_type,
                target_words=max(700, int(target_tokens * 0.6)),
                deepen_cb=_doc_deepen)
            if _pi.get("ok") and _pi.get("text"):
                content = _pi["text"]
                log.debug(f"[GENERATE_DOCUMENT] multi-stage pipeline produced "
                          f"{len(content)} chars across {len(_pi.get('sections') or [])} sections")
    except Exception as _rp_err:
        log.debug(f"[GENERATE_DOCUMENT] pipeline failed, single-pass fallback: {_rp_err}")
    if not content:
        try:
            content = _gguf.chat_completion(
                user_prompt,
                system=system_prompt,
                max_tokens=target_tokens,
                temperature=0.4,
                top_p=0.85,
            )
        except Exception as exc:
            return _not_written(a, topic, f"the model failed ({exc})")
    content = re.sub(r"^```[a-z]*\n?", "", str(content or "").strip(), flags=re.MULTILINE)
    content = re.sub(r"\n?```$", "", content.strip(), flags=re.MULTILINE).strip()
    if not content:
        return _not_written(a, topic, "the model returned nothing")
    _min_doc_chars = int(_os.environ.get("ELI_DOCUMENT_MIN_CHARS", "800") or "800")
    if len(content) < _min_doc_chars:
        return _not_written(a, topic, f"the draft was {len(content)} characters, under the {_min_doc_chars} "
                                      "a document is held to")
    if any(rule[2:] in content for rule in user_prompt.splitlines() if rule.startswith("- ")):
        return _not_written(a, topic, "the draft repeated the instructions it was given")
    path = _where(args, topic)
    try:
        path = _write(content, path, topic)
    except Exception as exc:
        return _not_written(a, topic, f"it could not be saved to {path} ({exc})")
    return {
        "ok": True, "action": a, "content": content,
        "response": json.dumps({"event": "artifact_generated", "kind": "document", "path": str(path),
                                "chars": len(content)}, ensure_ascii=False, default=str),
        "doc_path": str(path), "filename": path.name, "open_in_ide": True,
    }


_BODY_KEYS = ("content", "body", "text", "markdown", "generated")
_TEXT_FORMATS = frozenset(("md", "txt", "json", "csv", "tex", "py"))
_LAID_OUT_FORMATS = frozenset(("docx", "pdf"))


def written_text(args) -> str:
    """The text a caller gives to be saved as a document; "" when it gives none."""
    return next((str(args.get(k)) for k in _BODY_KEYS if isinstance(args.get(k), str) and args.get(k).strip()), "")


def _where(args, title) -> Path:
    """The file named in `args`, or one in the documents folder under `title` in the format asked for (markdown
    otherwise), numbered rather than over another."""
    named = str(args.get("filename") or args.get("filepath") or args.get("path") or "")
    if named:
        return Path(named).expanduser()
    fmt = str(args.get("format") or args.get("ext") or "md").lower().lstrip(".")
    fmt = fmt if fmt in _TEXT_FORMATS | _LAID_OUT_FORMATS else "md"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", str(title).strip()).strip("._-")[:60] or "document"
    path = documents_dir() / f"{stem}.{fmt}"
    if path.exists() and not args.get("overwrite"):
        path = next(path.with_name(f"{path.stem}_{n}{path.suffix}") for n in range(2, 10 ** 6)
                    if not path.with_name(f"{path.stem}_{n}{path.suffix}").exists())
    return path


def _write(body, path: Path, title) -> Path:
    """`body` written at `path`: laid out when it is a .docx or .pdf (a PDF goes to .docx where Qt cannot lay it
    out), as text otherwise; where it went."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower().lstrip(".") in _LAID_OUT_FORMATS:
        from eli.runtime.rich_document import write_document
        return write_document(body, path, title=str(title))
    path.write_text(body, encoding="utf-8")
    return path


def save_written_document(a, args, *, open_it: bool = False):
    """Text already written, saved as a document (_where, _write). Refused without text: it once wrote a
    placeholder and said it was saved."""
    args = args if isinstance(args, dict) else {}
    body = written_text(args)
    if not body and args.get("referent") == "last_reply":
        from eli.runtime.session_continuity import elis_last_reply
        body = elis_last_reply()
        if body and not (args.get("title") or args.get("name")):
            args = {**args, "title": re.sub(r"^[#*\s]+", "", body.strip().splitlines()[0])[:60] or "reply"}
    if not body:
        msg = "No text was given to save as a document, so nothing was saved."
        return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}
    title = str(args.get("title") or args.get("name") or args.get("topic") or args.get("query") or "document")
    path = _where(args, title)
    try:
        path = _write(body, path, title)
    except Exception as exc:
        msg = f"The document could not be saved to {path}: {exc}"
        return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}
    msg = f"Document saved: {path}"
    if open_it:
        from eli.utils.platform_compat import open_file
        if open_file(str(path)):
            msg = f"Document saved to `{path}` and opened."
    return {"ok": True, "action": a, "doc_path": str(path), "path": str(path), "filepath": str(path),
            "content": msg, "response": msg}


def _h_doc_generate(a, args):
    """Text given, or ELI's last reply pointed at, is saved and opened; a topic is drafted like GENERATE_DOCUMENT."""
    if written_text(args) or args.get("referent") == "last_reply":
        return save_written_document(a, args, open_it=True)
    return _h_generate_document(a, args)


from eli.execution.effectors.registry import register as _register

_register("GENERATE_DOCUMENT", _h_generate_document)
_register("CREATE_DOCUMENT", _h_generate_document)
_register("DOC_GENERATE", _h_doc_generate)
