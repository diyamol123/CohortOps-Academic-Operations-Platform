# P1 Architecture Decisions and Execution Tracker

Review basis: Maintainer P1 Final Acceptance Review, 2026-11-29

Status: Accepted limitations recorded for phase-based remediation. These entries do not authorize work outside the approved phase.

## AD-01 — Identity-provider group mapping

- Decision: Limited deferral accepted for P1.
- Current P1 control: Explicit institution- and team-scoped access grants.
- Security requirement: Unmapped identity-provider groups must never grant permissions. Delegated authorization, revocation, tenant isolation and privilege-escalation prevention remain enforced.
- Limitation / impact: Administrators cannot manage local permissions through identity-provider group mappings. Explicit scoped grants remain necessary.
- Remediation phase / gate: P5 latest closure gate.
- Owner: Project / architecture owner.
- Status: Accepted limitation; remediation deferred.

## AD-02 — Managed secret-store integration

- Decision: Deferred to P2.
- Current P1 control: Secure secret references; secrets must not be exposed through configuration responses, logs or audit records.
- Limitation / impact: P1 remains limited to the approved sample/demo and configured secret-reference approach. Live institutional connector use is not approved until managed secret-store integration is completed.
- Remediation phase / gate: P2, before enabling live institutional connector use.
- Owner: Connector / security implementation owner.
- Status: Accepted limitation; remediation deferred.

## AD-03 — Identity merging and reconciliation

- Decision: Proposal-and-approval workflow accepted for P1.
- Current P1 control: Ambiguous identities must not be silently merged or misassociated.
- Limitation / impact: P1 records proposals and decisions but does not merge identity records.
- Remediation phase / gate: P2 identity reconciliation work.
- Owner: Identity / reconciliation implementation owner.
- Status: Accepted limitation; further reconciliation deferred.

## Execution boundaries

- These decisions record the maintainer-approved P1 limitations and remediation phases.
- No production credentials or live institutional connector readiness are implied.
- No P2 implementation is included in the P1 baseline.
- Any change to these decisions requires maintainer authorization.
