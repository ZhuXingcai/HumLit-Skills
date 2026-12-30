from __future__ import annotations

import json
from pathlib import Path

from humlit.cli._common import _output


def cmd_journal_profile(args):
    """profile 工具：--template 产出模板；--validate 校验已填 profile。"""
    from humlit.core import journal_fit as JF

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
        errors = JF.validate_profile(data)
        if errors:
            _output({"status": "error", "code": "PROFILE_INVALID", "errors": errors,
                     "message": f"profile 有 {len(errors)} 处问题"})
        else:
            _output({"status": "success", "message": "profile 合法", "name": data.get("name")})
        return

    tpl = JF.build_template()
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
        _output({"status": "success", "message": f"模板已写入: {args.output}", "output": args.output})
    else:
        print(json.dumps(tpl, ensure_ascii=False, indent=2))


def _read_text_and_model(filepath: str):
    """按扩展名解析为 (full_text, DocModel)；返回 (text, model, error_dict)。"""
    from humlit.core.thesis_format import inspect as I
    path = Path(filepath)
    if not path.exists():
        return None, None, {"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {filepath}"}
    suffix = path.suffix.lower()
    if suffix == ".docx":
        try:
            model = I.inspect_docx(str(path))
        except ImportError:
            return None, None, {"status": "error", "code": "MISSING_DEPENDENCY", "message": "缺少 python-docx 依赖"}
        except Exception as e:
            return None, None, {"status": "error", "code": "DOCX_PARSE_FAILED", "message": f"docx 解析失败: {e}"}
        try:
            from docx import Document
            doc = Document(str(path))
            text = "\n".join(p.text for p in doc.paragraphs)
        except Exception:
            text = ""
        return text, model, None
    if suffix in (".md", ".markdown", ".txt"):
        text = None
        for enc in ("utf-8", "utf-8-sig", "gbk", "gb2312", "gb18030"):
            try:
                text = path.read_text(encoding=enc); break
            except (UnicodeDecodeError, LookupError):
                continue
        if text is None:
            return None, None, {"status": "error", "code": "ENCODING_ERROR", "message": "无法识别文件编码"}
        return text, I.inspect_markdown(text), None
    return None, None, {"status": "error", "code": "UNSUPPORTED_FORMAT", "message": f"不支持的格式: {suffix}"}


def cmd_journal_check(args):
    """对照期刊 profile 检查篇幅/摘要/关键词/参考文献 + 匿名泄露扫描，或初始化/校验 profile。"""
    if getattr(args, "init_profile", False) or getattr(args, "validate_profile", None):
        from argparse import Namespace
        cmd_journal_profile(Namespace(
            template=bool(getattr(args, "init_profile", False)),
            validate=getattr(args, "validate_profile", None),
            output=getattr(args, "output", None),
        ))
        return

    if not getattr(args, "filepath", None):
        _output({"status": "error", "code": "FILE_REQUIRED", "message": "请提供稿件文件路径，或使用 --init-profile / --validate-profile"})
        return

    from humlit.core import journal_fit as JF

    if args.profile:
        ppath = Path(args.profile)
        if not ppath.exists():
            _output({"status": "error", "code": "FILE_NOT_FOUND", "message": f"profile 不存在: {args.profile}"})
            return
        try:
            raw = json.loads(ppath.read_text(encoding="utf-8"))
        except Exception as e:
            _output({"status": "error", "code": "PROFILE_PARSE_FAILED", "message": f"profile JSON 解析失败: {e}"})
            return
        errors = JF.validate_profile(raw)
        if errors:
            _output({"status": "error", "code": "PROFILE_INVALID", "errors": errors,
                     "message": f"profile 有 {len(errors)} 处问题"})
            return
        profile = JF.load_profile(str(ppath))
    else:
        profile = JF.DEFAULT_PROFILE

    text, model, err = _read_text_and_model(args.filepath)
    if err:
        _output(err); return

    report = JF.check_journal_fit(text or "", model, profile)
    out = {"status": "success", "profile": profile.get("name"), "file": args.filepath, **report}
    fp = Path(args.filepath)
    if fp.suffix.lower() == ".docx" and fp.is_file():
        from humlit.core.ooxml_audit import scan_docx_blind_leaks
        ooxml_leaks = scan_docx_blind_leaks(fp)
        out["ooxml_leaks"] = ooxml_leaks
        if profile.get("anonymous") and ooxml_leaks:
            out["anonymity"]["leaks"].extend(ooxml_leaks)
            if isinstance(out.get("summary"), dict):
                out["summary"]["leaks"] = len(out["anonymity"]["leaks"])
    if getattr(args, "check_ssot", False):
        from humlit.core.ooxml_audit import check_text_against_ssot
        project = getattr(args, "project", None)
        ssot_res = check_text_against_ssot(text or "", project=project)
        out["ssot_check"] = ssot_res
        out["deprecated_term_hits"] = ssot_res["deprecated_term_hits"]
        if project:
            out["project"] = project
    target_journal = getattr(args, "journal_name", None) or profile.get("name")
    if target_journal:
        from humlit.core.venues import annotate_venue_quality
        probe = annotate_venue_quality({"journal": str(target_journal)})
        cas_warn = probe.get("cas_warning") if isinstance(probe.get("cas_warning"), dict) else {}
        out["venue_index_signals"] = {
            "query_journal": str(target_journal),
            "venue_tags": probe.get("venue_tags", []),
            "core_type": probe.get("core_type"),
            "is_warning": bool(probe.get("is_warning", False)),
            "cas_warning": probe.get("cas_warning"),
            "warning_reason": cas_warn.get("reason") or None,
            "warning_history": probe.get("cas_warning_history"),
            "boundary_note": "离线索引匹配仅作投稿前风险提示，不构成期刊质量或录用决定。",
        }

    if args.raw:
        m = report["metrics"]
        lines = [f"投稿适配：{profile.get('name')}",
                 f"  正文字数 {m['length']['value']}  {'OK' if m['length']['ok'] else '不达标'}",
                 f"  摘要字数 {m['abstract']['value']}  含英文摘要={m['abstract']['has_en']}  {'OK' if m['abstract']['ok'] else '不达标'}",
                 f"  关键词 {m['keywords']['value']} 个  {'OK' if m['keywords']['ok'] else '不达标'}",
                 f"  参考文献 {m['references']['value']} 条  {'OK' if m['references']['ok'] else '不达标'}"]
        if report["issues"]:
            lines.append("适配问题：")
            for i in report["issues"]:
                lines.append(f"  - {i['type']}: {i['detail']}")
        anon = report["anonymity"]
        if anon["leaks"]:
            lines.append(f"匿名泄露（{'一票否决' if anon['required'] else '非匿名稿可保留'}）：")
            for lk in anon["leaks"]:
                lines.append(f"  - [{lk['severity']}] {lk['type']}: {lk['detail']} —— {lk['excerpt']}")
        print("\n".join(lines))
    else:
        _output(out)


def add_parser(sub, *, include_deprecated: bool = True):
    # journal-profile（兼容别名）
    if include_deprecated:
        p_prof = sub.add_parser("journal-profile", help="生成期刊投稿要求模板 / 校验 profile（兼容别名，推荐 journal-check --init-profile/--validate-profile）")
        p_prof.add_argument("--template", action="store_true", help="输出 profile 模板（默认动作）")
        p_prof.add_argument("--validate", help="校验指定 profile JSON 文件")
        p_prof.add_argument("--output", help="模板输出路径（默认打印到 stdout）")
        p_prof.set_defaults(func=cmd_journal_profile)

    # journal-check
    p_chk = sub.add_parser("journal-check", help="投稿前适配与匿名泄露自查（也支持 --init-profile / --validate-profile）")
    p_chk.add_argument("filepath", nargs="?", help="稿件文件（.docx/.md/.txt）")
    p_chk.add_argument("--init-profile", action="store_true", help="输出期刊投稿要求 profile 模板")
    p_chk.add_argument("--validate-profile", help="校验指定期刊 profile JSON 文件")
    p_chk.add_argument("--output", help="配合 --init-profile 指定模板输出路径")
    p_chk.add_argument("--profile", help="期刊投稿要求 profile JSON（缺省用内置默认）")
    p_chk.add_argument("--journal-name", help="可选：目标国际期刊名称，用于离线核查 SSCI/AHCI/SCI/CCF 与中科院预警状态")
    p_chk.add_argument("--check-ssot", action="store_true", help="对照课题 ssot.json 检查废弃口径命中")
    p_chk.add_argument("--project", default=None, help="配合 --check-ssot 指定课题名")
    p_chk.add_argument("--raw", action="store_true", help="输出纯文本而非 JSON")
    p_chk.set_defaults(func=cmd_journal_check)
