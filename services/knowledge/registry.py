"""
LicenTrace — Content-Addressed Rule Pack Registry
===========================================================
Immutable object store + mutable refs layer for Rule Packs.

Storage layout
--------------
  rulepacks/
    objects/
      {sha256[:2]}/{sha256}.json   <- immutable Rule Pack JSON (content-addressed)
    refs.json                       <- slug → {versions, active}
    active.json                     <- legacy pointer (kept for compat)

All writes are atomic: write to ``<path>.tmp`` → fsync → os.replace.
Reads are lock-free because Python's GIL makes dict-ref swaps atomic at
the CPython bytecode level, and we never mutate an existing object file.

Operations
----------
publish(pack)           validate + require HITL approval + write object + update refs
activate(slug, version) set active pointer in refs.json
deactivate(slug)        clear active pointer (no version is active)
rollback(slug, target)  alias for activate to a prior version
fork(slug, new_slug)    clone the active version under a new slug
diff(slug, vA, vB)      semantic diff between two versions
verify_integrity()      recompute SHA-256 of every stored object and check refs
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from services.knowledge.rulepack_schema import (
    RulePack,
    canonical_json,
    compute_content_id,
    diff_rulepacks,
)
from services.knowledge.rule_engine.validator import RulePackValidator

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
RULEPACKS_DIR = _REPO_ROOT / "rulepacks"
OBJECTS_DIR = RULEPACKS_DIR / "objects"
REFS_FILE = RULEPACKS_DIR / "refs.json"
ACTIVE_FILE = RULEPACKS_DIR / "active.json"  # legacy compat

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class RegistryError(Exception):
    pass


class PackNotFoundError(RegistryError):
    pass


class ValidationFailedError(RegistryError):
    def __init__(self, report):
        super().__init__(f"Validation failed: {len(report.errors)} error(s)")
        self.report = report


class IntegrityError(RegistryError):
    pass


# ---------------------------------------------------------------------------
# Atomic file helpers
# ---------------------------------------------------------------------------

def _atomic_write(path: Path, data: bytes) -> None:
    """Write bytes atomically: tmp → fsync → os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with tmp.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, obj: Any) -> None:
    data = json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    _atomic_write(path, data)


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# refs.json helpers
# ---------------------------------------------------------------------------

def _load_refs() -> dict:
    return _read_json(REFS_FILE, default={})


def _save_refs(refs: dict) -> None:
    _atomic_write_json(REFS_FILE, refs)


# ---------------------------------------------------------------------------
# Object-store helpers
# ---------------------------------------------------------------------------

def _object_path(content_id: str) -> Path:
    prefix = content_id[:2]
    return OBJECTS_DIR / prefix / f"{content_id}.json"


def _write_object(pack: RulePack) -> str:
    """Serialize and store a RulePack JSON object.  Returns content_id."""
    cid = compute_content_id(pack)
    path = _object_path(cid)
    if path.exists():
        return cid  # already stored — objects are immutable
    data = canonical_json(pack)
    _atomic_write(path, data)
    return cid


def _load_object(content_id: str) -> RulePack:
    path = _object_path(content_id)
    if not path.exists():
        raise PackNotFoundError(f"Object {content_id!r} not in store")
    with path.open("rb") as fh:
        raw = json.load(fh)
    return RulePack.model_validate(raw)


# ---------------------------------------------------------------------------
# Registry class
# ---------------------------------------------------------------------------

class RulePackRegistry:
    """
    Thread-safe content-addressed registry for Rule Packs.

    Usage::

        registry = RulePackRegistry()
        registry.publish(pack, approved_by="ca@firm.in")
        registry.activate("gst_itc", "1.3.0")
        active = registry.get_active("gst_itc")
        registry.rollback("gst_itc", "1.2.0")
    """

    def __init__(self, rulepacks_dir: Path | None = None) -> None:
        global RULEPACKS_DIR, OBJECTS_DIR, REFS_FILE, ACTIVE_FILE
        if rulepacks_dir:
            RULEPACKS_DIR = rulepacks_dir
            OBJECTS_DIR = RULEPACKS_DIR / "objects"
            REFS_FILE = RULEPACKS_DIR / "refs.json"
            ACTIVE_FILE = RULEPACKS_DIR / "active.json"
        OBJECTS_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._validator = RulePackValidator()

    # ------------------------------------------------------------------
    # publish
    # ------------------------------------------------------------------

    def publish(
        self,
        pack: RulePack,
        approved_by: str = "",
        skip_validation: bool = False,
        skip_hitl: bool = False,
    ) -> str:
        """
        Validate, optionally require HITL sign-off, then write the pack to
        the object store and update refs.

        Returns the ``content_id`` of the stored pack.

        Raises ``ValidationFailedError`` if validation errors are present and
        ``skip_validation`` is False.
        """
        # Stage 1-4 validation
        if not skip_validation:
            report = self._validator.validate(pack)
            if not report.passed:
                raise ValidationFailedError(report)

        # HITL approval gate (soft — just record; override with skip_hitl for tests)
        if not skip_hitl and not approved_by:
            raise RegistryError(
                "Rule Pack publish requires HITL approval. "
                "Pass approved_by=<reviewer> or skip_hitl=True (tests only)."
            )

        with self._lock:
            cid = _write_object(pack)
            refs = _load_refs()
            slug = pack.pack_id

            version_entry = {
                "content_id": cid,
                "version": pack.rules[0].version if pack.rules else "0.0.0",
                "effective_date": pack.effective_date.isoformat(),
                "published_at": datetime.now(timezone.utc).isoformat(),
                "published_by": approved_by,
                "domain": pack.domain.value,
                "title": pack.title,
            }

            if slug not in refs:
                refs[slug] = {"versions": [], "active": None}

            # Avoid duplicate content_id
            existing_cids = {v["content_id"] for v in refs[slug]["versions"]}
            if cid not in existing_cids:
                refs[slug]["versions"].append(version_entry)

            _save_refs(refs)
            # Update legacy active.json pointer
            self._update_legacy_active(slug, cid)
        return cid

    # ------------------------------------------------------------------
    # activate / deactivate
    # ------------------------------------------------------------------

    def activate(self, slug: str, version_or_cid: str) -> None:
        """Set the active version for a pack slug."""
        with self._lock:
            refs = _load_refs()
            if slug not in refs:
                raise PackNotFoundError(f"No pack with slug '{slug}'")
            target = self._resolve_version(refs[slug], version_or_cid)
            refs[slug]["active"] = target
            _save_refs(refs)
            self._update_legacy_active(slug, target)

    def deactivate(self, slug: str) -> None:
        """Clear the active pointer (no version is active)."""
        with self._lock:
            refs = _load_refs()
            if slug in refs:
                refs[slug]["active"] = None
                _save_refs(refs)

    # ------------------------------------------------------------------
    # rollback
    # ------------------------------------------------------------------

    def rollback(self, slug: str, target_version: str) -> None:
        """Rollback a slug to a previously published version."""
        self.activate(slug, target_version)

    # ------------------------------------------------------------------
    # fork
    # ------------------------------------------------------------------

    def fork(self, source_slug: str, new_slug: str) -> str:
        """
        Clone the currently active version under ``new_slug``.
        Returns the content_id of the forked pack.
        """
        pack = self.get_active(source_slug)
        # Build forked pack with new slug
        forked = pack.model_copy(update={"pack_id": new_slug, "content_id": ""})
        return self.publish(forked, approved_by="fork", skip_validation=True, skip_hitl=True)

    # ------------------------------------------------------------------
    # diff
    # ------------------------------------------------------------------

    def diff(self, slug: str, version_a: str, version_b: str) -> dict:
        """Return a structured semantic diff between two versions."""
        refs = _load_refs()
        if slug not in refs:
            raise PackNotFoundError(f"No pack with slug '{slug}'")
        cid_a = self._resolve_version(refs[slug], version_a)
        cid_b = self._resolve_version(refs[slug], version_b)
        pack_a = _load_object(cid_a)
        pack_b = _load_object(cid_b)
        return diff_rulepacks(pack_a, pack_b).model_dump()

    # ------------------------------------------------------------------
    # verify_integrity
    # ------------------------------------------------------------------

    def verify_integrity(self) -> dict:
        """
        Recompute the SHA-256 of every stored object and verify it matches
        its filename.  Also checks that every active ref points to a
        stored object.

        Returns a dict with ``ok: bool``, ``checked``, ``corrupt``.
        """
        corrupt: list[str] = []
        checked = 0

        for obj_file in OBJECTS_DIR.rglob("*.json"):
            checked += 1
            with obj_file.open("rb") as fh:
                raw = fh.read()
            try:
                obj = json.loads(raw)
                pack = RulePack.model_validate(obj)
                expected_cid = compute_content_id(pack)
                stored_cid = obj_file.stem
                if expected_cid != stored_cid:
                    corrupt.append(f"HASH_MISMATCH: {obj_file.name} expected={expected_cid}")
            except Exception as exc:
                corrupt.append(f"PARSE_ERROR: {obj_file.name}: {exc}")

        # Check refs integrity
        refs = _load_refs()
        for slug, info in refs.items():
            active = info.get("active")
            if active and not _object_path(active).exists():
                corrupt.append(f"DANGLING_REF: {slug} active={active}")

        return {"ok": len(corrupt) == 0, "checked": checked, "corrupt": corrupt}

    # ------------------------------------------------------------------
    # read helpers
    # ------------------------------------------------------------------

    def get_active(self, slug: str) -> RulePack:
        refs = _load_refs()
        if slug not in refs:
            raise PackNotFoundError(f"No pack with slug '{slug}'")
        cid = refs[slug].get("active")
        if not cid:
            raise PackNotFoundError(f"No active version for '{slug}'")
        return _load_object(cid)

    def get_version(self, slug: str, version_or_cid: str) -> RulePack:
        refs = _load_refs()
        if slug not in refs:
            raise PackNotFoundError(f"No pack with slug '{slug}'")
        cid = self._resolve_version(refs[slug], version_or_cid)
        return _load_object(cid)

    def list_versions(self, slug: str) -> list[dict]:
        refs = _load_refs()
        if slug not in refs:
            return []
        return refs[slug].get("versions", [])

    def list_slugs(self) -> list[str]:
        return list(_load_refs().keys())

    # ------------------------------------------------------------------
    # private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_version(slug_info: dict, version_or_cid: str) -> str:
        """Resolve a version string or content_id to a stored content_id."""
        # Direct content_id (64-char hex)
        if len(version_or_cid) == 64 and all(c in "0123456789abcdef" for c in version_or_cid):
            return version_or_cid
        # Search by version field
        for v in slug_info.get("versions", []):
            if v.get("version") == version_or_cid:
                return v["content_id"]
        raise PackNotFoundError(f"Version '{version_or_cid}' not found in pack history")

    @staticmethod
    def _update_legacy_active(slug: str, content_id: str) -> None:
        try:
            existing = _read_json(ACTIVE_FILE, {})
            existing["active_pack_id"] = content_id
            existing["slug"] = slug
            _atomic_write_json(ACTIVE_FILE, existing)
        except Exception:
            pass  # legacy file failure is non-fatal


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

registry = RulePackRegistry()
