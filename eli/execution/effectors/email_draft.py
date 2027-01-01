"""WRITE_EMAIL: an email written and put, ready to look over, in the user's own mail program or web mail. ELI never sends it."""
from __future__ import annotations

import re
import subprocess
from typing import Any, Dict, Tuple
from urllib.parse import quote, urlencode

from eli.execution.effectors._base import asked_for
from eli.execution.effectors.registry import register as _register

_ADDRESS = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
_WEB = {"gmail": ("https://mail.google.com/mail/?view=cm&fs=1&", "to", "su", "body"),
        "outlook": ("https://outlook.live.com/mail/0/deeplink/compose?", "to", "subject", "body"),
        "yahoo": ("https://compose.mail.yahoo.com/?", "to", "subject", "body")}
_LONGEST_ON_WINDOWS = 2083   # what ShellExecute takes of an address


def draft_link(to: str, subject: str, body: str, site: str = "") -> str:
    """The address that opens a new message with all of it filled in."""
    if site in _WEB:
        start, *keys = _WEB[site]
        return start + urlencode({k: v for k, v in zip(keys, (to, subject, body)) if v}, quote_via=quote)
    fields = urlencode({k: v.replace("\n", "\r\n") for k, v in (("subject", subject), ("body", body)) if v}, quote_via=quote)
    return f"mailto:{quote(to, safe='@,+')}" + (f"?{fields}" if fields else "")


def _mail_opens_here() -> bool:
    """Whether this desktop has a program for mail links; xdg-open gives no sign when there is none."""
    from eli.utils.platform_compat import freedesktop
    from eli.utils.programs import find_program
    asks = find_program("xdg-mime") if freedesktop() else None
    if not asks:
        return not freedesktop()
    try:
        return bool(subprocess.run([asks, "query", "default", "x-scheme-handler/mailto"], capture_output=True, text=True, timeout=10).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def _written(about: str, to: str) -> Tuple[str, str]:
    """(subject, body) the loaded model writes; the body is "" without a model."""
    from eli.cognition import gguf_inference
    from eli.cognition.context_budget import output_reserve_tokens
    window = gguf_inference.context_window()
    said = str(gguf_inference.chat_completion(
        f"Write an email{f' to {to}' if to else ''}. What the sender wants it to say: {about}\n\nFirst line: \"Subject: \" and the subject. "
        "Then an empty line, then the email, ready to send. Say only what the sender said: where a name, a date or a detail is missing, "
        "put it in square brackets for them to fill in.",
        system="You write emails for the person you work for, in their voice: plain, polite and no longer than needed.",
        temperature=0.3, **({"max_tokens": output_reserve_tokens(0, window)} if window else {})) or "").strip()
    first, _, rest = said.partition("\n")
    subject = re.match(r"\W*subject\W*:\W*(.+?)\W*$", first, re.I)
    return (subject.group(1), rest.strip()) if subject else ("", said)


def _h_write_email(a: str, args: Dict[str, Any]) -> Dict[str, Any]:
    from eli.utils import platform_compat
    to, subject, body, about, site = (str(args.get(k) or "").strip() for k in ("to", "subject", "body", "about", "site"))
    if not any((to, subject, body, about)):
        return asked_for(a, "Who is the email to, and what should it say?", "write an email to {answer}", "details")
    addresses = ",".join(dict.fromkeys(_ADDRESS.findall(to)))
    if about and not body:
        new_subject, body = _written(about, to)
        subject = subject or new_subject
    site = next((name for name in _WEB if name in site.lower()), "")
    notes = [] if addresses or not to else [f"I don't have an address for {to}, so that is left for you to fill in."]
    if about and not body:
        body = about
        notes.append("No model is loaded to write it, so your own words are in it.")
    link = draft_link(addresses, subject, body, site)
    if platform_compat.WINDOWS and not site and len(link) > _LONGEST_ON_WINDOWS:
        link = draft_link(addresses, subject, "")
        notes.append("The text is too long for Windows to hand over: it is on your clipboard, ready to paste."
                     if platform_compat.copy_to_clipboard(body) else "The text is too long for Windows to hand over: copy it from here.")
    opened = platform_compat.open_url(link) if site else _mail_opens_here() and platform_compat.open_app_uri(link)
    text = "\n".join(filter(None, (f"To: {addresses or to}" if to else "", f"Subject: {subject}" if subject else "", f"\n{body}" if body else "")))
    lead = (f"The email is open in {site.capitalize() if site else 'your mail program'}. I have not sent it: look it over and press send."
            if opened else "I wrote the email, but no mail program opened here. Copy it from below.")
    msg = "\n\n".join(filter(None, (lead, " ".join(notes), text)))
    return {"ok": bool(opened), "action": a, "content": msg, "response": msg, "sent": False, **({} if opened else {"error": "no mail program opened"})}


_register("WRITE_EMAIL", _h_write_email)
