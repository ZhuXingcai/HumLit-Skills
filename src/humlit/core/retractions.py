"""Offline O(1) Retraction Watch CSV index (Crossref GitLab CC0 dataset)."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from humlit.core.paths import state_path

RETRACTION_WATCH_CSV_URL = (
    "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/"
    "retraction_watch.csv?ref_type=heads&inline=false"
)


def default_retraction_csv_path() -> Path:
    """Return protected .humlit/data/retraction_watch.csv path (never wiped by clean-cache)."""
    return state_path("data", "retraction_watch.csv")


def normalize_doi(raw: Any) -> str:
    doi = str(raw or "").strip().lower()
    prefixes = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:")
    changed = True
    while changed and doi:
        changed = False
        for prefix in prefixes:
            if doi.startswith(prefix):
                doi = doi[len(prefix):].strip()
                changed = True
    doi = doi.strip().rstrip(".,;")
    while doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1].rstrip(".,;")
    if not doi or doi == "unavailable":
        return ""
    return doi


def _parse_retraction_sort_key(rec: Dict[str, Any]) -> tuple[int, int, int, int]:
    raw_date = str(rec.get("retraction_date") or "").strip()
    rid_raw = str(rec.get("record_id") or "").strip()
    rid_num = int(rid_raw) if rid_raw.isdigit() else 0
    for fmt in ("%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw_date, fmt)
            return (dt.year, dt.month, dt.day, rid_num)
        except ValueError:
            continue
    return (0, 0, 0, rid_num)


def load_retraction_index(csv_path: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Load Retraction Watch CSV into {normalized_doi: [records...]}."""
    index: Dict[str, List[Dict[str, Any]]] = {}
    if not csv_path.is_file():
        return index
    raw_text: Optional[str] = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            raw_text = csv_path.read_text(encoding=enc)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if raw_text is None:
        return index
    reader = csv.DictReader(raw_text.splitlines())
    for row in reader:
        doi = normalize_doi(row.get("OriginalPaperDOI"))
        if not doi:
            continue
        rec = {
            "record_id": str(row.get("Record ID") or "").strip(),
            "nature": str(row.get("RetractionNature") or "").strip(),
            "retraction_date": str(row.get("RetractionDate") or "").strip(),
            "reason": str(row.get("Reason") or "").strip(),
            "retraction_doi": normalize_doi(row.get("RetractionDOI")),
            "title": str(row.get("Title") or "").strip(),
            "journal": str(row.get("Journal") or "").strip(),
        }
        index.setdefault(doi, []).append(rec)
    return index


def classify_retraction_records(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolve multiple Retraction Watch events per DOI (handling Reinstatement overrides)."""
    ordered = sorted(records, key=_parse_retraction_sort_key)
    natures = [str(r.get("nature") or "").strip().lower() for r in ordered]
    latest_nature = natures[-1] if natures else ""

    if latest_nature == "reinstatement":
        status = "reinstated"
        is_retracted = False
    elif any("retraction" in n for n in natures):
        status = "retracted"
        is_retracted = True
    elif any("concern" in n for n in natures):
        status = "expression_of_concern"
        is_retracted = False
    else:
        status = "correction"
        is_retracted = False

    return {
        "status": status,
        "is_retracted": is_retracted,
        "event_count": len(ordered),
        "latest_event": ordered[-1] if ordered else None,
        "events": ordered,
    }


def check_papers_retractions(
    papers: List[Dict[str, Any]],
    *,
    csv_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Check papers against offline Retraction Watch CSV plus upstream is_retracted flags."""
    resolved_csv = Path(csv_path) if csv_path else default_retraction_csv_path()
    csv_loaded = resolved_csv.is_file()
    index = load_retraction_index(resolved_csv) if csv_loaded else {}

    retracted_hits: List[Dict[str, Any]] = []
    concern_or_correction_hits: List[Dict[str, Any]] = []
    reinstated_notes: List[Dict[str, Any]] = []
    seen_dois: set[str] = set()

    for p in papers:
        if not isinstance(p, dict):
            continue
        doi = normalize_doi(p.get("doi"))
        title = str(p.get("title") or "")[:120]
        if doi and doi in seen_dois:
            continue
        if doi:
            seen_dois.add(doi)

        if doi and doi in index:
            verdict = classify_retraction_records(index[doi])
            entry = {"doi": doi, "title": title, "source": "retraction_watch_csv", **verdict}
            if verdict["status"] == "retracted":
                retracted_hits.append(entry)
            elif verdict["status"] == "reinstated":
                reinstated_notes.append(entry)
            else:
                concern_or_correction_hits.append(entry)
        elif p.get("is_retracted") is True:
            retracted_hits.append({
                "doi": doi,
                "title": title,
                "source": "upstream_metadata",
                "status": "retracted",
                "is_retracted": True,
                "event_count": 1,
            })

    return {
        "csv_loaded": csv_loaded,
        "csv_path": str(resolved_csv) if csv_loaded else None,
        "checked_count": len(papers),
        "retracted_hits": retracted_hits,
        "concern_or_correction_hits": concern_or_correction_hits,
        "reinstated_notes": reinstated_notes,
        "boundary_note": (
            "已结合本地 Retraction Watch CSV 与上游标记离线核查；未命中不等于绝对无撤稿。"
            if csv_loaded
            else "未检测到本地 Retraction Watch CSV（可放至 .humlit/data/retraction_watch.csv 或传 --retraction-csv），仅核查上游 is_retracted 标记。"
        ),
    }
