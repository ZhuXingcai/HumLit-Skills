from __future__ import annotations

import hashlib
import re
import os
import tempfile
from typing import Any, Dict, List, Optional
from pathlib import Path
from urllib.parse import urlparse

from humlit.core.search import resolve_crossref, resolve_openalex_oa, resolve_unpaywall
from humlit.cli._common import (
    CITATION_STYLE_CHOICES,
    _output,
)
from humlit.cli._download_batch import run_batch_download


MAX_OA_PDF_BYTES = 100 * 1024 * 1024


class _OAPdfTooLarge(ValueError):
    pass


def _is_cnki_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    hostname = (parsed.hostname or "").lower().rstrip(".")
    return (
        parsed.scheme.lower() in {"http", "https"}
        and (hostname == "cnki.net" or hostname.endswith(".cnki.net"))
    )


def _download_oa_pdf(
    url: str,
    output_path: Path,
    *,
    max_bytes: int = MAX_OA_PDF_BYTES,
) -> Dict[str, Any]:
    """Stream and atomically save a size-bounded, verified PDF."""
    if output_path.exists():
        try:
            with output_path.open("rb") as existing:
                signature = existing.read(5)
        except OSError as exc:
            return {
                "status": "error",
                "code": "OA_OUTPUT_EXISTS",
                "message": f"无法检查既有文件: {exc}",
                "url": url,
            }
        if signature == b"%PDF-":
            return {
                "status": "success",
                "path": str(output_path),
                "bytes": output_path.stat().st_size,
                "url": url,
                "content_type": "application/pdf",
                "cached": True,
            }
        return {
            "status": "error",
            "code": "OA_OUTPUT_EXISTS",
            "message": "目标路径已存在且不是可验证 PDF，拒绝覆盖",
            "url": url,
        }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f"{output_path.name}.",
        suffix=".part",
        dir=str(output_path.parent),
    )
    os.close(fd)
    temp_path = Path(temp_name)
    headers = {"User-Agent": "Mozilla/5.0 HumLit/1.0"}
    total = 0
    content_type = ""
    final_url = url

    def write_chunks(chunks):
        nonlocal total
        with temp_path.open("wb") as handle:
            for chunk in chunks:
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise _OAPdfTooLarge(
                        f"OA PDF 超过大小上限 {max_bytes} bytes"
                    )
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())

    try:
        try:
            import httpx

            with httpx.Client(timeout=60, follow_redirects=True) as client:
                if hasattr(client, "stream"):
                    response_context = client.stream(
                        "GET",
                        url,
                        headers=headers,
                    )
                    with response_context as response:
                        response.raise_for_status()
                        content_type = response.headers.get("content-type", "")
                        final_url = str(response.url)
                        content_length = response.headers.get("content-length")
                        if content_length and int(content_length) > max_bytes:
                            raise _OAPdfTooLarge(
                                f"OA PDF 超过大小上限 {max_bytes} bytes"
                            )
                        write_chunks(response.iter_bytes())
                else:
                    response = client.get(url, headers=headers)
                    response.raise_for_status()
                    content_type = response.headers.get("content-type", "")
                    final_url = str(response.url)
                    write_chunks([response.content])
        except ImportError:
            import urllib.request

            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                content_type = response.headers.get("content-type", "")
                final_url = response.geturl()
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > max_bytes:
                    raise _OAPdfTooLarge(
                        f"OA PDF 超过大小上限 {max_bytes} bytes"
                    )

                def urllib_chunks():
                    while True:
                        chunk = response.read(64 * 1024)
                        if not chunk:
                            break
                        yield chunk

                write_chunks(urllib_chunks())

        with temp_path.open("rb") as downloaded:
            signature = downloaded.read(5)
        if signature != b"%PDF-":
            raise ValueError(f"响应不是 PDF（content-type={content_type or 'unknown'}）")
        os.replace(temp_path, output_path)
        return {
            "status": "success",
            "path": str(output_path),
            "bytes": total,
            "url": final_url,
            "content_type": content_type,
            "cached": False,
        }
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        return {
            "status": "error",
            "code": (
                "OA_PDF_TOO_LARGE"
                if isinstance(exc, _OAPdfTooLarge)
                else "OA_DOWNLOAD_FAILED"
            ),
            "message": str(exc),
            "url": url,
        }


def _doi_filename(doi: str) -> str:
    normalized = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", normalized).strip("._")
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    stem = (safe or "open_access_paper")[:96]
    return f"{stem}-{digest}.pdf"


def cmd_download(args):
    from humlit.core.config import get as cfg_get

    targets = list(getattr(args, "targets", None) or [])
    legacy_target = getattr(args, "target", None)
    if legacy_target and not targets:
        targets = [legacy_target]
    is_batch = (
        len(targets) > 1
        or bool(getattr(args, "from_session", False))
        or bool(getattr(args, "retry_failed", None))
    )
    if getattr(args, "doi", None) and is_batch:
        _output({
            "status": "error",
            "code": "CONFLICTING_ARGS",
            "message": "--doi 单篇 OA 下载不能与多 URL / --from-session / --retry-failed 批量模式同时使用",
        })
        return
    if is_batch:
        run_batch_download(
            args,
            is_cnki_url=_is_cnki_url,
            raw_urls=targets,
            checkpoint_cmd="download",
        )
        return

    target = targets[0] if targets else None
    save_dir = args.dir if args.dir != "./papers" else cfg_get("save_dir", "./papers")

    if args.doi:
        unpaywall = resolve_unpaywall(args.doi)
        oa = unpaywall if unpaywall and unpaywall.get("oa_url") else resolve_openalex_oa(args.doi)
        if oa and oa.get("oa_url"):
            if getattr(args, "link_only", False):
                _output({
                    "status": "success",
                    "method": f"{oa.get('source', 'oa').lower()}_link",
                    "url": oa["oa_url"],
                    "message": f"找到 OA 链接: {oa['oa_url']}",
                })
                return
            output_path = Path(save_dir) / "pdf" / _doi_filename(args.doi)
            downloaded = _download_oa_pdf(oa["oa_url"], output_path)
            if downloaded.get("status") == "success":
                downloaded.update({
                    "method": f"{oa.get('source', 'oa').lower()}_oa",
                    "doi": args.doi,
                    "title": oa.get("title", ""),
                })
                _output(downloaded)
                return
            _output({
                **downloaded,
                "doi": args.doi,
                "title": oa.get("title", ""),
            })
            return

        crossref = resolve_crossref(args.doi)
        meta = {
            "title": (crossref or {}).get("title", ""),
            "authors": (crossref or {}).get("authors", ""),
            "journal": (crossref or {}).get("journal", ""),
            "doi": args.doi,
        }
        if target and _is_cnki_url(target):
            from humlit.core.cnki import download_cnki

            result = download_cnki(target, save_dir=save_dir, file_format=args.file_format or "pdf")
            _output(result)
            return
        _output({
            "status": "error",
            "code": "OA_NOT_FOUND",
            "message": "Unpaywall 未找到 OA 版本，无知网 URL 可回退",
            "metadata": meta,
        })
        return

    if target and _is_cnki_url(target):
        from humlit.core.cnki import download_cnki

        result = download_cnki(target, save_dir=save_dir, file_format=args.file_format or "pdf")
        _output(result)
    elif target:
        _output({
            "status": "error",
            "code": "UNSUPPORTED_URL",
            "message": "目前仅支持知网 URL 直接下载",
        })
    else:
        _output({"status": "error", "code": "NO_DOWNLOAD_TARGET",
                 "message": "请提供下载目标（URL 或 --doi）"})


def cmd_batch_download(args):
    """兼容旧命令 batch-download，复用批量下载内核。"""
    run_batch_download(
        args,
        is_cnki_url=_is_cnki_url,
        raw_urls=list(getattr(args, "urls", None) or []),
        checkpoint_cmd="download",
    )


def add_parser(sub, *, include_deprecated: bool = True):
    # download（统一单篇 DOI/URL 与多篇/会话批量下载）
    p_download = sub.add_parser("download", help="下载知网论文（单篇或批量），或按 DOI 验证并保存 OA PDF")
    p_download.add_argument("targets", nargs="*", help="知网论文 URL（1 个为单篇；多个自动走批量）")
    p_download.add_argument("--doi", help="通过 DOI 解析并下载合法 OA PDF（仅单篇模式）")
    p_download.add_argument("--from-session", action="store_true",
                            help="批量模式：从上次搜索结果（session.json）读取 URL")
    p_download.add_argument("--top-n", type=int, help="配合 --from-session，只下载前 N 篇")
    p_download.add_argument("--dir", default="./papers", help="保存目录")
    p_download.add_argument("--file-format", choices=["pdf", "caj"], default="pdf")
    p_download.add_argument("--fallback-format", choices=["caj"], default=None,
                            help="批量模式主格式失败时的兜底格式")
    p_download.add_argument("--citation-style", choices=CITATION_STYLE_CHOICES,
                            default="gbt7714", help="批量下载清单引用格式")
    p_download.add_argument("--report-output", help="批量下载清单输出路径（默认写入下载目录）")
    p_download.add_argument("--no-report", action="store_true", help="批量模式不生成下载清单")
    p_download.add_argument("--retry-failed", nargs="?", const="latest", default=None,
                            help="续跑指定或最近一次 download/batch-download 失败检查点")
    p_download.add_argument("--project", help="课题文献库名称；配合 --from-session/--retry-failed 使用")
    p_download.add_argument("--link-only", action="store_true",
                            help="DOI 模式仅返回 OA 链接，不下载文件")
    p_download.set_defaults(func=cmd_download)

    if include_deprecated:
        p_bdl = sub.add_parser("batch-download", help="批量下载知网论文（兼容别名，推荐 download）")
        p_bdl.add_argument("urls", nargs="*", help="知网论文 URL 列表（可选，也可用 --from-session）")
        p_bdl.add_argument("--from-session", action="store_true",
                           help="从上次搜索结果（session.json）读取 URL")
        p_bdl.add_argument("--top-n", type=int, help="配合 --from-session，只下载前 N 篇")
        p_bdl.add_argument("--dir", default="./papers", help="保存目录")
        p_bdl.add_argument("--file-format", choices=["pdf", "caj"], default="pdf")
        p_bdl.add_argument("--fallback-format", choices=["caj"], default=None,
                           help="主格式失败时的兜底格式；例如 PDF 按钮不存在时尝试 CAJ")
        p_bdl.add_argument("--citation-style", choices=CITATION_STYLE_CHOICES,
                           default="gbt7714", help="下载清单引用格式")
        p_bdl.add_argument("--report-output", help="下载清单输出路径（默认写入下载目录）")
        p_bdl.add_argument("--no-report", action="store_true", help="不生成下载清单")
        p_bdl.add_argument("--retry-failed", nargs="?", const="latest", default=None,
                           help="续跑指定或最近一次 batch-download 失败检查点")
        p_bdl.add_argument("--project", help="课题文献库名称；配合 --from-session 使用")
        p_bdl.set_defaults(func=cmd_batch_download)
