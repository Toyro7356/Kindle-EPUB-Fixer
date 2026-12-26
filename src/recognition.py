"""Human-readable evidence for deterministic rules, shared by all clients."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Recognition:
    confidence: Literal["high", "medium", "low"]
    basis: str
    conflicts: tuple[str, ...] = ()

    @property
    def summary(self) -> str:
        level = {"high": "高", "medium": "中", "low": "低"}[self.confidence]
        parts = [f"置信度{level}", self.basis]
        parts.extend(f"请核对 · {warning}" for warning in self.conflicts)
        return " · ".join(parts)

    def payload(self) -> dict:
        return {"confidence": self.confidence, "basis": self.basis,
                "conflicts": list(self.conflicts), "summary": self.summary}
