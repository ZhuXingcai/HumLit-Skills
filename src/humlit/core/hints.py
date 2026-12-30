"""Unified emit pipeline with physically separated, throttled trailing next_hints."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from humlit.core.paths import state_dir

PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2}
COOLDOWN_SECONDS = {"P0": 0, "P1": 1800, "P2": 3600}
MAX_HINTS = 3
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")
_SAFE_PROJECT_RE = re.compile(r"^[\w._ -]+$")
_ACTIVE_DEPRECATION: Optional[Dict[str, str]] = None


def set_active_deprecation(alias: Optional[str], replacement: Optional[str]) -> None:
    """Record or clear the active deprecated CLI alias for the current invocation."""
    global _ACTIVE_DEPRECATION
    if alias and replacement:
        _ACTIVE_DEPRECATION = {
            "alias": str(alias),
            "replacement": str(replacement),
            "removal_version": "3.0.0",
        }
    else:
        _ACTIVE_DEPRECATION = None


def _safe_token(value: Any, fallback: str = "") -> str:
    text = str(value or "").strip()
    return text if text and _SAFE_TOKEN_RE.match(text) else fallback


def _safe_project_arg(value: Any) -> str:
    text = str(value or "").strip()
    if not text or not _SAFE_PROJECT_RE.match(text):
        return ""
    if " " in text:
        return f" --project {shlex.quote(text)}"
    return f" --project {text}"


def _cmd_for_run_id(run_id: str) -> str:
    if run_id.startswith("sr_"):
        return "batch-search"
    if run_id.startswith("rd_"):
        return "read-detail"
    return "download"


def make_hint(
    hint_id: str,
    priority: str,
    fact: str,
    condition: str,
    command: str,
    cooldown_key: Optional[str] = None,
) -> Dict[str, str]:
    prio = priority if priority in PRIORITY_ORDER else "P2"
    return {
        "id": hint_id if hint_id.startswith("H_") else f"H_{hint_id}",
        "priority": prio,
        "fact": str(fact)[:140],
        "condition": str(condition)[:120],
        "command": str(command)[:180],
        "cooldown_key": str(cooldown_key or hint_id)[:80],
    }


def _load_hint_state(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _save_hint_state(path: Path, state: Dict[str, Any]) -> None:
    """Best-effort atomic write that never creates .humlit/ or leaks .tmp files."""
    if not path.parent.is_dir():
        return
    import tempfile
    tmp_path: Optional[Path] = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="hint_state.", suffix=".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.flush()
        os.replace(tmp_path, path)
    except OSError:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def filter_and_throttle_hints(
    hints: List[Dict[str, str]],
    *,
    verbose_hints: bool = False,
) -> tuple[List[Dict[str, str]], int]:
    """Apply cooldown + edge-flip throttling and cap at MAX_HINTS."""
    if not hints:
        return [], 0
    ordered = sorted(hints, key=lambda h: PRIORITY_ORDER.get(h.get("priority", "P2"), 2))
    active_state_dir = state_dir()
    state_path = active_state_dir / "hint_state.json"
    persist = active_state_dir.is_dir() and not verbose_hints
    state = _load_hint_state(state_path) if persist else {}
    now = time.time()

    kept: List[Dict[str, str]] = []
    suppressed = 0
    state_dirty = False

    for h in ordered:
        ckey = h.get("cooldown_key") or h["id"]
        shash = hashlib.sha256(f"{ckey}|{h['fact']}".encode("utf-8")).hexdigest()[:12]
        cooldown = COOLDOWN_SECONDS.get(h["priority"], 3600)
        prev = state.get(ckey) if isinstance(state, dict) else None
        prev_ts = 0.0
        if isinstance(prev, dict):
            try:
                prev_ts = float(prev.get("ts", 0))
            except (TypeError, ValueError):
                prev_ts = 0.0
        if (
            persist
            and cooldown > 0
            and isinstance(prev, dict)
            and prev.get("hash") == shash
            and (now - prev_ts) < cooldown
        ):
            suppressed += 1
            continue
        if len(kept) >= MAX_HINTS:
            suppressed += 1
            continue
        kept.append(h)
        if persist:
            state[ckey] = {"hash": shash, "ts": now}
            state_dirty = True

    if state_dirty:
        _save_hint_state(state_path, state)
    return kept, suppressed


def derive_contextual_hints(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    """Derive safe template-only hints from deterministic payload signals."""
    if not isinstance(payload, dict):
        return []
    hints: List[Dict[str, str]] = []
    code = str(payload.get("code") or "")
    proj_arg = _safe_project_arg(payload.get("project"))

    # 1. Reuse existing CNKI session
    if code.startswith("CNKI_") or (payload.get("status") == "warning" and "auth" in code.lower()):
        cookies = state_dir() / "cookies.json"
        if cookies.is_file():
            try:
                age_h = (time.time() - cookies.stat().st_mtime) / 3600.0
                if age_h < 24.0:
                    hints.append(make_hint(
                        "H_CNKI_REUSE_SESSION", "P0",
                        f"本机已存在活跃知网会话（{age_h:.1f}h 前更新）。",
                        "如需校验或复用机构权限，切勿传 --force（会清空已保存 Cookie）。",
                        "humlit auth-cnki --reuse-session",
                        f"cnki_session:{int(age_h)}",
                    ))
            except OSError:
                pass

    # 2. Retry failed batch run
    run_id = _safe_token(payload.get("run_id"), "")
    retry_failed = int(payload.get("retryable_failed") or 0)
    cmd_name = _safe_token(payload.get("cmd"), "download")
    if cmd_name == "batch-download":
        cmd_name = "download"
    if run_id and retry_failed > 0:
        hints.append(make_hint(
            "H_BATCH_RETRY_FAILED", "P1",
            f"任务 {run_id} 有 {retry_failed} 项失败已保存检查点。",
            "排除网络或验证码阻断后，可仅续跑失败子集。",
            f"humlit {cmd_name} --retry-failed {run_id}{proj_arg}",
            f"run_retry:{run_id}:{retry_failed}",
        ))
    elif isinstance(payload.get("health"), dict) and payload["health"].get("retryable_runs"):
        first_run = _safe_token(payload["health"]["retryable_runs"][0], "latest")
        inferred_cmd = _cmd_for_run_id(first_run)
        hints.append(make_hint(
            "H_BATCH_RETRY_FAILED", "P1",
            f"检测到可续跑的批量任务 {first_run}。",
            "仅补跑失败项以节省时间与配额。",
            f"humlit {inferred_cmd} --retry-failed {first_run}{proj_arg}",
            f"run_pending:{first_run}",
        ))

    # 3. Deprecated terms or open stale marks
    dep_hits = int(payload.get("deprecated_term_hits") or 0)
    open_stale = int((payload.get("health") or {}).get("open_stale_marks") or 0) if isinstance(payload.get("health"), dict) else 0
    if dep_hits > 0 or open_stale > 0:
        hints.append(make_hint(
            "H_DEPRECATED_TERM_HIT", "P0",
            f"存在 {dep_hits} 处废弃口径命中或 {open_stale} 条 SSOT 变更待复核标记。",
            "定稿或送审前需统一至当前课题口径。",
            f"humlit library --stale{proj_arg}",
            f"stale:{dep_hits}:{open_stale}",
        ))

    # 4. Scanned/garbled PDF OCR warning
    pdf_q = payload.get("pdf_quality") if isinstance(payload.get("pdf_quality"), dict) else None
    if pdf_q and pdf_q.get("ocr_needed"):
        pct = int(round(float(pdf_q.get("text_layer_ratio", 0)) * 100))
        hints.append(make_hint(
            "H_PDF_SCAN_OCR_NEEDED", "P1",
            f"目标 PDF 可提取文本层比例仅 {pct}%，疑似扫描件或字体映射异常。",
            "切勿基于缺失文本推断原文结论，请先 OCR 预处理或人工核查。",
            "humlit read-paper <file.pdf> --quality",
            f"pdf_ocr:{pct}",
        ))

    # 5. OA fallback hint
    meta_dict = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    doi = _safe_token(payload.get("doi") or meta_dict.get("doi"), "")
    if code in ("OA_DOWNLOAD_FAILED", "OA_NOT_FOUND") and doi:
        hints.append(make_hint(
            "H_OA_FALLBACK_REPO", "P1",
            "出版商直链未能下载有效 PDF。",
            "可尝试 --link-only 查看合法 OA 备选仓储链接。",
            f"humlit download --doi {doi} --link-only",
            f"oa_fallback:{hashlib.sha256(doi.encode()).hexdigest()[:8]}",
        ))

    # 6. Year conflicts
    conflicts = int((payload.get("evidence") or {}).get("metadata_conflicts") or 0) if isinstance(payload.get("evidence"), dict) else 0
    if conflicts > 0:
        hints.append(make_hint(
            "H_YEAR_CONFLICT", "P2",
            f"有 {conflicts} 篇文献存在多源出版年冲突。",
            "生成正式参考文献前需按正式卷期锁定年份。",
            f"humlit library --conflicts{proj_arg}",
            f"conflicts:{conflicts}",
        ))

    return hints


def emit_payload(
    payload: Dict[str, Any],
    *,
    hints: Optional[List[Dict[str, str]]] = None,
    channel: Optional[str] = None,
    verbose_hints: bool = False,
    allow_overflow: bool = True,
    raw_text: Optional[str] = None,
) -> None:
    """Emit JSON payload (or raw text) with optional separated next_hints and overflow spill."""
    active_channel = (channel or os.environ.get("HUMLIT_HINTS_CHANNEL", "auto")).strip().lower()
    if active_channel not in ("auto", "envelope", "stderr", "none"):
        active_channel = "auto"

    candidates = list(hints) if hints is not None else derive_contextual_hints(payload)
    kept_hints: List[Dict[str, str]] = []
    if active_channel != "none" and candidates:
        kept_hints, _ = filter_and_throttle_hints(candidates, verbose_hints=verbose_hints)

    if raw_text is not None:
        print(raw_text)
        if kept_hints:
            print("<humlit_hints>\n" + json.dumps(kept_hints, ensure_ascii=False, indent=2) + "\n</humlit_hints>", file=sys.stderr)
        return

    out_obj: Dict[str, Any] = payload
    # Optional opt-in overflow spill ONLY when HUMLIT_MAX_STDOUT_BYTES is explicitly set.
    max_bytes_raw = os.environ.get("HUMLIT_MAX_STDOUT_BYTES", "").strip()
    if allow_overflow and max_bytes_raw.isdigit() and int(max_bytes_raw) > 0:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        if len(serialized.encode("utf-8")) > int(max_bytes_raw):
            tmp_dir = state_dir() / "tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            overflow_path = tmp_dir / f"out_{stamp}_{hashlib.sha256(serialized.encode('utf-8')).hexdigest()[:8]}.json"
            with overflow_path.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(serialized + "\n")
            out_obj = {
                "status": payload.get("status", "success"),
                "truncated": True,
                "preview": serialized[:600],
                "_harness": {
                    "overflow_file": str(overflow_path),
                    "total_bytes": len(serialized.encode("utf-8")),
                },
            }

    if _ACTIVE_DEPRECATION is not None:
        out_obj = dict(out_obj)
        harness = dict(out_obj.get("_harness") or {})
        harness["deprecated_alias"] = dict(_ACTIVE_DEPRECATION)
        out_obj["_harness"] = harness

    if kept_hints:
        if active_channel == "stderr":
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            print("<humlit_hints>\n" + json.dumps(kept_hints, ensure_ascii=False, indent=2) + "\n</humlit_hints>", file=sys.stderr)
            return
        out_obj = dict(out_obj)
        out_obj["next_hints"] = kept_hints

    print(json.dumps(out_obj, ensure_ascii=False, indent=2))
