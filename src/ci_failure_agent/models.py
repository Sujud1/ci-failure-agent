"""Core data model shared by parsers, clustering, the agent and reporters."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Category(str, Enum):
    CODE_BUG = "code_bug"
    TEST_BUG = "test_bug"
    FLAKY = "flaky"
    ENVIRONMENT = "environment"
    DEPENDENCY = "dependency"
    UNKNOWN = "unknown"

    @classmethod
    def parse(cls, value: str | None) -> Category:
        if not value:
            return cls.UNKNOWN
        norm = value.strip().lower().replace(" ", "_").replace("-", "_")
        aliases = {
            "bug": cls.CODE_BUG,
            "code": cls.CODE_BUG,
            "test": cls.TEST_BUG,
            "env": cls.ENVIRONMENT,
            "infra": cls.ENVIRONMENT,
            "infrastructure": cls.ENVIRONMENT,
            "deps": cls.DEPENDENCY,
            "dependencies": cls.DEPENDENCY,
        }
        if norm in aliases:
            return aliases[norm]
        try:
            return cls(norm)
        except ValueError:
            return cls.UNKNOWN


@dataclass
class Failure:
    """A single failing test (or collection/setup error)."""

    test_id: str
    error_type: str = ""
    message: str = ""
    stack_trace: str = ""
    file: str | None = None
    line: int | None = None
    kind: str = "failure"  # failure | error | skipped-error
    source: str = ""  # which report/log it came from

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Failure:
        return cls(**{k: d.get(k) for k in cls.__dataclass_fields__ if k in d})


@dataclass
class Cluster:
    """A group of failures believed to share one root cause."""

    id: int
    signature: str
    failures: list[Failure] = field(default_factory=list)

    @property
    def size(self) -> int:
        return len(self.failures)

    @property
    def representative(self) -> Failure:
        return self.failures[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "signature": self.signature,
            "size": self.size,
            "failures": [f.to_dict() for f in self.failures],
        }


@dataclass
class Verdict:
    """The agent's conclusion for one cluster."""

    root_cause: str
    category: Category
    confidence: float
    suggested_fix: str
    evidence: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["category"] = self.category.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Verdict:
        try:
            conf = float(d.get("confidence", 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        return cls(
            root_cause=str(d.get("root_cause", "")).strip() or "Unknown",
            category=Category.parse(d.get("category")),
            confidence=max(0.0, min(1.0, conf)),
            suggested_fix=str(d.get("suggested_fix", "")).strip(),
            evidence=[str(x) for x in (d.get("evidence") or [])],
            files=[str(x) for x in (d.get("files") or [])],
        )
