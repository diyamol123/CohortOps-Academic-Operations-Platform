# Domain and application interfaces

Use UUIDs for internal identities, UTC timestamps, and explicit institution and program scopes. Represent source event time separately from receipt time. Store a monotonic revision on mutable configuration, case and proposal records. References across institutional records include institution ID in their database constraints. Record scope at query execution even when a request links to an existing snapshot.

| Aggregate | Fields and constraints |
|---|---|
| Program and cohort | institution_id, program_id, cohort_id, code, lifecycle, timezone. Unique cohort code within program. |
| Learner and enrollment | learner_id, enrollment_id, cohort_id, status, start/end. Source aliases unique on institution, connector and external entity key. Ambiguity is reconciled by staff. |
| Learning event | connector_id, external_event_id, enrollment_id, kind, occurred_at, received_at, revision, provenance. Unique source event key, with revisions applied in order. |
| Signal | enrollment_id or cohort_id, concern, measured_at, coverage status, evidence references, policy revision and source watermark. Incomplete coverage remains visible. |
| Case and follow-up | case_id, enrollment_id, concern, status, team, assignee, revision, due time; one active case per enrollment and concern. Follow-ups carry independent status, owner and due time. |
| Finding and membership | finding_id, revision, scope, triggering signal, snapshot time, evidence links and exact set of affected enrollment IDs. Persist membership for review and intersect with current permissions at read time. |
| Proposal and approval | kind, approved target IDs, canonical content hash, snapshot and case revisions, configuration revision, approver and expiry. Apply optimistic concurrency. |
| Intervention and observation | case_id, intervention type, consent evidence, command and provider correlation, delivery status; observation type, window, coverage and qualifying event reference. |

## State rules

Create an eligible support case as New. Assign to an eligible member or team and transition to Assigned. Start work to enter In Progress. Schedule follow-up to enter Awaiting Follow-up. Resolve with disposition and timestamp. Reopening must specify a reason and respect the active-case uniqueness constraint. Reassignment records old and new ownership and preserves outstanding follow-ups unless explicitly transferred. Transitions append audit history in the same transaction as the case update.

## API surface

| Interface | Contract |
|---|---|
| GET /api/v1/operations and /api/v1/cases | Scope filters, as-of timestamp and opaque cursor. Dashboard links carry metric key and snapshot. Detail uses the same measure and filters. Show when current access reduces snapshot visibility. |
| GET /api/v1/findings/{id}/members | Current scope intersected with immutable finding membership for the selected revision. Include evidence freshness and existing case association. |
| GET /api/v1/learners/{id} | Scoped learner timeline and enrollment references; note body visibility depends on permission. |
| POST /api/v1/cases and /api/v1/cases/{id}/actions | Accept idempotency key and action payload. Existing cases require expected revision. Return resulting case revision and event ID. |
| POST /api/v1/proposals/{id}/approve | Bind the exact revision and selected target set to the acting approver. Return command status. |
| GET /api/v1/outcomes | Filter by program, cohort, action and observation window. Return eligible denominator, coverage gaps, measured counts and drill-down key. |

Return 401 for unauthenticated, 403 for forbidden capability, 404 for inaccessible resource lookup, 409 for stale revision or inconsistent idempotency key reuse, and 422 for invalid command. Emit a request correlation ID. Keep raw provider and source errors out of staff responses.
