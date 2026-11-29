"""Durable, explicitly-triggered CSI 300 cache refresh orchestration.

This module only leases ledger items and calls its injected single-stock
refresher.  It deliberately has no LLM dependency and never derives research
scores itself.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from threading import Lock
from typing import Callable, Mapping
from uuid import uuid4

from finscope.storage import (
    Csi300CacheRefreshLeaseActiveError,
    Csi300CacheRefreshRun,
    SQLiteRepository,
)


_DOMAINS = frozenset({"daily", "financial", "industry", "valuation", "risk"})
_TERMINAL_STATUSES = frozenset({"succeeded", "partial", "failed", "skipped"})
_DOMAIN_STATES = frozenset({
    "pending", "succeeded", "partial", "failed", "skipped", "available",
    "unavailable", "data_missing", "not_applicable",
})


@dataclass(frozen=True, slots=True)
class Csi300RefreshOneResult:
    """The source-backed outcome for one already leased constituent."""

    status: str
    domain_states: Mapping[str, str]
    scorecard_recalculated: bool
    error_code: str | None = None

    @classmethod
    def succeeded(cls) -> "Csi300RefreshOneResult":
        return cls(
            status="succeeded",
            domain_states={domain: "succeeded" for domain in _DOMAINS},
            scorecard_recalculated=True,
        )

    @classmethod
    def failed(cls, error_code: str) -> "Csi300RefreshOneResult":
        return cls(
            status="failed",
            domain_states={domain: "failed" for domain in _DOMAINS},
            scorecard_recalculated=False,
            error_code=error_code,
        )

    def validated(self) -> "Csi300RefreshOneResult":
        if self.status not in _TERMINAL_STATUSES:
            raise ValueError("refresh result must have a terminal status")
        states = dict(self.domain_states)
        if set(states) != _DOMAINS or any(value not in _DOMAIN_STATES for value in states.values()):
            raise ValueError("refresh result must provide valid states for every domain")
        if not isinstance(self.scorecard_recalculated, bool):
            raise ValueError("scorecard_recalculated must be a boolean")
        if self.status == "failed" and not self.error_code:
            raise ValueError("failed refresh result requires an error code")
        if self.status in {"succeeded", "skipped"} and self.error_code is not None:
            raise ValueError("successful or skipped refresh result cannot have an error code")
        return self


RefreshOne = Callable[[str, str], Csi300RefreshOneResult]


class Csi300CacheRefreshService:
    """Run a frozen 300-member cache refresh through the SQLite ledger.

    The caller supplies ``refresh_one`` so provider work stays in the explicit
    action layer.  At most two worker threads call it concurrently; completion
    is performed once, by the dispatcher after both workers have exited.
    """

    _active_run_ids: set[str] = set()
    _active_run_ids_lock = Lock()

    def __init__(
        self,
        repository: SQLiteRepository,
        *,
        refresh_one: RefreshOne,
        worker_count: int = 2,
        lease_seconds: int = 900,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        if not 1 <= worker_count <= 2:
            raise ValueError("worker_count must be between 1 and 2")
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        self.repository = repository
        self.refresh_one = refresh_one
        self.worker_count = worker_count
        self.lease_seconds = lease_seconds
        self._now = now

    def create_and_run(self, *, run_id: str | None = None) -> Csi300CacheRefreshRun:
        """Freeze the current verified universe, then synchronously process it."""

        return self.run(self.create_run(run_id=run_id).run_id)

    def create_run(self, *, run_id: str | None = None) -> Csi300CacheRefreshRun:
        """Persist a frozen, verified universe without dispatching a worker.

        The explicit HTTP action uses this split phase to return the durable
        run identifier before it starts the two-worker dispatcher in a
        background thread.
        """

        members = self.repository.list_csi300_constituents()
        if len(members) != 300:
            raise ValueError("CSI 300 refresh requires a complete verified directory")
        source_ids = {member.source_id for member in members}
        if len(source_ids) != 1:
            raise ValueError("CSI 300 refresh requires one verified directory source")
        source_id = next(iter(source_ids))
        universe = self.repository.get_csi300_universe_status()
        if (
            universe.state != "available"
            or universe.member_count != 300
            or universe.source_id != source_id
        ):
            raise ValueError("CSI 300 refresh requires a complete verified directory")
        snapshot_hash = self._snapshot_hash(members)
        return self.repository.create_csi300_cache_refresh_run(
            run_id or f"csi300-refresh-{uuid4().hex}",
            members,
            source_id,
            snapshot_hash,
            self._now(),
        )

    def run(self, run_id: str) -> Csi300CacheRefreshRun:
        """Lease and process pending work; this never retries terminal items."""

        if not self._acquire_run(run_id):
            existing = self.repository.get_csi300_cache_refresh_run(run_id)
            if existing is None:
                raise KeyError(f"unknown CSI 300 cache refresh run: {run_id}")
            return existing
        worker_token = uuid4().hex[:12]
        try:
            try:
                with ThreadPoolExecutor(
                    max_workers=self.worker_count, thread_name_prefix="csi300-refresh",
                ) as pool:
                    futures = [
                        pool.submit(self._run_worker, run_id, f"csi300-{worker_token}-{index}")
                        for index in range(self.worker_count)
                    ]
                    for future in futures:
                        future.result()
            finally:
                completed = self.repository.complete_csi300_cache_refresh_run(run_id, self._now())
        finally:
            self._release_run(run_id)
        return completed

    def resume_and_run(
        self, run_id: str, *, stale_before: datetime | None = None,
    ) -> Csi300CacheRefreshRun:
        """Resume only stale interrupted work, then run the remaining pending items."""

        return self.run(self.resume_run(run_id, stale_before=stale_before).run_id)

    def resume_run(
        self, run_id: str, *, stale_before: datetime | None = None,
    ) -> Csi300CacheRefreshRun:
        """Make an interrupted run queued again without dispatching workers."""

        # Expiry alone is insufficient inside this Python process: a slow
        # provider call may outlive its lease while the dispatcher is still
        # about to write the item result.  Only another process can be
        # treated as crashed after the durable lease has expired.
        if self._is_active_run(run_id):
            raise Csi300CacheRefreshLeaseActiveError(
                "CSI 300 refresh is active in this process"
            )
        resumed_at = self._now()
        return self.repository.resume_csi300_cache_refresh_run(
            run_id,
            resumed_at=resumed_at,
            stale_before=stale_before or resumed_at,
        )

    def request_stop(self, run_id: str) -> Csi300CacheRefreshRun:
        """Request a durable stop; in-flight items finish without new leases."""

        return self.repository.request_stop_csi300_cache_refresh_run(run_id, self._now())

    def _run_worker(self, run_id: str, lease_owner: str) -> None:
        while True:
            item = self.repository.claim_next_csi300_cache_refresh_item(
                run_id, lease_owner, self._now(), self.lease_seconds,
            )
            if item is None:
                return
            try:
                outcome = self.refresh_one(item.ts_code, item.name).validated()
            except Exception:
                outcome = Csi300RefreshOneResult.failed("refresh_one_failed")
            self.repository.finish_csi300_cache_refresh_item(
                run_id,
                item.ts_code,
                outcome.status,
                dict(outcome.domain_states),
                outcome.scorecard_recalculated,
                outcome.error_code,
                self._now(),
            )

    @classmethod
    def _acquire_run(cls, run_id: str) -> bool:
        with cls._active_run_ids_lock:
            if run_id in cls._active_run_ids:
                return False
            cls._active_run_ids.add(run_id)
            return True

    @classmethod
    def _is_active_run(cls, run_id: str) -> bool:
        with cls._active_run_ids_lock:
            return run_id in cls._active_run_ids

    @classmethod
    def _release_run(cls, run_id: str) -> None:
        with cls._active_run_ids_lock:
            cls._active_run_ids.discard(run_id)

    @staticmethod
    def _snapshot_hash(members: list[object]) -> str:
        payload = json.dumps(
            [
                [member.ts_code, member.name, member.as_of.isoformat(), member.source_id]
                for member in sorted(members, key=lambda item: item.ts_code)
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return sha256(payload.encode("utf-8")).hexdigest()
