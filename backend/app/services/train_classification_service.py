from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

CATEGORY_CONFIG: tuple[dict[str, Any], ...] = (
    {
        "category_id": "vande_bharat",
        "category_name": "Vande Bharat",
        "category_color": "#32B8F0",
        "priority": 1,
        "keyword": "vande bharat",
    },
    {
        "category_id": "rajdhani",
        "category_name": "Rajdhani",
        "category_color": "#F5222D",
        "priority": 2,
        "keyword": "rajdhani",
    },
    {
        "category_id": "jan_shatabdi",
        "category_name": "Jan Shatabdi",
        "category_color": "#55CFA3",
        "priority": 3,
        "keyword": "jan shatabdi",
    },
    {
        "category_id": "shatabdi",
        "category_name": "Shatabdi",
        "category_color": "#F2C14E",
        "priority": 4,
        "keyword": "shatabdi",
    },
    {
        "category_id": "duronto",
        "category_name": "Duronto",
        "category_color": "#A78BFA",
        "priority": 5,
        "keyword": "duronto",
    },
    {
        "category_id": "sampark_kranti",
        "category_name": "Sampark Kranti",
        "category_color": "#E6FF00",
        "priority": 6,
        "keyword": "sampark kranti",
    },
    {
        "category_id": "superfast_express",
        "category_name": "Superfast Express",
        "category_color": "#00C2A8",
        "priority": 7,
        "keyword": "superfast",
    },
    {
        "category_id": "express",
        "category_name": "Express",
        "category_color": "#FF5EC4",
        "priority": 8,
        "keyword": "express",
    },
    {
        "category_id": "others",
        "category_name": "Others",
        "category_color": "#FF7043",
        "priority": 9,
        "keyword": None,
    },
)

APPROVED_CATEGORIES: tuple[str, ...] = tuple(c["category_name"] for c in CATEGORY_CONFIG)
APPROVED_COLOR_PALETTE: dict[str, str] = {c["category_name"]: c["category_color"] for c in CATEGORY_CONFIG}
_CONFIG_BY_NAME: dict[str, dict[str, Any]] = {c["category_name"]: c for c in CATEGORY_CONFIG}

_RE_PUNCT_TO_SPACE = re.compile(r"[-–—_/.,()]+")
_RE_MULTI_SPACE = re.compile(r"\s+")

# Priority-ordered token-boundary patterns (Premium -> Superfast Express -> Express)
_ORDERED_PATTERNS: tuple[tuple[dict[str, Any], re.Pattern[str]], ...] = (
    (_CONFIG_BY_NAME["Vande Bharat"], re.compile(r"\bvande\s+bharat\b")),
    (_CONFIG_BY_NAME["Rajdhani"], re.compile(r"\brajdhani\b")),
    (_CONFIG_BY_NAME["Jan Shatabdi"], re.compile(r"\bjan\s*shatabdi\b")),
    (_CONFIG_BY_NAME["Shatabdi"], re.compile(r"\bshatabdi\b")),
    (_CONFIG_BY_NAME["Duronto"], re.compile(r"\bduronto\b")),
    (_CONFIG_BY_NAME["Sampark Kranti"], re.compile(r"\b(?:sampark\s+kranti|s\.?\s*kranti)\b")),
    (
        _CONFIG_BY_NAME["Superfast Express"],
        re.compile(r"(?<!\bnon\s)\b(?:super\s*fast|sf\s*(?:express|exp)|sf|s\s+f\s+(?:express|exp|mail|special|spl|intercity))\b"),
    ),
    (_CONFIG_BY_NAME["Express"], re.compile(r"\b(?:express|exp)\b")),
)


@dataclass(frozen=True)
class NameClassificationResult:
    category_id: str
    category_name: str
    category_color: str
    matched_keyword: str | None
    classification_method: str
    canonical_train_name: str
    normalized_train_name: str
    name_missing: bool
    conflicting_keywords: tuple[str, ...]
    has_conflict: bool
    train_number: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_train_name(raw_name: str | None) -> str:
    """
    Normalize a train name deterministically:
    - Unicode NFKC
    - Lowercase
    - Hyphens and punctuation normalized to spaces
    - Repeated spaces collapsed and trimmed
    """
    if raw_name is None:
        return ""
    text = unicodedata.normalize("NFKC", str(raw_name)).lower()
    text = _RE_PUNCT_TO_SPACE.sub(" ", text)
    text = _RE_MULTI_SPACE.sub(" ", text).strip()
    return text


@lru_cache(maxsize=16384)
def _classify_normalized(normalized: str) -> tuple[str, str | None, str, tuple[str, ...]]:
    if not normalized:
        return ("Others", None, "NAME_MISSING_FALLBACK", ())

    matched_configs: list[dict[str, Any]] = []
    for cfg, pattern in _ORDERED_PATTERNS:
        if pattern.search(normalized):
            matched_configs.append(cfg)

    if not matched_configs:
        return ("Others", None, "NAME_UNMATCHED_FALLBACK", ())

    # Ignore the expected subsumption of "shatabdi" when "jan shatabdi" already matched,
    # and ignore generic "express" when a higher-precedence category already matched.
    matched_keywords = [c["keyword"] for c in matched_configs if c["keyword"]]
    has_higher_than_express = any(kw != "express" for kw in matched_keywords)
    effective_conflicts = [
        kw for kw in matched_keywords
        if not (kw == "shatabdi" and "jan shatabdi" in matched_keywords)
        and not (kw == "express" and has_higher_than_express)
    ]

    winner = matched_configs[0]
    return (
        winner["category_name"],
        winner["keyword"],
        "NAME_BASED_EXACT",
        tuple(effective_conflicts) if len(effective_conflicts) > 1 else (),
    )


def classify_train_by_name(
    train_name: str | None,
    train_number: str | None = None,
) -> NameClassificationResult:
    """
    Single authoritative name-based train classifier for TrainTrack.
    Train numbers, provider typeIds, and curated overrides never override name matching.
    """
    canonical = str(train_name).strip() if train_name is not None else ""
    normalized = normalize_train_name(train_name)
    cat_name, matched_kw, method, conflicts = _classify_normalized(normalized)
    cfg = _CONFIG_BY_NAME[cat_name]
    return NameClassificationResult(
        category_id=cfg["category_id"],
        category_name=cfg["category_name"],
        category_color=cfg["category_color"],
        matched_keyword=matched_kw,
        classification_method=method,
        canonical_train_name=canonical,
        normalized_train_name=normalized,
        name_missing=(method == "NAME_MISSING_FALLBACK"),
        conflicting_keywords=conflicts,
        has_conflict=len(conflicts) > 1,
        train_number=str(train_number).strip() if train_number is not None else None,
    )


_PREMIUM_SET: frozenset[str] = frozenset(
    {
        "Vande Bharat",
        "Rajdhani",
        "Shatabdi",
        "Duronto",
        "Jan Shatabdi",
        "Sampark Kranti",
    }
)
_SPECIFIC_CLASSIFIED_SET: frozenset[str] = _PREMIUM_SET | {"Superfast Express", "Express"}
_RE_SF_ABBR = re.compile(r"\bsf\b")


@dataclass(frozen=True)
class HybridClassificationResult:
    category_id: str
    category_name: str
    category_color: str
    classification_method: str
    priority_level: int
    canonical_train_name: str
    matched_keyword: str | None
    train_number: str | None
    verification_grade: str | None
    has_conflict: bool
    conflict_reason: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@lru_cache(maxsize=1)
def _load_stage35_index() -> dict[str, Any]:
    """Load audited Stage 3.5 verification records once per process."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "data" / "stage3_5_verification_results.json"
    corr_path = Path(__file__).resolve().parents[2] / "data" / "catalogue_correction_audit.json"
    high_by_num: dict[str, dict[str, Any]] = {}
    medium_by_num: dict[str, dict[str, Any]] = {}
    discontinued_nums: set[str] = set()
    conflict_nums: set[str] = set()

    # Track verified authoritative corrections applied after Stage 3.5 so stale
    # seed entries (e.g. 12435 -> old Dibrugarh Rajdhani) never override them.
    override_by_num: dict[str, dict[str, Any]] = {}
    if corr_path.exists():
        try:
            for entry in json.loads(corr_path.read_text(encoding="utf-8")) or []:
                tn = str(entry.get("train_number") or "").strip()
                nv = entry.get("new_value") or {}
                if tn and nv.get("train_type"):
                    override_by_num[tn] = {
                        "train_number": tn,
                        "train_name": nv.get("train_name"),
                        "category": nv.get("train_type"),
                        "confidence": "HIGH",
                        "service_status": "ACTIVE",
                        "source": entry.get("source"),
                    }
        except Exception:
            pass

    if not path.exists():
        return {
            "high": override_by_num,
            "medium": medium_by_num,
            "discontinued": discontinued_nums,
            "conflicts": conflict_nums,
        }

    payload = json.loads(path.read_text(encoding="utf-8"))
    for item in payload.get("human_review_items", []) or []:
        tn = str(item.get("train_number") or "").strip()
        if tn and tn not in override_by_num:
            conflict_nums.add(tn)

    for rec in payload.get("records", []) or []:
        tn = str(rec.get("train_number") or "").strip()
        if not tn or tn in override_by_num:
            continue
        grade = str(
            rec.get("new_confidence")
            or rec.get("verification_grade")
            or rec.get("current_confidence")
            or ""
        ).strip().upper()
        status = str(rec.get("service_status") or "ACTIVE").strip().upper()
        cat = str(rec.get("current_category") or rec.get("category") or "").strip()
        normalized_rec = {**rec, "category": cat, "confidence": grade, "service_status": status}
        if grade == "DISCONTINUED" or status == "DISCONTINUED":
            discontinued_nums.add(tn)
        elif grade == "HIGH":
            high_by_num[tn] = normalized_rec
        elif grade == "MEDIUM":
            medium_by_num[tn] = normalized_rec

    high_by_num.update(override_by_num)
    return {
        "high": high_by_num,
        "medium": medium_by_num,
        "discontinued": discontinued_nums,
        "conflicts": conflict_nums,
    }


@lru_cache(maxsize=1)
def load_classification_registry_with_meta() -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """
    Load and validate the auditable persistent train classification registry.

    Raises RuntimeError if the registry file is missing, unreadable, corrupt,
    or fails structural validation — never silently returning an empty dict.
    """
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "data" / "train_classification_registry.json"
    if not path.exists():
        raise RuntimeError(f"Classification registry file is missing: {path}")

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Classification registry JSON is corrupt or unreadable: {exc}") from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("records"), dict):
        raise RuntimeError("Classification registry JSON must be an object containing a 'records' map.")

    version = str(payload.get("classification_version") or "").strip()
    generated_at = str(payload.get("generated_at") or "").strip()
    raw_records: dict[str, Any] = payload["records"]

    verified: dict[str, dict[str, Any]] = {}
    unverified_keys: list[str] = []
    invalid_entries: list[dict[str, Any]] = []
    conflict_resolved_count = 0

    for tn_raw, rec in raw_records.items():
        tn = str(tn_raw or "").strip()
        if not tn or not isinstance(rec, dict):
            invalid_entries.append({"train_number": tn_raw, "reason": "INVALID_RECORD_STRUCTURE"})
            continue
        v_status = str(rec.get("verification_status") or "").strip().upper()
        cat = rec.get("category")
        if v_status == "UNVERIFIED":
            unverified_keys.append(tn)
            continue
        if cat not in _CONFIG_BY_NAME:
            invalid_entries.append({"train_number": tn, "reason": "UNAPPROVED_CATEGORY", "category": cat})
            continue
        if v_status == "CONFLICT_RESOLVED":
            conflict_resolved_count += 1
        verified[tn] = rec

    meta = {
        "classification_version": version or "unknown",
        "generated_at": generated_at or None,
        "total_records": len(raw_records),
        "verified_count": len(verified),
        "unverified_count": len(unverified_keys),
        "invalid_count": len(invalid_entries),
        "conflict_resolved_count": conflict_resolved_count,
        "registry_ready": len(verified) > 0 and len(invalid_entries) == 0,
        "inconsistencies": invalid_entries[:25],
        "color_palette": dict(APPROVED_COLOR_PALETTE),
    }
    return verified, meta


@lru_cache(maxsize=1)
def load_classification_registry() -> dict[str, dict[str, Any]]:
    """
    Load the auditable persistent train classification registry generated by
    `scripts/build_classification_registry.py`. Only verified entries with a
    non-null approved category are returned.
    """
    records, _meta = load_classification_registry_with_meta()
    return records


def validate_registry_change_entry(
    existing_entry: dict[str, Any] | None,
    proposed_entry: dict[str, Any],
) -> tuple[bool, list[str]]:
    """
    Strict governance guard for adding or modifying a canonical registry record.

    Enforces:
    - Required audit fields (`train_number`, `service_identity`, `category`,
      `display_category`, `service_type`, `evidence_source`, `evidence_reference`,
      `verification_status`, `confidence`, `reason` on updates).
    - Approved 9-category list and exact display_category parity.
    - Blocks silent overwrites of existing VERIFIED records unless explicitly
      marked `CONFLICT_RESOLVED` with an effective date and modification reason.
    - Blocks promoting UNVERIFIED / PENDING_VERIFICATION entries with a guessed category.
    """
    errors: list[str] = []
    if not isinstance(proposed_entry, dict):
        return False, ["Proposed entry must be a dict."]

    tn = str(proposed_entry.get("train_number") or "").strip()
    if not re.fullmatch(r"\d{4,6}", tn):
        errors.append("train_number must be 4 to 6 digits preserving leading zeros.")

    v_status = str(proposed_entry.get("verification_status") or "").strip().upper()
    cat = proposed_entry.get("category")
    disp = proposed_entry.get("display_category")

    if v_status in ("UNVERIFIED", "PENDING_VERIFICATION"):
        if cat is not None:
            errors.append(f"{v_status} entries must not carry an assigned category.")
        return len(errors) == 0, errors

    if v_status not in ("VERIFIED", "CORROBORATED", "CONFLICT_RESOLVED"):
        errors.append(f"Invalid verification_status: {v_status!r}.")
    if cat not in _CONFIG_BY_NAME:
        errors.append(f"Unapproved category: {cat!r}.")
    if disp != cat:
        errors.append("display_category must equal category.")

    for req_field in ("service_identity", "service_type", "evidence_source", "evidence_reference", "confidence"):
        if not str(proposed_entry.get(req_field) or "").strip():
            errors.append(f"Missing required audit field: {req_field}.")

    if existing_entry is not None:
        existing_status = str(existing_entry.get("verification_status") or "").upper()
        existing_cat = existing_entry.get("category")
        if existing_status in ("VERIFIED", "CORROBORATED", "CONFLICT_RESOLVED") and existing_cat != cat:
            if v_status != "CONFLICT_RESOLVED":
                errors.append(
                    "Modifying an existing verified category requires verification_status='CONFLICT_RESOLVED'."
                )
            if not str(proposed_entry.get("reason") or "").strip():
                errors.append("Modifying an existing verified category requires an explicit 'reason'.")
            if not str(proposed_entry.get("effective_from") or "").strip():
                errors.append("Modifying an existing verified category requires 'effective_from' (YYYY-MM-DD).")

    return len(errors) == 0, errors


def classify_train(
    train_number: str | None = None,
    train_name: str | None = None,
    catalogue_type: str | None = None,
    curated_record: dict[str, Any] | None = None,
) -> HybridClassificationResult:
    """
    Centralized 4-priority hybrid train classification:
    1. Officially verified train-number record (HIGH confidence, active, no conflict, not discontinued).
    2. Canonical train-name matching (Jan Shatabdi before Shatabdi).
    3. Verified local catalogue metadata (when matching an approved premium category).
    4. Others fallback (#FF7043).
    Never uses Loko typeId or train-number ranges.
    """
    tn = str(train_number).strip() if train_number is not None else ""
    canonical = str(train_name).strip() if train_name is not None else ""
    index = _load_stage35_index()
    name_res = classify_train_by_name(canonical, tn or None)

    is_discontinued = tn in index["discontinued"] or (
        curated_record is not None
        and str(curated_record.get("service_status") or "").strip().upper() == "DISCONTINUED"
    )
    if is_discontinued:
        # Preserve specific category from canonical name if the service is actually
        # still represented with a valid named identity (stale DISCONTINUED flag protection).
        if name_res.category_name in _SPECIFIC_CLASSIFIED_SET:
            cfg = _CONFIG_BY_NAME[name_res.category_name]
            return HybridClassificationResult(
                category_id=cfg["category_id"],
                category_name=cfg["category_name"],
                category_color=cfg["category_color"],
                classification_method="NAME_BASED_WITH_STALE_DISCONTINUED",
                priority_level=2,
                canonical_train_name=canonical,
                matched_keyword=name_res.matched_keyword,
                train_number=tn or None,
                verification_grade="DISCONTINUED",
                has_conflict=True,
                conflict_reason=f"Marked DISCONTINUED in Stage 3.5 but carries active named identity ({name_res.category_name})",
            )
        cfg = _CONFIG_BY_NAME["Others"]
        return HybridClassificationResult(
            category_id=cfg["category_id"],
            category_name=cfg["category_name"],
            category_color=cfg["category_color"],
            classification_method="DISCONTINUED_FALLBACK",
            priority_level=4,
            canonical_train_name=canonical,
            matched_keyword=None,
            train_number=tn or None,
            verification_grade="DISCONTINUED",
            has_conflict=False,
            conflict_reason=None,
        )

    # Priority 1: Officially verified train-number record
    verified_rec = None
    if curated_record is not None:
        c_conf = str(curated_record.get("confidence") or "").strip().upper()
        c_stat = str(curated_record.get("service_status") or "").strip().upper()
        c_cat = str(curated_record.get("category") or "").strip()
        if c_conf == "HIGH" and c_stat == "ACTIVE" and c_cat in _PREMIUM_SET:
            verified_rec = curated_record
    elif tn and tn in index["high"] and tn not in index["conflicts"]:
        rec = index["high"][tn]
        rec_cat = str(rec.get("category") or "").strip()
        if rec_cat in _PREMIUM_SET or (
            rec.get("source") == "IR_TIMETABLE_VERIFIED_2026_12"
            and rec_cat in _CONFIG_BY_NAME
        ):
            verified_rec = rec

    conflict_reason: str | None = None
    has_conflict = name_res.has_conflict

    if tn and tn in index["conflicts"]:
        has_conflict = True
        conflict_reason = "Unresolved human-review conflict on train number"
    elif verified_rec is not None:
        rec_cat = str(verified_rec.get("category") or "").strip()
        # Legacy 7-category IR_TIMETABLE_VERIFIED_2026_12 entries stored Express/SF
        # trains as "Others" before Express and Superfast Express were split out.
        # Defer to Priority 2 name-based classification whenever the canonical name
        # identifies a more specific category (e.g., Humsafar Express, Garib Rath Express).
        if (
            verified_rec.get("source") == "IR_TIMETABLE_VERIFIED_2026_12"
            and rec_cat == "Others"
        ):
            override_name = str(verified_rec.get("train_name") or "").strip() or canonical
            override_name_res = classify_train_by_name(override_name, tn or None)
            if override_name_res.category_name in _SPECIFIC_CLASSIFIED_SET:
                rec_cat = override_name_res.category_name
                canonical = override_name
        if (
            verified_rec.get("source") != "IR_TIMETABLE_VERIFIED_2026_12"
            and name_res.category_name in _PREMIUM_SET
            and name_res.category_name != rec_cat
        ):
            has_conflict = True
            conflict_reason = (
                f"Verified record ({rec_cat}) conflicts with name ({name_res.category_name})"
            )
        else:
            cfg = _CONFIG_BY_NAME[rec_cat]
            use_name = (
                str(verified_rec.get("train_name") or "").strip() or canonical
                if verified_rec.get("source") == "IR_TIMETABLE_VERIFIED_2026_12"
                else (canonical or str(verified_rec.get("train_name") or "").strip())
            )
            return HybridClassificationResult(
                category_id=cfg["category_id"],
                category_name=cfg["category_name"],
                category_color=cfg["category_color"],
                classification_method="VERIFIED_NUMBER_RECORD",
                priority_level=1,
                canonical_train_name=use_name,
                matched_keyword=name_res.matched_keyword,
                train_number=tn or None,
                verification_grade="HIGH",
                has_conflict=has_conflict,
                conflict_reason=conflict_reason,
            )

    # Priority 2: Canonical train-name matching (also handles MEDIUM-confidence records)
    grade = "MEDIUM" if (tn and tn in index["medium"]) else None
    norm_name = normalize_train_name(canonical)
    norm_cat_type = normalize_train_name(catalogue_type)

    # Explicit SF abbreviation supported by reliable catalogue metadata -> Superfast Express
    if (
        name_res.category_name in {"Express", "Others"}
        and norm_name
        and _RE_SF_ABBR.search(norm_name)
        and norm_cat_type
        and ("superfast" in norm_cat_type or "super fast" in norm_cat_type or _RE_SF_ABBR.search(norm_cat_type))
    ):
        cfg = _CONFIG_BY_NAME["Superfast Express"]
        return HybridClassificationResult(
            category_id=cfg["category_id"],
            category_name=cfg["category_name"],
            category_color=cfg["category_color"],
            classification_method="NAME_AND_CATALOGUE_SF",
            priority_level=2,
            canonical_train_name=canonical,
            matched_keyword="sf",
            train_number=tn or None,
            verification_grade=grade,
            has_conflict=has_conflict,
            conflict_reason=conflict_reason,
        )

    if name_res.category_name in _SPECIFIC_CLASSIFIED_SET:
        cfg = _CONFIG_BY_NAME[name_res.category_name]
        if name_res.has_conflict and not conflict_reason:
            conflict_reason = f"Multiple keywords in name: {', '.join(name_res.conflicting_keywords)}"
        return HybridClassificationResult(
            category_id=cfg["category_id"],
            category_name=cfg["category_name"],
            category_color=cfg["category_color"],
            classification_method="NAME_BASED_EXACT",
            priority_level=2,
            canonical_train_name=canonical,
            matched_keyword=name_res.matched_keyword,
            train_number=tn or None,
            verification_grade=grade,
            has_conflict=has_conflict,
            conflict_reason=conflict_reason,
        )

    # Priority 3: Verified local catalogue type
    if catalogue_type:
        cat_res = classify_train_by_name(catalogue_type, tn or None)
        if cat_res.category_name in _SPECIFIC_CLASSIFIED_SET:
            cfg = _CONFIG_BY_NAME[cat_res.category_name]
            return HybridClassificationResult(
                category_id=cfg["category_id"],
                category_name=cfg["category_name"],
                category_color=cfg["category_color"],
                classification_method="CATALOGUE_VERIFIED",
                priority_level=3,
                canonical_train_name=canonical,
                matched_keyword=cat_res.matched_keyword,
                train_number=tn or None,
                verification_grade=grade,
                has_conflict=has_conflict,
                conflict_reason=conflict_reason,
            )

    # Priority 4: Others fallback
    cfg = _CONFIG_BY_NAME["Others"]
    return HybridClassificationResult(
        category_id=cfg["category_id"],
        category_name=cfg["category_name"],
        category_color=cfg["category_color"],
        classification_method="OTHERS_FALLBACK",
        priority_level=4,
        canonical_train_name=canonical,
        matched_keyword=None,
        train_number=tn or None,
        verification_grade=grade,
        has_conflict=has_conflict,
        conflict_reason=conflict_reason,
    )


def generate_name_classification_diagnostics(db: "Session") -> dict[str, Any]:
    """
    Diagnostic report across all TrainCatalogue rows comparing name-based
    classification against the legacy curated_train_classification table.
    """
    from sqlalchemy import select

    from app.models.curated_train_classification import CuratedTrainClassification
    from app.models.train_catalogue import TrainCatalogue
    from app.services.curated_classification_service import resolve_effective_category

    catalogue_rows = db.execute(
        select(TrainCatalogue).where(TrainCatalogue.is_active.is_(True)).order_by(TrainCatalogue.train_number.asc())
    ).scalars().all()
    curated_by_num = {
        r.train_number: resolve_effective_category(r.category, r.service_status, r.confidence)
        for r in db.execute(select(CuratedTrainClassification)).scalars().all()
    }

    by_cat: dict[str, int] = {cat: 0 for cat in APPROVED_CATEGORIES}
    missing_names = 0
    conflicting_matches: list[dict[str, Any]] = []
    diffs_from_curated: list[dict[str, Any]] = []

    for row in catalogue_rows:
        res = classify_train_by_name(row.train_name, row.train_number)
        by_cat[res.category_name] = by_cat.get(res.category_name, 0) + 1
        if res.name_missing:
            missing_names += 1
        if res.has_conflict:
            conflicting_matches.append(res.to_dict())
        old_cat = curated_by_num.get(row.train_number, "Others")
        if old_cat != res.category_name:
            diffs_from_curated.append(
                {
                    "train_number": row.train_number,
                    "train_name": row.train_name,
                    "old_curated_category": old_cat,
                    "new_name_based_category": res.category_name,
                    "matched_keyword": res.matched_keyword,
                }
            )

    return {
        "total_records_examined": len(catalogue_rows),
        "by_category": by_cat,
        "missing_name_count": missing_names,
        "conflicting_match_count": len(conflicting_matches),
        "conflicting_matches": conflicting_matches,
        "diff_from_curated_count": len(diffs_from_curated),
        "diffs_from_curated": diffs_from_curated,
    }
