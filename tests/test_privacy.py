from __future__ import annotations

import json

import pytest

from political_annotator.db import database, migrate
from political_annotator.privacy import (
    normalize_provider_policy,
    redact_provider_request,
    redact_stored_value,
)


def test_provider_policy_validates_and_redacts_message_text_without_mutating_schema():
    policy = normalize_provider_policy({
        "allow_external_provider": True,
        "redaction_terms": ["Private Name", "internal memo"],
    })
    request = {
        "system": "Follow policy for PRIVATE NAME.",
        "user": "Text: private name; metadata: INTERNAL MEMO.",
        "schema": {"properties": {"label": {"enum": ["Private Name"]}}},
    }

    redacted = redact_provider_request(request, policy)

    assert "private name" in request["user"]
    assert "[REDACTED]" in redacted["system"]
    assert "[REDACTED]" in redacted["user"]
    assert redacted["schema"] == request["schema"]
    with pytest.raises(ValueError, match="unique"):
        normalize_provider_policy({"allow_external_provider": True,
                                  "redaction_terms": ["name", "NAME"]})
    with pytest.raises(ValueError, match="at most 50"):
        normalize_provider_policy({"allow_external_provider": True,
                                  "redaction_terms": ["term"] * 51})


def test_stored_redaction_preserves_structural_identifiers_and_hashes():
    phrase = "Private value"
    redacted, count = redact_stored_value({
        "metadata": {"note": phrase}, "record_id": phrase,
        "text_sha256": phrase, "values": {"stance": phrase},
    }, [phrase])
    assert redacted == {
        "metadata": {"note": "[REDACTED]"}, "record_id": phrase,
        "text_sha256": phrase, "values": {"stance": "[REDACTED]"},
    }
    assert count == 2


def test_v7_database_upgrade_adds_compatible_privacy_and_retention_policies(tmp_path):
    engine, _ = database(f"sqlite:///{tmp_path / 'legacy-v7.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE projects (id VARCHAR(36) PRIMARY KEY, created FLOAT, name VARCHAR(200), owner_id VARCHAR(36), draft JSON, revision INTEGER)")
        connection.exec_driver_sql("INSERT INTO projects VALUES ('legacy-project', 1, 'Legacy', 'owner', '{}', 0)")
        connection.exec_driver_sql("INSERT INTO schema_migrations VALUES (1), (2), (3), (4), (5), (6), (7)")

    migrate(engine)

    with engine.connect() as connection:
        project = connection.exec_driver_sql(
            "SELECT name, provider_policy, artifact_retention_days, data_retention_days, "
            "data_retention_expires_at FROM projects WHERE id = 'legacy-project'"
        ).one()
        versions = set(connection.exec_driver_sql("SELECT version FROM schema_migrations").scalars())
    assert project.name == "Legacy"
    assert json.loads(project.provider_policy) == {
        "allow_external_provider": True, "redaction_terms": [],
    }
    assert project.artifact_retention_days is None
    assert versions == set(range(1, 11))
    assert project.artifact_retention_days is None
    assert project.data_retention_days is None
    assert project.data_retention_expires_at is None
