from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import inspect, select, text

from political_annotator.db import (
    Dataset,
    DatasetVersion,
    Migration,
    Project,
    Record,
    User,
    database,
    digest,
    migrate,
)
from political_annotator.segmentation import (
    _spans,
    create_segmented_dataset_version,
    structural_context_window,
)


@pytest.fixture
def segmentation_store(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'segmentation.db'}")
    migrate(engine)
    with factory.begin() as session:
        user = User(username="segmentation-test", password="test-password")
        session.add(user)
        session.flush()
        project = Project(name="Synthetic segmentation", owner_id=user.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        original_text = "  First paragraph.\n\nSecond paragraph has two sentences. Last one!  "
        source = DatasetVersion(
            dataset_id=dataset.id, number=1,
            manifest={"count": 1, "source": {"test": True}},
        )
        session.add(source)
        session.flush()
        parent = Record(
            version_id=source.id, external_id="document-a", text=original_text,
            text_hash=hashlib.sha256(original_text.encode()).hexdigest(), position=0,
            metadata_json={"source": "synthetic"},
        )
        session.add(parent)
        session.flush()
        data = (project.id, dataset.id, source.id, parent.id, original_text)
    yield engine, factory, data
    engine.dispose()


def test_paragraph_and_sentence_spans_preserve_exact_offsets():
    text_value = "  First sentence. Second sentence!\n\nThird paragraph?  "
    paragraph_spans = _spans(text_value, "paragraph")
    assert [text_value[start:end] for start, end in paragraph_spans] == [
        "First sentence. Second sentence!", "Third paragraph?",
    ]
    sentence_spans = _spans(text_value, "sentence")
    assert [text_value[start:end] for start, end in sentence_spans] == [
        "First sentence.", "Second sentence!", "Third paragraph?",
    ]
    assert all(text_value[start:end].strip() for start, end in sentence_spans)
    windows_text = "Alpha paragraph.\r\n\r\nBeta paragraph."
    assert [windows_text[start:end] for start, end in _spans(windows_text, "paragraph")] == [
        "Alpha paragraph.", "Beta paragraph.",
    ]


def test_segmented_version_pins_parent_offsets_and_context_window(segmentation_store):
    _, factory, (project_id, dataset_id, source_id, parent_id, original_text) = segmentation_store
    with factory.begin() as session:
        version = create_segmented_dataset_version(
            session, project_id, source_id, unit="paragraph",
        )
        segment_ids = [entry["record_id"] for entry in version.manifest["records"]]
        children = list(session.query(Record).filter(Record.version_id == version.id)
                        .order_by(Record.position))
        assert version.dataset_id == dataset_id
        assert version.number == 2
        assert version.manifest["source"]["dataset_version_id"] == source_id
        assert version.manifest["segmentation"]["unit"] == "paragraph"
        assert version.manifest["segmentation_sha256"] == digest(
            {"algorithm": "structural-v1", "unit": "paragraph"}
        )
        assert [row.id for row in children] == segment_ids
        assert [row.text for row in children] == [
            "First paragraph.", "Second paragraph has two sentences. Last one!",
        ]
        for row, provenance in zip(children, version.manifest["records"], strict=True):
            assert row.parent_record_id == parent_id
            assert original_text[row.start_offset:row.end_offset] == row.text
            assert provenance["parent_text_sha256"] == session.get(Record, parent_id).text_hash
            assert row.segmentation_sha256 == version.manifest["segmentation_sha256"]
        window = structural_context_window(session, children[0].id, before=0, after=1)
        assert window["text"] == original_text[children[0].start_offset:children[1].end_offset]
        assert len(window["segments"]) == 2
        assert window["parent_record_id"] == parent_id
        assert window["unit"] == "paragraph"
        source_parent = session.get(Record, parent_id)
        assert source_parent.version_id == source_id
        assert source_parent.text == original_text


def test_sentence_segmentation_and_context_window_limits(segmentation_store):
    _, factory, (project_id, _, source_id, _, _) = segmentation_store
    with factory.begin() as session:
        version = create_segmented_dataset_version(
            session, project_id, source_id, unit="sentence",
        )
        records = list(session.query(Record).filter(Record.version_id == version.id)
                       .order_by(Record.position))
        assert [record.text for record in records] == [
            "First paragraph.", "Second paragraph has two sentences.", "Last one!",
        ]
        one = structural_context_window(session, records[1].id, before=1, after=1)
        assert len(one["segments"]) == 3
        assert one["text"] == "First paragraph.\n\nSecond paragraph has two sentences. Last one!"
        with pytest.raises(ValueError, match="between 0 and 10"):
            structural_context_window(session, records[0].id, before=11)
        with pytest.raises(ValueError, match="not a structurally segmented child"):
            structural_context_window(session, source_id)


def test_segment_creation_rejects_foreign_source_and_unknown_unit(segmentation_store):
    _, factory, (project_id, _, source_id, _, _) = segmentation_store
    with factory() as session, pytest.raises(ValueError, match="does not belong"):
        create_segmented_dataset_version(session, "foreign-project", source_id, unit="paragraph")
    with factory() as session, pytest.raises(ValueError, match="paragraph or sentence"):
        create_segmented_dataset_version(session, project_id, source_id, unit="token")


def test_context_window_rejects_tampered_parent_text(segmentation_store):
    _, factory, (project_id, _, source_id, parent_id, _) = segmentation_store
    with factory.begin() as session:
        version = create_segmented_dataset_version(
            session, project_id, source_id, unit="paragraph",
        )
        child_id = session.scalar(select(Record.id).where(Record.version_id == version.id))
    with factory.begin() as session:
        parent = session.get(Record, parent_id)
        parent.text += " changed"
    with factory() as session, pytest.raises(ValueError, match="immutable dataset manifest"):
        structural_context_window(session, child_id)


def test_context_window_rejects_tampered_segmentation_manifest(segmentation_store):
    _, factory, (project_id, _, source_id, _, _) = segmentation_store
    with factory.begin() as session:
        version = create_segmented_dataset_version(
            session, project_id, source_id, unit="paragraph",
        )
        child_id = session.scalar(select(Record.id).where(Record.version_id == version.id))
        rows = [dict(row) for row in version.manifest["records"]]
        rows[0]["start_offset"] += 1
        version.manifest = {**version.manifest, "records": rows}
        session.flush()
    with factory() as session, pytest.raises(ValueError, match="immutable dataset manifest"):
        structural_context_window(session, child_id)


def test_migration_v7_to_v9_preserves_records_and_adds_project_policies(tmp_path):
    engine, _ = database(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE records (id VARCHAR(36) PRIMARY KEY, created FLOAT, "
            "version_id VARCHAR(36) NOT NULL, external_id TEXT NOT NULL, text TEXT NOT NULL, "
            "text_hash VARCHAR(64) NOT NULL, position INTEGER NOT NULL, metadata_json JSON NOT NULL, "
            "UNIQUE(version_id, external_id))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE projects (id VARCHAR(36) PRIMARY KEY, created FLOAT, "
            "name VARCHAR(200), owner_id VARCHAR(36), draft JSON, revision INTEGER)"
        )
        connection.execute(Migration.__table__.insert(), [{"version": version} for version in range(1, 7)])
        connection.exec_driver_sql(
            "INSERT INTO records (id, created, version_id, external_id, text, text_hash, position, metadata_json) "
            "VALUES ('legacy', 1, 'version', 'old', 'unchanged', 'hash', 0, '{}')"
        )
    migrate(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("records")}
    assert {"parent_record_id", "segment_index", "start_offset", "end_offset",
            "segmentation_sha256"} <= columns
    with engine.connect() as connection:
        row = connection.execute(text(
            "SELECT text, parent_record_id, segment_index, start_offset, end_offset, "
            "segmentation_sha256 FROM records WHERE id = 'legacy'"
        )).one()
        assert tuple(row) == ("unchanged", None, None, None, None, "")
        assert connection.execute(text(
            "SELECT version FROM schema_migrations ORDER BY version"
        )).scalars().all() == list(range(1, 11))
    engine.dispose()
