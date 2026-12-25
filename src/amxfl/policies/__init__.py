"""Policy engine, deterministic rules, versioned taxonomy, and P3 layered policies.

The existing 2.0 modules (``engine``, ``rules``, ``models``, ``interventions``) remain
unchanged. The P3 layered subsystem is exported below for additive use.
"""
from amxfl.policies.audit import (
    PolicyDecisionService,
    PolicyJournalPort,
    policy_decision_journal_draft,
    verify_policy_decision_record,
)
from amxfl.policies.bridge import evidence_content_hash, policy_input_from_context
from amxfl.policies.evaluator import LayeredPolicyEvaluator
from amxfl.policies.explanation import (
    derive_explanation,
    explanation_hash,
    verify_explanation,
    with_explanation,
)
from amxfl.policies.layered import (
    LAYERS,
    POLICY_SCHEMA_VERSION,
    ActionAlternative,
    AdaptiveCandidate,
    AdaptivePolicy,
    ContextCondition,
    ContextualPolicy,
    EvidenceReference,
    LayeredPolicy,
    PolicyCandidate,
    PolicyContextRef,
    PolicyDecisionRecord,
    PolicyError,
    PolicyEvaluationInput,
    PolicyEvaluationReport,
    PolicyPromotionError,
    PolicyRegistryError,
    PolicyVersionRecord,
    RuleOutcomeRecord,
    StaticPolicy,
    UncertaintyInfo,
    compute_candidate_hash,
)
from amxfl.policies.registry import PolicyRegistry, version_key

__all__ = [
    "LAYERS",
    "POLICY_SCHEMA_VERSION",
    "ActionAlternative",
    "AdaptiveCandidate",
    "AdaptivePolicy",
    "ContextCondition",
    "ContextualPolicy",
    "EvidenceReference",
    "LayeredPolicy",
    "LayeredPolicyEvaluator",
    "PolicyCandidate",
    "PolicyContextRef",
    "PolicyDecisionRecord",
    "PolicyDecisionService",
    "PolicyError",
    "PolicyEvaluationInput",
    "PolicyEvaluationReport",
    "PolicyJournalPort",
    "PolicyPromotionError",
    "PolicyRegistry",
    "PolicyRegistryError",
    "PolicyVersionRecord",
    "RuleOutcomeRecord",
    "StaticPolicy",
    "UncertaintyInfo",
    "compute_candidate_hash",
    "derive_explanation",
    "evidence_content_hash",
    "explanation_hash",
    "policy_decision_journal_draft",
    "policy_input_from_context",
    "verify_explanation",
    "verify_policy_decision_record",
    "version_key",
    "with_explanation",
]
