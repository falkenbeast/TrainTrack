"""
Durable canonical service-identity, effective-dated train-number alias lookup,
classification/route change-history resolution, and bounded unresolved-record queue.

Design guarantees:
- Train numbers are treated as time-bounded assignments, never permanent identities.
- Supports single-step and multi-step successive renumberings (A -> B -> C)
  strictly within a single verified `service_identity`.
- Supports bidirectional lookup (old <-> new) and date-bounded historical queries.
- Strictly separates five event types:
    IDENTITY_CHANGE, NUMBER_CHANGE, CATEGORY_CHANGE, SERVICE_TYPE_CHANGE, ROUTE_CHANGE.
- Supports effective-dated classification history (e.g. Express -> Superfast Express,
  Duronto -> Express, Passenger -> MEMU) while preserving historical categories.
- Explicitly isolates reused train numbers belonging to unrelated services so
  historical journeys are never silently merged across distinct trains.
- Never inherits classification from UNVERIFIED, PENDING_VERIFICATION, conflicting,
  or ambiguous aliases — and never auto-changes category from Loko type_id alone.
- Tracks unknown/unresolved feed identifiers in a bounded, deduplicated, backoff-aware
  in-memory diagnostic queue without adding unverified records to the registry.
- Zero database dependency: backed by `backend/data/train_number_aliases.json`
  and ready to be backed by PostgreSQL `train_services` + `train_number_history`
  tables in a future approved migration.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import OrderedDict
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

ALIAS_PATH = Path(__file__).resolve().parents[2] / "data" / "train_number_aliases.json"
TRUSTED_STATUSES = frozenset({"VERIFIED", "CORROBORATED", "CONFLICT_RESOLVED"})

RECORD_STATUSES = (
    "VERIFIED",
    "VERIFIED_WITH_UPDATED_METADATA",
    "UNRESOLVED",
    "INVALID_IDENTIFIER",
    "AMBIGUOUS_IDENTITY",
    "NON_STANDARD_EXCLUDED",
    "PENDING_VERIFICATION",
)

CHANGE_EVENT_TYPES = (
    "IDENTITY_CHANGE",
    "NUMBER_CHANGE",
    "CATEGORY_CHANGE",
    "SERVICE_TYPE_CHANGE",
    "ROUTE_CHANGE",
)

_RE_TRAIN_NUMBER = re.compile(r"^\d{4,6}$")
_RE_NON_STANDARD_SHUTTLE = re.compile(r"^\d{1,2}-SPL\s+\d{1,3}$", re.IGNORECASE)

# Controlled backoff intervals (seconds) for rechecking unresolved identifiers
RECHECK_BACKOFF_SECONDS: tuple[int, ...] = (30, 120, 300, 900, 1800)
_MAX_QUEUE_SIZE = 500
_MAX_CHANGE_EVENTS = 200

# Live Map tracking eligibility constants
STALE_FEED_THRESHOLD_SECONDS = 2 * 60 * 60  # 2 hours
MAX_ACTIVE_MULTI_DAY_AGE_DAYS = 3

TRACKING_ELIGIBILITY_STATES = (
    "ACTIVE_LIVE",
    "STATIONARY_ACTIVE",
    "INACTIVE_NON_LIVE",
    "HISTORICAL_OR_COMPLETED",
    "INVALID_COORDS",
)

_ACTIVE_JOURNEY_STATUSES = frozenset(
    {"RUNNING", "IN_TRANSIT", "DELAYED", "AT_STATION", "HALTED", "ON_TIME", "LIVE", "EN_ROUTE"}
)
_INACTIVE_JOURNEY_STATUSES = frozenset(
    {"COMPLETED", "CANCELLED", "HISTORICAL", "PAST", "FUTURE", "INACTIVE", "NOT_RUNNING", "YET_TO_START", "TERMINATED", "DIVERTED_CANCELLED"}
)


def _parse_iso_epoch(ts: Any) -> float | None:
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)):
        val = float(ts)
        # Convert millisecond epochs to seconds
        return val / 1000.0 if val > 1e12 else val
    s = str(ts).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _parse_optional_bool(val: Any) -> bool | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if val in (1, "1", "true", "True"):
        return True
    if val in (0, "0", "false", "False"):
        return False
    return None


def evaluate_live_tracking_eligibility(
    observation: dict[str, Any] | None,
    *,
    now_epoch: float | None = None,
    today_ist: date | None = None,
    stale_threshold_seconds: int = STALE_FEED_THRESHOLD_SECONDS,
) -> dict[str, Any]:
    """
    Determine whether an observation is currently eligible for Live Map tracking
    and active classification verification.

    Rules (NEVER uses `speed > 0` or `is_live === True` alone):
    - Historical / completed / cancelled / future / >3-day-old journeys are excluded
      from active verification (`HISTORICAL_OR_COMPLETED`).
    - Explicitly stale observations or timestamps older than `stale_threshold_seconds`
      are excluded (`INACTIVE_NON_LIVE` / `STALE_FEED_OBSERVATION`).
    - Stationary active trains (`speed == 0`) or trains awaiting GPS (`is_live=False`
      with `departed=True` and fresh observation) REMAIN ELIGIBLE (`STATIONARY_ACTIVE`).
    - Records with `is_live=False` AND `departed=False` AND no active journey status
      (neither departed nor live-tracked) are excluded as `INACTIVE_NON_LIVE`.
    - Records lacking provider operational flags on a fresh feed fail-safe as `ACTIVE_LIVE`
      so running trains are never silently dropped.
    """
    if not isinstance(observation, dict):
        return {
            "state": "ACTIVE_LIVE",
            "is_eligible_for_live_map": True,
            "requires_active_verification": True,
            "is_stationary_active": False,
            "reason": "NO_OPERATIONAL_FLAGS_FAIL_SAFE_ACTIVE",
        }

    # 1. Explicit data mode / journey status / lifecycle check
    data_mode = str(observation.get("data_mode") or "").strip().upper()
    if data_mode in ("HISTORICAL", "FUTURE"):
        return {
            "state": "HISTORICAL_OR_COMPLETED",
            "is_eligible_for_live_map": False,
            "requires_active_verification": False,
            "is_stationary_active": False,
            "reason": f"DATA_MODE_{data_mode}",
        }

    for status_key in ("journey_status", "operational_status", "lifecycle_state", "status"):
        st = str(observation.get(status_key) or "").strip().upper()
        if st in _INACTIVE_JOURNEY_STATUSES:
            return {
                "state": "HISTORICAL_OR_COMPLETED",
                "is_eligible_for_live_map": False,
                "requires_active_verification": False,
                "is_stationary_active": False,
                "reason": f"STATUS_{st}",
            }
        if st in _ACTIVE_JOURNEY_STATUSES:
            active_status = st
            break
    else:
        active_status = None

    # 2. Journey date recency check (multi-day overnight trains <= 3 days stay active)
    jd_raw = str(observation.get("journey_date") or observation.get("journeyDate") or "").strip()
    if jd_raw and today_ist is not None:
        try:
            jd = date.fromisoformat(jd_raw[:10])
            age_days = (today_ist - jd).days
            if age_days > MAX_ACTIVE_MULTI_DAY_AGE_DAYS:
                return {
                    "state": "HISTORICAL_OR_COMPLETED",
                    "is_eligible_for_live_map": False,
                    "requires_active_verification": False,
                    "is_stationary_active": False,
                    "reason": f"HISTORICAL_JOURNEY_DATE_AGE_{age_days}D",
                }
        except ValueError:
            pass

    # 3. Feed / observation freshness check
    is_stale_flag = _parse_optional_bool(observation.get("is_stale"))
    freshness = str(observation.get("freshness_status") or "").strip().upper()
    if is_stale_flag is True or freshness == "STALE":
        return {
            "state": "INACTIVE_NON_LIVE",
            "is_eligible_for_live_map": False,
            "requires_active_verification": False,
            "is_stationary_active": False,
            "reason": "EXPLICIT_STALE_FLAG",
        }

    obs_ts = _parse_iso_epoch(
        observation.get("observation_timestamp")
        or observation.get("observationTimestamp")
        or observation.get("feed_timestamp")
        or observation.get("feedTimestamp")
    )
    if obs_ts is not None and now_epoch is not None:
        age_s = now_epoch - obs_ts
        if age_s > stale_threshold_seconds:
            return {
                "state": "INACTIVE_NON_LIVE",
                "is_eligible_for_live_map": False,
                "requires_active_verification": False,
                "is_stationary_active": False,
                "reason": "STALE_FEED_OBSERVATION",
            }

    # 4. Operational flags (never rely on speed > 0 or is_live === True alone)
    is_live = _parse_optional_bool(
        observation.get("is_live") if "is_live" in observation else observation.get("isLive")
    )
    departed = _parse_optional_bool(observation.get("departed"))
    raw_speed = observation.get("speed")
    try:
        speed = float(raw_speed) if raw_speed is not None and raw_speed != "" else None
    except (TypeError, ValueError):
        speed = None
    is_stopped = speed is None or speed <= 0

    if active_status is not None:
        return {
            "state": "STATIONARY_ACTIVE" if is_stopped else "ACTIVE_LIVE",
            "is_eligible_for_live_map": True,
            "requires_active_verification": True,
            "is_stationary_active": is_stopped,
            "reason": f"ACTIVE_STATUS_{active_status}",
        }

    if is_live is True:
        return {
            "state": "STATIONARY_ACTIVE" if is_stopped else "ACTIVE_LIVE",
            "is_eligible_for_live_map": True,
            "requires_active_verification": True,
            "is_stationary_active": is_stopped,
            "reason": "STATIONARY_LIVE_AT_HALT" if is_stopped else "LIVE_MOVING",
        }

    if is_live is False and departed is True:
        return {
            "state": "STATIONARY_ACTIVE",
            "is_eligible_for_live_map": True,
            "requires_active_verification": True,
            "is_stationary_active": True,
            "reason": "DEPARTED_AWAITING_GPS_UPDATE",
        }

    if is_live is False and departed is False:
        return {
            "state": "INACTIVE_NON_LIVE",
            "is_eligible_for_live_map": False,
            "requires_active_verification": False,
            "is_stationary_active": False,
            "reason": "NOT_LIVE_AND_NOT_DEPARTED",
        }

    # Fail-safe: unknown flags on a fresh record stay eligible so running trains aren't dropped
    return {
        "state": "STATIONARY_ACTIVE" if (is_stopped and departed is True) else "ACTIVE_LIVE",
        "is_eligible_for_live_map": True,
        "requires_active_verification": True,
        "is_stationary_active": is_stopped and departed is not None,
        "reason": "FRESH_RECORD_FAIL_SAFE_ACTIVE",
    }


def is_non_standard_shuttle(raw_train_number: str, observation: dict[str, Any] | None = None) -> bool:
    """Explicit, evidence-backed Matheran Hill Railway narrow-gauge shuttle rule."""
    trimmed = str(raw_train_number or "").strip()
    if not _RE_NON_STANDARD_SHUTTLE.match(trimmed):
        return False
    obs = observation or {}
    cur = str(obs.get("current_station") or obs.get("currentStation") or "").strip().upper()
    nxt = str(obs.get("next_station") or obs.get("nextStation") or "").strip().upper()
    raw_type_id = obs.get("type_id") if "type_id" in obs else obs.get("typeId")
    try:
        type_id = int(raw_type_id) if raw_type_id is not None and raw_type_id != "" else None
    except (TypeError, ValueError):
        type_id = None
    is_matheran_corridor = (cur == "ANLG" and nxt == "MAE") or (cur == "MAE" and nxt == "ANLG")
    return type_id == 9 or is_matheran_corridor


@lru_cache(maxsize=1)
def load_alias_ledger() -> dict[str, Any]:
    if not ALIAS_PATH.exists():
        return {"schema_version": "1.0", "services": []}
    return json.loads(ALIAS_PATH.read_text(encoding="utf-8"))


def _date_in_range(target: date | None, eff_from: str | None, eff_to: str | None) -> bool:
    if target is None:
        return True
    if eff_from and target < date.fromisoformat(eff_from):
        return False
    if eff_to and target > date.fromisoformat(eff_to):
        return False
    return True


def _parse_date(as_of_date: date | str | None) -> date | None:
    if isinstance(as_of_date, date):
        return as_of_date
    if isinstance(as_of_date, str) and as_of_date.strip():
        return date.fromisoformat(as_of_date.strip())
    return None


def _resolve_classification_history(
    svc: dict[str, Any],
    target_date: date | None,
) -> dict[str, Any]:
    """
    Resolve effective-dated category & service_type history for a service.

    Guarantees:
    - Never promotes UNVERIFIED or PENDING_VERIFICATION entries; retains the
      latest verified classification and surfaces pending updates separately.
    - Detects overlapping conflicting verified entries on target_date.
    - Emits explicit CATEGORY_CHANGE / SERVICE_TYPE_CHANGE events when
      successive verified entries differ.
    """
    history = svc.get("classification_history") or []
    if not isinstance(history, list) or len(history) == 0:
        return {
            "category": svc.get("category"),
            "service_type": svc.get("service_type"),
            "has_classification_history": False,
            "classification_history": [],
            "pending_updates": [],
            "detected_changes": [],
            "is_classification_ambiguous": False,
            "ambiguity_reason": None,
        }

    verified_entries: list[dict[str, Any]] = []
    pending_updates: list[dict[str, Any]] = []
    for item in history:
        if not isinstance(item, dict):
            continue
        v_status = str(item.get("verification_status") or "UNVERIFIED").upper()
        if v_status in TRUSTED_STATUSES and item.get("category"):
            verified_entries.append(item)
        else:
            pending_updates.append(
                {
                    "event_type": item.get("change_type") or "CATEGORY_CHANGE",
                    "proposed_category": item.get("category"),
                    "proposed_service_type": item.get("service_type"),
                    "effective_from": item.get("effective_from"),
                    "verification_status": v_status,
                    "evidence_source": item.get("evidence_source"),
                    "reason": item.get("reason") or "Awaiting independent verification",
                }
            )

    def _sort_key(e: dict[str, Any]) -> str:
        return str(e.get("effective_from") or "0000-00-00")

    verified_entries.sort(key=_sort_key)

    # Emit distinct CATEGORY_CHANGE / SERVICE_TYPE_CHANGE events between consecutive entries
    detected_changes: list[dict[str, Any]] = []
    for i in range(1, len(verified_entries)):
        prev_e = verified_entries[i - 1]
        cur_e = verified_entries[i]
        if prev_e.get("category") != cur_e.get("category"):
            detected_changes.append(
                {
                    "event_type": "CATEGORY_CHANGE",
                    "service_identity": svc.get("service_identity"),
                    "from_category": prev_e.get("category"),
                    "to_category": cur_e.get("category"),
                    "effective_from": cur_e.get("effective_from"),
                    "evidence_source": cur_e.get("evidence_source"),
                    "verification_status": str(cur_e.get("verification_status") or "VERIFIED").upper(),
                    "reason": cur_e.get("reason"),
                }
            )
        if prev_e.get("service_type") != cur_e.get("service_type"):
            detected_changes.append(
                {
                    "event_type": "SERVICE_TYPE_CHANGE",
                    "service_identity": svc.get("service_identity"),
                    "from_service_type": prev_e.get("service_type"),
                    "to_service_type": cur_e.get("service_type"),
                    "effective_from": cur_e.get("effective_from"),
                    "evidence_source": cur_e.get("evidence_source"),
                    "verification_status": str(cur_e.get("verification_status") or "VERIFIED").upper(),
                    "reason": cur_e.get("reason"),
                }
            )

    is_ambiguous = False
    ambiguity_reason: str | None = None
    chosen: dict[str, Any] | None = None

    if target_date is not None:
        active = [
            e for e in verified_entries
            if _date_in_range(target_date, e.get("effective_from"), e.get("effective_to"))
        ]
        if len(active) == 1:
            chosen = active[0]
        elif len(active) > 1:
            distinct_cats = {
                (e.get("category"), e.get("service_type")) for e in active
            }
            if len(distinct_cats) > 1:
                is_ambiguous = True
                ambiguity_reason = "OVERLAPPING_CONFLICTING_CLASSIFICATION_HISTORY"
            chosen = active[-1]
        elif verified_entries:
            # Date precedes or falls outside recorded history; do not fabricate
            chosen = None
    else:
        current_entries = [e for e in verified_entries if e.get("status") == "CURRENT"]
        if len(current_entries) == 1:
            chosen = current_entries[0]
        elif len(current_entries) > 1:
            distinct_cats = {(e.get("category"), e.get("service_type")) for e in current_entries}
            if len(distinct_cats) > 1:
                is_ambiguous = True
                ambiguity_reason = "MULTIPLE_CONFLICTING_CURRENT_CLASSIFICATIONS"
            chosen = current_entries[-1]
        elif verified_entries:
            chosen = verified_entries[-1]

    return {
        "category": chosen.get("category") if (chosen and not is_ambiguous) else (svc.get("category") if not is_ambiguous and not verified_entries else None),
        "service_type": chosen.get("service_type") if (chosen and not is_ambiguous) else (svc.get("service_type") if not is_ambiguous and not verified_entries else None),
        "has_classification_history": True,
        "classification_history": [
            {
                "category": e.get("category"),
                "service_type": e.get("service_type"),
                "effective_from": e.get("effective_from"),
                "effective_to": e.get("effective_to"),
                "status": e.get("status"),
                "change_type": e.get("change_type") or "CATEGORY_CHANGE",
                "evidence_source": e.get("evidence_source"),
                "evidence_reference": e.get("evidence_reference"),
                "verification_status": str(e.get("verification_status") or "UNVERIFIED").upper(),
                "confidence": e.get("confidence"),
                "reason": e.get("reason"),
            }
            for e in verified_entries
        ],
        "pending_updates": pending_updates,
        "detected_changes": detected_changes,
        "is_classification_ambiguous": is_ambiguous,
        "ambiguity_reason": ambiguity_reason,
    }


def _resolve_route_history(svc: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    raw = svc.get("route_history") or []
    if not isinstance(raw, list) or not raw:
        return [], []
    cleaned = [dict(r) for r in raw if isinstance(r, dict)]
    events: list[dict[str, Any]] = []
    for i in range(1, len(cleaned)):
        prev_r, cur_r = cleaned[i - 1], cleaned[i]
        if (prev_r.get("origin"), prev_r.get("destination")) != (cur_r.get("origin"), cur_r.get("destination")):
            events.append(
                {
                    "event_type": "ROUTE_CHANGE",
                    "service_identity": svc.get("service_identity"),
                    "from_origin": prev_r.get("origin"),
                    "from_destination": prev_r.get("destination"),
                    "to_origin": cur_r.get("origin"),
                    "to_destination": cur_r.get("destination"),
                    "effective_from": cur_r.get("effective_from"),
                    "verification_status": str(cur_r.get("verification_status") or "UNVERIFIED").upper(),
                }
            )
    return cleaned, events


def resolve_service_identity(
    train_number: str,
    as_of_date: date | str | None = None,
    *,
    ledger_override: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """
    Resolve a train number (with optional `as_of_date`) to its canonical
    `service_identity`, current number, historical numbers, classification history,
    route history, detected change events, reuse warnings, and whether
    classification inheritance is safely allowed.

    Returns None when the train number has no recorded alias/renumbering/history.
    """
    tn = str(train_number or "").strip()
    if not tn:
        return None
    target_date = _parse_date(as_of_date)

    ledger = ledger_override if ledger_override is not None else load_alias_ledger()
    matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for svc in ledger.get("services", []):
        for assign in svc.get("assignments", []):
            if str(assign.get("train_number") or "").strip() == tn:
                matches.append((svc, assign))

    if not matches:
        return None

    distinct_services = sorted({svc["service_identity"] for svc, _ in matches})
    reused_collision = len(distinct_services) > 1

    # Select assignment matching target_date strictly when provided
    date_matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
    if target_date is not None:
        date_matches = [
            (svc, assign)
            for svc, assign in matches
            if _date_in_range(target_date, assign.get("effective_from"), assign.get("effective_to"))
        ]

    is_ambiguous = False
    ambiguity_reason: str | None = None
    chosen_svc: dict[str, Any] | None = None
    chosen_assign: dict[str, Any] | None = None

    if target_date is not None:
        if len(date_matches) == 1:
            chosen_svc, chosen_assign = date_matches[0]
        elif len(date_matches) > 1:
            distinct_on_date = {s["service_identity"] for s, _ in date_matches}
            is_ambiguous = len(distinct_on_date) > 1
            if is_ambiguous:
                ambiguity_reason = "OVERLAPPING_SERVICES_FOR_TRAIN_NUMBER_ON_DATE"
            chosen_svc, chosen_assign = date_matches[0]
        else:
            chosen_svc, chosen_assign = matches[0]
            is_ambiguous = reused_collision
            if is_ambiguous:
                ambiguity_reason = "NO_ACTIVE_ASSIGNMENT_ON_DATE_FOR_REUSED_NUMBER"
    else:
        current_matches = [(s, a) for s, a in matches if a.get("status") == "CURRENT"]
        if len(current_matches) == 1:
            chosen_svc, chosen_assign = current_matches[0]
        elif len(current_matches) > 1:
            is_ambiguous = len({s["service_identity"] for s, _ in current_matches}) > 1
            if is_ambiguous:
                ambiguity_reason = "MULTIPLE_CURRENT_SERVICES_FOR_TRAIN_NUMBER"
            chosen_svc, chosen_assign = current_matches[0]
        else:
            is_ambiguous = reused_collision
            if is_ambiguous:
                ambiguity_reason = "REUSED_NUMBER_WITHOUT_SINGLE_CURRENT_SERVICE"
            chosen_svc, chosen_assign = matches[0]

    # Resolve effective-dated classification & route history separately from numbering
    cls_hist = _resolve_classification_history(chosen_svc, target_date)
    route_history, route_events = _resolve_route_history(chosen_svc)
    if cls_hist["is_classification_ambiguous"]:
        is_ambiguous = True
        ambiguity_reason = ambiguity_reason or cls_hist["ambiguity_reason"]

    v_status = str(chosen_assign.get("verification_status") or "UNVERIFIED").upper()
    is_date_active = (
        True
        if target_date is None
        else _date_in_range(target_date, chosen_assign.get("effective_from"), chosen_assign.get("effective_to"))
    )
    allow_inheritance = (
        v_status in TRUSTED_STATUSES
        and not is_ambiguous
        and (is_date_active if target_date is not None else chosen_assign.get("status") in ("CURRENT", "SUPERSEDED"))
        and bool(cls_hist["category"])
    )

    assignments = chosen_svc.get("assignments", [])
    current_assign = next((a for a in assignments if a.get("status") == "CURRENT"), chosen_assign)
    historical_numbers = [
        {
            "train_number": a["train_number"],
            "effective_from": a.get("effective_from"),
            "effective_to": a.get("effective_to"),
            "status": a.get("status"),
            "verification_status": str(a.get("verification_status") or "UNVERIFIED").upper(),
        }
        for a in assignments
        if a["train_number"] != current_assign["train_number"]
    ]

    detected_changes: list[dict[str, Any]] = []
    if tn != current_assign["train_number"]:
        detected_changes.append(
            {
                "event_type": "NUMBER_CHANGE",
                "service_identity": chosen_svc["service_identity"],
                "from_train_number": tn,
                "to_train_number": current_assign["train_number"],
                "effective_from": current_assign.get("effective_from"),
                "verification_status": str(current_assign.get("verification_status") or "VERIFIED").upper(),
            }
        )
    elif historical_numbers:
        last_hist = historical_numbers[-1]
        detected_changes.append(
            {
                "event_type": "NUMBER_CHANGE",
                "service_identity": chosen_svc["service_identity"],
                "from_train_number": last_hist["train_number"],
                "to_train_number": current_assign["train_number"],
                "effective_from": current_assign.get("effective_from"),
                "verification_status": str(current_assign.get("verification_status") or "VERIFIED").upper(),
            }
        )
    detected_changes.extend(cls_hist["detected_changes"])
    detected_changes.extend(route_events)

    return {
        "service_identity": chosen_svc["service_identity"],
        "canonical_name": chosen_svc["canonical_name"],
        "category": cls_hist["category"] if allow_inheritance else None,
        "service_type": cls_hist["service_type"] if allow_inheritance else None,
        "matched_train_number": tn,
        "matched_status": chosen_assign.get("status"),
        "matched_effective_from": chosen_assign.get("effective_from"),
        "matched_effective_to": chosen_assign.get("effective_to"),
        "is_active_on_date": is_date_active,
        "current_train_number": current_assign["train_number"],
        "is_historical_alias": tn != current_assign["train_number"],
        "historical_numbers": historical_numbers,
        "has_classification_history": cls_hist["has_classification_history"],
        "classification_history": cls_hist["classification_history"],
        "route_history": route_history,
        "detected_changes": detected_changes,
        "pending_updates": cls_hist["pending_updates"],
        "reused_number_collision": reused_collision,
        "is_ambiguous": is_ambiguous,
        "ambiguity_reason": ambiguity_reason,
        "allow_classification_inheritance": allow_inheritance,
        "other_service_identities_for_number": [
            sid for sid in distinct_services if sid != chosen_svc["service_identity"]
        ],
        "evidence_source": chosen_assign.get("evidence_source"),
        "evidence_reference": chosen_assign.get("evidence_reference"),
        "verification_status": v_status,
        "confidence": chosen_assign.get("confidence"),
    }


def resolve_classification_via_verified_alias(
    train_number: str,
    as_of_date: date | str | None = None,
    *,
    ledger_override: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """
    Return inherited classification metadata strictly when a verified,
    unambiguous alias exists for the train number (and effective date).
    Never inherits across UNVERIFIED, PENDING_VERIFICATION, or conflicting aliases.
    """
    ident = resolve_service_identity(
        train_number,
        as_of_date=as_of_date,
        ledger_override=ledger_override,
    )
    if not ident or not ident.get("allow_classification_inheritance"):
        return None
    if not ident.get("category"):
        return None
    return ident


def get_alias_index_by_train_number(
    *,
    ledger_override: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Build a fast lookup map of train_number -> resolved identity metadata
    for enriching category-map responses without repeated scans.
    """
    ledger = ledger_override if ledger_override is not None else load_alias_ledger()
    all_tns: set[str] = set()
    for svc in ledger.get("services", []):
        for assign in svc.get("assignments", []):
            tn = str(assign.get("train_number") or "").strip()
            if tn:
                all_tns.add(tn)
    out: dict[str, dict[str, Any]] = {}
    for tn in all_tns:
        ident = resolve_service_identity(tn, ledger_override=ledger)
        if ident is not None:
            out[tn] = ident
    return out


class ClassificationResilienceTracker:
    """
    Thread-safe, bounded in-memory unresolved-record queue & change-event log.

    Zero DB writes, zero sensitive data, deduplicated by `(train_number, journey_date)`
    with stepped retry backoff so unknown feed entries never spam rechecks.
    """

    def __init__(self, max_queue_size: int = _MAX_QUEUE_SIZE, max_events: int = _MAX_CHANGE_EVENTS) -> None:
        self._lock = threading.Lock()
        self._max_queue_size = max_queue_size
        self._max_events = max_events
        self._queue: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._change_events: list[dict[str, Any]] = []
        self._last_refresh_at: str | None = None
        self._last_batch_summary: dict[str, Any] = {}

    def _utcnow_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def record_unresolved(
        self,
        *,
        train_number: str,
        verification_status: str,
        reason: str,
        observation: dict[str, Any] | None = None,
        candidate_identities: list[dict[str, Any]] | None = None,
        candidate_categories: list[str] | None = None,
    ) -> dict[str, Any]:
        obs = observation or {}
        now_mono = time.monotonic()
        now_iso = self._utcnow_iso()
        jd = str(obs.get("journey_date") or obs.get("journeyDate") or "").strip() or "active"
        key = f"{train_number}:{jd}"

        with self._lock:
            existing = self._queue.get(key)
            if existing is not None:
                attempts = int(existing.get("recheck_attempts", 0)) + 1
                backoff_idx = min(attempts - 1, len(RECHECK_BACKOFF_SECONDS) - 1)
                existing["last_seen_at"] = now_iso
                existing["observation_count"] = int(existing.get("observation_count", 1)) + 1
                existing["recheck_attempts"] = attempts
                existing["next_recheck_after_epoch"] = now_mono + RECHECK_BACKOFF_SECONDS[backoff_idx]
                existing["next_recheck_delay_s"] = RECHECK_BACKOFF_SECONDS[backoff_idx]
                existing["verification_status"] = verification_status
                existing["reason"] = reason
                # Refresh latest telemetry if present
                for field, aliases in (
                    ("train_name", ("train_name", "trainName")),
                    ("type_id", ("type_id", "typeId")),
                    ("source_station", ("source_station", "source_station_name", "sourceStationName")),
                    ("destination_station", ("destination_station", "destination_station_name", "destinationStationName")),
                    ("current_station", ("current_station", "currentStation")),
                    ("next_station", ("next_station", "nextStation")),
                    ("latitude", ("latitude",)),
                    ("longitude", ("longitude",)),
                    ("feed_timestamp", ("feed_timestamp", "feedTimestamp")),
                ):
                    for a in aliases:
                        if obs.get(a) not in (None, ""):
                            existing[field] = obs[a]
                            break
                if candidate_identities is not None:
                    existing["candidate_identities"] = candidate_identities
                if candidate_categories is not None:
                    existing["candidate_categories"] = candidate_categories
                self._queue.move_to_end(key)
                return {k: v for k, v in existing.items() if k != "next_recheck_after_epoch"}

            backoff_s = RECHECK_BACKOFF_SECONDS[0]
            record = {
                "train_number": train_number,
                "journey_date": jd if jd != "active" else None,
                "train_name": obs.get("train_name") or obs.get("trainName") or None,
                "type_id": obs.get("type_id") if "type_id" in obs else obs.get("typeId"),
                "source_station": obs.get("source_station") or obs.get("source_station_name") or obs.get("sourceStationName") or None,
                "destination_station": obs.get("destination_station") or obs.get("destination_station_name") or obs.get("destinationStationName") or None,
                "current_station": obs.get("current_station") or obs.get("currentStation") or None,
                "next_station": obs.get("next_station") or obs.get("nextStation") or None,
                "latitude": obs.get("latitude"),
                "longitude": obs.get("longitude"),
                "feed_timestamp": obs.get("feed_timestamp") or obs.get("feedTimestamp") or None,
                "first_seen_at": now_iso,
                "last_seen_at": now_iso,
                "observation_count": 1,
                "recheck_attempts": 1,
                "next_recheck_delay_s": backoff_s,
                "next_recheck_after_epoch": now_mono + backoff_s,
                "candidate_identities": candidate_identities or [],
                "candidate_categories": candidate_categories or [],
                "verification_status": verification_status,
                "reason": reason,
            }
            self._queue[key] = record
            while len(self._queue) > self._max_queue_size:
                self._queue.popitem(last=False)
            return {k: v for k, v in record.items() if k != "next_recheck_after_epoch"}

    def clear_resolved(self, train_number: str) -> int:
        prefix = f"{train_number}:"
        with self._lock:
            to_del = [k for k in self._queue if k.startswith(prefix)]
            for k in to_del:
                del self._queue[k]
            return len(to_del)

    def record_change_event(self, event: dict[str, Any]) -> None:
        with self._lock:
            entry = {"recorded_at": self._utcnow_iso(), **event}
            # Deduplicate identical recent event
            sig = (
                entry.get("event_type"),
                entry.get("train_number"),
                entry.get("service_identity"),
                entry.get("from_category"),
                entry.get("to_category"),
                entry.get("observed_type_id"),
            )
            if not any(
                (
                    e.get("event_type"),
                    e.get("train_number"),
                    e.get("service_identity"),
                    e.get("from_category"),
                    e.get("to_category"),
                    e.get("observed_type_id"),
                )
                == sig
                for e in self._change_events[-50:]
            ):
                self._change_events.append(entry)
                if len(self._change_events) > self._max_events:
                    self._change_events = self._change_events[-self._max_events:]

    def update_batch_summary(self, summary: dict[str, Any]) -> None:
        with self._lock:
            self._last_refresh_at = self._utcnow_iso()
            self._last_batch_summary = dict(summary)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            items = [
                {k: v for k, v in r.items() if k != "next_recheck_after_epoch"}
                for r in self._queue.values()
            ]
            by_status: dict[str, int] = {}
            for r in items:
                st = r.get("verification_status") or "UNRESOLVED"
                by_status[st] = by_status.get(st, 0) + 1
            return {
                "last_refresh_at": self._last_refresh_at,
                "last_batch_summary": dict(self._last_batch_summary),
                "unresolved_queue_count": len(items),
                "unresolved_by_status": by_status,
                "unresolved_records": items[-100:],
                "detected_changes_count": len(self._change_events),
                "detected_changes": list(self._change_events[-50:]),
            }

    def reset(self) -> None:
        with self._lock:
            self._queue.clear()
            self._change_events.clear()
            self._last_refresh_at = None
            self._last_batch_summary = {}


_global_resilience_tracker = ClassificationResilienceTracker()


def get_resilience_tracker() -> ClassificationResilienceTracker:
    return _global_resilience_tracker


def detect_metadata_change_without_reclassifying(
    train_number: str,
    verified_entry: dict[str, Any],
    observation: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """
    Detect when live-feed metadata disagrees with or updates a verified record.

    CRITICAL SAFETY RULE:
    - Never auto-changes a verified category solely because Loko supplies a
      different `type_id` or slightly altered name.
    - Returns a non-destructive diagnostic event so the verified classification
      stays active while flagging the update for authoritative verification.
    """
    if not observation:
        return None
    obs_name = str(observation.get("train_name") or observation.get("trainName") or "").strip()
    reg_name = str(verified_entry.get("train_name") or "").strip()
    obs_origin = str(observation.get("source_station") or observation.get("source_station_name") or "").strip()
    reg_origin = str(verified_entry.get("source_station_name") or "").strip()
    obs_dest = str(observation.get("destination_station") or observation.get("destination_station_name") or "").strip()
    reg_dest = str(verified_entry.get("destination_station_name") or "").strip()
    obs_type_id = observation.get("type_id") if "type_id" in observation else observation.get("typeId")

    reasons: list[str] = []
    event_type = "IDENTITY_CHANGE"
    if obs_name and reg_name and obs_name.lower() != reg_name.lower():
        reasons.append("TRAIN_NAME_CHANGED")
    if (obs_origin and reg_origin and obs_origin.lower() != reg_origin.lower()) or (
        obs_dest and reg_dest and obs_dest.lower() != reg_dest.lower()
    ):
        reasons.append("ROUTE_ENDPOINTS_CHANGED")
        event_type = "ROUTE_CHANGE"
    if obs_type_id is not None and obs_type_id != "" and str(observation.get("expected_type_id") or "") not in ("", str(obs_type_id)):
        reasons.append("FEED_TYPE_ID_CHANGED_NEEDS_CORROBORATION")
        event_type = "CATEGORY_CHANGE"

    if not reasons:
        return None
    return {
        "event_type": event_type,
        "train_number": train_number,
        "service_identity": verified_entry.get("service_identity") or train_number,
        "current_verified_category": verified_entry.get("category"),
        "observed_type_id": obs_type_id,
        "observed_train_name": obs_name or None,
        "reasons": reasons,
        "auto_reclassified": False,
        "verification_status": "PENDING_VERIFICATION",
    }
