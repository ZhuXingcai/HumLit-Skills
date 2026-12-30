from __future__ import annotations

import json
from pathlib import Path

from humlit.cli._common import _output


def cmd_format_profile(args):
    """profile 工具：--template 产出模板；--validate 校验已填 profile。"""
    from humlit.core.thesis_format import profile as P

    if args.validate:
        path = Path(args.validate)
        if not path.exists():
            _output({"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {args.validate}"})
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            _output({"status": "error", "code": "PROFILE_PARSE_FAILED", "message": f"JSON 解析失败: {e}"})
            return
        errors = P.validate_profile(data)
        if errors:
            _output({"status": "error", "code": "PROFILE_INVALID", "errors": errors,
                     "message": f"profile 有 {len(errors)} 处问题"})
        else:
            _output({"status": "success", "message": "profile 合法", "name": data.get("name")})
        return

    # 默认/--template：输出模板
    tpl = P.build_template()
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
        _output({"status": "success", "message": f"模板已写入: {args.output}", "output": args.output})
    else:
        print(json.dumps(tpl, ensure_ascii=False, indent=2))


def _load_model(filepath: str):
    """按扩展名解析为 DocModel；返回 (model, error_dict)。"""
    from humlit.core.thesis_format import inspect as I
    path = Path(filepath)
    if not path.exists():
        return None, {"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {filepath}"}
    suffix = path.suffix.lower()
    if suffix == ".docx":
        try:
            return I.inspect_docx(str(path)), None
        except ImportError:
            return None, {"status": "error", "code": "MISSING_DEPENDENCY", "message": "缺少 python-docx 依赖"}
        except Exception as e:
            return None, {"status": "error", "code": "DOCX_PARSE_FAILED", "message": f"docx 解析失败: {e}"}
    if suffix in (".md", ".markdown", ".txt"):
        text = None
        for enc in ("utf-8", "utf-8-sig", "gbk", "gb2312", "gb18030"):
            try:
                text = path.read_text(encoding=enc); break
            except (UnicodeDecodeError, LookupError):
                continue
        if text is None:
            return None, {"status": "error", "code": "ENCODING_ERROR", "message": "无法识别文件编码"}
        return I.inspect_markdown(text), None
    return None, {"status": "error", "code": "UNSUPPORTED_FORMAT", "message": f"不支持的格式: {suffix}"}


def _resolve_profile(profile_path: str):
    """加载并校验 profile；返回 (profile, error_dict)。"""
    from humlit.core.thesis_format import profile as P
    path = Path(profile_path)
    if not path.exists():
        return None, {"status": "error", "code": "FILE_NOT_FOUND", "message": f"profile 不存在: {profile_path}"}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return None, {"status": "error", "code": "PROFILE_PARSE_FAILED", "message": f"profile JSON 解析失败: {e}"}
    errors = P.validate_profile(raw)
    if errors:
        return None, {"status": "error", "code": "PROFILE_INVALID", "errors": errors,
                      "message": f"profile 有 {len(errors)} 处问题"}
    return P.load_profile(str(path)), None


def cmd_format_check(args):
    """格式 linter：对照 profile / 渲染 PDF / SSOT 黑名单输出问题清单，或初始化/校验 profile。"""
    if getattr(args, "init_profile", False) or getattr(args, "validate_profile", None):
        from argparse import Namespace
        cmd_format_profile(Namespace(
            template=bool(getattr(args, "init_profile", False)),
            validate=getattr(args, "validate_profile", None),
            output=getattr(args, "output", None),
        ))
        return

    from humlit.core.thesis_format import check as C

    profile_arg = getattr(args, "profile", None)
    render_pdf = getattr(args, "render_pdf", None)
    check_ssot = bool(getattr(args, "check_ssot", False))
    project = getattr(args, "project", None)

    if not getattr(args, "filepath", None):
        _output({"status": "error", "code": "FILE_REQUIRED", "message": "请提供待检论文文件路径，或使用 --init-profile / --validate-profile"})
        return

    if not profile_arg and not render_pdf and not check_ssot:
        _output({"status": "error", "code": "PROFILE_REQUIRED", "message": "请提供 --profile，或指定 --render-pdf / --check-ssot"})
        return

    out: dict = {"status": "success", "file": args.filepath}
    if profile_arg:
        profile, err = _resolve_profile(profile_arg)
        if err:
            _output(err); return
        model, err = _load_model(args.filepath)
        if err:
            _output(err); return
        report = C.check_format(model, profile)
        out.update({"profile": profile.get("name"), **report})

    if render_pdf:
        from humlit.core.pdf_audit import audit_rendered_pdf
        pdf_report = audit_rendered_pdf(Path(render_pdf))
        if pdf_report.get("status") == "error":
            if not profile_arg and not check_ssot:
                _output(pdf_report)
                return
            out["status"] = "partial"
        out["pdf_audit"] = pdf_report

    if check_ssot:
        from humlit.core.ooxml_audit import check_text_against_ssot
        fp = Path(args.filepath)
        text = ""
        if fp.is_file():
            if fp.suffix.lower() == ".docx":
                try:
                    from docx import Document
                    text = "\n".join(p.text for p in Document(str(fp)).paragraphs)
                except Exception:
                    text = ""
            else:
                text = fp.read_text(encoding="utf-8", errors="ignore")
        ssot_res = check_text_against_ssot(text, project=project)
        out["ssot_check"] = ssot_res
        out["deprecated_term_hits"] = ssot_res["deprecated_term_hits"]
        if project:
            out["project"] = project

    _output(out)


def cmd_format_apply(args):
    """套用 profile 或执行非破坏盲审元数据脱敏（.docx -> 新副本）。"""
    from humlit.core.thesis_format import apply as A

    profile_arg = getattr(args, "profile", None)
    strip_meta = bool(getattr(args, "strip_metadata", False))
    if not profile_arg and not strip_meta:
        _output({"status": "error", "code": "PROFILE_REQUIRED", "message": "请提供 --profile 或指定 --strip-metadata"})
        return

    path = Path(args.filepath)
    if not path.exists():
        _output({"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {args.filepath}"})
        return

    suffix = path.suffix.lower()
    default_suffix = "_blind.docx" if (strip_meta and not profile_arg) else "_formatted.docx"
    out = args.output or str(path.with_name(path.stem + default_suffix))

    if strip_meta and path.resolve() == Path(out).resolve():
        _output({"status": "error", "code": "SAME_INPUT_OUTPUT", "message": "盲审脱敏禁止原地覆盖原稿，请指定新输出路径"})
        return

    if strip_meta and not profile_arg:
        if suffix != ".docx":
            _output({"status": "error", "code": "UNSUPPORTED_FORMAT", "message": "--strip-metadata 仅支持 .docx 文件"})
            return
        from humlit.core.ooxml_sanitize import sanitize_docx_for_blind_review
        _output(sanitize_docx_for_blind_review(path, Path(out)))
        return

    profile, err = _resolve_profile(profile_arg)
    if err:
        _output(err); return

    if suffix == ".docx":
        res = A.apply_to_docx(str(path), profile, out)
    elif suffix in (".md", ".markdown", ".txt"):
        text = None
        for enc in ("utf-8", "utf-8-sig", "gbk", "gb2312", "gb18030"):
            try:
                text = path.read_text(encoding=enc); break
            except (UnicodeDecodeError, LookupError):
                continue
        if text is None:
            _output({"status": "error", "code": "ENCODING_ERROR", "message": "无法识别文件编码"})
            return
        res = A.apply_from_markdown(text, profile, out)
    else:
        _output({"status": "error", "code": "UNSUPPORTED_FORMAT", "message": f"不支持的格式: {suffix}"})
        return

    if strip_meta and res.get("status") == "success":
        import tempfile
        from humlit.core.ooxml_sanitize import sanitize_docx_for_blind_review
        out_path = Path(out)
        with tempfile.NamedTemporaryFile(suffix=".docx", dir=str(out_path.parent), delete=False) as tf:
            tmp_copy = Path(tf.name)
        tmp_copy.write_bytes(out_path.read_bytes())
        try:
            san = sanitize_docx_for_blind_review(tmp_copy, out_path)
            res["blind_sanitize"] = {k: san[k] for k in ("zero_leak_passed", "remaining_leaks", "sanitized_actions") if k in san}
        finally:
            tmp_copy.unlink(missing_ok=True)
    _output(res)


def add_parser(sub, *, include_deprecated: bool = True):
    # format-profile（兼容别名）
    if include_deprecated:
        p_prof = sub.add_parser("format-profile", help="生成 profile 模板 / 校验 profile（兼容别名，推荐 format-check --init-profile/--validate-profile）")
        p_prof.add_argument("--template", action="store_true", help="输出 profile 模板（默认动作）")
        p_prof.add_argument("--validate", help="校验指定 profile JSON 文件")
        p_prof.add_argument("--output", help="模板输出路径（默认打印到 stdout）")
        p_prof.set_defaults(func=cmd_format_profile)

    # format-check
    p_chk = sub.add_parser("format-check", help="检测论文格式、渲染 PDF 与 SSOT 黑名单（也支持 --init-profile / --validate-profile）")
    p_chk.add_argument("filepath", nargs="?", help="论文文件（.docx/.md）")
    p_chk.add_argument("--init-profile", action="store_true", help="输出格式 profile 模板")
    p_chk.add_argument("--validate-profile", help="校验指定格式 profile JSON 文件")
    p_chk.add_argument("--output", help="配合 --init-profile 指定模板输出路径")
    p_chk.add_argument("--profile", required=False, default=None, help="格式规范 profile JSON（仅跑 --render-pdf/--check-ssot 时可省略）")
    p_chk.add_argument("--render-pdf", default=None, help="可选：导出的渲染 PDF 路径，检测孤页/目录偏移/越界/孤行标题/元数据泄露")
    p_chk.add_argument("--check-ssot", action="store_true", help="对照课题 ssot.json 检查废弃口径命中")
    p_chk.add_argument("--project", default=None, help="配合 --check-ssot 指定课题名")
    p_chk.add_argument("--raw", action="store_true", help="输出纯 JSON")
    p_chk.set_defaults(func=cmd_format_check)

    # format-apply
    p_app = sub.add_parser("format-apply", help="按 profile 套用格式或执行盲审元数据脱敏产出合规 .docx")
    p_app.add_argument("filepath", help="论文文件（.docx 原地重排 / .md 生成）")
    p_app.add_argument("--profile", required=False, default=None, help="格式规范 profile JSON（仅跑 --strip-metadata 时可省略）")
    p_app.add_argument("--strip-metadata", action="store_true", help="产出盲审脱敏副本（清零属性/批注/修订/路径/图片原名并复扫零泄露）")
    p_app.add_argument("--output", help="输出 .docx 路径（默认 原名_formatted.docx 或 _blind.docx）")
    p_app.add_argument("--only", help="仅套用指定维度，逗号分隔（预留）")
    p_app.set_defaults(func=cmd_format_apply)
