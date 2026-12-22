# P3 local finalization commands

Run from the repository root on the developer Mac. These commands do not commit, push, or delete files.

## 1. Verify source and compile

```bash
python3 -m compileall -q backend/app backend/tests
```

## 2. Run full backend suite in the existing backend container

```bash
docker exec cohortops-academic-operations-learner-success-platform-backend-1 python -m pytest -q backend/tests
```

If the container's working directory is not the repository root, first check `docker exec ... pwd` and use the container's mounted project path. Save the full output.

## 3. Run focused P3 security and capability tests

```bash
docker exec cohortops-academic-operations-learner-success-platform-backend-1 python -m pytest -q \
  backend/tests/test_agent_run_model.py \
  backend/tests/test_agent_run_service.py \
  backend/tests/test_case_api.py::test_agent_run_api_supports_both_p3_capabilities \
  backend/tests/test_case_api.py::test_finding_members_returns_revision_members_with_current_scope \
  backend/tests/test_case_api.py::test_program_finding_members_respects_cohort_limited_access \
  backend/tests/test_c02_controls.py::test_connector_worker_successfully_ingests_event \
  backend/tests/test_configuration_api.py \
  backend/tests/test_configuration_service.py \
  backend/tests/test_configuration_validation.py
```

## 4. Build frontend

```bash
cd frontend
npm run build
cd ..
```

## 5. Run isolated ADK comparison (requires package-index network)

```bash
python3 -m venv .venv-p3-runtime-compare
source .venv-p3-runtime-compare/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/prototypes/adk_langgraph_comparison/requirements.txt
python backend/prototypes/adk_langgraph_comparison/compare.py | tee docs/phase-evidence/P3/ADK_LANGGRAPH_EXECUTION_RESULTS.txt
deactivate
```

Do not add prototype dependencies to production `backend/requirements.txt`. If installation or execution fails, retain the error output and mark the prototype unexecuted.

## 6. Generate a fresh P3 source bundle after all code changes

First inspect the installed Repomix options:

```bash
npx --no-install repomix --help
```

Then generate a separately named output using the installed version's supported output option. Do not overwrite the historical `repomix-output.xml` or any P2 XML feeder. Calculate its digest:

```bash
shasum -a 256 CohortOps-P3-Final-Source-20261220.xml
```

Check the generated bundle header, included-file count, excluded secrets/backups, branch/HEAD metadata and presence of the P2 closure feeder hash before submission.

## 7. Screenshots

Capture real screenshots from the running local application for: model configuration list, configuration detail/revision, test/publish/rollback audit history, AgentRun list/detail, finding revision and authorized learner drill-down, and CaseBrief view. Redact tokens and learner-identifying information. Do not synthesize screenshots.

## Important

The local backend full suite and frontend build must be run after the final code changes. Reviewer acceptance must come from the maintainer; these commands cannot produce that decision.
