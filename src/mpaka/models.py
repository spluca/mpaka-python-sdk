"""Public response models for mPaka."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ExecutionStatus(StrEnum):
    QUEUED = "queued"
    ASSIGNED = "assigned"
    LEASED = "leased"
    PROVISIONING = "provisioning"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {
            ExecutionStatus.COMPLETED,
            ExecutionStatus.FAILED,
            ExecutionStatus.TIMED_OUT,
            ExecutionStatus.CANCELLED,
        }


class EnvironmentStatus(StrEnum):
    QUEUED = "queued"
    BUILDING = "building"
    READY = "ready"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in {EnvironmentStatus.READY, EnvironmentStatus.FAILED}


@dataclass(frozen=True)
class Execution:
    id: str
    status: ExecutionStatus
    language: str
    timeout_ms: int
    memory_mb: int
    vcpu_count: int
    created_at: str
    finished_at: str | None
    stdout: str
    stderr: str
    exit_code: int | None
    mode: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Execution:
        try:
            return cls(
                id=str(data["id"]),
                status=ExecutionStatus(data["status"]),
                language=str(data["language"]),
                timeout_ms=int(data["timeout_ms"]),
                memory_mb=int(data["memory_mb"]),
                vcpu_count=int(data["vcpu_count"]),
                created_at=str(data["created_at"]),
                finished_at=data.get("finished_at"),
                stdout=str(data["stdout"]),
                stderr=str(data["stderr"]),
                exit_code=data.get("exit_code"),
                mode=str(data["mode"]),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("invalid execution response") from error


@dataclass(frozen=True)
class ExecutionSummary:
    id: str
    status: ExecutionStatus
    language: str
    created_at: str
    finished_at: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExecutionSummary:
        return cls(
            id=str(data["id"]),
            status=ExecutionStatus(data["status"]),
            language=str(data["language"]),
            created_at=str(data["created_at"]),
            finished_at=data.get("finished_at"),
        )


@dataclass(frozen=True)
class ExecutionPage:
    items: tuple[ExecutionSummary, ...]
    page: int
    page_size: int
    total: int
    has_next: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExecutionPage:
        return cls(
            items=tuple(ExecutionSummary.from_dict(item) for item in data["items"]),
            page=int(data["page"]),
            page_size=int(data["page_size"]),
            total=int(data["total"]),
            has_next=bool(data["has_next"]),
        )


@dataclass(frozen=True)
class Environment:
    id: str
    language: str
    status: EnvironmentStatus
    requirements: tuple[str, ...]
    package_json: dict[str, Any] | None
    package_lock: dict[str, Any] | None
    artifact_sha256: str | None
    artifact_size_bytes: int | None
    resolved_digest: str | None
    created_at: str
    updated_at: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Environment:
        try:
            return cls(
                id=str(data["id"]),
                language=str(data["language"]),
                status=EnvironmentStatus(data["status"]),
                requirements=tuple(data.get("requirements", ())),
                package_json=data.get("package_json"),
                package_lock=data.get("package_lock"),
                artifact_sha256=data.get("artifact_sha256"),
                artifact_size_bytes=data.get("artifact_size_bytes"),
                resolved_digest=data.get("resolved_digest"),
                created_at=str(data["created_at"]),
                updated_at=str(data["updated_at"]),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("invalid environment response") from error


@dataclass(frozen=True)
class EnvironmentPage:
    items: tuple[Environment, ...]
    page: int
    page_size: int
    total: int
    has_next: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EnvironmentPage:
        return cls(
            items=tuple(Environment.from_dict(item) for item in data["items"]),
            page=int(data["page"]),
            page_size=int(data["page_size"]),
            total=int(data["total"]),
            has_next=bool(data["has_next"]),
        )


@dataclass(frozen=True)
class RequestBounds:
    language: str
    supported_languages: tuple[str, ...]
    enabled_languages: tuple[str, ...]
    max_code_bytes: int
    min_timeout_ms: int
    max_timeout_ms: int
    default_timeout_ms: int
    min_memory_mb: int
    max_memory_mb: int
    default_memory_mb: int
    guest_memory_profiles: tuple[str, ...]
    guest_cpu_profiles: tuple[str, ...]
    min_vcpu_count: int
    max_vcpu_count: int
    default_vcpu_count: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RequestBounds:
        values = {key: value for key, value in data.items()}
        values["supported_languages"] = tuple(values["supported_languages"])
        values["enabled_languages"] = tuple(values["enabled_languages"])
        values["guest_memory_profiles"] = tuple(values["guest_memory_profiles"])
        values["guest_cpu_profiles"] = tuple(values["guest_cpu_profiles"])
        return cls(**values)


@dataclass(frozen=True)
class Quota:
    used_units: int
    limit_units: int
    active_count: int
    active_limit: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Quota:
        return cls(**{key: int(data[key]) for key in cls.__dataclass_fields__})
