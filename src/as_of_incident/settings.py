"""Facts about the case that do not come from telemetry."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CaseSettings:
    title: str
    timezone: str
    window_start: str
    window_end: str
    org_label: str
    trusted_hosts: tuple[str, ...]
    internal_domains: tuple[str, ...]

    @classmethod
    def load(cls, path: Path) -> CaseSettings:
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        raw["trusted_hosts"] = tuple(raw["trusted_hosts"])
        raw["internal_domains"] = tuple(raw["internal_domains"])
        return cls(**raw)

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
