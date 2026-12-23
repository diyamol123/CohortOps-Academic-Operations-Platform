"""P1 database model registry."""

from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.learners import (
    Enrollment,
    Learner,
    LearnerSourceAlias,
)
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.signals import Signal
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.access import AccessGrant, AccessGrantEvent, UserIdentity

__all__ = [
    "AccessGrantEvent",
    "AccessGrant",
    "UserIdentity",
    "Institution",
    "Program",
    "Cohort",
    "Learner",
    "Enrollment",
    "LearnerSourceAlias",
    "Connector",
    "LearningEvent",
    "LearningEventRevision",
    "Signal",
    "SupportCase",
    "CaseEvent",
    "FollowUp",
]

from backend.app.models.teams import Team
__all__.append("Team")

from backend.app.models.idempotency import IdempotencyRecord
__all__.append("IdempotencyRecord")

from backend.app.models.findings import Finding, FindingRevision, FindingMembership

__all__.extend(["Finding", "FindingRevision", "FindingMembership"])


from backend.app.models.proposals import Proposal, ProposalApproval, ProposalApprovalTarget
__all__.extend(["Proposal", "ProposalApproval", "ProposalApprovalTarget"])

from backend.app.models.interventions import Intervention, OutcomeObservation
__all__.extend(["Intervention", "OutcomeObservation"])

from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
    ConfigurationEvent,
)
__all__.extend([
    "Configuration",
    "ConfigurationRevision",
    "ConfigurationEvent",
])

from backend.app.models.workflow_audit import WorkflowAuditRecord
__all__.append("WorkflowAuditRecord")


from backend.app.models.c02_controls import (
    WorkloadQuotaPolicy,
    WorkloadQuotaUsage,
    ConnectorRefreshRun,
    IdentityReconciliationProposal,
)

__all__.extend([
    "WorkloadQuotaPolicy",
    "WorkloadQuotaUsage",
    "ConnectorRefreshRun",
    "IdentityReconciliationProposal",
])

from backend.app.models.p2_monitoring import (
    ConnectorCheckpoint,
    ConnectorQuarantineRecord,
    ConnectorFeedHealth,
    SupportPolicyRun,
)

__all__.extend([
    "ConnectorCheckpoint",
    "ConnectorQuarantineRecord",
    "ConnectorFeedHealth",
    "SupportPolicyRun",
])

from backend.app.models.identity_recovery import IdentityRecoveryEvent
__all__.append("IdentityRecoveryEvent")

from backend.app.models.c02_controls import QuotaPolicyBootstrapEvent

from backend.app.models.p5_outcomes import (
    IdpGroupMapping,
    IdpGroupMappingEvent,
    OperationalReadinessRecord,
    OutcomeWindow,
    RetentionPolicy,
)
__all__.extend([
    "OutcomeWindow",
    "IdpGroupMapping",
    "IdpGroupMappingEvent",
    "RetentionPolicy",
    "OperationalReadinessRecord",
])

from backend.app.models.agent_run import AgentRun
__all__.append("AgentRun")

from backend.app.models.case_briefs import CaseBrief
__all__.append("CaseBrief")

from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
__all__.append("P3TriggerOutbox")

from backend.app.models.provider_approval import ProviderApprovalEvent
__all__.append("ProviderApprovalEvent")

from backend.app.models.agent_run_quota import AgentRunQuotaReservation
__all__.append("AgentRunQuotaReservation")

from backend.app.models.agent_run_results import AgentRunResult
__all__.append("AgentRunResult")

from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    InterventionDeliveryAttempt,
    LearnerConsent,
)
__all__.extend([
    "LearnerConsent",
    "ActionCommand",
    "ActionCommandTarget",
    "InterventionDeliveryAttempt",
])
