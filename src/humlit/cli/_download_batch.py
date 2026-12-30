"""Batch CNKI download helper split from download_cmd to keep modules compact."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from humlit.cli._common import (
    _load_session,
    _merge_fallback_download,
    _output,
    _session_project,
    attach_download_report,
)


def run_batch_download(
    args,
    *,
    is_cnki_url: Callable[[str], bool],
    raw_urls: Optional[List[str]] = None,
    checkpoint_cmd: str = "download",
) -> None:
    """批量下载：浏览器只启动一次，多标签页并行下载。"""
    from humlit.core.config import get as cfg_get
    from humlit.core.ledger import (
        load_run_checkpoint,
        resolve_run_checkpoint,
        save_run_checkpoint,
    )

    retry_ref = getattr(args, "retry_failed", None)
    prev_run_id: Optional[str] = None
    session_data: List[Dict[str, Any]] = []
    if retry_ref:
        cp = load_run_checkpoint(_session_project(args), str(retry_ref), cmd="download")
        if not cp or not cp.get("failed"):
            _output({
                "status": "warning",
                "code": "NO_RETRYABLE_RUN",
                "message": "未找到可重试的 download 失败检查点",
            })
            return
        prev_run_id = str(cp.get("run_id") or "") or None
        urls = [
            str(item.get("url") or "")
            for item in cp["failed"]
            if isinstance(item, dict) and item.get("url")
        ]
    else:
        urls = list(raw_urls) if raw_urls is not None else list(getattr(args, "urls", None) or [])

    if getattr(args, "from_session", False) and not retry_ref:
        session_data = _load_session(_session_project(args))
        if not session_data:
            _output({
                "status": "error",
                "code": "NO_SESSION",
                "message": "没有搜索记录，请先执行 search 或 batch-search",
            })
            return
        top_n = getattr(args, "top_n", None) or len(session_data)
        session_urls = [
            p.get("url")
            for p in session_data[:top_n]
            if isinstance(p, dict) and p.get("url")
        ]
        urls.extend(session_urls)

    if not urls:
        _output({
            "status": "error",
            "code": "NO_URLS",
            "message": "未提供下载 URL（可用 --from-session 从上次搜索结果读取）",
        })
        return
    invalid_urls = [url for url in urls if not is_cnki_url(str(url))]
    if invalid_urls:
        _output({
            "status": "error",
            "code": "UNSUPPORTED_URL",
            "message": "批量下载仅接受合法的 CNKI http/https URL",
            "invalid_urls": invalid_urls[:10],
        })
        return

    from humlit.core.cnki import batch_download_cnki

    save_dir = args.dir if args.dir != "./papers" else cfg_get("save_dir", "./papers")
    result = batch_download_cnki(
        urls=urls,
        save_dir=save_dir,
        file_format=args.file_format or "pdf",
    )
    fallback_format = getattr(args, "fallback_format", None)
    if fallback_format:
        failed_urls = [
            err.get("url")
            for err in (result.get("errors") or [])
            if isinstance(err, dict)
            and err.get("url")
            and err.get("code") == "DOWNLOAD_BTN_NOT_FOUND"
        ]
        if failed_urls:
            fallback_result = batch_download_cnki(
                urls=failed_urls,
                save_dir=save_dir,
                file_format=fallback_format,
            )
            result = _merge_fallback_download(result, fallback_result)
    if not getattr(args, "no_report", False):
        result = attach_download_report(
            result,
            save_dir=save_dir,
            session_papers=session_data,
            requested_urls=urls,
            citation_style=getattr(args, "citation_style", "gbt7714") or "gbt7714",
            file_format=args.file_format or "pdf",
            report_output=getattr(args, "report_output", None),
        )
    failed_items = [
        e for e in (result.get("errors") or [])
        if isinstance(e, dict) and e.get("url")
    ]
    if failed_items:
        raw_ok = result.get("results") or result.get("downloaded") or []
        ok_items = [d.get("url", "") for d in raw_ok if isinstance(d, dict)]
        run_id = save_run_checkpoint(
            _session_project(args), checkpoint_cmd, urls, ok_items, failed_items
        )
        result["run_id"] = run_id
        result["retryable_failed"] = len(failed_items)
        result["cmd"] = checkpoint_cmd
        if prev_run_id and prev_run_id != run_id:
            resolve_run_checkpoint(
                _session_project(args), prev_run_id, note=f"superseded by {run_id}"
            )
    elif prev_run_id:
        resolve_run_checkpoint(_session_project(args), prev_run_id, note="retry succeeded")
        result["resolved_run_id"] = prev_run_id

    _output(result)
