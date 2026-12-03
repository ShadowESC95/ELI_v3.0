"""Shared ELI branding assets (window icon, Freedesktop theme, Windows .ico)."""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Optional

APP_NAME = "ELI v3.0"  # the product name everywhere it is shown
ICON_NAME = "eli-v3"  # named for v3: other ELI versions install their own icons
_ICON_REL_CANDIDATES = (
    "packaging/desktop/Eli_Icon.png",
    "blueprints/Eli_Icon.png",
)


def _project_root(root: Optional[Path] = None) -> Optional[Path]:
    if root is not None:
        return Path(root).expanduser().resolve()
    try:
        from eli.core.paths import project_root
        return Path(project_root())
    except Exception:
        return None


def source_icon_path(root: Optional[Path] = None) -> Optional[Path]:
    base = _project_root(root)
    if base is None:
        return None
    for rel in _ICON_REL_CANDIDATES:
        p = base / rel
        if p.is_file():
            return p
    return None


def _square_png_bytes(src: Path, size: int, *, maskable: bool = False) -> bytes:
    from PIL import Image

    im = Image.open(src).convert("RGBA")
    bg = (6, 20, 31, 255) if maskable else (0, 0, 0, 0)
    pad = 0.72 if maskable else 0.88
    canvas = Image.new("RGBA", (size, size), bg)
    box = int(size * pad)
    sw, sh = im.size
    scale = min(box / max(1, sw), box / max(1, sh))
    nw, nh = max(1, int(sw * scale)), max(1, int(sh * scale))
    im = im.resize((nw, nh), Image.LANCZOS)
    canvas.alpha_composite(im, ((size - nw) // 2, (size - nh) // 2))
    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue()


def write_packaged_icons(root: Optional[Path] = None) -> Path:
    """Build square PNG sizes + Eli_Icon.ico under packaging/desktop/ (release step)."""
    base = _project_root(root)
    src = source_icon_path(base)
    if base is None or src is None:
        raise FileNotFoundError("Eli_Icon.png not found under packaging/desktop or blueprints/")
    out_dir = base / "packaging" / "desktop"
    out_dir.mkdir(parents=True, exist_ok=True)
    for size in (48, 128, 256):
        (out_dir / f"eli-{size}.png").write_bytes(_square_png_bytes(src, size))
    ico_path = out_dir / "Eli_Icon.ico"
    from PIL import Image

    # Save from the LARGEST frame and let Pillow derive the rest via `sizes` (its ICO writer clamps every size to the base image).
    _ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master = Image.open(io.BytesIO(_square_png_bytes(src, 256))).convert("RGBA")
    master.save(ico_path, format="ICO", sizes=_ICO_SIZES)
    return ico_path


def install_linux_theme_icon(root: Optional[Path] = None) -> str:
    """Install ~/.local/share/icons/hicolor/*/apps/eli-v3.png — returns Freedesktop icon name."""
    src = source_icon_path(root)
    if src is None:
        return ICON_NAME
    from eli.core.paths import platform_data_home
    theme_base = platform_data_home("linux") / "icons" / "hicolor"
    for size in (48, 128, 256):
        dest_dir = theme_base / f"{size}x{size}" / "apps"
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / f"{ICON_NAME}.png").write_bytes(_square_png_bytes(src, size))
    # Scalable alias for DEs that prefer it: rendered like every other size (square, padded), not the non-square source art.
    scalable = theme_base / "scalable" / "apps"
    scalable.mkdir(parents=True, exist_ok=True)
    (scalable / f"{ICON_NAME}.png").write_bytes(_square_png_bytes(src, 512))
    return ICON_NAME


def prepare_launcher_icons(root: Optional[Path] = None) -> str:
    """Install the Freedesktop theme icon; return the .desktop Icon= value (on Windows the .ico)."""
    if os.name == "nt":
        base = _project_root(root)
        if base is None:
            return ICON_NAME
        ico = base / "packaging" / "desktop" / "Eli_Icon.ico"
        png = base / "packaging" / "desktop" / "Eli_Icon.png"
        if ico.is_file():
            return str(ico)
        if png.is_file():
            return str(png)
        return ICON_NAME
    return install_linux_theme_icon(root)


def resolve_app_icon_path() -> Optional[Path]:
    return source_icon_path()


def load_app_icon():
    from eli.gui.panels._qt import QIcon

    p = resolve_app_icon_path()
    return QIcon(str(p)) if p else None
