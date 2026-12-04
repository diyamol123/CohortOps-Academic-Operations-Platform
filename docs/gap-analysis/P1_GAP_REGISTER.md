# P1 Gap Register

Originating phase: P1 — UI/UX and Product Experience Assessment

Assessment baseline:
- Commit: e16c66eb0c2ff50e2c976f54a9179ea8cd016396
- Status: CLOSED
- P2 readiness: APPROVED
- Assessment outcome: PASS WITH ACCEPTED LIMITATIONS

## P1-GAP-001 — Operations dashboard drill-down

- Expected behavior: Dashboard metrics should support meaningful drill-down while retaining consistent institution, program, and cohort scope.
- Current implementation: Operations summary and shared scope filters are present. Consistent metric-to-detail drill-down has not yet been demonstrated.
- Evidence: P1 `frontend/src/P1Workspace.tsx`; scoped operations summary and filtered API calls.
- Operational impact: Users may need to navigate to another workspace to investigate a metric.
- Classification: Implemented; drill-down behavior not demonstrated.
- Recommended correction: Verify metric links and preserve the active scope across detail views.
- Decision: Track for consolidated UI/UX correction unless testing identifies a broken mandatory workflow.

## P1-GAP-002 — Student profile UI

- Expected behavior: Provide an accessible student profile containing relevant enrollment, support signals, and learning history.
- Current implementation: The learner detail API returns scoped enrollment, signal, and learning-event information. A dedicated profile screen was not demonstrated in the assessed P1 frontend.
- Evidence: P1 learner detail API and `frontend/src/P1Workspace.tsx`.
- Operational impact: Staff may need to rely on separate views or API-level access to assemble a learner picture.
- Classification: Backend implemented; dedicated UI exposure not demonstrated.
- Recommended correction: Add a scoped student profile view using the existing API.
- Decision: Track for consolidated UI/UX correction.

## P1-GAP-003 — Counsellor workspace consolidation

- Expected behavior: Give counsellors a coherent workspace for assigned cases, pending follow-ups, intervention activity, and resolution progress.
- Current implementation: Case creation/actions and follow-up lifecycle operations exist, but a consolidated counsellor workspace was not demonstrated.
- Evidence: P1 case and follow-up APIs, lifecycle acceptance evidence, and P1 frontend tabs.
- Operational impact: Counsellors may need to move between separate views to complete daily work.
- Classification: Partial; backend lifecycle capability implemented, consolidated UI not demonstrated.
- Recommended correction: Consolidate assigned cases, pending follow-ups, intervention activity, and progress into a role-scoped workspace.
- Decision: Track for consolidated UI/UX correction; raise separately if a required lifecycle action is found unavailable.

## P1-GAP-004 — People and access management UI

- Expected behavior: Authorized administrators should be able to review and manage people, roles, and access scopes through an appropriate interface.
- Current implementation: Local access grants and role/scope authorization are implemented. A People & Access management UI was not demonstrated.
- Evidence: P1 access-grant and authorization implementation; P1 frontend navigation.
- Operational impact: Access administration may require a separate operational or backend process.
- Classification: Backend authorization implemented; management UI not demonstrated.
- Recommended correction: Provide an authorized management interface for access grants and scope review.
- Decision: Track UI exposure separately; do not treat backend authorization as absent.

## P1-GAP-005 — Follow-up lifecycle UI coverage

- Expected behavior: Staff should be able to view and manage follow-ups through their lifecycle.
- Current implementation: Follow-up list/update APIs exist and integrated lifecycle validation passed. Dedicated frontend coverage was incomplete.
- Evidence: P1 closure report integrated API acceptance; follow-up endpoints.
- Operational impact: Follow-up work may be less discoverable in the UI.
- Classification: Backend implemented; dedicated UI coverage incomplete.
- Recommended correction: Expose follow-up status and actions in the relevant staff workspace.
- Decision: Track for consolidated UI/UX correction.

## P1-GAP-006 — Intervention and outcome UI exposure

- Expected behavior: Authorized staff should be able to manage consent-checked interventions and record outcomes.
- Current implementation: Intervention and outcome backend operations exist with consent and role checks. Dedicated UI coverage was not demonstrated.
- Evidence: P1 intervention/outcome API implementation and scoped authorization.
- Operational impact: Staff may not have a complete interface for intervention tracking and outcome recording.
- Classification: Backend implemented; dedicated UI exposure not demonstrated.
- Recommended correction: Expose intervention and outcome operations in the appropriate role-scoped workspace.
- Decision: Track for consolidated UI/UX correction.

## P1-GAP-007 — Authenticated Priority Outreach API evidence

- Expected behavior: An authorized counsellor request should execute the real workflow, produce a traceable Priority Outreach recommendation, and persist auditable evidence accessible only to an authorized auditor.
- Current implementation: The new P2 integration test exercises the real workflow in the authenticated application request context.
- Evidence: `backend/tests/test_workflow_api.py::test_authenticated_priority_outreach_workflow_and_audit`; complete Docker workflow API test file: 7 passed. The Priority Outreach scenario asserts score 100, HIGH band, Attendance 30, Engagement 20, Support Load 50, expected decision reasons, and all four evidence sources. Audit access is checked for counselor denial and auditor approval.
- Operational impact: Confirms the tested application authorization, decision, and audit path for this scenario.
- Classification: Validated in test application context; live Keycloak token exchange not covered by this test.
- Recommended correction: Retain the test and add live identity-provider integration validation separately if required by the assessment.
- Decision: Validation evidence recorded; no claim of live Keycloak verification.
