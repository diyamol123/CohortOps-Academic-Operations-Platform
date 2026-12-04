# P1 Gap Register

Originating phase: P1 — UI/UX and Product Experience Assessment
## Assessment baseline

- Commit: `e16c66eb0c2ff50e2c976f54a9179ea8cd016396`
- Status: CLOSED
- P2 readiness: APPROVED
- Assessment outcome: PASS WITH ACCEPTED LIMITATIONS
## Scope and assessment clarification

The original AA004 Product Bible and implementation plan establish the
baseline for assessing the original P1 requirements.

The expanded CohortOps enterprise Product Bible and approved phase documents
remain the source of truth for the product currently being built.

Where an explicitly defined P1 experience requirement is incomplete, it
remains recorded as an original scope gap. Existing backend capability does
not by itself mean the corresponding user-facing requirement is complete.

The mentor has accepted deferred correction of these gaps, provided the
underlying mandatory operational and security capabilities remain functional.

- P1 assessment follow-up: ACCEPTED
- P1 phase: CLOSED WITH ACCEPTED LIMITATIONS
- P2 progression: APPROVED
- UI/UX gap correction: Deferred for consolidated final correction

## P1-GAP-001 — Operations dashboard drill-down

- Originating phase: P1.
- Expected behavior: Dashboard metrics should support meaningful drill-down while retaining consistent institution, program, and cohort scope.
- Current implementation: Operations summary and shared scope filters are present. Consistent metric-to-detail drill-down has not been demonstrated.
- Evidence: P1 `frontend/src/P1Workspace.tsx`; scoped operations summary and filtered API calls.
- Operational impact: Users may need to navigate to another workspace to investigate a metric.
- Classification: Original P1 scope gap — dashboard drill-down behavior remains incomplete or unverified.
- Recommended correction: Verify metric links and preserve active scope across detail views.
- Decision: Accepted for consolidated correction; raise separately if testing identifies a broken mandatory workflow.

## P1-GAP-002 — Student Profile experience

- Originating phase: P1.
- Expected behavior: Provide an accessible student profile containing relevant enrollment, support signals, and learning history.
- Current implementation: The learner detail API returns scoped enrollment, signal, and learning-event information. A dedicated profile experience was not demonstrated in the assessed P1 frontend.
- Evidence: P1 learner detail API and `frontend/src/P1Workspace.tsx`.
- Operational impact: Staff may need separate views or API-level access to assemble a learner picture.
- Classification: Original P1 scope gap — dedicated Student Profile UI incomplete; related backend capability exists.
- Recommended correction: Add a scoped student profile view using the existing API.
- Decision: Accepted for consolidated correction. Do not classify the missing experience as merely optional usability polish.

## P1-GAP-003 — Counsellor Workspace consolidation

- Originating phase: P1.
- Expected behavior: Give counsellors a coherent workspace for assigned cases, pending follow-ups, intervention activity, and resolution progress.
- Current implementation: Case creation/actions and follow-up lifecycle operations exist, but a consolidated counsellor workspace was not demonstrated.
- Evidence: P1 case and follow-up APIs, lifecycle acceptance evidence, and P1 frontend tabs.
- Operational impact: Counsellors may need to move between separate views to complete daily work.
- Classification: Original P1 scope gap — consolidated Counsellor Workspace experience incomplete; backend lifecycle capabilities exist.
- Recommended correction: Consolidate assigned cases, pending follow-ups, intervention activity, and progress into a role-scoped workspace.
- Decision: Accepted for consolidated correction. Raise separately if a required lifecycle action is unavailable.

## P1-GAP-004 — People and Access management experience

- Originating phase: P1.
- Expected behavior: Authorized administrators should be able to review and manage people, roles, and access scopes through an appropriate interface.
- Current implementation: Local access grants and role/scope authorization are implemented. A People & Access management UI was not demonstrated.
- Evidence: P1 access-grant and authorization implementation; P1 frontend navigation.
- Operational impact: Access administration may require a separate operational or backend process.
- Classification: Original P1 scope gap — People & Access management UI incomplete; backend authorization capability exists.
- Recommended correction: Provide an authorized management interface for access grants and scope review.
- Decision: Accepted for consolidated correction. Preserve existing authorization and security controls.

## P1-GAP-005 — Follow-up lifecycle UI coverage

- Originating phase: P1.
- Expected behavior: Staff should be able to view and manage follow-ups through their lifecycle.
- Current implementation: Follow-up list/update APIs exist and integrated lifecycle validation passed. Dedicated frontend coverage is incomplete.
- Evidence: P1 closure report integrated API acceptance and follow-up endpoints.
- Operational impact: Follow-up work may be less discoverable or harder to manage through the UI.
- Classification: Original P1 scope gap — complete user-facing follow-up lifecycle coverage incomplete; backend operations exist.
- Recommended correction: Expose follow-up status and actions in the relevant staff workspace.
- Decision: Accepted for consolidated correction, provided mandatory lifecycle operations remain functional.

## P1-GAP-006 — Intervention and outcome UI exposure

- Originating phase: P1.
- Expected behavior: Authorized staff should be able to manage consent-checked interventions and record outcomes.
- Current implementation: Intervention and outcome backend operations exist with consent and role checks. Dedicated UI coverage was not demonstrated.
- Evidence: P1 intervention/outcome API implementation and scoped authorization.
- Operational impact: Staff may not have a complete interface for intervention tracking and outcome recording.
- Classification: Original P1 scope gap — user-facing intervention and outcome experience incomplete; backend operations and controls exist.
- Recommended correction: Expose intervention and outcome operations in the appropriate role-scoped workspace.
- Decision: Accepted for consolidated correction. Preserve consent and authorization checks.

## P1-GAP-007 — Authenticated Priority Outreach validation evidence

- Originating phase: P1 assessment follow-up; supplementary validation in P2.
- Expected behavior: An authorized counsellor request should execute the workflow, produce a traceable Priority Outreach recommendation, and persist auditable evidence accessible only to an authorized auditor.
- Current implementation: The integration test exercises the real workflow in the authenticated application request context.
- Evidence: `backend/tests/test_workflow_api.py::test_authenticated_priority_outreach_workflow_and_audit`; workflow API test file: 7 passed. The Priority Outreach scenario asserts score 100, HIGH band, Attendance 30, Engagement 20, Support Load 50, expected decision reasons, and evidence sources. Audit access is checked for counsellor denial and auditor approval.
- Operational impact: Confirms the tested application authorization, decision, and audit path for this scenario.
- Classification: Application-level authenticated regression evidence; live Keycloak token exchange is not covered by this test.
- Recommended correction: Retain the test and perform live identity-provider integration validation separately if required.
- Decision: Validation evidence accepted with the live identity-provider testing limitation explicitly retained.

## Consolidated correction policy

The incomplete experiences recorded in P1-GAP-001 through P1-GAP-006
remain original P1 scope gaps. Their correction is deferred for consolidated
final correction in accordance with the mentor's acceptance.

This deferral does not waive mandatory operational or security requirements.
Any mandatory missing capability, security defect, authorization failure,
or broken required workflow must be raised and addressed separately.

P1-GAP-007 records validation evidence and its identity-provider testing
limitation; it is not a deferred UI/UX enhancement.
