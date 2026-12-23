"""License activation + purchase dialogs for retail / ELI_REQUIRE_LICENSE builds: one dialog with the
key field in it.

Any ``QApplication`` created here is left alive for the main window to reuse (see
``eli.gui.main_window.window.main``): Qt allows only one application object per process.
"""
from __future__ import annotations

import logging
import sys
import webbrowser
from typing import Optional

from eli.licensing.launch_gate import PURCHASE_URL  # the website: buying and support

log = logging.getLogger(__name__)


def _qt():
    """Qt widget names, or None when no binding is importable."""
    try:
        from eli.gui.qt_compat import (  # noqa: F401
            QApplication,
            QDialog,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QMessageBox,
            QPushButton,
            Qt,
            QVBoxLayout,
        )
    except Exception:
        return None
    if QApplication is None or getattr(QApplication, "__name__", "") == "_Stub":
        return None
    return {
        "QApplication": QApplication,
        "QDialog": QDialog,
        "QHBoxLayout": QHBoxLayout,
        "QLabel": QLabel,
        "QLineEdit": QLineEdit,
        "QMessageBox": QMessageBox,
        "QPushButton": QPushButton,
        "Qt": Qt,
        "QVBoxLayout": QVBoxLayout,
    }


# Holds any QApplication this module creates: without a strong reference it is collected when the creating call returns.
_OWNED_APP = None


def _ensure_app(qt: dict):
    """Return a live QApplication, creating one only if none exists."""
    global _OWNED_APP
    app = qt["QApplication"].instance()
    if app is None:
        app = qt["QApplication"](sys.argv[:1] or ["eli"])
        _OWNED_APP = app
    return app


def _run(dialog) -> int:
    """exec() across PySide6/PyQt6 (exec) and PyQt5 (exec_)."""
    runner = getattr(dialog, "exec", None) or getattr(dialog, "exec_")
    return int(runner())


def _open_purchase_page() -> None:
    try:
        webbrowser.open(PURCHASE_URL)
    except Exception:
        log.debug("could not open the purchase page in a browser", exc_info=True)


def _key_dialog(
    *, title: str, heading: str, body: str, buy_label: str, cancel_label: str = "Quit",
    problem: str = "", code: str = "",
) -> Optional[str]:
    """The key entered, or None when cancelled. `problem`: why the key entered before was refused.
    `code`: this computer's activation code, for a button that copies it."""
    qt = _qt()
    if qt is None:
        return None
    _ensure_app(qt)

    dialog = qt["QDialog"]()
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(520)

    layout = qt["QVBoxLayout"](dialog)
    layout.setContentsMargins(20, 18, 20, 16)
    layout.setSpacing(12)

    head = qt["QLabel"](heading)
    head.setWordWrap(True)
    head.setStyleSheet("font-size: 15px; font-weight: 600;")
    layout.addWidget(head)

    text = qt["QLabel"](body)
    text.setWordWrap(True)
    text.setOpenExternalLinks(True)
    # the activation code in it can be selected, not only read
    text.setTextInteractionFlags(qt["Qt"].TextInteractionFlag.TextBrowserInteraction)
    layout.addWidget(text)

    if problem:
        refused = qt["QLabel"](f"That key was not accepted: {problem}")
        refused.setObjectName("licenceProblem")
        refused.setTextFormat(qt["Qt"].TextFormat.PlainText)
        refused.setTextInteractionFlags(qt["Qt"].TextInteractionFlag.TextSelectableByMouse)
        refused.setWordWrap(True)
        refused.setStyleSheet("color: #d64545; font-weight: 600;")
        layout.addWidget(refused)

    field = qt["QLineEdit"]()
    field.setPlaceholderText("ELIV3-…  (paste your license key here)")
    field.setClearButtonEnabled(True)
    layout.addWidget(field)

    row = qt["QHBoxLayout"]()
    buy = qt["QPushButton"](buy_label)
    quit_btn = qt["QPushButton"](cancel_label)
    activate = qt["QPushButton"]("Activate")
    activate.setDefault(True)
    row.addWidget(buy)
    if code:
        copy = qt["QPushButton"]("Copy activation code")
        copy.setAutoDefault(False)
        copy.clicked.connect(lambda: qt["QApplication"].clipboard().setText(code))
        row.addWidget(copy)
    row.addStretch(1)
    row.addWidget(quit_btn)
    row.addWidget(activate)
    layout.addLayout(row)

    # "Buy" opens the browser and keeps the dialog up, so the key can be pasted straight back in.
    buy.clicked.connect(_open_purchase_page)
    activate.clicked.connect(dialog.accept)
    quit_btn.clicked.connect(dialog.reject)
    field.returnPressed.connect(activate.click)
    # with nothing entered, Activate would close the dialog as if it had been cancelled
    activate.setEnabled(False)
    field.textChanged.connect(lambda entered: activate.setEnabled(bool(entered.strip())))

    accepted = _run(dialog) == int(qt["QDialog"].DialogCode.Accepted)
    if not accepted:
        return None
    return (field.text() or "").strip() or None


def enter_licence_key(*, label: str = "") -> Optional[str]:
    """Ask for a key (for ELI v3, or for one of its packages) and activate it. Returns a line
    saying what happened, or None when the person cancelled. The key is kept where every ELI
    product on this computer finds it, so entering it once is enough."""
    for_what = f" for {label}" if label else ""
    key = _key_dialog(
        title="ELI — enter a licence key",
        heading=f"Enter a licence key{for_what}.",
        body=(
            "<p>Paste the key (it starts with <b>ELIV3-</b>). A key for ELI v3 opens every package "
            "it includes; a package's own key opens that package. Once entered here it is there for "
            "ELI VR, ELI Legal and the rest on this computer.</p>"
            f'<p>Purchase: <a href="{PURCHASE_URL}">{PURCHASE_URL}</a><br>'
            '</p>'
        ),
        buy_label="Buy a licence",
        cancel_label="Cancel",
    )
    if not key:
        return None
    from eli.licensing.activation import activate_license_key, ask_the_seller, is_licence_number
    from eli.licensing.products import product_label
    if is_licence_number(key):
        # A licence number pasted where the key goes is told apart from a key.
        return ask_the_seller(what=f"“{key}” is a licence number, not a key.")
    try:
        state = activate_license_key(key)
    except ValueError as exc:
        return f"That key was not accepted: {exc}."
    return f"{product_label(state.product)} licence activated ({state.tier})."


def _code() -> str:
    """This computer's activation code, or "" when it cannot be read."""
    try:
        from eli.licensing.activation import activation_code

        return activation_code()
    except Exception:
        log.debug("activation code unavailable", exc_info=True)
        return ""


def _this_computer(code: str) -> str:
    """This computer's activation code, and what to do with it (nothing is sent anywhere)."""
    if not code:
        return ""
    return ("<p>Each computer has its own key. To get this computer's, send the seller your licence number "
            f"and this computer's activation code:<br><code>{code}</code></p>")


def prompt_for_license_key(*, reason: str = "", problem: str = "") -> Optional[str]:
    """Ask for a key on a build that requires activation."""
    detail = f"<p>{reason}</p>" if reason else ""
    code = _code()
    return _key_dialog(
        title="ELI v3 — License required",
        heading="ELI v3 requires a paid license key on this build.",
        body=(
            f"{detail}"
            "<p>Paste this computer's key (it starts with <b>ELIV3-</b>).</p>"
            f"{_this_computer(code)}"
            f'<p>Purchase: <a href="{PURCHASE_URL}">{PURCHASE_URL}</a><br>'
            '</p>'
        ),
        buy_label="Buy a license",
        problem=problem,
        code=code,
    )


def prompt_for_product_key(*, label: str, reason: str = "") -> Optional[str]:
    """Ask, mid-session, for the key of a separately sold product such as ELI Legal."""
    detail = f"<p>{reason}</p>" if reason else ""
    code = _code()
    return _key_dialog(
        title=f"{label} — License required",
        heading=f"{label} is a separate product with its own license key.",
        body=(
            f"{detail}"
            f"<p>Paste this computer's {label} key (it starts with <b>ELIV3-</b>). Your ELI v3 key "
            "does not open it, unless it was sold with it included.</p>"
            f"{_this_computer(code)}"
            f'<p>Purchase: <a href="{PURCHASE_URL}">{PURCHASE_URL}</a><br>'
            '</p>'
        ),
        buy_label="Buy a license",
        cancel_label="Cancel",
        code=code,
    )


def prompt_purchase_or_key(*, reason: str = "", problem: str = "") -> Optional[str]:
    """Trial-over dialog: purchase the full platform, or paste a bought key."""
    detail = f"<p>{reason}</p>" if reason else ""
    code = _code()
    return _key_dialog(
        title="ELI v3 — Trial ended",
        heading="Your ELI v3 trial has ended.",
        body=(
            f"{detail}"
            "<p>The trial license for this machine has been revoked. Purchase the "
            "full platform to carry on — your conversations, memories and settings "
            "are kept and will be there when you activate.</p>"
            f'<p><b>Purchase:</b> <a href="{PURCHASE_URL}">{PURCHASE_URL}</a><br>'
            '</p>'
            "<p>Already bought one? Paste this computer's key below.</p>"
            f"{_this_computer(code)}"
        ),
        buy_label="Buy now",
        problem=problem,
        code=code,
    )


def show_trial_started(*, days: int, reference: str = "") -> None:
    """One-time notice that this install's trial has begun."""
    qt = _qt()
    if qt is None:
        return
    try:
        _ensure_app(qt)
        ref = f"<p>Trial reference: {reference}</p>" if reference else ""
        box = qt["QMessageBox"](
            qt["QMessageBox"].Icon.Information,
            "ELI v3 — Trial started",
            f"<p>Your {days}-day ELI v3 trial has started on this machine.</p>"
            "<p>Everything is unlocked for the trial period. When it ends you can "
            "purchase the full platform to keep going.</p>"
            f'{ref}<p>Purchase: <a href="{PURCHASE_URL}">{PURCHASE_URL}</a></p>',
        )
        # the link opens the browser, as in the purchase dialogs
        box.setTextFormat(qt["Qt"].TextFormat.RichText)
        box.setTextInteractionFlags(qt["Qt"].TextInteractionFlag.TextBrowserInteraction)
        _run(box)
    except Exception:
        log.debug("trial-started dialog could not be shown", exc_info=True)


def prompt_terminal(reason: str = "") -> Optional[str]:
    """Terminal fallback when no display is available."""
    print("\nELI v3 — license activation required")
    if reason:
        print(f"  {reason}")
    print(f"  Purchase: {PURCHASE_URL}")
    try:
        from eli.licensing.activation import activation_code

        print(f"  This computer's activation code (send it to the seller for its key): {activation_code()}")
    except Exception:
        pass
    try:
        key = input("  Paste license key (ELIV3-…): ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    return key or None
