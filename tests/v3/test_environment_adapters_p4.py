"""P4 shared environment-adapter contract tests and dependency boundaries."""
from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from amxfl import AMXFL
from amxfl.core.registry import AgentRegistry
from amxfl.governance import (
    DataGovernancePolicy,
    LearnerDataGovernor,
    Principal,
    TokenAuthenticator,
)
from amxfl.integration.environment import (
    EnvironmentEvent,
    EnvironmentOutbound,
    EnvironmentTurnResult,
    StructuredEventAdapter,
)
from amxfl.integration.webxr import WebXRGateway
from amxfl.integration.webxr_v3 import WebXRV3Adapter
from tests.helpers import make_agents, make_assessment
from tests.v3.support.adapter_contract import run_environment_adapter_contract
from tests.v3.support.rar import (
    RarWorkflowTurnProcessor,
    make_rar_supervisor,
    seed_session,
)


class _StubTurnProcessor:
    """Deterministic turn boundary stand-in for the non-WebXR adapter suite."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def process_turn(
        self,
        *,
        session_id: str,
        learner_id: str,
        text: str,
        metadata: Mapping[str, Any],
        answer_keys: tuple[str, ...],
        constraints: Mapping[str, Any],
        principal: Principal,
        consent_id: str | None,
    ) -> EnvironmentTurnResult:
        self.calls.append(
            {
                "session_id": session_id,
                "learner_id": learner_id,
                "text": text,
                "principal_id": principal.principal_id,
                "consent_id": consent_id,
            }
        )
        return EnvironmentTurnResult(
            status="delivered",
            response_text="What operation would remove the constant term?",
            intervention_id="rar.reflective_questioning",
            validation_report_id="val-report-1",
            turn_id="turn-1",
            trace_id="trace-1",
        )


def _governor() -> LearnerDataGovernor:
    return LearnerDataGovernor(
        DataGovernancePolicy(),
        authenticator=TokenAuthenticator.from_tokens(
            {
                "alice-token": Principal(principal_id="alice", roles=("learner",)),
                "bob-token": Principal(principal_id="bob", roles=("learner",)),
                "mod-token": Principal(principal_id="mod1", roles=("moderator",)),
            }
        ),
    )


def _webxr_adapter(
    governor: LearnerDataGovernor,
) -> tuple[WebXRV3Adapter, WebXRGateway]:
    moderator, tutor = make_agents(
        moderator_default=make_assessment(),
        tutor_default={
            "response_text": "What operation would remove the constant term?"
        },
    )
    registry = AgentRegistry()
    registry.register(moderator)
    registry.register(tutor)
    framework = AMXFL(registry=registry, governor=governor)
    gateway = WebXRGateway(framework)
    return WebXRV3Adapter(gateway), gateway


async def test_webxr_v3_adapter_passes_shared_environment_adapter_contract() -> None:
    governor = _governor()
    adapter, gateway = _webxr_adapter(governor)
    assert adapter.adapter_id == "webxr"
    assert adapter.connection_count == gateway.connection_count
    await run_environment_adapter_contract(adapter=adapter, governor=governor)


async def test_structured_event_adapter_passes_same_contract_without_webxr() -> None:
    governor = _governor()
    processor = _StubTurnProcessor()
    adapter = StructuredEventAdapter(
        governor=governor,
        turn_processor=processor,
    )
    assert adapter.adapter_id == "structured_events"
    assert not isinstance(adapter, WebXRV3Adapter)
    await run_environment_adapter_contract(adapter=adapter, governor=governor)
    assert len(processor.calls) == 1
    assert processor.calls[0]["learner_id"] == "alice"
    assert processor.calls[0]["principal_id"] == "alice"
    assert processor.calls[0]["consent_id"] is not None


async def test_structured_event_adapter_runs_end_to_end_rar_workflow_contract() -> None:
    governor = _governor()
    supervisor, _, policy_journal, _ = make_rar_supervisor()
    objective = "Solve 2x + 3 = 11"
    await seed_session(supervisor, session_id="sess-a", objective=objective)
    processor = RarWorkflowTurnProcessor(
        supervisor, objectives={"sess-a": objective}
    )
    adapter = StructuredEventAdapter(governor=governor, turn_processor=processor)

    await run_environment_adapter_contract(
        adapter=adapter,
        governor=governor,
        expected_response=None,
        expected_response_prefix=f"For the objective '{objective}'",
    )

    assert processor.calls == 1
    assert await supervisor.journal.verify_chain("run_adapter_1")
    snapshots = await supervisor.state_manager.list_snapshots()
    session_snapshot = next(item for item in snapshots if item.key == "session:sess-a")
    assert session_snapshot.revision == 2
    assert session_snapshot.value["last_intervention_id"] == "rar.reflective_questioning"
    assert len(session_snapshot.value["rar_outcomes"]) == 1
    assert session_snapshot.value["rar_outcomes"][0]["valid"] is True
    await supervisor.state_manager.verify_rebuild("run_adapter_1")

    policy_events = await policy_journal.events("run_adapter_1")
    assert len(policy_events) == 1
    assert policy_events[0].details["decision"] == "allow"
    dumped_policy = " ".join(event.model_dump_json() for event in policy_events)
    assert "Can you just give me the answer?" not in dumped_policy
    assert "learner@example.test" not in dumped_policy
    assert "sk-secret" not in dumped_policy


async def test_adapters_accept_typed_events_and_fail_closed_on_exceptions() -> None:
    class _CrashingProcessor:
        async def process_turn(
            self,
            *,
            session_id: str,
            learner_id: str,
            text: str,
            metadata: Mapping[str, Any],
            answer_keys: tuple[str, ...],
            constraints: Mapping[str, Any],
            principal: Principal,
            consent_id: str | None,
        ) -> EnvironmentTurnResult:
            raise RuntimeError(f"secret text {text}")

    governor = _governor()
    adapter = StructuredEventAdapter(
        governor=governor, turn_processor=_CrashingProcessor()
    )
    consent = await governor.grant_consent(learner_id="alice", session_id="sess-e")
    joined = await adapter.handle(
        "conn-e",
        EnvironmentEvent(
            type="join",
            session_id="sess-e",
            learner_id="alice",
            token="alice-token",
            consent_id=consent.consent_id,
            learning_objective="Solve 2x + 3 = 11",
            environment="cli",
        ),
    )
    assert isinstance(joined, EnvironmentOutbound)
    assert joined.type == "joined"

    response = await adapter.handle(
        "conn-e",
        EnvironmentEvent(
            type="chat", text="private learner message", metadata={"token": "hidden"}
        ),
    )
    assert response.type == "error"
    assert response.error is not None
    assert response.error.code == "gateway_error"
    dumped = response.model_dump_json()
    assert "private learner message" not in dumped
    assert "hidden" not in dumped


def _imports_for(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
    return modules


def _v3_core_paths() -> tuple[Path, ...]:
    root = Path("src/amxfl")
    paths: list[Path] = []
    for directory in ("coordination", "runtime", "state", "policies", "context"):
        paths.extend(sorted((root / directory).glob("*.py")))
    paths.append(root / "integration" / "environment.py")
    return tuple(paths)


def test_v3_core_imports_no_rar_agents_domain_or_webxr_modules() -> None:
    forbidden_prefixes = (
        "amxfl.agents",
        "amxfl.domains",
        "amxfl.integration",
    )
    offenders: dict[str, list[str]] = {}
    for path in _v3_core_paths():
        bad = sorted(
            module
            for module in _imports_for(path)
            if any(
                module == prefix or module.startswith(prefix + ".")
                for prefix in forbidden_prefixes
            )
        )
        if bad:
            offenders[str(path)] = bad
    assert offenders == {}


def test_v3_adapter_modules_respect_domain_boundaries() -> None:
    environment_imports = _imports_for(Path("src/amxfl/integration/environment.py"))
    for module in environment_imports:
        assert not module.startswith("amxfl.domains")
        assert not module.startswith("amxfl.agents")
        assert not module.startswith("amxfl.integration.webxr")

    webxr_imports = _imports_for(Path("src/amxfl/integration/webxr_v3.py"))
    for module in webxr_imports:
        assert not module.startswith("amxfl.domains")
        assert not module.startswith("amxfl.agents")

    rar_imports = _imports_for(Path("src/amxfl/domains/rar/workflow.py"))
    assert "amxfl.runtime.workflow" in rar_imports
    assert "amxfl.coordination" in rar_imports


def test_existing_2_0_integration_exports_remain_unchanged() -> None:
    from amxfl.integration import WebXRGateway as LegacyGateway
    from amxfl.integration import (
        WebXRMessage,
        WebXROutbound,
    )

    assert LegacyGateway is WebXRGateway
    assert WebXRMessage is not None
    assert WebXROutbound is not None
    assert not hasattr(__import__("amxfl.integration", fromlist=["*"]), "WebXRV3Adapter")


def test_rar_domain_modules_do_not_import_webxr_or_environment_adapters() -> None:
    for path in sorted(Path("src/amxfl/domains/rar").glob("*.py")):
        for module in _imports_for(path):
            assert not module.startswith("amxfl.integration")
