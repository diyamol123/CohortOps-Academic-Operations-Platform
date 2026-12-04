"""Integration tests for version-bound configuration lifecycle."""

from uuid import uuid4
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from sqlalchemy import delete, select

from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.academic import Institution, Program
from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
    ConfigurationEvent,
)
from backend.app.services.scope_service import resolve_effective_access
from backend.app.services.policy_service import (
    DEFAULT_POLICY,
    resolve_published_support_policy,
)

from backend.app.services.configuration_service import (
    create_configuration,
    update_draft,
    test_configuration as run_configuration_test,
    publish_configuration,
    rollback_configuration,
)


@pytest.fixture
def configuration_context():
    factory = __import__(
        "backend.app.db.session", fromlist=["get_session_factory"]
    ).get_session_factory()

    institution_id = uuid4()
    program_id = uuid4()
    admin_id = uuid4()

    with factory.begin() as session:
        session.add(
            Institution(
                id=institution_id,
                name="Configuration Test Institution",
                code=f"CFG-{uuid4().hex[:10]}",
            )
        )
        session.flush()

        session.add(
            Program(
                id=program_id,
                institution_id=institution_id,
                name="Configuration Test Program",
                code=f"CPRG-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add(
            UserIdentity(
                id=admin_id,
                issuer="https://test-issuer.example",
                subject=f"configuration-admin-{admin_id}",
            )
        )
        session.flush()

        session.add(
            AccessGrant(
                institution_id=institution_id,
                user_id=admin_id,
                program_id=program_id,
                team_id=None,
                role="configuration_administrator",
                status="active",
                revision=1,
            )
        )

    context = {
        "factory": factory,
        "institution": institution_id,
        "program": program_id,
        "admin": admin_id,
    }

    yield context

    with factory.begin() as session:
        session.execute(
            delete(ConfigurationEvent).where(
                ConfigurationEvent.institution_id == institution_id
            )
        )
        session.execute(
            delete(ConfigurationRevision).where(
                ConfigurationRevision.institution_id == institution_id
            )
        )
        session.execute(
            delete(Configuration).where(
                Configuration.institution_id == institution_id
            )
        )
        session.execute(
            delete(AccessGrant).where(
                AccessGrant.institution_id == institution_id
            )
        )
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == admin_id)
        )
        session.execute(
            delete(Program).where(Program.institution_id == institution_id)
        )
        session.execute(
            delete(Institution).where(Institution.id == institution_id)
        )


def _access(session, context):
    return resolve_effective_access(
        session,
        user_id=context["admin"],
        institution_id=context["institution"],
    )


def _create(context):
    with context["factory"]() as session:
        config, revision = create_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            institution_id=context["institution"],
            program_id=context["program"],
            kind="connector",
            content={"adapter": "unregistered-test-adapter"},
            credential_binding=f"secret-ref:{context['institution']}:test-binding",
        )
        session.commit()
        return config.id, revision.revision


def test_secret_values_are_rejected(configuration_context):
    context = configuration_context

    with context["factory"]() as session:
        with pytest.raises(ValueError, match="secret references"):
            create_configuration(
                session,
                access=_access(session, context),
                actor_id=context["admin"],
                institution_id=context["institution"],
                program_id=context["program"],
                kind="connector",
                content={"password": "must-not-be-stored"},
            )


def test_server_test_does_not_allow_caller_to_force_success(
    configuration_context,
):
    context = configuration_context
    configuration_id, revision_number = _create(context)

    with context["factory"]() as session:
        result = run_configuration_test(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

        assert result.status == "draft"
        assert result.test_result["passed"] is False
        assert result.test_result["diagnostics"]["adapter"] == "connector"


def test_failed_test_cannot_be_published(configuration_context):
    context = configuration_context
    configuration_id, revision_number = _create(context)

    with context["factory"]() as session:
        run_configuration_test(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

    with context["factory"]() as session:
        with pytest.raises(ValueError, match="must pass testing"):
            publish_configuration(
                session,
                access=_access(session, context),
                actor_id=context["admin"],
                configuration_id=configuration_id,
                expected_revision=revision_number,
            )


def test_stale_revision_cannot_be_published(configuration_context):
    context = configuration_context
    configuration_id, revision_number = _create(context)

    with context["factory"]() as session:
        with pytest.raises(ValueError, match="revision conflict"):
            publish_configuration(
                session,
                access=_access(session, context),
                actor_id=context["admin"],
                configuration_id=configuration_id,
                expected_revision=revision_number + 1,
            )


def test_rollback_creates_a_new_draft_revision(configuration_context):
    context = configuration_context
    configuration_id, first_revision = _create(context)

    with context["factory"]() as session:
        config, second = update_draft(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=first_revision,
            content={"adapter": "updated-test-adapter"},
            credential_binding=f"secret-ref:{context['institution']}:updated-binding",
        )
        session.commit()
        second_revision = second.revision

    with context["factory"]() as session:
        config, revision = rollback_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            target_revision=first_revision,
            expected_revision=second_revision,
        )
        session.commit()

        assert revision.revision == second_revision + 1
        assert revision.status == "draft"
        assert config.current_revision == second_revision + 1
        assert revision.credential_binding == f"secret-ref:{context['institution']}:test-binding"


def test_successful_connector_test_can_be_published(
    configuration_context, monkeypatch
):
    context = configuration_context

    def fake_adapter(*, institution_id, content, credential_binding):
        assert institution_id == context["institution"]
        assert content["adapter"] == "json_feed"
        return [], "test-watermark"

    monkeypatch.setattr(
        "backend.app.services.configuration_service.execute_registered_adapter",
        fake_adapter,
    )

    with context["factory"]() as session:
        config, revision = create_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            institution_id=context["institution"],
            program_id=context["program"],
            kind="connector",
            content={
                "adapter": "json_feed",
                "connector_key": "configuration-test-connector",
            },
        )
        session.commit()
        configuration_id = config.id
        revision_number = revision.revision

    with context["factory"]() as session:
        result = run_configuration_test(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

        assert result.status == "tested"
        assert result.test_result["passed"] is True
        assert "registered_adapter" in result.test_result["diagnostics"]["checks"]
        assert result.test_result["diagnostics"]["records_available"] == 0
        assert result.test_result["diagnostics"]["watermark_available"] is True

    with context["factory"]() as session:
        config, published = publish_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

        assert published.status == "published"
        assert config.published_revision == revision_number



def test_mapping_change_after_test_requires_retesting_before_publish(
    configuration_context, monkeypatch
):
    context = configuration_context
    adapter_calls = []

    def fake_adapter(*, institution_id, content, credential_binding):
        adapter_calls.append(content["field_mappings"].copy())
        return [], "mapping-test-watermark"

    monkeypatch.setattr(
        "backend.app.services.configuration_service.execute_registered_adapter",
        fake_adapter,
    )

    with context["factory"]() as session:
        config, revision = create_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            institution_id=context["institution"],
            program_id=context["program"],
            kind="connector",
            content={
                "adapter": "json_feed",
                "connector_key": "mapping-change-regression",
                "field_mappings": {"external_student_id": "student_id"},
            },
        )
        session.commit()
        configuration_id = config.id
        first_revision = revision.revision

    # Test the original mapping successfully.
    with context["factory"]() as session:
        tested = run_configuration_test(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=first_revision,
        )
        session.commit()
        assert tested.status == "tested"
        assert tested.test_result["passed"] is True

    # Change the mapping, which creates a new, untested revision.
    with context["factory"]() as session:
        config, changed = update_draft(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=first_revision,
            content={
                "adapter": "json_feed",
                "connector_key": "mapping-change-regression",
                "field_mappings": {"external_student_id": "different_student_id"},
            },
        )
        session.commit()
        changed_revision = changed.revision
        assert changed_revision == first_revision + 1
        assert changed.status == "draft"
        assert config.current_revision == changed_revision

    # The old test result must not authorize publication of the changed mapping.
    with context["factory"]() as session:
        with pytest.raises(ValueError, match="exact current revision must pass testing"):
            publish_configuration(
                session,
                access=_access(session, context),
                actor_id=context["admin"],
                configuration_id=configuration_id,
                expected_revision=changed_revision,
            )
        session.rollback()

    assert adapter_calls == [
        {"external_student_id": "student_id"}
    ]


def test_concurrent_publication_allows_only_one_winner(configuration_context):
    """Two concurrent publishers cannot publish the same revision twice."""
    context = configuration_context
    configuration_id, revision_number = _create(context)

    with context["factory"].begin() as session:
        revision = session.scalar(
            select(ConfigurationRevision).where(
                ConfigurationRevision.configuration_id == configuration_id,
                ConfigurationRevision.revision == revision_number,
            )
        )
        revision.status = "tested"
        revision.tested_at = datetime.now(timezone.utc)
        revision.tested_by = context["admin"]
        revision.test_result = {
            "passed": True,
            "diagnostics": {"checks": ["concurrency_test"]},
        }

    barrier = Barrier(2)

    def attempt_publication():
        with context["factory"]() as session:
            access = _access(session, context)
            barrier.wait(timeout=10)

            try:
                publish_configuration(
                    session,
                    access=access,
                    actor_id=context["admin"],
                    configuration_id=configuration_id,
                    expected_revision=revision_number,
                )
                session.commit()
                return "published"
            except ValueError:
                session.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(attempt_publication),
            executor.submit(attempt_publication),
        ]
        results = [future.result(timeout=30) for future in futures]

    assert results.count("published") == 1
    assert results.count("rejected") == 1

    with context["factory"]() as session:
        config = session.get(Configuration, configuration_id)
        assert config.published_revision == revision_number

        publication_events = session.scalars(
            select(ConfigurationEvent).where(
                ConfigurationEvent.configuration_id == configuration_id,
                ConfigurationEvent.action == "published",
            )
        ).all()

        assert len(publication_events) == 1


def test_valid_support_policy_can_be_tested_and_published(configuration_context):
    from copy import deepcopy
    from backend.app.services.policy_service import DEFAULT_POLICY

    context = configuration_context

    with context["factory"]() as session:
        config, revision = create_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            institution_id=context["institution"],
            program_id=context["program"],
            kind="policy",
            content=deepcopy(DEFAULT_POLICY),
        )
        session.commit()
        configuration_id = config.id
        revision_number = revision.revision

    with context["factory"]() as session:
        tested = run_configuration_test(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

        assert tested.status == "tested"
        assert tested.test_result["passed"] is True
        assert "support_policy_schema" in tested.test_result["diagnostics"]["checks"]

    with context["factory"]() as session:
        config, published = publish_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

        assert published.status == "published"
        assert config.published_revision == revision_number


def test_invalid_support_policy_cannot_be_published(configuration_context):
    from copy import deepcopy
    from backend.app.services.policy_service import DEFAULT_POLICY

    context = configuration_context
    invalid_policy = deepcopy(DEFAULT_POLICY)
    invalid_policy["attendance"]["high_below"] = 90

    with context["factory"]() as session:
        config, revision = create_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            institution_id=context["institution"],
            program_id=context["program"],
            kind="policy",
            content=invalid_policy,
        )
        session.commit()
        configuration_id = config.id
        revision_number = revision.revision

    with context["factory"]() as session:
        tested = run_configuration_test(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

        assert tested.status == "draft"
        assert tested.test_result["passed"] is False

    with context["factory"]() as session:
        with pytest.raises(ValueError, match="exact current revision must pass testing"):
            publish_configuration(
                session,
                access=_access(session, context),
                actor_id=context["admin"],
                configuration_id=configuration_id,
                expected_revision=revision_number,
            )
        session.rollback()


def test_policy_resolver_returns_none_when_no_policy_is_published(
    configuration_context,
):
    context = configuration_context

    with context["factory"]() as session:
        result = resolve_published_support_policy(
            session,
            institution_id=context["institution"],
            program_id=context["program"],
        )

    assert result is None


def test_policy_resolver_checks_scope_and_content_hash(configuration_context):
    from copy import deepcopy

    context = configuration_context

    with context["factory"]() as session:
        config, revision = create_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            institution_id=context["institution"],
            program_id=context["program"],
            kind="policy",
            content=deepcopy(DEFAULT_POLICY),
        )
        session.commit()
        configuration_id = config.id
        revision_number = revision.revision

    with context["factory"]() as session:
        tested = run_configuration_test(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()
        assert tested.test_result["passed"] is True

    with context["factory"]() as session:
        publish_configuration(
            session,
            access=_access(session, context),
            actor_id=context["admin"],
            configuration_id=configuration_id,
            expected_revision=revision_number,
        )
        session.commit()

    with context["factory"]() as session:
        result = resolve_published_support_policy(
            session,
            institution_id=context["institution"],
            program_id=context["program"],
        )
        assert result["configuration_id"] == str(configuration_id)
        assert result["revision"] == revision_number
        assert result["policy"] == DEFAULT_POLICY
        assert len(result["content_hash"]) == 64

        wrong_scope = resolve_published_support_policy(
            session,
            institution_id=context["institution"],
            program_id=uuid4(),
        )
        assert wrong_scope is None

    with context["factory"].begin() as session:
        stored_revision = session.scalar(
            select(ConfigurationRevision).where(
                ConfigurationRevision.configuration_id == configuration_id,
                ConfigurationRevision.revision == revision_number,
            )
        )
        corrupted_content = deepcopy(stored_revision.content)
        corrupted_content["attendance"]["high_below"] = 70
        stored_revision.content = corrupted_content

    with context["factory"]() as session:
        with pytest.raises(ValueError, match="content hash mismatch"):
            resolve_published_support_policy(
                session,
                institution_id=context["institution"],
                program_id=context["program"],
            )
