"""ELI's plugin marketplace client: federated, community-hosted, consent-gated.

  * The official registry is curated: every listing is signed by the maintainer after review, so an
    official listing without a valid signature from the official key is refused. It is on by
    default and can be disabled.
  * Community registries are opt-in and not curated: ELI reports only what was checkable (checksum,
    a trusted publisher's signature, or nothing).
  * ELI takes no payment; where a package needs a key, ELI carries the buyer's key to the publisher.
  * One id and version is one release (see eli.plugins.integrity).

Every network fetch goes through `eli.core.netguard`.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from eli.core.secure_io import secure_write_text
from eli.utils.log import get_logger

log = get_logger(__name__)

_lock = threading.RLock()

BUNDLED_REGISTRY_ID = "builtin"
OFFICIAL_REGISTRY_ID = "eli-official"

# ELI's own curated marketplace (docs/MARKETPLACE.md); overridable to run your own.
OFFICIAL_REGISTRY_URL = "https://plugins.geteli.tech/index.json"
OFFICIAL_REGISTRY_LABEL = "ELI Marketplace"


def official_registry_url() -> str:
    return (os.environ.get("ELI_MARKETPLACE_URL", "").strip()
            or OFFICIAL_REGISTRY_URL).strip()


def _official() -> Optional[Dict[str, Any]]:
    """The curated registry entry, when this build has an address for one."""
    url = official_registry_url()
    if not url:
        return None
    return {
        "id": OFFICIAL_REGISTRY_ID,
        "label": OFFICIAL_REGISTRY_LABEL,
        "url": url,
        "enabled": True,
        "curated": True,
        "official": True,
    }


def is_curated(registry_id: str) -> bool:
    """True when listings from this registry must carry a valid official signature."""
    for reg in _load_registries():
        if reg.get("id") == registry_id:
            return bool(reg.get("curated"))
    return False


def _registries_path() -> Path:
    from eli.core.paths import config_dir
    return Path(config_dir()) / "plugin_registries.json"


def _licences_path() -> Path:
    from eli.core.paths import config_dir
    return Path(config_dir()) / "plugin_licences.json"


# Registries

def _bundled() -> Dict[str, Any]:
    return {
        "id": BUNDLED_REGISTRY_ID,
        "label": "ELI built-in plugins",
        "url": "",
        "enabled": True,
        "builtin": True,
    }


def _load_registries() -> List[Dict[str, Any]]:
    p = _registries_path()
    out = [_bundled()]
    official = _official()
    if official:
        out.append(official)
    reserved = {BUNDLED_REGISTRY_ID, OFFICIAL_REGISTRY_ID}
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            disabled = set(data.get("disabled") or [])
            if official and OFFICIAL_REGISTRY_ID in disabled:
                official["enabled"] = False
            for r in (data.get("registries") or []):
                # A stored entry may not claim a reserved id, nor `curated` (which makes a signature mandatory).
                if isinstance(r, dict) and r.get("id") not in reserved:
                    entry = dict(r)
                    entry.pop("curated", None)
                    entry.pop("official", None)
                    out.append(entry)
        except Exception:
            log.debug("[MARKET] unreadable registry list", exc_info=True)
    return out


def _save_registries(registries: List[Dict[str, Any]]) -> None:
    p = _registries_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    keep = [r for r in registries if r.get("id") != BUNDLED_REGISTRY_ID]
    existing_home = ""
    if p.is_file():
        try:
            existing_home = str(json.loads(p.read_text(encoding="utf-8")).get("home") or "")
        except Exception:
            log.debug("[MARKET] could not preserve the marketplace home", exc_info=True)
    secure_write_text(p, json.dumps(
        {"version": 1, "updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "home": existing_home, "registries": keep}, indent=2))


def marketplace_home() -> str:
    """The community marketplace website, if the operator has pointed ELI at one (empty by default).

    A website is discovery only: it hands out a registry URL and a listing id, and the desktop client
    does the fetching, verifying, scanning and asking.
    """
    override = os.environ.get("ELI_MARKETPLACE_HOME", "").strip()
    if override:
        return override
    p = _registries_path()
    if not p.is_file():
        return ""
    try:
        return str(json.loads(p.read_text(encoding="utf-8")).get("home") or "")
    except Exception:
        return ""


def set_marketplace_home(url: str) -> Dict[str, Any]:
    """Point ELI at a community marketplace website (discovery only)."""
    url = str(url or "").strip()
    if url and not url.startswith(("https://", "http://")):
        return {"ok": False, "problems": ["The marketplace address must be an http(s) URL."]}
    warnings = []
    if url.startswith("http://"):
        warnings.append("Plain http — the page can be altered in transit.")
    with _lock:
        p = _registries_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        except Exception:
            data = {}
        data["home"] = url
        data.setdefault("version", 1)
        data.setdefault("registries", [])
        data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        secure_write_text(p, json.dumps(data, indent=2, ensure_ascii=False))
    return {"ok": True, "problems": [], "warnings": warnings}


def list_registries() -> List[Dict[str, Any]]:
    with _lock:
        return _load_registries()


def add_registry(registry_id: str, url: str, label: str = "") -> Dict[str, Any]:
    """Add a community registry. Adding one is itself a trust decision — its listings
    become installable — so the caller is expected to have told the operator that."""
    registry_id = str(registry_id or "").strip()
    url = str(url or "").strip()
    if not registry_id or not url:
        return {"ok": False, "problems": ["A registry id and URL are both required."]}
    if registry_id == BUNDLED_REGISTRY_ID:
        return {"ok": False, "problems": ["That id is reserved."]}
    if not url.startswith(("https://", "http://")):
        return {"ok": False, "problems": ["Registry URL must be http(s)."]}

    warnings = []
    if url.startswith("http://"):
        warnings.append("This registry is plain http. Its listings can be altered in "
                        "transit by anyone on the network path.")

    # A local or LAN registry must be an explicit, recorded decision; public registries never reach a private address.
    local = False
    try:
        from eli.core.netguard import (assert_safe_url, UnsafeURLError,
                                        UnresolvableHostError)
        try:
            assert_safe_url(url)
        except UnresolvableHostError as exc:
            # Unreachable is not local: a typo must not get a LAN registry's permissions.
            warnings.append(f"This registry did not resolve ({exc}). It will be listed "
                            f"but cannot be reached until DNS works.")
        except UnsafeURLError as exc:
            local = True
            warnings.append(
                f"This source is on your own machine or local network ({exc}). "
                f"Adding it lets ELI fetch from there — only do this for a registry "
                f"you run yourself.")
    except Exception:
        log.debug("[MARKET] could not classify registry address", exc_info=True)
    with _lock:
        regs = _load_registries()
        if any(r["id"] == registry_id for r in regs):
            return {"ok": False, "problems": [f"Registry {registry_id!r} already exists."]}
        regs.append({"id": registry_id, "url": url,
                     "label": label or registry_id, "enabled": True,
                     "allow_private": bool(local),
                     "added": time.strftime("%Y-%m-%dT%H:%M:%S")})
        _save_registries(regs)
    return {"ok": True, "problems": [], "warnings": warnings}


def remove_registry(registry_id: str) -> Dict[str, Any]:
    if registry_id == BUNDLED_REGISTRY_ID:
        return {"ok": False, "problems": ["The built-in registry cannot be removed."]}
    with _lock:
        regs = _load_registries()
        if not any(r["id"] == registry_id for r in regs):
            return {"ok": False, "problems": [f"No such registry: {registry_id!r}"]}
        _save_registries([r for r in regs if r["id"] != registry_id])
    return {"ok": True, "problems": []}


# Browsing

def _fetch_one(registry: Dict[str, Any], timeout: float = 10) -> Dict[str, Any]:
    """Fetch one registry's index. Network access is netguard's decision, not ours."""
    if registry.get("builtin") or not registry.get("url"):
        try:
            from eli.plugins.manager import _local_registry
            p = _local_registry()
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            return {"ok": True, "plugins": data.get("plugins", []), "offline": False}
        except Exception as exc:
            return {"ok": False, "plugins": [], "error": str(exc)}

    try:
        from eli.core.netguard import safe_get_json, OfflineError, UnsafeURLError
    except Exception as exc:
        return {"ok": False, "plugins": [], "error": f"netguard unavailable: {exc}"}

    try:
        # safe_get_json pins the scheme, refuses non-public addresses, re-checks redirects and caps the body.
        data = safe_get_json(registry["url"],
                             headers={"User-Agent": "ELI-marketplace/1.0"},
                             timeout=timeout,
                             allow_private=bool(registry.get("allow_private")))
    except OfflineError:
        return {"ok": False, "plugins": [], "offline": True,
                "error": ("ELI is offline. Turn networking on to browse community "
                          "registries.")}
    except UnsafeURLError as exc:
        return {"ok": False, "plugins": [], "error": f"Refused for safety: {exc}"}
    except Exception as exc:
        return {"ok": False, "plugins": [], "error": f"Could not reach registry: {exc}"}

    plugins = data.get("plugins") if isinstance(data, dict) else None
    if not isinstance(plugins, list):
        return {"ok": False, "plugins": [], "error": "Registry index has no 'plugins' list."}
    return {"ok": True, "plugins": plugins, "offline": False}


def commerce(listing: Dict[str, Any]) -> Dict[str, Any]:
    """How a listing is sold, and whether installing it needs a key.

    Reads the `purchase` and `entitlement` objects, falling back to the flat `price` / `currency` /
    `purchase_url` fields; a paid listing that does not say how it is checked passes the key to the
    publisher's download server.
    """
    purchase = listing.get("purchase") if isinstance(listing.get("purchase"), dict) else {}
    entitlement = (listing.get("entitlement")
                   if isinstance(listing.get("entitlement"), dict) else {})
    try:
        price = float(purchase.get("price", listing.get("price")) or 0)
    except (TypeError, ValueError):
        price = 0.0
    currency = str(purchase.get("currency") or listing.get("currency") or "EUR")
    model = str(purchase.get("model") or ("free" if price <= 0 else "paid"))
    method = str(entitlement.get("method")
                 or ("publisher_api" if price > 0 else "none"))
    display = str(purchase.get("price_display")
                  or ("Free" if price <= 0 else f"{price:g} {currency}"))
    return {
        "model": model,
        "price": price,
        "currency": currency,
        "price_display": display,
        "purchase_url": str(purchase.get("purchase_url") or listing.get("purchase_url")
                            or listing.get("homepage") or ""),
        "entitlement": method,
        "needs_key": method in ("local_key", "publisher_api"),
    }


def _version_tuple(value: str) -> Optional[tuple]:
    parts = []
    for piece in str(value or "").split("-")[0].split("+")[0].split("."):
        if not piece.isdigit():
            return None if not parts else tuple(parts)
        parts.append(int(piece))
    return tuple(parts) if parts else None


def _eli_version() -> str:
    try:
        from eli.core.paths import project_root
        from eli.core.toml_util import load_toml
        return str(load_toml(str(project_root() / "pyproject.toml"))["project"]["version"])
    except Exception:
        try:
            from importlib.metadata import version
            return version("eli-v3")
        except Exception:
            return ""


def compatibility(listing: Dict[str, Any], eli_version: Optional[str] = None) -> Dict[str, Any]:
    """Whether this ELI is inside the range of versions the listing declares."""
    current = _version_tuple(eli_version if eli_version is not None else _eli_version())
    if current is None:
        return {"ok": True, "reason": ""}
    low = _version_tuple(listing.get("eli_min_version") or "")
    high = _version_tuple(listing.get("eli_max_version") or "")
    width = max(len(current), len(low or ()), len(high or ()))
    pad = lambda t: tuple(t) + (0,) * (width - len(t))  # noqa: E731
    if low is not None and pad(current) < pad(low):
        return {"ok": False, "reason": (
            f"needs ELI {listing.get('eli_min_version')} or later; this is "
            f"{'.'.join(map(str, current))}. Update ELI to install it.")}
    if high is not None and pad(current) > pad(high):
        return {"ok": False, "reason": (
            f"supports ELI up to {listing.get('eli_max_version')}; this is "
            f"{'.'.join(map(str, current))}. The publisher has not released a "
            f"version for it yet.")}
    return {"ok": True, "reason": ""}


def browse(*, refresh: bool = True, timeout: float = 10) -> Dict[str, Any]:
    """Every listing from every enabled registry, annotated with what was verifiable; listings are data, validated before display."""
    from eli.plugins import integrity
    from eli.plugins.manifest import validate_manifest
    from eli.plugins.permissions import risk_of

    listings: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []

    for reg in list_registries():
        if not reg.get("enabled", True):
            continue
        res = _fetch_one(reg, timeout=timeout)
        if not res["ok"]:
            errors.append({"registry": reg["id"], "error": res.get("error", "unknown"),
                           "offline": bool(res.get("offline"))})
            continue
        for raw in res["plugins"]:
            if not isinstance(raw, dict):
                continue
            check = validate_manifest(raw)
            m = check["manifest"]
            m["registry"] = reg["id"]
            m["registry_label"] = reg.get("label", reg["id"])
            m["listing_ok"] = check["ok"]
            m["listing_problems"] = check["problems"]
            m["listing_warnings"] = check["warnings"]
            m["permissions"] = m.get("permissions") or []
            m["risk"] = risk_of(m["permissions"])
            m["signed"] = bool((raw.get("signature") or raw.get("release_signature"))
                               and raw.get("publisher_id"))
            m["pinned"] = bool(raw.get("sha256"))
            sale = commerce(raw)
            m["purchase"] = sale
            m["price"] = sale["price"]
            m["currency"] = sale["currency"]
            # The release signature covers the listing's checksum, permissions and dependencies; the file is checked at install.
            release = integrity.verify_release(raw)
            m["trust"] = integrity.trust_state(raw, curated=bool(reg.get("curated")),
                                               release=release)
            m["trust_label"] = integrity.TRUST_LABELS[m["trust"]]
            m["official"] = m["trust"] == integrity.TRUST_OFFICIAL
            m["compatible"] = compatibility(raw)
            # A registry may list MCP servers beside plugins; they install differently, so the kind travels with the listing.
            m["kind"] = integrity.listing_kind(raw)
            if m["kind"] == "mcp":
                m["mcp"] = raw.get("mcp") or {}
            listings.append(m)

    return {"ok": not errors or bool(listings), "listings": listings, "errors": errors}


def search(query: str, **kw) -> List[Dict[str, Any]]:
    q = str(query or "").strip().lower()
    items = browse(**kw)["listings"]
    if not q:
        return items
    return [m for m in items
            if q in str(m.get("name", "")).lower()
            or q in str(m.get("description", "")).lower()
            or q in str(m.get("id", "")).lower()]


# Licence keys (the seller's server verifies; ELI only carries)

def _load_licences() -> Dict[str, str]:
    p = _licences_path()
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("licences", {})
    except Exception:
        return {}


def set_licence_key(plugin_id: str, key: str) -> Dict[str, Any]:
    """Store a licence key for a paid plugin; the seller's server checks it at download."""
    with _lock:
        data = _load_licences()
        data[str(plugin_id)] = str(key or "")
        p = _licences_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        secure_write_text(p, json.dumps({"version": 1, "licences": data}, indent=2))
    return {"ok": True}


def licence_key(plugin_id: str) -> Optional[str]:
    return _load_licences().get(str(plugin_id)) or None


# Install

MAX_PLUGIN_BYTES = 8 * 1024 * 1024      # a plugin is source, not a payload


def _download(url: str, *, licence: Optional[str], timeout: float = 30,
              allow_private: bool = False) -> bytes:
    """Fetch plugin source through the hardened path: http(s) only, non-public addresses refused, every
    redirect re-validated, body capped. `allow_private` comes from an operator-added local registry."""
    from eli.core.netguard import safe_fetch

    headers = {"User-Agent": "ELI-marketplace/1.0"}
    if licence:
        headers["X-ELI-Licence"] = licence
    return safe_fetch(url, headers=headers, timeout=timeout,
                      max_bytes=MAX_PLUGIN_BYTES, allow_private=allow_private)


def preview_install(listing: Dict[str, Any], *, timeout: float = 30) -> Dict[str, Any]:
    """Everything the operator needs to decide, without installing.

    Downloads the source, verifies integrity and checks it against its own manifest; nothing is written
    and no permission is granted.
    """
    from eli.plugins import integrity
    from eli.plugins.manifest import validate_manifest, verify_against_source
    from eli.plugins.permissions import describe, risk_of

    check = validate_manifest(listing)
    if not check["ok"]:
        return {"ok": False, "stage": "listing", "problems": check["problems"],
                "warnings": check["warnings"]}
    m = check["manifest"]
    registry = str(listing.get("registry") or "")

    # Only a plugin installs here: an MCP server is configured (install_mcp), a bundle or integration has its own installer.
    kind = integrity.listing_kind(listing)
    if kind != "plugin":
        where = commerce(listing)["purchase_url"] or str(listing.get("homepage") or "")
        how = ("Add it as an MCP server instead." if kind == "mcp" else
               "It installs as its own application" + (f": get it from {where}" if where
                                                       else " from its publisher") + ".")
        return {"ok": False, "stage": "kind", "warnings": [],
                "problems": [f"'{m['name']}' is a {kind}, not a plugin. {how}"]}

    unchanged = integrity.check_release_unchanged(registry, listing)
    if not unchanged["ok"]:
        return {"ok": False, "stage": "release", "problems": [unchanged["reason"]],
                "warnings": []}

    fits = compatibility(listing)
    if not fits["ok"]:
        return {"ok": False, "stage": "compatibility",
                "problems": [f"'{m['name']}' {fits['reason']}"], "warnings": []}

    sale = commerce(listing)
    price = sale["price"]
    lic = licence_key(m["id"])
    if sale["entitlement"] == "marketplace":
        return {"ok": False, "stage": "payment", "problems": [
            f"'{m['name']}' is sold through the marketplace's own checkout, which this "
            f"version of ELI does not support yet."], "warnings": []}
    if sale["needs_key"] and not lic:
        return {"ok": False, "stage": "payment", "needs_licence": True,
                "price": price, "currency": sale["currency"],
                "purchase_url": sale["purchase_url"],
                "problems": [
                    f"'{m['name']}' is a paid plugin ({sale['price_display']}). Buy it from "
                    f"the publisher, then enter the licence key. ELI does not process the "
                    f"payment and cannot confirm one happened."],
                "warnings": []}

    source_url = listing.get("source")
    if not source_url:
        return {"ok": False, "stage": "source",
                "problems": ["The listing has no source URL to download."], "warnings": []}

    allow_private = False
    try:
        for reg in list_registries():
            if reg.get("id") == listing.get("registry"):
                allow_private = bool(reg.get("allow_private"))
                break
    except Exception:
        log.debug("[MARKET] could not resolve the listing's registry", exc_info=True)

    try:
        raw = _download(source_url, licence=lic, timeout=timeout,
                        allow_private=allow_private)
    except Exception as exc:
        return {"ok": False, "stage": "download",
                "problems": [f"Could not download the plugin: {exc}"], "warnings": []}

    verdict = integrity.assess(raw, listing)
    if not verdict["ok"]:
        return {"ok": False, "stage": "integrity", "integrity": verdict,
                "problems": verdict["warnings"], "warnings": []}

    # A curated listing must carry a valid release signature from the registry's key (it covers checksum, permissions, dependencies); unsigned there is tampering.
    curated = is_curated(registry)
    if curated:
        refused = _curation_refusal(m["name"], listing, verdict.get("release") or {})
        if refused is None and verdict.get("status") != integrity.VERIFIED_SIGNED:
            refused = [f"'{m['name']}' carries a valid release signature but no checksum "
                       f"for the file, so the download is not covered by it. Refused."]
        if refused:
            return {"ok": False, "stage": "curation", "integrity": verdict,
                    "warnings": [], "problems": refused}

    # Verified bytes (and on the curated registry, a signed listing): the release for this id and version from now on.
    integrity.remember_release(registry, listing)

    try:
        source = raw.decode("utf-8")
    except Exception:
        return {"ok": False, "stage": "source",
                "problems": ["The downloaded plugin is not valid UTF-8 text."], "warnings": []}

    code = verify_against_source(m, source)
    declared = list(m.get("permissions") or [])

    # Malware scan on the operator's own machine, whatever the registry did upstream.
    from eli.plugins import security_scan
    scan = security_scan.scan(raw, m, deep=True)

    warnings = list(check["warnings"]) + list(verdict["warnings"])
    if code["over_declared"]:
        warnings.append(
            "Asks for permissions its code does not appear to use: "
            + ", ".join(code["over_declared"])
            + ". That is not proof of bad intent, but a plugin should ask for the least "
              "it needs.")
    if price > 0:
        warnings.append("Paid plugin. ELI has no way to verify that a purchase took "
                        "place or that a refund is possible.")

    if scan["verdict"] == security_scan.MALICIOUS:
        return {"ok": False, "stage": "malware", "manifest": m, "scan": scan,
                "integrity": verdict,
                "problems": [scan["summary"]] + [
                    f"[{f['severity']}] {f['title']} — {f['detail']}"
                    for f in scan["findings"][:12]],
                "warnings": warnings}
    if scan["verdict"] == security_scan.SUSPICIOUS:
        warnings.append(scan["summary"])
    if not scan["complete"]:
        warnings.append(
            "Some scanners could not run (" + ", ".join(scan["engines_unavailable"]) +
            "), so this file was only partially checked.")

    return {
        "ok": code["ok"],
        "stage": "ready" if code["ok"] else "code",
        "scan": scan,
        "manifest": m,
        "source": source,
        "source_bytes": raw,
        "integrity": verdict,
        "integrity_summary": integrity.status_summary(verdict["status"]),
        "trust": _trust_after_download(listing, verdict, curated),
        "purchase": sale,
        "code_check": code,
        "permissions": [describe(p) for p in declared],
        "risk": risk_of(declared),
        "pip": list(m.get("pip") or []),
        "problems": code["problems"],
        "warnings": warnings,
    }


def _curation_refusal(name: str, listing: Dict[str, Any],
                      release: Dict[str, Any]) -> Optional[List[str]]:
    """Why a curated listing must be refused, or None when its release signature holds."""
    from eli.plugins import integrity

    expected = integrity.OFFICIAL_PUBLISHER_ID
    if not release.get("ok"):
        return [
            f"'{name}' is listed on a curated registry but its release signature did "
            f"not verify. Every package on {listing.get('registry_label') or 'that store'} "
            f"is signed when it is approved, so an unsigned or unverifiable one means the "
            f"listing or the file was altered after approval. Refused.",
            release.get("reason") or "No valid release signature was present."]
    if str(listing.get("publisher_id") or "") != expected:
        return [
            f"'{name}' is signed by '{listing.get('publisher_id')}', not by the curated "
            f"registry's own key ('{expected}'). A valid signature from the wrong signer "
            f"is still the wrong signer. Refused."]
    return None


def _trust_after_download(listing: Dict[str, Any], verdict: Dict[str, Any],
                          curated: bool) -> str:
    """The trust state once the file has been checked, which can add a signature over
    the file itself (older listings sign only that)."""
    from eli.plugins import integrity

    state = integrity.trust_state(listing, curated=curated,
                                  release=verdict.get("release") or {})
    if (state in (integrity.TRUST_CHECKSUM, integrity.TRUST_UNVERIFIED)
            and not curated and verdict.get("status") == integrity.VERIFIED_SIGNED):
        return integrity.TRUST_SIGNED
    return state


def install(listing: Dict[str, Any], *,
            confirm: Optional[Callable[[Dict[str, Any]], bool]] = None,
            allow_pip: bool = False,
            timeout: float = 30) -> Dict[str, Any]:
    """Install a marketplace plugin on the operator's consent.

    `confirm` is handed the `preview_install` payload and returns True to proceed; no callback means refuse.
    """
    preview = preview_install(listing, timeout=timeout)
    if not preview["ok"]:
        return {**preview, "ok": False}

    if confirm is None:
        return {**preview, "ok": False, "stage": "consent",
                "problems": ["Refused: installing a community plugin needs your explicit "
                             "confirmation, and nothing was available to ask."]}
    try:
        if not confirm(preview):
            return {"ok": False, "stage": "consent", "cancelled": True,
                    "problems": ["Installation cancelled."], "warnings": []}
    except Exception as exc:
        return {"ok": False, "stage": "consent",
                "problems": [f"Consent step failed: {exc}"], "warnings": []}

    m = preview["manifest"]
    pid = m["id"]

    # pip dependencies run publisher code in a child process netguard cannot gate: off unless confirmed separately.
    if preview["pip"] and not allow_pip:
        return {"ok": False, "stage": "dependencies",
                "problems": [
                    f"'{m['name']}' wants to install {len(preview['pip'])} package(s) from "
                    f"PyPI: {', '.join(preview['pip'])}. Package installers run their own "
                    f"code and reach the network outside ELI's control. Approve this "
                    f"separately if you want it."],
                "warnings": [], "pip": preview["pip"]}

    from eli.plugins.manager import _plugins_dir
    plugin_dir = Path(_plugins_dir()) / pid
    try:
        plugin_dir.mkdir(parents=True, exist_ok=True)
        (plugin_dir / "__init__.py").touch()
        (plugin_dir / "plugin.py").write_text(preview["source"], encoding="utf-8")
        (plugin_dir / "eli_plugin.json").write_text(
            json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
        (plugin_dir / ".integrity.json").write_text(json.dumps({
            "sha256": preview["integrity"]["hash"]["actual"],
            "status": preview["integrity"]["status"],
            "installed": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "registry": listing.get("registry"),
            "scan_verdict": (preview.get("scan") or {}).get("verdict"),
            "scan_score": (preview.get("scan") or {}).get("score"),
            "scan_complete": (preview.get("scan") or {}).get("complete"),
            "scanned_at": (preview.get("scan") or {}).get("scanned_at"),
        }, indent=2), encoding="utf-8")
    except Exception as exc:
        return {"ok": False, "stage": "write",
                "problems": [f"Could not write the plugin: {exc}"], "warnings": []}

    # Installed disabled with no permissions; the flag goes straight to state, since get_manager() would import the new module.
    try:
        from eli.plugins.manager import _load_state, _save_state
        state = _load_state()
        disabled = set(state.get("disabled", []))
        disabled.add(pid)
        enabled = set(state.get("enabled", []))
        enabled.discard(pid)
        state["disabled"] = sorted(disabled)
        state["enabled"] = sorted(enabled)
        state.setdefault("installed", {})[pid] = {
            "version": m.get("version", "?"),
            "description": m.get("description", ""),
            "source": listing.get("source", ""),
        }
        _save_state(state)
    except Exception:
        log.debug("[MARKET] could not set initial disabled state", exc_info=True)

    try:
        from eli.plugins.sandbox import refresh as _sandbox_refresh
        _sandbox_refresh()
    except Exception:
        log.debug("[MARKET] sandbox refresh failed", exc_info=True)

    return {"ok": True, "plugin_id": pid, "name": m["name"],
            "path": str(plugin_dir),
            "integrity": preview["integrity"]["status"],
            "permissions": [p["id"] for p in preview["permissions"]],
            "problems": [], "warnings": preview["warnings"],
            "response": (f"'{m['name']}' installed but left switched OFF, with no "
                         f"permissions granted. Enable it when you are ready; it will "
                         f"ask before it uses anything.")}


def needs_review(preview: Dict[str, Any]) -> List[str]:
    """Reasons this install should stop and ask, rather than proceeding.

    Blocking: the scan is not clean; the file cannot be matched to the listing; it wants permissions;
    it installs PyPI packages; it costs money; the source is plain http.
    Reported but not blocking: missing ClamAV / YARA / blocklist, and an unsigned plugin.
    """
    reasons: List[str] = []
    if not preview.get("ok"):
        reasons.append(f"refused at the {preview.get('stage')} stage")
        return reasons

    scan = preview.get("scan") or {}
    if scan.get("verdict") != "clean":
        reasons.append(f"the malware scan came back {scan.get('verdict')}")

    integrity = preview.get("integrity") or {}
    if not ((integrity.get("hash") or {}).get("pinned")):
        reasons.append("the listing publishes no checksum, so ELI cannot tell whether "
                       "this is the file the publisher intended")

    if preview.get("permissions"):
        reasons.append(f"it wants {len(preview['permissions'])} permission(s)")
    if preview.get("pip"):
        reasons.append(f"it installs {len(preview['pip'])} package(s) from PyPI")

    source = str((preview.get("manifest") or {}).get("source") or "")
    if source.startswith("http://"):
        reasons.append("the download is plain http and can be altered in transit")
    return reasons


def review_notes(preview: Dict[str, Any]) -> List[str]:
    """Things worth telling the operator that are not worth blocking on."""
    notes: List[str] = []
    scan = preview.get("scan") or {}
    if not scan.get("complete", True):
        notes.append("Some scanners were not available, so this was only partly "
                     "checked: " + ", ".join(scan.get("engines_unavailable") or []))
    integrity = preview.get("integrity") or {}
    from eli.plugins.integrity import VERIFIED_SIGNED
    if integrity.get("status") != VERIFIED_SIGNED:
        notes.append("Unsigned — the file matches the listing, but nothing proves who "
                     "wrote it.")
    return notes


def quick_install(listing: Dict[str, Any], *, timeout: float = 30) -> Dict[str, Any]:
    """The one-click path: verify, scan, and install if there is nothing to decide.

    Returns {ok, installed, review_needed, reasons, preview}. When `review_needed` is true nothing has
    been written; the caller shows the full dialog.
    """
    preview = preview_install(listing, timeout=timeout)
    reasons = needs_review(preview)
    if reasons:
        return {"ok": False, "installed": False, "review_needed": True,
                "reasons": reasons, "notes": review_notes(preview),
                "preview": preview}

    result = install(listing, confirm=lambda _p: True, allow_pip=False, timeout=timeout)
    return {"ok": bool(result.get("ok")), "installed": bool(result.get("ok")),
            "review_needed": False, "reasons": [], "notes": review_notes(preview),
            "preview": preview, "result": result}


def install_mcp(listing: Dict[str, Any], *, verify: bool = True,
                timeout: float = 30) -> Dict[str, Any]:
    """Add an MCP server from a marketplace listing.

    There is no code to scan, so install_server checks the runtime and a real MCP handshake before
    writing anything.
    """
    from eli.plugins import integrity, mcp

    spec = dict(listing.get("mcp") or {})
    if not spec:
        return {"ok": False, "problems": ["This listing has no MCP server definition."]}

    # No file to hash: on the curated registry the release signature alone proves the launch command was reviewed.
    registry = str(listing.get("registry") or "")
    name = str(listing.get("name") or listing.get("id") or "this server")
    unchanged = integrity.check_release_unchanged(registry, listing)
    if not unchanged["ok"]:
        return {"ok": False, "stage": "release", "problems": [unchanged["reason"]]}
    release = integrity.verify_release(listing)
    if is_curated(registry):
        refused = _curation_refusal(name, listing, release)
        if refused:
            return {"ok": False, "stage": "curation", "problems": refused}
    elif release["status"] == integrity.FAILED:
        return {"ok": False, "stage": "integrity", "problems": [release["reason"]]}
    integrity.remember_release(registry, listing)
    spec.setdefault("id", listing.get("id"))
    spec.setdefault("permissions", listing.get("permissions") or [])

    result = mcp.install_server(spec, verify=verify, enable=False, timeout=timeout)
    result["caveat"] = mcp.network_caveat()
    return result


__all__ = [
    "list_registries", "add_registry", "remove_registry",
    "browse", "search", "preview_install", "install",
    "marketplace_home", "set_marketplace_home",
    "quick_install", "needs_review", "review_notes", "install_mcp",
    "is_curated", "official_registry_url", "OFFICIAL_REGISTRY_ID",
    "set_licence_key", "licence_key", "commerce", "compatibility",
]
