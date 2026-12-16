from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any


@dataclass
class BodySettings:
    material: dict = field(default_factory=dict)
    conditions: dict = field(default_factory=dict)
    load: dict = field(default_factory=dict)
    support: dict = field(default_factory=dict)
    calculation: dict = field(default_factory=dict)
    nominal_thickness_mm: float | None = None
    nominal_confirmed: bool = False
    draft_axis: list[float] | None = None
    draft_confirmed: bool = False
    rib_height_branch: str = "3tr"


@dataclass
class Feature:
    id: str
    body_id: str
    kind: str
    face_ids: list[int] = field(default_factory=list)
    dimensions: dict = field(default_factory=dict)
    original_dimensions: dict = field(default_factory=dict)
    evidence: str = ""
    state: str = "candidate"
    origin: str = "auto"


@dataclass
class Finding:
    id: str
    body_id: str
    title: str
    status: str
    measured: str = ""
    suggestion: str = ""
    formula: str = ""
    source: str = ""
    conditions: str = ""
    feature_id: str = ""
    face_ids: list[int] = field(default_factory=list)


@dataclass
class Body:
    id: str
    name: str
    kind: str
    definition_id: str = ""
    instance_path: str = ""
    color: list[float] = field(default_factory=lambda: [0.58, 0.68, 0.75])
    visible: bool = True
    included: bool = True
    valid: bool = True
    bbox: list[float] = field(default_factory=list)
    area_mm2: float | None = 0.0
    volume_mm3: float | None = None
    face_count: int = 0
    face_fingerprints: list[str] = field(default_factory=list)
    settings: BodySettings = field(default_factory=BodySettings)
    features: list[Feature] = field(default_factory=list)
    thickness: dict = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    calculation_result: dict = field(default_factory=dict)
    stale: bool = False

    @property
    def dimensions(self) -> list[float]:
        return [self.bbox[i + 3] - self.bbox[i] for i in range(3)] if self.bbox else []


@dataclass
class Project:
    source_name: str = ""
    source_path: str = ""
    source_sha256: str = ""
    source_units: list[str] = field(default_factory=list)
    unit_override: str | None = None
    bodies: list[Body] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    geometry_version: str = ""
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Project:
        if data.get("schema_version", 1) != 1:
            raise ValueError("不支持此项目版本")
        project = cls(**{f.name: data[f.name] for f in fields(cls) if f.name in data and f.name != "bodies"})
        for item in data.get("bodies", []):
            body = Body(**{f.name: item[f.name] for f in fields(Body) if f.name in item and f.name not in {"settings", "features", "findings"}})
            body.settings = BodySettings(**{f.name: item["settings"][f.name] for f in fields(BodySettings) if f.name in item.get("settings", {})})
            body.features = [Feature(**v) for v in item.get("features", [])]
            body.findings = [Finding(**v) for v in item.get("findings", [])]
            project.bodies.append(body)
        if len({b.id for b in project.bodies}) != len(project.bodies):
            raise ValueError("实体实例 ID 重复")
        return project
