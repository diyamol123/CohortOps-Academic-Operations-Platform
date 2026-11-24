# Access and configuration enforcement

| Capability | Default accountable role | Object and scope |
|---|---|---|
| Case work and individual follow-up approval | Counselor | Assigned case or permitted team, authorized enrollment, permitted contact channel |
| Cohort review and escalation | Program owner | Assigned program/cohort and approved evidence fields |
| Bulk assignments and team escalation | Academic operations manager | Delegated teams/programs and every selected case |
| Grant access or map identity groups | Access administrator | Institution and delegable role/scope pair |
| Publish AI, connectors, policies or outreach | Configuration administrator with explicit permission per configuration type | Institution and permitted program, credential binding or adapter |
| Review operational audit | Auditor | Explicit institution and object scope, redacted payloads |
| Diagnose agent or connector runs | Technical operator | Explicit operational scope and minimized diagnostics |

## A01 · Consistent scope
Resolve effective grants from authenticated identity. Filter by institution and permitted role/scope at database, API, export, worker and tool boundaries. Apply field-level policy to notes and contact data. Where a single record is inaccessible, follow Set 02 lookup semantics. Use an authorized metric population and recheck current scope at drill-down. Show when changed grants reduce visible membership. Scope cache entries by effective permissions and invalidate them on changes. Recheck authorization for queued actions. Include institutional IDs in relationship constraints.

Proof: use two institutions, two teams, and a user whose access is revoked after work is queued. Exercise list, direct lookup, drill-down, export and background handling. Show no cross-scope rows or metadata disclosure.

## A02 · Delegated administration
Keep access grants separate from configuration and learner access. Administrators cannot extend their own delegated scope by editing roles or group mappings. Preview effective grants before publication. Audit actor, old/new role and scope, decision time and correlation. A retired team or unmapped group cannot confer authority.

Proof: attempt a delegated grant outside scope and a group change that would create self-escalation. Show that intended team members receive only the published permissions.

## C01 · Version-bound configuration
Store a versioned draft. Test it with approved sample data, a scoped connection and redacted diagnostics. A changed draft invalidates its test. Publish atomically after checking the exact tested revision and current privileges. Rollback publishes a new revision validated against current bindings. Keep secrets in an approved secret store. Mask references and values as required for staff views and audit. Audit test, publication and rollback without raw credentials or full sensitive payloads.

Proof: fail publication for stale test, cross-institution credential and unsupported tool. Demonstrate concurrent publication conflict and a successful rollback without exposing credentials.

## C02 · Safe staged adoption
Pin runs to authorized published configuration. Disable new model work immediately when capability is disabled and reject publication of outputs whose scope or policy was withdrawn. Retain evidence pages and deterministic operations. Honor source refresh, identity reconciliation, and program coverage. Use connector and model quotas by institution and workload. Release only approved adapters and tool capabilities.
