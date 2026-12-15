# P2 Phase Evidence

## Baseline and feeder

- P1 closure commit: `e16c66eb0c2ff50e2c976f54a9179ea8cd016396`
- P1 reviewed Repomix: `CohortOps-P1-Final-Reviewed-Source.xml` (retained in the assessment workspace; not included in this repository).
- P1 Repomix SHA-256:
  `4bced1fa9c739b598ccd852b85ec67d9d86396e0a4a61d067c6c9195ae9f079a`
- P2 implementation branch: `p2-policy-integration-20261205`
- P2 implementation commit at start of final validation: `b161575`

## Validation results

- Full backend suite: `241 passed`
- Command:
  `docker compose -f docker-compose.yml -f docker-compose.keycloak.yml exec backend pytest backend/tests -q`
- Frontend production build: PASS (`tsc -b && vite build`)
- `git diff --check`: PASS

## Acceptance evidence

### V-02.1 — Mapping revision and retest

Automated test passed. A mapping change creates a new revision, and a stale test does not authorize publication.

Evidence: `V-02.1-V-02.2-test-evidence.txt`

### V-02.2 — Synchronization, replay and case effect

Automated tests passed. The connector worker ingests normalized events, binds evaluation to the published policy version, creates the intended case effect, and does not duplicate the effect on replay. The replay-specific worker test performs a second refresh with the exact same source revision and verifies zero newly created records, zero policy evaluations, zero affected records, zero newly created cases, and one remaining active case.

Evidence:
- `V-02.1-V-02.2-test-evidence.txt`
- `V-02.2-sync-replay-case-evidence.txt` — `test_connector_worker_successfully_ingests_event` passed (1 passed).

Automated replay validation is established. Live authenticated connector synchronization and replay were also demonstrated on 2026-12-15; see `V-02-live-acceptance-2026-12-15.txt`.

### V-02.3 — Ambiguous identity and stale coverage

Automated checks passed for ambiguous identity handling, checkpoint preservation, fail-closed behavior and feed freshness calculation.

Evidence: `V-02.3-test-evidence.txt`

**Remaining live evidence:**

- A naturally stopped external-feed demonstration, if required by approved acceptance criteria.
- A live authenticated case-effect demonstration, if required by approved acceptance criteria.
- Formal P2 maintainer review and closure decision.

## Runtime and authorization limitation

The local application and Keycloak server are running. The latest Keycloak user-list check for the `cohortops` realm returned zero users. No live Keycloak account has therefore been verified for the approved target subject.

A one-time demo bootstrap utility and six focused passing tests exist in the local working tree, but are excluded from this documentation commit pending maintainer verification of identity provisioning and approval. The utility remains disabled; no bootstrap grant has been created.

Identity governance remains unresolved:

- The approved operator identity exists in the application database with issuer `urn:cohortops:local-demo-service` and subject `p2-access-administrator`.
- No matching `p2-access-administrator` user was found in the Keycloak `cohortops` realm.
- The target database identity is active and its stored issuer matches the configured realm issuer. However, the `cohortops` realm currently returns zero users, so its corresponding live Keycloak account has not been verified.
- The configured runtime issuer is `http://localhost:8180/realms/cohortops`.

No database identity or grant was manually modified. No authorization checks were bypassed.

**Operational impact:** Live synchronization, policy evaluation, replay and stale classification have been demonstrated. Three authenticated P2 monitoring screenshots are stored in `screenshots/`, covering the dashboard, feed health, synchronization checkpoints, policy evaluations and refresh history. Remaining conditional evidence includes a naturally stopped-feed demonstration and a live authenticated case-effect demonstration if required by approved criteria.

**Owner:** Authorized institution administrator / project maintainer.

**Closure condition:** Obtain maintainer confirmation of the approved identity provisioning route, verify both identities, complete any remaining approved acceptance evidence, and obtain formal P2 review.

## Review status

Maintainer review and formal P2 closure decision are pending.

## Final source bundle

- Bundle: `CohortOps-P2-Policy-Integration-Final-Reviewed-Source-20261215.xml`
- SHA-256: `cb0666ea393820a15a172f02f33ed24f786081eb8947fe04aa4089b3bc8868ae`
- Source branch: `p2-policy-integration-20261205`

- Latest source commit: `e12e661`
- Implementation baseline commit: `b161575c8a3f639ef8cdfefadcf3dbc33661ae09`
- Generated: 2026-12-15 at 23:02 IST
- Bundle includes 190 files, 318,402 tokens and 1,395,426 characters.
- Three authenticated P2 monitoring screenshots are included under `docs/phase-evidence/P2/screenshots/`.
- Live technical acceptance: synchronization, policy evaluation, replay and stale classification demonstrated.
- Formal P1 closure: ACCEPTED by maintainer.
- P2 maintainer review and formal closure decision: pending.

## Latest live identity verification — 2026-12-13

The following read-only checks were performed against the running local environment:

- Keycloak realm `cohortops` is enabled.
- Client `cohortops-frontend` is enabled.
- The Keycloak user listing for `cohortops` returned zero users.
- The operator database identity is active, with subject
  `p2-access-administrator` and the existing `access_administrator` grant.
  Its issuer remains `urn:cohortops:local-demo-service`.
- The target database identity is active, with its expected subject and
  configured realm issuer `http://localhost:8180/realms/cohortops`.
- The target's existing `program_owner` and `technical_operator` grants
  remain active and unchanged.
- The recovery service's expected issuer was verified against the exact
  plain-text URL.
- Backend health check returned healthy.

No Keycloak users were created. No identity issuer was changed, no grants
were modified, and no identity recovery operation was executed.

**Current blocker:** Original approved Keycloak account provisioning details
and a P2 maintainer approval reference are still required. These identity
governance requirements remain open for formal closure. Authenticated local
connector synchronization, policy evaluation, replay and stale-feed
classification were subsequently demonstrated on 2026-12-15, as documented
below. No identity recovery or bootstrap was performed.

## Live authenticated acceptance — 2026-12-15

The following live checks were completed in the running local application.

### Connector synchronization

The published synthetic attendance connector configuration was executed successfully.

- Refresh run: `9821f1e7-6aa7-4102-89ba-be82bbf34561`
- Result: `succeeded`
- Records seen: 1
- Records created: 1
- Records updated: 0
- Records quarantined: 0
- Persisted attendance rate: 82.50
- Configuration revision: 1
- Event provenance includes connector key `p2-synthetic-attendance`.

### Live policy evaluation

A separate synthetic fixture supplied an attendance event with attendance rate 82.5 and missed submissions 2.

- Policy run: `1a86da6f-db2e-4fe7-bc5a-0ce21293399e`
- Status: `completed`
- Evaluated count: 1
- Affected count: 0
- Cases created: 0
- Missing attendance data: 0
- Missing missed-submission data: 0

The event was evaluated against published policy revision 1. No support case was expected because the attendance rate did not meet the priority threshold.

### Live replay and idempotency

A separate replay-verification connector was synchronized twice.

- Connector: `29b27482-0aa8-4deb-b73f-42b221b96ae4`
- First refresh: `c41d31bb-3002-4107-86e5-cfcdc2b3674b`
- Replay refresh: `f5948039-3600-42e7-b6d5-d51467ac4915`
- Both refreshes succeeded.
- First refresh created one event.
- Replay created zero additional events.
- Checkpoint advanced to `p2-replay-watermark-002`.

This demonstrates successful live replay without duplicate event creation.

### Live stale-feed demonstration

The authenticated connector-monitoring health endpoint returned HTTP 200.

For a controlled stale-feed demonstration, the replay connector's freshness threshold was temporarily set to one second. The health response then reported that connector as `stale`.

The original freshness threshold of 86400 seconds was restored afterward and verified by a read-only database check.

### Acceptance classification

Live synchronization, policy evaluation, replay/idempotency and stale-feed behavior were demonstrated successfully.

Three authenticated P2 monitoring screenshots were captured on 2026-12-15 and are stored in `screenshots/`, covering the dashboard, feed health, synchronization checkpoints, policy evaluations and refresh history. The identity-provisioning approval question under P2-GAP-001 and formal P2 maintainer closure remain separate review items.

## Live acceptance update — 2026-12-15

Additional authenticated live acceptance evidence is recorded in
`V-02-live-acceptance-2026-12-15.txt`.

The local application demonstrated:

- Successful synthetic connector synchronization.
- Successful evaluation of one attendance event against the published policy.
- Successful replay with zero duplicate records and an advanced checkpoint.
- Stale-feed classification through the authenticated monitoring API.
  The freshness threshold was temporarily reduced for this controlled
  check and restored to 86400 seconds afterwards.

The focused automated validation checks also passed:
2 mapping/ingestion tests and 3 fail-closed/identity/freshness tests.
`git diff --check` passed.

These results update the earlier statement that all live acceptance
was pending. They do not establish a naturally stopped external feed,
nor do they replace any conditionally required natural stopped-feed or live case-effect demonstration, or formal review.

GAP-001 identity provisioning and approval requirements remain
subject to maintainer verification. Formal P2 maintainer review and
closure decision remain pending.
