"""Versioned intervention taxonomy and catalog validation."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, ValidationError

from amxfl.core.contracts import StrictModel
from amxfl.core.errors import ConfigurationError

DEFAULT_KNOWN_CHECK_IDS = frozenset(
    {
        "intended_intervention",
        "answer_leakage",
        "misconception_targeting",
        "evidence_grounding",
        "constraints",
    }
)


class CatalogValidationError(ConfigurationError):
    code = "catalog_validation_error"


class ValidationCriterion(StrictModel):
    check_id: str
    required: bool = True
    params: dict[str, Any] = Field(default_factory=dict)


class InterventionDefinition(StrictModel):
    intervention_id: str
    version: str
    name: str
    purpose: str
    trigger_conditions: tuple[str, ...]
    preconditions: tuple[str, ...]
    intended_outcome: str
    applicable_policy_ids: tuple[str, ...]
    target_agent_role: str
    validation_criteria: tuple[ValidationCriterion, ...]
    fallback_intervention_id: str | None = None


class InterventionCatalog(StrictModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    taxonomy_id: str = "rar"
    taxonomy_version: str
    entries: tuple[InterventionDefinition, ...]


class InterventionRegistry:
    """Validated, immutable-at-runtime registry of versioned interventions."""

    def __init__(
        self,
        catalog: InterventionCatalog,
        *,
        known_check_ids: Iterable[str] = DEFAULT_KNOWN_CHECK_IDS,
    ) -> None:
        self.catalog = catalog
        self.taxonomy_id = catalog.taxonomy_id
        self.taxonomy_version = catalog.taxonomy_version
        self.known_check_ids = frozenset(known_check_ids)
        self.config_hash = self._hash_catalog(catalog)
        self._by_id: dict[tuple[str, str], InterventionDefinition] = {}
        self._latest: dict[str, InterventionDefinition] = {}
        self._validate_entries(catalog.entries, validate_checks=True)

    @staticmethod
    def _hash_catalog(catalog: InterventionCatalog) -> str:
        payload = catalog.model_dump(mode="json")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _validate_entries(
        self,
        entries: Iterable[InterventionDefinition],
        *,
        validate_checks: bool,
    ) -> None:
        seen: set[tuple[str, str]] = set()
        for entry in entries:
            key = (entry.intervention_id, entry.version)
            if key in seen:
                raise CatalogValidationError(
                    f"Duplicate intervention {entry.intervention_id!r} version {entry.version!r}"
                )
            seen.add(key)
            for criterion in entry.validation_criteria:
                if validate_checks and criterion.check_id not in self.known_check_ids:
                    raise CatalogValidationError(
                        f"Unknown validation check {criterion.check_id!r} on "
                        f"{entry.intervention_id!r}"
                    )
        for entry in entries:
            if entry.fallback_intervention_id is not None:
                if not any(
                    i == entry.fallback_intervention_id for i, _ in seen
                ):
                    raise CatalogValidationError(
                        f"Fallback {entry.fallback_intervention_id!r} for "
                        f"{entry.intervention_id!r} does not exist in catalog"
                    )
        # Detect fallback cycles on each version.
        for entry in entries:
            seen_cycle: list[str] = []
            current: InterventionDefinition | None = entry
            while current is not None and current.fallback_intervention_id:
                if current.intervention_id in seen_cycle:
                    raise CatalogValidationError(
                        f"Fallback cycle detected involving {current.intervention_id!r}"
                    )
                seen_cycle.append(current.intervention_id)
                nxt_id = current.fallback_intervention_id
                nxt = next(
                    (
                        e
                        for e in entries
                        if e.intervention_id == nxt_id and e.version == entry.version
                    ),
                    None,
                )
                if nxt is None:
                    # version-agnostic resolution fallback
                    nxt = next((e for e in entries if e.intervention_id == nxt_id), None)
                current = nxt
            if current is not None and current.intervention_id in seen_cycle:
                raise CatalogValidationError(
                    f"Fallback cycle detected involving {current.intervention_id!r}"
                )

    def _index(self) -> None:
        if self._by_id:
            return
        for entry in self.catalog.entries:
            self._by_id[(entry.intervention_id, entry.version)] = entry
            current = self._latest.get(entry.intervention_id)
            if current is None or entry.version > current.version:
                self._latest[entry.intervention_id] = entry

    def get(
        self, intervention_id: str, version: str | None = None
    ) -> InterventionDefinition:
        self._index()
        if version is not None:
            try:
                return self._by_id[(intervention_id, version)]
            except KeyError as exc:
                raise CatalogValidationError(
                    f"Unknown intervention {intervention_id!r} version {version!r}"
                ) from exc
        try:
            return self._latest[intervention_id]
        except KeyError as exc:
            raise CatalogValidationError(
                f"Unknown intervention {intervention_id!r}"
            ) from exc

    def entries(self) -> tuple[InterventionDefinition, ...]:
        return self.catalog.entries

    def fallback_chain(self, intervention_id: str, version: str | None = None) -> tuple[str, ...]:
        chain: list[str] = []
        current = self.get(intervention_id, version)
        seen: set[str] = set()
        while current.fallback_intervention_id is not None:
            if current.intervention_id in seen:
                raise CatalogValidationError(f"Fallback cycle at {current.intervention_id!r}")
            seen.add(current.intervention_id)
            chain.append(current.fallback_intervention_id)
            current = self.get(current.fallback_intervention_id)
        return tuple(chain)


def load_catalog_dict(data: dict[str, Any]) -> InterventionRegistry:
    try:
        catalog = InterventionCatalog.model_validate(data)
    except ValidationError as exc:
        raise CatalogValidationError(f"Invalid intervention catalog: {exc}") from exc
    return InterventionRegistry(catalog)


def load_catalog_yaml(path: Path) -> InterventionRegistry:
    try:
        import yaml
    except ImportError as exc:
        raise CatalogValidationError("pyyaml is required to load the YAML catalog") from exc
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise CatalogValidationError("Catalog YAML must contain a mapping")
    return load_catalog_dict(raw)


def default_catalog_path() -> Path:
    return Path(__file__).resolve().parent / "catalog" / "rar_v1.yaml"


def load_default_catalog() -> InterventionRegistry:
    return load_catalog_yaml(default_catalog_path())
