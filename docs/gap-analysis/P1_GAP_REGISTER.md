# P1 Assessment Gap Register — Corrected Follow-up

**Project:** AA004 — Student Support Case Prioritization
**Assessed commit:** e16c66eb0c2ff50e2c976f54a9179ea8cd016396
**Assessed branch:** p1-database-foundation
**Assessment:** P1 UI/UX and Product Experience Assessment

## Scope and classification

The Product Bible and Phase 1.4 Implementation Plan remain the source of truth for P1 acceptance.

The Product Bible's expected MVP UI includes:
- Case summary and indicator cards
- Agent execution trace
- Priority score
- Recommended next action
- Explanation and audit evidence

The Phase 1.4 plan specifies five deterministic agents executing sequentially. It explicitly excludes LangGraph and LLMs from P1. These technologies belong to later phases.

The additional workspace requirements raised during the assessment are recorded as product-experience findings. They are not automatically treated as failures of the original P1 acceptance criteria.

Each functional finding identifies its originating phase and uses one of the assessment classifications:
- Backend capability implemented but UI exposure incomplete
- Functionality partially implemented
- Mandatory functionality not implemented
- Optional usability enhancement

Backend capability and frontend exposure are assessed separately.

## P1-GAP-001 — Operations dashboard drill-down

**Originating phase:** P1 — UI/UX and Product Experience Assessment
**Expected behaviour:** Dashboard metrics should support meaningful drill-down while retaining institution, program and cohort scope.
**Current implementation and limitation:** Operations summary, scope-related authorization and filtered case-list capability are recorded in the P1 closure evidence. Consistent metric-to-detail dashboard drill-down with preserved filters was not demonstrated.
**Evidence and validation:** P1 closure report records operations-summary reconciliation and filtered queue validation as PASS. It does not establish that every dashboard metric has a corresponding scope-preserving drill-down.
**Operational impact:** Staff may need to navigate to another workspace to investigate a metric.
**Classification:** Functionality partially implemented.
**Recommended correction:** Verify metric links and preserve active institution, program and cohort scope in destination views.
**Disposition:** Product-experience follow-up unless a required workflow is shown to be broken.

## P1-GAP-002 — Student profile UI

**Originating phase:** P1 — UI/UX and Product Experience Assessment
**Expected behaviour:** Provide an accessible student profile containing relevant enrollment, support signals and learning history.
**Current implementation and limitation:** Learner detail API capability was reported, but a dedicated student profile screen was not demonstrated.
**Evidence and validation:** Assessment observations; no dedicated profile-screen validation is recorded in the supplied P1 closure evidence.
**Operational impact:** Staff may need separate views to assemble a learner picture.
**Classification:** Backend capability implemented but UI exposure incomplete.
**Recommended correction:** Add a scoped profile view using the existing learner detail capability.
**Disposition:** Product-experience follow-up.

## P1-GAP-003 — Counsellor workspace consolidation

**Originating phase:** P1 — UI/UX and Product Experience Assessment
**Expected behaviour:** Provide a coherent workspace for assigned cases, pending follow-ups, intervention activity and resolution progress.
**Current implementation and limitation:** Case and follow-up operations are reported and the integrated lifecycle passed. A consolidated counsellor workspace was not demonstrated.
**Evidence and validation:** P1 closure report records case creation and assignment, follow-up completion and case resolution as PASS.
**Operational impact:** Counsellors may need to navigate separate views.
**Classification:** Functionality partially implemented.
**Recommended correction:** Consolidate role-scoped case, follow-up and intervention activity.
**Disposition:** Product-experience follow-up. Escalate separately if a mandatory lifecycle action is unavailable.

## P1-GAP-004 — People and access management UI

**Originating phase:** P1 — UI/UX and Product Experience Assessment
**Expected behaviour:** Authorized administrators should be able to review people, roles and access scopes through an appropriate interface.
**Current implementation and limitation:** Backend access grants and role/scope authorization were reported and tested; a dedicated people and access management UI was not demonstrated.
**Evidence and validation:** P1 closure report records institution/team-scoped visibility, grant revocation, delegated privilege boundaries and authorization checks as PASS.
**Operational impact:** Access administration may require a separate operational process.
**Classification:** Backend capability implemented but UI exposure incomplete.
**Recommended correction:** Provide an authorized access-management interface.
**Disposition:** UI exposure follow-up. Do not classify existing backend authorization as absent.

## P1-GAP-005 — Complete case and follow-up lifecycle UI coverage

**Originating phase:** P1 — UI/UX and Product Experience Assessment
**Expected behaviour:** Staff should be able to manage cases and follow-ups through assignment, activity, follow-up completion and resolution.
**Current implementation and limitation:** The backend/operational lifecycle is validated. Dedicated frontend coverage of the complete lifecycle was not demonstrated as a single coherent staff experience.
**Evidence and validation:** P1 closure report records the integrated CSV import, case creation and assignment, follow-up completion, resolution and operations-summary reconciliation test as PASS. It also records persistence verification separately.
**Operational impact:** The workflow is technically available, but staff may not have one discoverable interface for all lifecycle actions.
**Classification:** Functionality partially implemented.
**Recommended correction:** Expose the validated lifecycle actions and status transitions in the appropriate role-scoped workspace.
**Disposition:** UI/UX follow-up. Do not report the backend lifecycle as missing.

## P1-GAP-006 — Intervention and outcome UI exposure

**Originating phase:** P1 — UI/UX and Product Experience Assessment
**Expected behaviour:** Authorized staff should be able to manage consent-checked interventions and record outcomes.
**Current implementation and limitation:** Backend intervention/outcome operations with consent and role checks were reported; dedicated UI coverage was not demonstrated.
**Evidence and validation:** Reported backend capability; a dedicated end-to-end UI demonstration is not identified in the supplied P1 closure evidence.
**Operational impact:** Staff may lack a complete interface for intervention tracking.
**Classification:** Backend capability implemented but UI exposure incomplete.
**Recommended correction:** Expose intervention and outcome operations in the appropriate role-scoped workspace.
**Disposition:** Product-experience follow-up.

## P1-GAP-008 — Case Queue UI exposure

**Originating phase:** P1 — UI/UX and Product Experience Assessment
**Expected behaviour:** Staff should be able to access a case queue and review cases using appropriate filters and scope.
**Current implementation and limitation:** Filtered queue and case-list drill-down capability were validated in the P1 operational acceptance evidence. A dedicated Case Queue screen and its complete user experience were not separately demonstrated in the assessment material.
**Evidence and validation:** P1 closure report records the filtered queue as part of V-01.1 PASS. The integrated test also verifies case-list drill-down and operations-summary reconciliation.
**Operational impact:** Queue functionality is validated, but its discoverability and dedicated UI experience require confirmation.
**Classification:** Backend capability implemented but UI exposure incomplete.
**Recommended correction:** Confirm the existing queue UI, its filters and scope preservation; implement only any verified UI exposure gaps.
**Disposition:** UI verification/follow-up. Do not classify Case Queue backend functionality as missing.

## Supplementary validation — Priority Outreach

The test `test_authenticated_priority_outreach_workflow_and_audit` was added in the later P2 working tree. It is supplementary validation and is not part of assessed P1 commit `e16c66eb0c2ff50e2c976f54a9179ea8cd016396` or the original P1 Repomix.

The test was executed in the Docker backend container:
- Dedicated test: 1 passed.
- Complete `test_workflow_api.py` file: 7 passed.
- Assertions cover PRIORITY_OUTREACH, score 100, HIGH band, specialist score contributions, decision reasons, evidence sources, five-agent execution trace and role-dependent audit retrieval.

The test fixture creates an authenticated application principal and overrides the authentication dependency. It verifies application request-context authorization behaviour, including counsellor denial and auditor access. It does not establish live Keycloak/OIDC token exchange or live identity-provider integration.

**Disposition:** Retain as supplementary later-phase evidence. Do not represent it as part of the assessed P1 snapshot or as live identity-provider verification.

## Overall disposition

The P1 closure report records the operational lifecycle, authorization/isolation and concurrent-update acceptance scenarios as PASS. The additional UI/workspace observations are tracked separately from those validated backend capabilities.

The original P1 assessed commit remains unchanged. This register is a follow-up clarification, not a replacement for the original P1 source snapshot or a claim that all UI findings have been implemented.

Mandatory missing functionality, security defects and broken workflows must be raised separately if subsequent evidence identifies them. Formal P1 closure remains subject to authorized reviewer sign-off.
