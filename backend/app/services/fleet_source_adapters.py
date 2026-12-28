"""
Request Governance & Source Adapter architecture for Stage 22.2.

Strictly enforces authorization, credential presence, public display/storage
permissions, rate-limit quotas, and per-train due timestamps before any
external source request can be attempted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from app.config import settings
from app.models.live_map import FleetIngestionState, TrainCohortRegistry


@dataclass(frozen=True)
class GovernanceDecision:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class NormalizedFleetObservation:
    train_number: str
    journey_date: date
    latitude: float
    longitude: float
    feed_timestamp: datetime | None
    observation_timestamp: datetime | None
    ingested_at: datetime
    source_identifier: str
    calculation_method: str
    confidence_score: float | None
    is_estimated: bool
    last_known_station_code: str | None = None
    last_known_station_name: str | None = None


class BaseFleetSourceAdapter:
    source_identifier: str = "BASE"
    supported_methods: frozenset[str] = frozenset()

    def authorization_status(self) -> dict[str, Any]:
        raise NotImplementedError

    def fetch_train_observation(
        self,
        train_number: str,
        *,
        now_utc: datetime | None = None,
    ) -> NormalizedFleetObservation | None:
        raise NotImplementedError


class AuthorizedLokoAdapter(BaseFleetSourceAdapter):
    source_identifier = "LOKO_API"
    supported_methods = frozenset({"BULK_LIVE_MAP", "INDIVIDUAL_ENQUIRY"})

    def authorization_status(self) -> dict[str, Any]:
        return {
            "source_identifier": self.source_identifier,
            "authorized": bool(settings.LOKO_SERVER_AUTHORIZED),
            "credentials_configured": bool((settings.LOKO_API_KEY or "").strip()),
            "public_display_permitted": bool(settings.LOKO_PUBLIC_DISPLAY_PERMITTED),
            "storage_permitted": bool(settings.LOKO_STORAGE_PERMITTED),
            "supported_methods": sorted(self.supported_methods),
        }

    def fetch_train_observation(
        self,
        train_number: str,
        *,
        now_utc: datetime | None = None,
    ) -> NormalizedFleetObservation | None:
        raise PermissionError(
            "Loko API requests are blocked until explicit server authorization and key are configured."
        )


class AuthorizedBengawalkAdapter(BaseFleetSourceAdapter):
    source_identifier = "BENGAWALK_GTFS_RT"
    supported_methods = frozenset({"GTFS_RT_FEED"})

    def authorization_status(self) -> dict[str, Any]:
        return {
            "source_identifier": self.source_identifier,
            "authorized": bool(settings.BENGAWALK_AUTHORIZED),
            "credentials_configured": True,
            "public_display_permitted": bool(settings.BENGAWALK_PUBLIC_DISPLAY_PERMITTED),
            "storage_permitted": bool(settings.BENGAWALK_STORAGE_PERMITTED),
            "supported_methods": sorted(self.supported_methods),
        }

    def fetch_train_observation(
        self,
        train_number: str,
        *,
        now_utc: datetime | None = None,
    ) -> NormalizedFleetObservation | None:
        raise PermissionError(
            "Bengawalk GTFS-RT ingestion is blocked until explicit licensing/permission is confirmed."
        )


class NTESIndividualAdapter(BaseFleetSourceAdapter):
    """Retains existing restricted single-train enquiry purpose only; never bulk."""

    source_identifier = "NTES_INDIVIDUAL"
    supported_methods = frozenset({"INDIVIDUAL_ENQUIRY"})

    def authorization_status(self) -> dict[str, Any]:
        return {
            "source_identifier": self.source_identifier,
            "authorized": True,
            "credentials_configured": True,
            "public_display_permitted": True,
            "storage_permitted": True,
            "supported_methods": sorted(self.supported_methods),
            "bulk_permitted": False,
        }

    def fetch_train_observation(
        self,
        train_number: str,
        *,
        now_utc: datetime | None = None,
    ) -> NormalizedFleetObservation | None:
        raise PermissionError(
            "NTESIndividualAdapter is restricted to single-train enquiries and cannot be used for bulk fleet polling."
        )


class DryRunSimulatorAdapter(BaseFleetSourceAdapter):
    source_identifier = "DRY_RUN_SIMULATOR"
    supported_methods = frozenset({"DRY_RUN", "BULK_LIVE_MAP", "GTFS_RT_FEED"})

    def authorization_status(self) -> dict[str, Any]:
        return {
            "source_identifier": self.source_identifier,
            "authorized": True,
            "credentials_configured": True,
            "public_display_permitted": False,
            "storage_permitted": False,
            "supported_methods": sorted(self.supported_methods),
            "external_network_calls": False,
        }

    def fetch_train_observation(
        self,
        train_number: str,
        *,
        now_utc: datetime | None = None,
    ) -> NormalizedFleetObservation | None:
        ref = now_utc or datetime.now(timezone.utc)
        return NormalizedFleetObservation(
            train_number=train_number,
            journey_date=ref.date(),
            latitude=28.6423,
            longitude=77.2200,
            feed_timestamp=ref,
            observation_timestamp=ref,
            ingested_at=ref,
            source_identifier=self.source_identifier,
            calculation_method="DRY_RUN_SIMULATION",
            confidence_score=0.0,
            is_estimated=True,
        )


ADAPTER_REGISTRY: dict[str, BaseFleetSourceAdapter] = {
    "LOKO_API": AuthorizedLokoAdapter(),
    "BENGAWALK_GTFS_RT": AuthorizedBengawalkAdapter(),
    "NTES_INDIVIDUAL": NTESIndividualAdapter(),
    "DRY_RUN_SIMULATOR": DryRunSimulatorAdapter(),
}


def get_source_adapter(source_identifier: str) -> BaseFleetSourceAdapter | None:
    return ADAPTER_REGISTRY.get((source_identifier or "").strip().upper())


def check_request_governance(
    *,
    source_identifier: str,
    access_method: str,
    state: FleetIngestionState | None = None,
    cohort_row: TrainCohortRegistry | None = None,
    dry_run: bool | None = None,
    fleet_enabled: bool | None = None,
    now_utc: datetime | None = None,
) -> GovernanceDecision:
    """
    Evaluate all 7 governance gates before permitting a request:
    1. Bulk ingestion enabled (or explicit dry-run simulation).
    2. Source registered & explicitly authorized.
    3. Source supports requested access_method.
    4. Required credentials configured.
    5. Public display & storage permissions confirmed.
    6. Minute & hour quotas not exceeded.
    7. Train is due for update & within retry limit.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    is_dry = settings.FLEET_DRY_RUN if dry_run is None else dry_run
    is_enabled = settings.FLEET_INGESTION_ENABLED if fleet_enabled is None else fleet_enabled

    if not is_enabled and not is_dry:
        return GovernanceDecision(False, "FLEET_INGESTION_DISABLED")

    adapter = get_source_adapter(source_identifier)
    if adapter is None:
        return GovernanceDecision(False, "UNKNOWN_SOURCE")

    if access_method not in adapter.supported_methods:
        return GovernanceDecision(False, "UNSUPPORTED_ACCESS_METHOD")

    auth = adapter.authorization_status()
    if not is_dry:
        if not auth.get("authorized"):
            return GovernanceDecision(False, "SOURCE_NOT_AUTHORIZED")
        if not auth.get("credentials_configured"):
            return GovernanceDecision(False, "MISSING_CREDENTIALS")
        if not (auth.get("public_display_permitted") and auth.get("storage_permitted")):
            return GovernanceDecision(False, "REDISTRIBUTION_OR_STORAGE_NOT_PERMITTED")

    if state is not None:
        if (
            state.minute_window_start is not None
            and (ref_now - state.minute_window_start).total_seconds() < 60
            and state.minute_requests >= settings.FLEET_MAX_REQUESTS_PER_MINUTE
        ):
            return GovernanceDecision(False, "MINUTE_QUOTA_EXCEEDED")
        if (
            state.hour_window_start is not None
            and (ref_now - state.hour_window_start).total_seconds() < 3600
            and state.hour_requests >= settings.FLEET_MAX_REQUESTS_PER_HOUR
        ):
            return GovernanceDecision(False, "HOUR_QUOTA_EXCEEDED")

    if cohort_row is not None:
        if cohort_row.retry_count > settings.FLEET_RETRY_LIMIT:
            return GovernanceDecision(False, "RETRY_LIMIT_EXCEEDED")
        if cohort_row.next_due_at is not None:
            due = (
                cohort_row.next_due_at.replace(tzinfo=timezone.utc)
                if cohort_row.next_due_at.tzinfo is None
                else cohort_row.next_due_at.astimezone(timezone.utc)
            )
            if due > ref_now:
                return GovernanceDecision(False, "TRAIN_NOT_YET_DUE")

    return GovernanceDecision(True, "ALLOWED")
