"""Record System v2: project-local session ledger, SSOT, stale marks, and run checkpoints."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from humlit.core.paths import state_dir, state_path

LEDGER_SCHEMA_VERSION = 2
SUPPORTED_SESSION_VERSIONS = (1, 2)
MAX_RECENT_ACTIONS = 20


class LedgerError(RuntimeError):
    """Structured error raised for unreadable or unsupported ledger files."""

    def __init__(self, code: str, message: str, backup_path: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.backup_path = backup_path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def safe_project_slug(project: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "._- " else "_" for c in project.strip())
    return cleaned.strip(" .") or "default"


def project_ledger_dir(project: Optional[str] = None) -> Path:
    if project:
        return state_path("projects", safe_project_slug(project))
    return state_dir()


def ssot_file(project: Optional[str] = None) -> Path:
    return project_ledger_dir(project) / "ssot.json"


def stale_file(project: Optional[str] = None) -> Path:
    return project_ledger_dir(project) / "stale.json"


def runs_dir(project: Optional[str] = None) -> Path:
    return project_ledger_dir(project) / "runs"


def normalize_doi(value: Any) -> str:
    doi = str(value or "").strip().lower()
    prefixes = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:")
    changed = True
    while changed and doi:
        changed = False
        for prefix in prefixes:
            if doi.startswith(prefix):
                doi = doi[len(prefix):].strip()
                changed = True
    return doi


def canonical_paper_id(paper: Dict[str, Any]) -> str:
    doi = normalize_doi(paper.get("doi"))
    if doi:
        return f"doi:{doi}"
    for field in ("openalex_id", "s2_id", "arxiv_id", "zotero_key", "url"):
        val = str(paper.get(field) or "").strip()
        if val:
            return f"{field}:{val.lower()}"
    title = " ".join(str(paper.get("title") or "").lower().split())
    year = str(paper.get("year") or "").strip()
    digest = hashlib.sha256(f"{title}|{year}".encode("utf-8")).hexdigest()[:12]
    return f"title:{digest}" if title else f"anon:{digest}"


def infer_evidence_level(paper: Dict[str, Any]) -> str:
    if paper.get("has_fulltext") or paper.get("fulltext_cache") or str(paper.get("local_pdf") or "").strip():
        return "fulltext"
    if str(paper.get("abstract") or "").strip():
        return "abstract"
    return "metadata_only"


def atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp_path, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def empty_session_envelope(project: Optional[str] = None) -> Dict[str, Any]:
    now = utc_now_iso()
    return {
        "schema_version": LEDGER_SCHEMA_VERSION,
        "project": project or "default",
        "created_at": now,
        "updated_at": now,
        "papers": [],
        "paper_meta": {},
        "intent": None,
        "local_roots": [],
        "active_run_ref": None,
        "recent_actions": [],
    }


def read_session_envelope(session_path: Path, project: Optional[str] = None) -> Dict[str, Any]:
    """Read v1/v2 session.json without writing to disk."""
    if not session_path.exists():
        return empty_session_envelope(project)
    try:
        raw = json.loads(session_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("session root must be an object")
        ver = raw.get("schema_version")
        if isinstance(ver, int) and ver > LEDGER_SCHEMA_VERSION:
            raise LedgerError(
                "SESSION_SCHEMA_TOO_NEW",
                f"会话 schema_version={ver} 高于当前支持版本 {LEDGER_SCHEMA_VERSION}，请升级 humlit-skills",
            )
        if ver not in SUPPORTED_SESSION_VERSIONS:
            raise ValueError(f"unsupported schema_version: {ver}")
        papers = raw.get("papers")
        if not isinstance(papers, list) or not all(isinstance(item, dict) for item in papers):
            raise ValueError("session papers must be an array of objects")
        env = empty_session_envelope(project or raw.get("project"))
        env.update({
            "schema_version": LEDGER_SCHEMA_VERSION,
            "created_at": raw.get("created_at") or raw.get("updated_at") or env["created_at"],
            "updated_at": raw.get("updated_at") or env["updated_at"],
            "papers": papers,
            "paper_meta": dict(raw.get("paper_meta") or {}) if isinstance(raw.get("paper_meta"), dict) else {},
            "intent": raw.get("intent") if isinstance(raw.get("intent"), dict) else None,
            "local_roots": list(raw.get("local_roots") or []) if isinstance(raw.get("local_roots"), list) else [],
            "active_run_ref": raw.get("active_run_ref"),
            "recent_actions": list(raw.get("recent_actions") or [])[-MAX_RECENT_ACTIONS:]
            if isinstance(raw.get("recent_actions"), list) else [],
            "_source_version": ver,
        })
        if ver == 1:
            env["migrated_from_version"] = 1
        return env
    except LedgerError:
        raise
    except Exception as exc:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = session_path.with_name(f"{session_path.name}.corrupt-{stamp}.bak")
        shutil.copy2(session_path, backup)
        raise LedgerError("SESSION_CORRUPT", f"会话文件损坏，原文件已备份: {backup}", str(backup)) from exc


def write_session_envelope(session_path: Path, envelope: Dict[str, Any]) -> None:
    """Atomically persist v2 session envelope, backing up legacy v1 on first write."""
    if session_path.exists():
        try:
            existing_ver = json.loads(session_path.read_text(encoding="utf-8")).get("schema_version")
        except Exception:
            existing_ver = None
        if existing_ver == 1:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = session_path.with_name(f"session.v1.{stamp}.bak")
            if not backup.exists():
                shutil.copy2(session_path, backup)
    payload = {k: v for k, v in envelope.items() if k != "_source_version"}
    payload["schema_version"] = LEDGER_SCHEMA_VERSION
    payload["updated_at"] = utc_now_iso()
    if isinstance(payload.get("recent_actions"), list):
        payload["recent_actions"] = payload["recent_actions"][-MAX_RECENT_ACTIONS:]
    atomic_write_json(session_path, payload)


def record_action(envelope: Dict[str, Any], cmd: str, summary: str, delta: Optional[Dict[str, Any]] = None) -> None:
    actions = list(envelope.get("recent_actions") or [])
    entry: Dict[str, Any] = {"ts": utc_now_iso(), "cmd": str(cmd), "summary": str(summary)[:120]}
    if delta:
        entry["delta"] = delta
    actions.append(entry)
    envelope["recent_actions"] = actions[-MAX_RECENT_ACTIONS:]


def _backup_corrupt_ledger(path: Path, label: str) -> LedgerError:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = path.with_name(f"{path.name}.corrupt-{stamp}.bak")
    try:
        shutil.copy2(path, backup)
    except OSError:
        pass
    return LedgerError("LEDGER_CORRUPT", f"{label}损坏，原文件已备份: {backup}", str(backup))


def load_ssot(project: Optional[str] = None) -> Dict[str, Any]:
    path = ssot_file(project)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("ssot root must be an object")
            return {
                "schema_version": 1,
                "parameters": dict(raw.get("parameters") or {}),
                "deprecated_terms": list(raw.get("deprecated_terms") or []),
                "artifacts": list(raw.get("artifacts") or []),
                "updated_at": raw.get("updated_at") or utc_now_iso(),
            }
        except Exception as exc:
            raise _backup_corrupt_ledger(path, "SSOT 账本文件") from exc
    return {"schema_version": 1, "parameters": {}, "deprecated_terms": [], "artifacts": [], "updated_at": utc_now_iso()}


def load_stale(project: Optional[str] = None) -> Dict[str, Any]:
    path = stale_file(project)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("marks"), list):
                raise ValueError("stale root must contain marks array")
            return {"schema_version": 1, "marks": list(raw["marks"]), "updated_at": raw.get("updated_at") or utc_now_iso()}
        except Exception as exc:
            raise _backup_corrupt_ledger(path, "stale 待复核文件") from exc
    return {"schema_version": 1, "marks": [], "updated_at": utc_now_iso()}


def set_ssot_parameter(project: Optional[str], key: str, value: str) -> Dict[str, Any]:
    ssot = load_ssot(project)
    old_val = ssot["parameters"].get(key)
    ssot["parameters"][key] = value
    ssot["updated_at"] = utc_now_iso()
    atomic_write_json(ssot_file(project), ssot)
    mark = None
    if old_val is not None and str(old_val) != str(value):
        stale = load_stale(project)
        mark_id = f"stale_{len(stale['marks']) + 1:03d}"
        mark = {
            "mark_id": mark_id,
            "trigger": f"ssot.parameters.{key}",
            "old_value": old_val,
            "new_value": value,
            "status": "open",
            "created_at": utc_now_iso(),
            "note": "",
        }
        stale["marks"].append(mark)
        stale["updated_at"] = utc_now_iso()
        atomic_write_json(stale_file(project), stale)
    return {"ssot": ssot, "stale_mark_created": mark}


def add_deprecated_term(project: Optional[str], term: str, replace_with: str = "") -> Dict[str, Any]:
    ssot = load_ssot(project)
    terms = [t for t in ssot["deprecated_terms"] if t.get("term") != term]
    terms.append({"term": term, "replace_with": replace_with, "added_at": utc_now_iso()})
    ssot["deprecated_terms"] = terms
    ssot["updated_at"] = utc_now_iso()
    atomic_write_json(ssot_file(project), ssot)
    return ssot


def resolve_stale_mark(project: Optional[str], mark_id: str, note: str = "") -> Optional[Dict[str, Any]]:
    stale = load_stale(project)
    target = None
    for m in stale["marks"]:
        if m.get("mark_id") == mark_id:
            m["status"] = "resolved"
            m["resolved_at"] = utc_now_iso()
            m["note"] = note
            target = m
            break
    if target is not None:
        stale["updated_at"] = utc_now_iso()
        atomic_write_json(stale_file(project), stale)
    return target


def save_run_checkpoint(
    project: Optional[str],
    cmd: str,
    items: List[Any],
    succeeded: List[Any],
    failed: List[Dict[str, Any]],
    meta: Optional[Dict[str, Any]] = None,
) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    digest = hashlib.sha256(f"{cmd}|{stamp}|{len(items)}|{os.urandom(3).hex()}".encode("utf-8")).hexdigest()[:6]
    prefix = {"batch-search": "sr", "download": "dl", "batch-download": "dl", "read-detail": "rd"}.get(cmd, "rn")
    run_id = f"{prefix}_{stamp}_{digest}"
    payload = {
        "schema_version": 1,
        "run_id": run_id,
        "cmd": cmd,
        "status": "open",
        "created_at": utc_now_iso(),
        "total": len(items),
        "succeeded_count": len(succeeded),
        "retryable_failed": len(failed),
        "succeeded": succeeded,
        "failed": failed,
        "meta": dict(meta or {}),
    }
    atomic_write_json(runs_dir(project) / f"{run_id}.json", payload)
    return run_id


def _checkpoint_path(rdir: Path, run_id: str) -> Optional[Path]:
    token = str(run_id or "").strip()
    if not token or not _RUN_ID_RE.match(token):
        return None
    rdir_resolved = rdir.resolve()
    cand = (rdir / f"{token}.json").resolve()
    if cand.parent != rdir_resolved:
        return None
    return cand


def load_run_checkpoint(project: Optional[str], run_id_or_latest: str = "latest", cmd: Optional[str] = None) -> Optional[Dict[str, Any]]:
    rdir = runs_dir(project)
    if not rdir.is_dir():
        return None
    if run_id_or_latest and run_id_or_latest != "latest":
        cand = _checkpoint_path(rdir, run_id_or_latest)
        if cand is None or not cand.is_file():
            return None
        try:
            return json.loads(cand.read_text(encoding="utf-8"))
        except Exception:
            return None
    files = sorted(rdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for fp in files:
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if cmd and data.get("cmd") != cmd and not ({cmd, data.get("cmd")} <= {"download", "batch-download"}):
            continue
        if data.get("status") == "resolved":
            continue
        if int(data.get("retryable_failed") or 0) > 0 and data.get("failed"):
            return data
    return None


def resolve_run_checkpoint(project: Optional[str], run_id: str, note: str = "") -> bool:
    rdir = runs_dir(project)
    if not rdir.is_dir():
        return False
    cand = _checkpoint_path(rdir, run_id)
    if cand is None or not cand.is_file():
        return False
    try:
        data = json.loads(cand.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    data["status"] = "resolved"
    data["retryable_failed"] = 0
    data["failed"] = []
    data["resolved_at"] = utc_now_iso()
    if note:
        data["note"] = note
    atomic_write_json(cand, data)
    return True
