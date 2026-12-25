"""AMX-FL core framework.

M1 provides typed contracts, agents, events, registry, state store, and
provider abstractions. M2 adds deterministic orchestration, policy governance,
intervention taxonomy, response validation, recovery, and decision tracing.
M3 adds evidence-aware retrieval, specialized pedagogical agents, deterministic
equity monitoring, and advisory pedagogical evaluation.
M4 adds deterministic versioned evaluation/statistics v2 tooling.
M5 adds learner-data governance (auth, consent, retention, redaction, audit)
and a transport-agnostic WebXR gateway adapter.
"""
__version__ = "3.0.0"
AMXFL_VERSION = __version__

from amxfl.agents import (
    EquityMonitor,
    EquityReport,
    LearningTutor,
    PedagogicalEvaluation,
    PedagogicalEvaluator,
    RARModerator,
    compute_equity_report,
)
from amxfl.coordination import (
    CapabilityDescriptor,
    CapabilityRegistry,
    CoordinationManager,
    TaskContract,
)
from amxfl.runtime import (
    RuntimeSupervisor,
    WorkflowSpec,
    replay_and_compare,
)
from amxfl.state import (
    StateEnvelope,
    StateManager,
    StateProposal,
)
from amxfl.policies import (
    LayeredPolicyEvaluator,
    PolicyDecisionService,
)
from amxfl.domains.rar import (
    RarWorkflowInput,
    build_rar_workflow,
)
from amxfl.experiments import (
    run_config,
    run_s2_fixture,
    run_s3_rar_fixture,
)
from amxfl.core.agent import BaseAgent, ValidationResult
from amxfl.core.context import AgentContext, TurnRequest, TurnResult
from amxfl.core.contracts import (
    AgentCapabilities,
    AgentConfig,
    AgentError,
    AgentRequest,
    AgentResponse,
    EvidenceItem,
    GeneratedResponse,
    StateValue,
    StrictModel,
    TokenUsage,
    new_id,
    utcnow,
)
from amxfl.core.errors import (
    AMXFLError,
    AgentNotFoundError,
    ConfigurationError,
    DuplicateAgentError,
    FailureCode,
    RoleResolutionError,
    StateNotFoundError,
    StateStoreError,
)
from amxfl.core.events import (
    Event,
    EventBus,
    EventPublishFailure,
    EventPublishReport,
    EventType,
)
from amxfl.core.registry import AgentDescriptor, AgentRegistry
from amxfl.core.state import (
    GroupState,
    InteractionTurn,
    LearnerState,
    Provenance,
    SessionState,
)
from amxfl.core.store import InMemorySessionStore, SessionStore
from amxfl.framework import AMXFL, AMXFLSession
from amxfl.governance import (
    ConsentRecord,
    ConsentRegistry,
    DataGovernancePolicy,
    GovernanceAuditEvent,
    GovernanceError,
    LearnerDataGovernor,
    Principal,
    TokenAuthenticator,
)
from amxfl.integration import (
    WebXRGateway,
    WebXRMessage,
    WebXROutbound,
    WebXRError,
)
from amxfl.knowledge import (
    EvidenceRetriever,
    InMemoryKnowledgeSource,
    KnowledgeDocument,
    KnowledgeSource,
    RetrievalEvaluation,
    RetrievalQuery,
    RetrievalResult,
    RetrievalStrategy,
    Retriever,
    TokenOverlapStrategy,
    evaluate_retrieval,
)
from amxfl.observability.tracing import (
    DecisionTrace,
    InMemoryTraceSink,
    JsonlTraceSink,
    TraceBuilder,
    TraceStep,
    canonical_hash,
)
from amxfl.orchestration.engine import EngineConfig, OrchestrationEngine
from amxfl.orchestration.recovery import RecoveryAction, RecoveryDecision, RecoveryPolicy
from amxfl.policies.engine import PolicyEngine
from amxfl.policies.interventions import (
    CatalogValidationError,
    InterventionCatalog,
    InterventionDefinition,
    InterventionRegistry,
    ValidationCriterion,
    load_catalog_dict,
    load_catalog_yaml,
    load_default_catalog,
)
from amxfl.policies.models import (
    PolicyContext,
    PolicyDecision,
    RuleOutcome,
    SituationAssessment,
)
from amxfl.policies.rules import PolicyRule
from amxfl.providers.base import (
    ChatMessage,
    CompletionRequest,
    CompletionResponse,
    ModelProvider,
    ProviderAuthError,
    ProviderConfigurationError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from amxfl.providers.fake import FakeProvider
from amxfl.validation.checks import ResponseCheck
from amxfl.validation.models import (
    CheckResult,
    ResponseValidationReport,
    ResponseValidationRequest,
)
from amxfl.validation.validator import CompositeResponseValidator

__all__ = [
    "AMXFL_VERSION",
    "AMXFL",
    "AMXFLSession",
    "AMXFLError",
    "AgentCapabilities",
    "AgentConfig",
    "AgentContext",
    "AgentDescriptor",
    "AgentError",
    "AgentNotFoundError",
    "AgentRegistry",
    "AgentRequest",
    "AgentResponse",
    "BaseAgent",
    "CatalogValidationError",
    "ChatMessage",
    "CheckResult",
    "CompletionRequest",
    "CompletionResponse",
    "CompositeResponseValidator",
    "ConfigurationError",
    "ConsentRecord",
    "ConsentRegistry",
    "DataGovernancePolicy",
    "DecisionTrace",
    "DuplicateAgentError",
    "EngineConfig",
    "EquityMonitor",
    "EquityReport",
    "EvidenceRetriever",
    "Event",
    "EventBus",
    "EventPublishFailure",
    "EventPublishReport",
    "EventType",
    "EvidenceItem",
    "FailureCode",
    "FakeProvider",
    "GeneratedResponse",
    "GovernanceAuditEvent",
    "GovernanceError",
    "GroupState",
    "InMemoryKnowledgeSource",
    "InMemorySessionStore",
    "InMemoryTraceSink",
    "InteractionTurn",
    "InterventionCatalog",
    "InterventionDefinition",
    "InterventionRegistry",
    "JsonlTraceSink",
    "KnowledgeDocument",
    "KnowledgeSource",
    "LearnerDataGovernor",
    "LearningTutor",
    "LearnerState",
    "Principal",
    "TokenAuthenticator",
    "ModelProvider",
    "OrchestrationEngine",
    "PolicyContext",
    "PedagogicalEvaluation",
    "PedagogicalEvaluator",
    "PolicyDecision",
    "PolicyEngine",
    "PolicyRule",
    "Provenance",
    "ProviderAuthError",
    "ProviderConfigurationError",
    "ProviderError",
    "ProviderRateLimitError",
    "ProviderResponseError",
    "ProviderTimeoutError",
    "RARModerator",
    "RecoveryAction",
    "RecoveryDecision",
    "RecoveryPolicy",
    "ResponseCheck",
    "ResponseValidationReport",
    "ResponseValidationRequest",
    "RetrievalEvaluation",
    "RetrievalQuery",
    "RetrievalResult",
    "RetrievalStrategy",
    "Retriever",
    "RoleResolutionError",
    "RuleOutcome",
    "SessionState",
    "SessionStore",
    "SituationAssessment",
    "StateNotFoundError",
    "StateStoreError",
    "StateValue",
    "StrictModel",
    "TokenOverlapStrategy",
    "TokenUsage",
    "TraceBuilder",
    "TraceStep",
    "TurnRequest",
    "TurnResult",
    "ValidationCriterion",
    "ValidationResult",
    "WebXRGateway",
    "WebXRMessage",
    "WebXROutbound",
    "WebXRError",
    "canonical_hash",
    "compute_equity_report",
    "evaluate_retrieval",
    "load_catalog_dict",
    "load_catalog_yaml",
    "load_default_catalog",
    "new_id",
    "utcnow",
    "__version__",
    "CapabilityDescriptor",
    "CapabilityRegistry",
    "CoordinationManager",
    "TaskContract",
    "RuntimeSupervisor",
    "WorkflowSpec",
    "replay_and_compare",
    "StateEnvelope",
    "StateManager",
    "StateProposal",
    "LayeredPolicyEvaluator",
    "PolicyDecisionService",
    "RarWorkflowInput",
    "build_rar_workflow",
    "run_config",
    "run_s2_fixture",
    "run_s3_rar_fixture",
]
