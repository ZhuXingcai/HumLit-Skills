"""Pure-stdlib social-science survey quality control (straightlining, attention, group balance, alpha/CITC)."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, Dict, List, Optional


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _variance(vals: List[float]) -> float:
    n = len(vals)
    if n < 2:
        return 0.0
    mean = sum(vals) / n
    return sum((x - mean) ** 2 for x in vals) / (n - 1)


def _pearson(xs: List[float], ys: List[float]) -> float:
    n = len(xs)
    if n < 3:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return 0.0
    return num / (dx * dy)


def _max_consecutive_run(values: List[Optional[float]]) -> int:
    best = 0
    cur = 0
    prev: Optional[float] = None
    for v in values:
        if v is None:
            cur = 0
            prev = None
            continue
        if prev is not None and v == prev:
            cur += 1
        else:
            cur = 1
            prev = v
        if cur > best:
            best = cur
    return best


def _infer_scale_cols(rows: List[Dict[str, Any]], exclude: set[str]) -> List[str]:
    if not rows:
        return []
    cols = [k for k in rows[0].keys() if k not in exclude]
    numeric_cols: List[str] = []
    for col in cols:
        nums = [_to_float(r.get(col)) for r in rows]
        valid = [v for v in nums if v is not None]
        if len(valid) >= max(2, int(len(rows) * 0.6)):
            numeric_cols.append(col)
    return numeric_cols


def run_survey_qc(
    rows: List[Dict[str, Any]],
    *,
    scale_cols: Optional[List[str]] = None,
    attention_col: Optional[str] = None,
    attention_val: Optional[str] = None,
    group_col: Optional[str] = None,
    max_run_threshold: int = 8,
) -> Dict[str, Any]:
    """Run deterministic survey QC screening and Cronbach's alpha / CITC diagnostics."""
    if not rows:
        return {"status": "error", "code": "EMPTY_DATA", "message": "输入数据为空"}

    headers = set(rows[0].keys())
    missing_cols: List[str] = []
    if scale_cols:
        missing_cols.extend(c for c in scale_cols if c not in headers)
    if attention_col and attention_col not in headers:
        missing_cols.append(attention_col)
    if group_col and group_col not in headers:
        missing_cols.append(group_col)
    if missing_cols:
        return {
            "status": "error",
            "code": "COLUMN_NOT_FOUND",
            "message": f"未在数据表中找到指定列名: {', '.join(missing_cols)}",
            "missing_columns": missing_cols,
        }

    exclude = {c for c in (attention_col, group_col) if c}
    cols = [c for c in (scale_cols or _infer_scale_cols(rows, exclude)) if c in headers]
    threshold = max(2, int(max_run_threshold or 8))

    straightline_flags: List[int] = []
    attention_fail_rows: List[int] = []
    valid_rows: List[Dict[str, Any]] = []
    expected_num = _to_float(attention_val) if attention_val is not None else None

    for idx, row in enumerate(rows, 1):
        vals = [_to_float(row.get(c)) for c in cols]
        is_bad = False
        if cols and _max_consecutive_run(vals) >= threshold:
            straightline_flags.append(idx)
            is_bad = True
        if attention_col and attention_val is not None:
            actual_raw = str(row.get(attention_col, "")).strip()
            actual_num = _to_float(actual_raw)
            if expected_num is not None and actual_num is not None:
                matched = abs(actual_num - expected_num) < 1e-9
            else:
                matched = actual_raw == str(attention_val).strip()
            if not matched:
                attention_fail_rows.append(idx)
                is_bad = True
        if not is_bad:
            valid_rows.append(row)

    group_balance: Optional[Dict[str, Any]] = None
    if group_col and group_col in rows[0]:
        counts = Counter(str(r.get(group_col, "")).strip() or "(missing)" for r in valid_rows)
        if counts:
            lo, hi = min(counts.values()), max(counts.values())
            group_balance = {
                "column": group_col,
                "counts": dict(counts),
                "min_max_ratio": round(lo / hi, 4) if hi else 0.0,
            }

    # Reliability on complete numeric valid rows
    complete_matrix: List[List[float]] = []
    for r in valid_rows:
        parsed = [_to_float(r.get(c)) for c in cols]
        if all(v is not None for v in parsed):
            complete_matrix.append([float(v) for v in parsed])  # type: ignore[arg-type]

    reliability: Dict[str, Any] = {
        "scale_cols": list(cols),
        "items_count": len(cols),
        "complete_valid_n": len(complete_matrix),
        "cronbach_alpha": None,
        "item_stats": [],
        "low_citc_items": [],
    }
    if len(cols) >= 2 and len(complete_matrix) >= 3:
        k = len(cols)
        totals = [sum(row) for row in complete_matrix]
        total_var = _variance(totals)
        item_vars: List[float] = []
        item_stats: List[Dict[str, Any]] = []
        low_citc: List[str] = []
        for ci, col in enumerate(cols):
            col_vals = [row[ci] for row in complete_matrix]
            mean = sum(col_vals) / len(col_vals)
            var = _variance(col_vals)
            item_vars.append(var)
            rest_totals = [totals[ri] - col_vals[ri] for ri in range(len(complete_matrix))]
            citc = _pearson(col_vals, rest_totals)
            item_stats.append({
                "item": col,
                "mean": round(mean, 4),
                "sd": round(math.sqrt(var), 4),
                "citc": round(citc, 4),
            })
            if citc < 0.30:
                low_citc.append(col)
        alpha = (k / (k - 1)) * (1.0 - (sum(item_vars) / total_var)) if total_var > 0 else None
        reliability["cronbach_alpha"] = round(alpha, 4) if alpha is not None else None
        reliability["item_stats"] = item_stats
        reliability["low_citc_items"] = low_citc

    alpha_str = f"{reliability['cronbach_alpha']:.4f}" if reliability["cronbach_alpha"] is not None else "N/A"
    md_lines = [
        "### 问卷质量控制与内部一致性初检（Survey QC）",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 总样本量 N | {len(rows)} |",
        f"| 直线作答剔除（max_run ≥ {threshold}） | {len(straightline_flags)} |",
        f"| 注意力题未通过 | {len(attention_fail_rows)} |",
        f"| 有效保留样本 n | {len(valid_rows)} |",
        f"| 量表题项数 k | {len(cols)} |",
        f"| Cronbach's α（完整有效样本 n={reliability['complete_valid_n']}） | {alpha_str} |",
        f"| 低 CITC（<0.30）题项 | {', '.join(reliability['low_citc_items']) or '无'} |",
    ]

    return {
        "status": "success",
        "total_n": len(rows),
        "valid_n": len(valid_rows),
        "straightline_count": len(straightline_flags),
        "straightline_rows": straightline_flags[:50],
        "attention_fail_count": len(attention_fail_rows),
        "attention_fail_rows": attention_fail_rows[:50],
        "group_balance": group_balance,
        "reliability": reliability,
        "markdown": "\n".join(md_lines),
        "boundary_note": "确定性废卷筛查与内部一致性初检（α/CITC）；正式验证性因子分析（CFA/WLSMV）、Bootstrap 中介/调节检验请使用 R (lavaan) 或 Mplus 复核。",
    }
