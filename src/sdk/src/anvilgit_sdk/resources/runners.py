"""Typed synchronous SDK resource for AnvilGit /api/v1/runners endpoints."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    coerce_bool,
    coerce_float,
    coerce_int,
    coerce_str_list,
    compact_dict,
    parse_iso_timestamp,
)

RunnerStatus = Literal["online", "busy", "draining", "offline"]
RunnerArch = Literal["amd64", "arm64", "riscv64"]
_LABEL_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,62}$")
_SAFE_ARCHES: frozenset[str] = frozenset({"amd64", "x86_64", "arm64", "aarch64", "riscv64"})
_SAFE_OS_NAMES: frozenset[str] = frozenset({"linux", "darwin", "windows", "freebsd"})
_ARCH_ALIASES: dict[str, str] = {"x86_64": "amd64", "aarch64": "arm64"}


def canonical_arch(raw_arch: str) -> str:
    lowered = str(raw_arch or "amd64").strip().lower()
    return _ARCH_ALIASES.get(lowered, lowered)


def validate_runner_label_map(labels: Mapping[str, Any]) -> tuple[bool, list[str]]:
    issues: list[str] = []
    for raw_key, raw_val in labels.items():
        key = str(raw_key).strip().lower()
        val = str(raw_val).strip()
        if not _LABEL_KEY_RE.fullmatch(key):
            issues.append(f"Invalid label key: {raw_key!r}")
        if not val or len(val) > 128 or any(ord(ch) < 32 for ch in val):
            issues.append(f"Invalid label value for {key!r}")
    return (not issues, issues)


def parse_label_selector(selector: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for token in str(selector or "").split(","):
        part = token.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip():
                parsed[k.strip().lower()] = v.strip().lower()
        else:
            parsed[part.lower()] = "true"
    return parsed


@dataclass(slots=True)
class RunnerCapacityProfile:
    cpu_cores: int = 4
    memory_mb: int = 8192
    disk_gb: int = 80
    gpu_count: int = 0
    max_concurrency: int = 4
    active_jobs: int = 0

    @property
    def free_slots(self) -> int:
        return max(0, self.max_concurrency - self.active_jobs)

    @property
    def utilization_ratio(self) -> float:
        if self.max_concurrency <= 0:
            return 1.0
        return round(min(1.0, max(0.0, self.active_jobs / self.max_concurrency)), 4)

    @property
    def estimated_free_cpu(self) -> float:
        if self.max_concurrency <= 0:
            return 0.0
        return round(self.cpu_cores * (self.free_slots / self.max_concurrency), 2)

    @property
    def estimated_free_memory_mb(self) -> int:
        if self.max_concurrency <= 0:
            return 0
        return int(self.memory_mb * (self.free_slots / self.max_concurrency))

    def can_fit(self, *, required_cpu: float = 1.0, required_memory_mb: int = 512, required_gpu: int = 0) -> bool:
        if self.free_slots <= 0:
            return False
        if required_gpu > self.gpu_count:
            return False
        if required_cpu > max(0.25, self.estimated_free_cpu):
            return False
        if required_memory_mb > max(128, self.estimated_free_memory_mb):
            return False
        return True


@dataclass(slots=True)
class RunnerRecord:
    id: str
    org_id: str = ""
    name: str = ""
    hostname: str = ""
    status: str = "online"
    os_name: str = "linux"
    arch: str = "amd64"
    version: str = "1.0.0"
    labels: list[str] = field(default_factory=list)
    label_map: dict[str, str] = field(default_factory=dict)
    capacity: RunnerCapacityProfile = field(default_factory=RunnerCapacityProfile)
    last_heartbeat_at: datetime | None = None
    region: str = "us-east-1"
    ephemeral: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_schedulable(self) -> bool:
        return self.status == "online" and self.capacity.free_slots > 0

    def heartbeat_age_seconds(self, *, now: datetime | None = None) -> float | None:
        if self.last_heartbeat_at is None:
            return None
        ref = now or datetime.now(timezone.utc)
        return max(0.0, round((ref - self.last_heartbeat_at).total_seconds(), 2))

    def is_stale(self, *, threshold_seconds: float = 180.0, now: datetime | None = None) -> bool:
        age = self.heartbeat_age_seconds(now=now)
        return age is None or age > threshold_seconds

    def matches_labels(self, required: Sequence[str], *, selector: Mapping[str, str] | None = None) -> bool:
        present = {lbl.strip().lower() for lbl in self.labels if lbl.strip()}
        for k, v in self.label_map.items():
            present.add(k.lower())
            present.add(f"{k.lower()}={v.lower()}")
        for req in required:
            norm = req.strip().lower()
            if norm and norm not in present:
                return False
        if selector:
            for sk, sv in selector.items():
                key_l = sk.strip().lower()
                val_l = sv.strip().lower()
                if key_l in self.label_map and self.label_map[key_l].lower() == val_l:
                    continue
                if f"{key_l}={val_l}" in present or (val_l == "true" and key_l in present):
                    continue
                return False
        return True

    def safe_to_offline(self) -> bool:
        return self.capacity.active_jobs == 0

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> RunnerRecord:
        raw_labels = data.get("labels") or []
        label_list: list[str] = []
        label_dict: dict[str, str] = {}
        if isinstance(raw_labels, Mapping):
            for k, v in raw_labels.items():
                ks = str(k).strip()
                vs = str(v).strip()
                if ks:
                    label_dict[ks] = vs
                    label_list.append(f"{ks}={vs}")
        else:
            for item in coerce_str_list(raw_labels):
                label_list.append(item)
                if "=" in item:
                    k, v = item.split("=", 1)
                    label_dict[k.strip()] = v.strip()
        cap = RunnerCapacityProfile(
            cpu_cores=max(1, coerce_int(data.get("cpu_cores", data.get("cpus")), 4)),
            memory_mb=max(256, coerce_int(data.get("memory_mb", data.get("ram_mb")), 8192)),
            disk_gb=max(10, coerce_int(data.get("disk_gb"), 80)),
            gpu_count=max(0, coerce_int(data.get("gpu_count", data.get("gpus")), 0)),
            max_concurrency=max(1, coerce_int(data.get("max_concurrency", data.get("concurrency")), 4)),
            active_jobs=max(0, coerce_int(data.get("active_jobs", data.get("running_jobs")), 0)),
        )
        return cls(
            id=str(data.get("id") or ""),
            org_id=str(data.get("org_id") or ""),
            name=str(data.get("name") or ""),
            hostname=str(data.get("hostname") or ""),
            status=str(data.get("status") or "online"),
            os_name=str(data.get("os_name") or data.get("os") or "linux").lower(),
            arch=canonical_arch(str(data.get("arch") or "amd64")),
            version=str(data.get("version") or "1.0.0"),
            labels=label_list,
            label_map=label_dict,
            capacity=cap,
            last_heartbeat_at=parse_iso_timestamp(data.get("last_heartbeat_at") or data.get("heartbeat_at")),
            region=str(data.get("region") or "us-east-1"),
            ephemeral=coerce_bool(data.get("ephemeral"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class JobPlacementSpec:
    job_name: str = "ci-job"
    required_labels: list[str] = field(default_factory=list)
    selector: dict[str, str] = field(default_factory=dict)
    required_os: str | None = None
    required_arch: str | None = None
    required_cpu: float = 1.0
    required_memory_mb: int = 512
    required_gpu: int = 0
    preferred_region: str | None = None
    prefer_ephemeral: bool = False
    stale_threshold_seconds: float = 180.0

    def validate(self) -> list[str]:
        errs: list[str] = []
        if self.required_os and self.required_os.lower() not in _SAFE_OS_NAMES:
            errs.append(f"Unsupported OS requirement: {self.required_os!r}")
        if self.required_arch and canonical_arch(self.required_arch) not in _SAFE_ARCHES:
            errs.append(f"Unsupported arch requirement: {self.required_arch!r}")
        if self.required_cpu <= 0:
            errs.append("required_cpu must be positive")
        if self.required_memory_mb <= 0:
            errs.append("required_memory_mb must be positive")
        if self.required_gpu < 0:
            errs.append("required_gpu cannot be negative")
        return errs


@dataclass(slots=True)
class PlacementCandidateScore:
    runner_id: str
    runner_name: str
    eligible: bool
    score: float
    free_slots: int
    rejection_reasons: list[str] = field(default_factory=list)
    score_breakdown: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class PoolCapacitySummary:
    total_runners: int
    online_runners: int
    busy_runners: int
    draining_runners: int
    offline_runners: int
    stale_runners: int
    total_slots: int
    used_slots: int
    free_slots: int
    total_cpu_cores: int
    total_memory_mb: int
    total_gpus: int
    utilization_ratio: float
    by_arch: dict[str, int]
    by_region: dict[str, int]


def score_runner_for_job(
    runner: RunnerRecord,
    spec: JobPlacementSpec,
    *,
    now: datetime | None = None,
) -> PlacementCandidateScore:
    reasons: list[str] = []
    if runner.status != "online":
        reasons.append(f"status={runner.status}")
    if runner.is_stale(threshold_seconds=spec.stale_threshold_seconds, now=now):
        reasons.append("stale_heartbeat")
    if spec.required_os and runner.os_name != spec.required_os.lower():
        reasons.append(f"os_mismatch:{runner.os_name}")
    if spec.required_arch and runner.arch != canonical_arch(spec.required_arch):
        reasons.append(f"arch_mismatch:{runner.arch}")
    if not runner.matches_labels(spec.required_labels, selector=spec.selector):
        reasons.append("label_mismatch")
    if not runner.capacity.can_fit(
        required_cpu=spec.required_cpu,
        required_memory_mb=spec.required_memory_mb,
        required_gpu=spec.required_gpu,
    ):
        reasons.append("insufficient_capacity")

    if reasons:
        return PlacementCandidateScore(
            runner_id=runner.id,
            runner_name=runner.name,
            eligible=False,
            score=0.0,
            free_slots=runner.capacity.free_slots,
            rejection_reasons=reasons,
        )

    free_ratio = runner.capacity.free_slots / max(1, runner.capacity.max_concurrency)
    slot_pts = round(free_ratio * 45.0, 2)
    headroom_cpu = min(1.0, runner.capacity.estimated_free_cpu / max(1.0, spec.required_cpu * 4.0))
    cpu_pts = round(headroom_cpu * 25.0, 2)
    mem_ratio = min(1.0, runner.capacity.estimated_free_memory_mb / max(512.0, spec.required_memory_mb * 4.0))
    mem_pts = round(mem_ratio * 15.0, 2)
    age = runner.heartbeat_age_seconds(now=now)
    fresh_pts = round(max(0.0, 10.0 * (1.0 - min(1.0, (age or 0.0) / max(1.0, spec.stale_threshold_seconds)))), 2)
    region_pts = 5.0 if spec.preferred_region and runner.region == spec.preferred_region else 0.0
    ephemeral_pts = 4.0 if spec.prefer_ephemeral and runner.ephemeral else 0.0
    total = round(slot_pts + cpu_pts + mem_pts + fresh_pts + region_pts + ephemeral_pts, 2)
    return PlacementCandidateScore(
        runner_id=runner.id,
        runner_name=runner.name,
        eligible=True,
        score=total,
        free_slots=runner.capacity.free_slots,
        score_breakdown={
            "slots": slot_pts,
            "cpu": cpu_pts,
            "memory": mem_pts,
            "freshness": fresh_pts,
            "region": region_pts,
            "ephemeral": ephemeral_pts,
        },
    )


def rank_runners_for_job(
    runners: Sequence[RunnerRecord],
    spec: JobPlacementSpec,
    *,
    now: datetime | None = None,
) -> list[PlacementCandidateScore]:
    scored = [score_runner_for_job(r, spec, now=now) for r in runners]
    scored.sort(key=lambda item: (0 if item.eligible else 1, -item.score, -item.free_slots, item.runner_id))
    return scored


def summarize_pool_capacity(
    runners: Sequence[RunnerRecord],
    *,
    stale_threshold_seconds: float = 180.0,
    now: datetime | None = None,
) -> PoolCapacitySummary:
    status_counts: Counter[str] = Counter()
    arch_counts: Counter[str] = Counter()
    region_counts: Counter[str] = Counter()
    stale = 0
    total_slots = 0
    used_slots = 0
    cpus = 0
    mem = 0
    gpus = 0
    for runner in runners:
        status_counts[runner.status] += 1
        arch_counts[runner.arch] += 1
        region_counts[runner.region or "unknown"] += 1
        if runner.status in {"online", "busy"} and runner.is_stale(threshold_seconds=stale_threshold_seconds, now=now):
            stale += 1
        total_slots += runner.capacity.max_concurrency
        used_slots += runner.capacity.active_jobs
        cpus += runner.capacity.cpu_cores
        mem += runner.capacity.memory_mb
        gpus += runner.capacity.gpu_count
    free = max(0, total_slots - used_slots)
    util = round(used_slots / total_slots, 4) if total_slots else 0.0
    return PoolCapacitySummary(
        total_runners=len(runners),
        online_runners=status_counts["online"],
        busy_runners=status_counts["busy"],
        draining_runners=status_counts["draining"],
        offline_runners=status_counts["offline"],
        stale_runners=stale,
        total_slots=total_slots,
        used_slots=used_slots,
        free_slots=free,
        total_cpu_cores=cpus,
        total_memory_mb=mem,
        total_gpus=gpus,
        utilization_ratio=util,
        by_arch=dict(arch_counts),
        by_region=dict(region_counts),
    )


def plan_bin_packed_fleet(
    runners: Sequence[RunnerRecord],
    jobs: Sequence[JobPlacementSpec],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    remaining_slots: dict[str, int] = {r.id: r.capacity.free_slots for r in runners}
    assignments: list[dict[str, Any]] = []
    unscheduled: list[dict[str, Any]] = []
    for job in sorted(jobs, key=lambda j: (-j.required_gpu, -j.required_cpu, -j.required_memory_mb)):
        candidates: list[tuple[float, RunnerRecord]] = []
        for runner in runners:
            if remaining_slots.get(runner.id, 0) <= 0:
                continue
            verdict = score_runner_for_job(runner, job, now=now)
            if verdict.eligible:
                tightness = 100.0 - (remaining_slots[runner.id] * 2.0)
                candidates.append((verdict.score + tightness * 0.1, runner))
        if not candidates:
            unscheduled.append({"job_name": job.job_name, "required_labels": job.required_labels})
            continue
        candidates.sort(key=lambda pair: (-pair[0], pair[1].id))
        chosen = candidates[0][1]
        remaining_slots[chosen.id] -= 1
        assignments.append(
            {
                "job_name": job.job_name,
                "runner_id": chosen.id,
                "runner_name": chosen.name,
                "remaining_slots_after": remaining_slots[chosen.id],
            }
        )
    return {
        "total_jobs": len(jobs),
        "assigned_count": len(assignments),
        "unscheduled_count": len(unscheduled),
        "assignments": assignments,
        "unscheduled": unscheduled,
    }


def compute_autoscale_recommendation(
    summary: PoolCapacitySummary,
    *,
    queued_jobs: int = 0,
    target_utilization: float = 0.72,
    slots_per_runner: int = 4,
) -> dict[str, Any]:
    effective_util = max(0.2, min(0.95, coerce_float(target_utilization, 0.72)))
    demand = summary.used_slots + max(0, queued_jobs)
    desired_slots = math.ceil(demand / effective_util) if demand > 0 else 0
    deficit = desired_slots - summary.total_slots
    delta_runners = math.ceil(deficit / max(1, slots_per_runner)) if deficit > 0 else 0
    action = "scale_up" if delta_runners > 0 else ("scale_down" if summary.free_slots > slots_per_runner * 2 and queued_jobs == 0 else "hold")
    return {
        "action": action,
        "demand_slots": demand,
        "desired_slots": desired_slots,
        "current_slots": summary.total_slots,
        "recommended_add_runners": delta_runners,
        "stale_runners_to_reap": summary.stale_runners,
    }


class RunnersResource(BaseSyncResource[RunnerRecord]):
    """Typed client for CI runner fleet lifecycle, heartbeats, capacity headroom, and matching."""

    resource_path = "/api/v1/runners"
    resource_name = "runner"
    model_factory = staticmethod(RunnerRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        org_id: str | None = None,
        status: str | None = None,
        arch: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        params = FilterBuilder().eq("org_id", org_id).eq("status", status).eq("arch", arch).search(query).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_typed(self, *, status: str | None = None) -> list[RunnerRecord]:
        params = compact_dict({"status": status})
        return [RunnerRecord.from_payload(r) for r in self._iter_raw_all(page_size=100, params=params)]

    def get(self, runner_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(runner_id))

    def get_typed(self, runner_id: str) -> RunnerRecord:
        return RunnerRecord.from_payload(self.get(runner_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        body = dict(payload or {})
        if isinstance(body.get("labels"), Mapping):
            ok, errs = validate_runner_label_map(body["labels"])
            if not ok:
                raise ValueError("; ".join(errs))
        return self._expect_dict(self._post("", body=body))

    def update(self, runner_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._patch_item(runner_id, "", body=dict(changes)))

    def delete(self, runner_id: str) -> dict[str, Any]:
        return self._expect_dict(self._delete_item(runner_id))

    def capacity(self) -> dict[str, Any]:
        return self._expect_dict(self._get("capacity"))

    def health_matrix(self) -> dict[str, Any]:
        return self._expect_dict(self._get("health-matrix"))

    def labels(self) -> dict[str, Any]:
        return self._expect_dict(self._get("labels"))

    def enums(self) -> dict[str, Any]:
        return self._expect_dict(self._get("enums"))

    def stats(self) -> dict[str, Any]:
        return self._expect_dict(self._get("stats"))

    def match(
        self,
        *,
        required_labels: Sequence[str] = (),
        os_name: str | None = None,
        arch: str | None = None,
        min_cpu: int | None = None,
        min_memory_mb: int | None = None,
    ) -> dict[str, Any]:
        body = compact_dict(
            {
                "labels": list(required_labels),
                "os": os_name,
                "arch": canonical_arch(arch) if arch else None,
                "min_cpu": min_cpu,
                "min_memory_mb": min_memory_mb,
            }
        )
        return self._expect_dict(self._post("match", body=body))

    def simulate_placement(self, jobs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return self._expect_dict(self._post("simulate-placement", body={"jobs": [dict(j) for j in jobs]}))

    def sweep_stale(self, *, threshold_seconds: int = 180, dry_run: bool = True) -> dict[str, Any]:
        body = {"threshold_seconds": max(30, int(threshold_seconds)), "dry_run": dry_run}
        return self._expect_dict(self._post("sweep-stale", body=body))

    def bulk_status(self, runner_ids: Sequence[str], status: RunnerStatus) -> BulkOperationReport:
        body = {"runner_ids": list(runner_ids), "status": status}
        return self._bulk_post("bulk-status", "runner_bulk_status", body, requested_count=len(runner_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        return self._export_artifact("export.csv", fmt="csv")

    def mark_busy(self, runner_id: str, *, active_jobs: int | None = None) -> dict[str, Any]:
        return self._expect_dict(self._post_item(runner_id, "busy", body=compact_dict({"active_jobs": active_jobs})))

    def drain(self, runner_id: str, *, reason: str = "maintenance") -> dict[str, Any]:
        return self._expect_dict(self._post_item(runner_id, "drain", body={"reason": reason}))

    def mark_offline(self, runner_id: str, *, force: bool = False, reason: str = "") -> dict[str, Any]:
        body = compact_dict({"force": force, "reason": reason or None})
        return self._expect_dict(self._post_item(runner_id, "offline", body=body))

    def mark_online(self, runner_id: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(runner_id, "online", body={}))

    def headroom(self, runner_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(runner_id, "headroom"))

    def heartbeat(
        self,
        runner_id: str,
        *,
        active_jobs: int | None = None,
        cpu_pct: float | None = None,
        memory_pct: float | None = None,
    ) -> dict[str, Any]:
        body = compact_dict({"active_jobs": active_jobs, "cpu_pct": cpu_pct, "memory_pct": memory_pct})
        return self._expect_dict(self._post_item(runner_id, "heartbeat", body=body))

    def jobs(self, runner_id: str) -> list[dict[str, Any]]:
        return self._expect_list(self._get_item(runner_id, "jobs"))

    def update_labels(self, runner_id: str, labels: Sequence[str] | Mapping[str, Any]) -> dict[str, Any]:
        if isinstance(labels, Mapping):
            ok, errs = validate_runner_label_map(labels)
            if not ok:
                raise ValueError("; ".join(errs))
            body: dict[str, Any] = {"labels": dict(labels)}
        else:
            body = {"labels": list(labels)}
        return self._expect_dict(self._post_item(runner_id, "labels", body=body))

    def fleet_autoscaling_plan(
        self,
        *,
        queued_jobs: int = 0,
        stale_threshold_seconds: float = 180.0,
    ) -> dict[str, Any]:
        runners = self.list_typed()
        summary = summarize_pool_capacity(runners, stale_threshold_seconds=stale_threshold_seconds)
        advice = compute_autoscale_recommendation(summary, queued_jobs=queued_jobs)
        return {
            "total_runners": summary.total_runners,
            "online_runners": summary.online_runners,
            "free_slots": summary.free_slots,
            "utilization_ratio": summary.utilization_ratio,
            "by_arch": summary.by_arch,
            "by_region": summary.by_region,
            "recommendation": advice,
        }

    def safely_drain_and_offline(self, runner_id: str) -> dict[str, Any]:
        current = self.get_typed(runner_id)
        if not current.safe_to_offline():
            drained = self.drain(runner_id, reason="graceful_shutdown_active_jobs")
            return {"action": "draining", "active_jobs": current.capacity.active_jobs, "runner": drained}
        offlined = self.mark_offline(runner_id, reason="idle_safe_offline")
        return {"action": "offline", "active_jobs": 0, "runner": offlined}
