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

The additional workspace requirements raised during the assessment are recorded below as product-experience findings. They are not automatically treated as failures of the original P1 acceptance criteria.

## P1-GAP-001 — Operations dashboard drill-down

**Expected behaviour:** Dashboard metrics should support meaningful drill-down while retaining institution, program and cohort scope.

**Observed limitation:** Operations summary and shared scope filters were reported as implemented. Consistent metric-to-detail drill-down was not demonstrated.

**Classification:** Existing summary capability; drill-down remains unverified.

**Impact:** Staff may need to navigate to another workspace to investigate a metric.

**Recommended correction:** Verify metric links and preserve active scope in destination views.

**Disposition:** UI/UX follow-up unless a required workflow is shown to be broken.

## P1-GAP-002 — Student profile UI

**Expected behaviour:** Provide an accessible student profile containing relevant enrollment, support signals and learning history.

**Observed limitation:** Learner detail API capability was reported, but a dedicated profile screen was not demonstrated.

**Classification:** Backend capability reported; dedicated UI exposure not demonstrated.

**Impact:** Staff may need separate views to assemble a learner picture.

**Recommended correction:** Add a scoped profile view using the existing learner detail capability.

**Disposition:** UI/UX follow-up.

## P1-GAP-003 — Counsellor workspace consolidation

**Expected behaviour:** Provide a coherent workspace for assigned cases, pending follow-ups, intervention activity and resolution progress.

**Observed limitation:** Case and follow-up operations were reported, but a consolidated counsellor workspace was not demonstrated.

**Classification:** Partial; backend lifecycle capability reported, consolidated UI not demonstrated.

**Impact:** Counsellors may need to navigate separate views.

**Recommended correction:** Consolidate role-scoped case, follow-up and intervention activity.

**Disposition:** UI/UX follow-up. Escalate separately if a mandatory lifecycle action is unavailable.

## P1-GAP-004 — People and access management UI

**Expected behaviour:** Authorized administrators should be able to review people, roles and access scopes through an appropriate interface.

**Observed limitation:** Backend access grants and role/scope authorization were reported; a dedicated management UI was not demonstrated.

**Classification:** Backend authorization reported; management UI not demonstrated.

**Impact:** Access administration may require a separate operational process.

**Recommended correction:** Provide an authorized access-management interface.

**Disposition:** UI exposure follow-up. Do not classify existing backend authorization as absent.

## P1-GAP-005 — Follow-up lifecycle UI coverage

**Expected behaviour:** Staff should be able to view and manage follow-ups through their lifecycle.

**Observed limitation:** Follow-up list/update APIs and integrated lifecycle validation were reported; dedicated frontend coverage was incomplete.

**Classification:** Backend capability reported; UI coverage incomplete.

**Impact:** Follow-up work may be less discoverable.

**Recommended correction:** Expose follow-up status and actions in the appropriate staff workspace.

**Disposition:** UI/UX follow-up.

## P1-GAP-006 — Intervention and outcome UI exposure

**Expected behaviour:** Authorized staff should be able to manage consent-checked interventions and record outcomes.

**Observed limitation:** Backend intervention/outcome operations with consent and role checks were reported; dedicated UI coverage was not demonstrated.

**Classification:** Backend capability reported; UI exposure not demonstrated.

**Impact:** Staff may lack a complete interface for intervention tracking.

**Recommended correction:** Expose intervention and outcome operations in the appropriate role-scoped workspace.

**Disposition:** UI/UX follow-up.

## P1-GAP-007 — Authenticated Priority Outreach evidence

**Expected behaviour:** An authorized counsellor request should execute the workflow, produce a traceable recommendation and persist auditable evidence accessible only to an authorized auditor.

**Evidence boundary:** The authenticated integration test named `test_authenticated_priority_outreach_workflow_and_audit` was added in the later P2 working tree. It is supplementary validation and is not part of assessed P1 commit e16c66e or the original P1 Repomix.

**Reported supplementary test assertions:** Priority score 100, HIGH band, Attendance 30, Engagement 20, Support Load 50, decision reasons, evidence sources, counsellor audit denial and auditor audit approval. The reported Docker workflow API test run contained seven passing tests.

**Classification:** Supplementary application-request-context test evidence; not original P1 snapshot evidence.

**Limitation:** This test does not establish live Keycloak token exchange or live identity-provider integration.

**Recommended correction:** Retain this as later-phase supplementary evidence. Perform live identity-provider validation separately if required.

**Disposition:** Do not use this test to claim that the assessed P1 commit contained this integration test or that live Keycloak verification occurred.

## Overall disposition

The reported UI findings are tracked as product-experience follow-ups unless further testing identifies a missing mandatory workflow, security defect or broken acceptance criterion.

The original P1 assessed commit remains unchanged. This document is a follow-up clarification, not a replacement for the original P1 source snapshot or a claim that all UI findings have been implemented.
