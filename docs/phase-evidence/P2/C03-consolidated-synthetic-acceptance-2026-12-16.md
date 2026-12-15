# C03 — Consolidated Synthetic Acceptance Evidence

Date: 2026-12-16
Phase: P2 — Connected Academic Monitoring and Cohort Operations

## Acceptance scope

This record consolidates existing automated synthetic acceptance evidence and
the separately recorded live acceptance checks. It does not represent one
continuous live scenario.

## 1. Automated synthetic case-effect and replay evidence

Test:
`backend/tests/test_c02_controls.py::test_connector_worker_successfully_ingests_event`

The test uses a synthetic connector, learner enrollment, published connector
configuration and versioned support policy.

The synthetic attendance event has attendance of 60% and 3 missed submissions.
The published policy uses an attendance threshold of 75 and a missed-submissions
threshold of 2.

Verified results:

- Connector refresh succeeded.
- Four source records were seen: two created and two quarantined.
- The policy run completed with one evaluated and one affected record.
- The policy result reports one created support case.
- Mean attendance rate was 73.75.
- The cohort summary reports two event records, one evaluated record and one
  affected record, with the same mean attendance rate of 73.75.
- Exactly one active support case exists for the affected enrollment.
- The test verifies the associated case event.
- Replaying the same source event revision succeeded with zero records created.
- The replay policy run evaluated zero records, affected zero records and
  created zero cases.
- Exactly one active support case remained after replay.

This establishes the automated synthetic relationship between the source
event, affected enrollment, cohort metric and support case, including
idempotent replay.

## 2. Separate automated stale-feed preservation evidence

Test:
`backend/tests/test_c02_controls.py::test_connector_worker_fails_closed_without_published_configuration`

This test starts with a known-good checkpoint watermark and a fresh feed-health
record. The refresh fails because published configuration is unavailable.

Verified results:

- Refresh status is failed with
  `published_configuration_unavailable`.
- No source records are processed.
- The checkpoint retains `known-good-watermark`.
- Feed health changes to stale.
- The previous successful timestamp is preserved.
- The failure code is recorded.

This is a separate automated failure-condition test, not the same execution
as the synthetic case-creation and replay test.

## 3. Separate live acceptance evidence

The existing live acceptance record is:
`V-02-live-acceptance-2026-12-15.txt`

It records authenticated local monitoring checks, a successful synthetic
connector synchronization, policy evaluation, replay with zero newly created
records, and controlled stale-feed classification.

The live policy fixture evaluated one record but affected zero records and
created zero cases. Therefore, live case creation is not claimed here.

The controlled stale-feed check does not demonstrate a naturally stopped
external feed. No naturally occurring external feed failure is claimed.

The exact cohortops Keycloak subject-to-username and authorization-scope
correspondence for the live checks is not established by the current evidence.
No credentials or tokens are included in this record.

## 4. Evidence boundaries and limitations

- Automated synthetic evidence establishes case creation, cohort metric
  reconciliation and replay without duplicate case creation.
- Stale-feed preservation is established by a separate automated test.
- Live synchronization, policy evaluation, replay and controlled stale
  classification are documented separately.
- No real external customer connection or naturally occurring external feed
  failure is claimed.
- Live authenticated case creation and the exact live identity-to-scope
  correspondence remain unverified.
- Formal P2 acceptance remains subject to maintainer review.
