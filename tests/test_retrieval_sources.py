from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import select

from political_annotator.db import (
    Annotation,
    Assignment,
    Dataset,
    DatasetVersion,
    Project,
    Record,
    RetrievalSource,
    RetrievalSourceVersion,
    Selection,
    Study,
    User,
    database,
    digest,
    migrate,
)
from political_annotator.presets import starter_config
from political_annotator.services import create_development_example_source_version, save_annotation


def test_development_example_source_versions_pin_exact_independent_labels(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'retrieval-sources.db'}")
    migrate(engine)
    with factory.begin() as session:
        annotator = User(username="retrieval-source-annotator", password="test-password")
        session.add(annotator)
        session.flush()
        project = Project(name="Synthetic retrieval project", owner_id=annotator.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic examples")
        session.add(dataset)
        session.flush()
        dataset_version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 2})
        session.add(dataset_version)
        session.flush()
        records = [
            Record(version_id=dataset_version.id, external_id=f"example-{index}",
                   text=f"Synthetic development source {index}.",
                   text_hash=hashlib.sha256(f"Synthetic development source {index}.".encode()).hexdigest(),
                   position=index, metadata_json={})
            for index in range(2)
        ]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=dataset_version.id,
                              name="Labelled development examples", purpose="development", seed=8,
                              record_ids=[record.id for record in records])
        config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, study])
        session.flush()
        assignments = []
        for index, record in enumerate(records):
            assignment = Assignment(project_id=project.id, study_id=study.id, record_id=record.id,
                                    user_id=annotator.id)
            session.add(assignment)
            session.flush()
            save_annotation(session, assignment, {"label": "category_a" if index == 0 else "category_b"},
                            expected_revision=0, submitted=True, actor_id=annotator.id)
            session.refresh(assignment)
            assignments.append(assignment)

        source, first_version = create_development_example_source_version(
            session, project.id, study, selection, annotator.id, source_name="Reviewed development labels"
        )
        session.flush()
        first_manifest = first_version.manifest.copy()
        first_items = list(first_version.manifest["items"])
        assert source.kind == "labelled_development_examples"
        assert first_version.number == 1
        assert first_version.sha256 == digest(first_version.manifest)
        assert first_version.manifest["record_ids"] == selection.record_ids
        assert [item["annotation_id"] for item in first_items] == [
            session.scalar(select(Annotation.id).where(
                Annotation.assignment_id == assignment.id, Annotation.revision == 1
            )) for assignment in assignments
        ]
        assert all("text" not in item for item in first_items)

        revised_values = {"label": "category_b"}
        save_annotation(session, assignments[0], revised_values, expected_revision=1,
                        submitted=True, actor_id=annotator.id)
        session.flush()
        session.refresh(assignments[0])
        source, second_version = create_development_example_source_version(
            session, project.id, study, selection, annotator.id, source_id=source.id
        )
        session.flush()
        assert second_version.number == 2
        assert second_version.sha256 != first_version.sha256
        assert first_version.manifest == first_manifest
        assert second_version.manifest["items"][0]["annotation_id"] != first_items[0]["annotation_id"]
        assert second_version.manifest["items"][1] == first_items[1]
        assert len(list(session.scalars(select(RetrievalSourceVersion).where(
            RetrievalSourceVersion.source_id == source.id
        )))) == 2


def test_source_rejects_heldout_and_unlabeled_records(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'retrieval-source-boundaries.db'}")
    migrate(engine)
    with factory.begin() as session:
        annotator = User(username="retrieval-boundary-annotator", password="test-password")
        session.add(annotator)
        session.flush()
        project = Project(name="Synthetic boundary project", owner_id=annotator.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        dataset_version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 2})
        session.add(dataset_version)
        session.flush()
        records = [
            Record(version_id=dataset_version.id, external_id=f"boundary-{index}",
                   text=f"Synthetic boundary text {index}.",
                   text_hash=hashlib.sha256(f"Synthetic boundary text {index}.".encode()).hexdigest(),
                   position=index, metadata_json={})
            for index in range(2)
        ]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=dataset_version.id,
                              name="Development", purpose="development", seed=1,
                              record_ids=[records[0].id])
        study_config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=study_config, sha256=digest(study_config))
        session.add_all([selection, study])
        session.flush()
        assignment = Assignment(project_id=project.id, study_id=study.id, record_id=records[0].id,
                                user_id=annotator.id)
        session.add(assignment)
        session.flush()
        save_annotation(session, assignment, {"label": "category_a"}, expected_revision=0,
                        submitted=True, actor_id=annotator.id)
        duplicate_record = Record(version_id=dataset_version.id, external_id="duplicate-text",
                                  text=records[0].text, text_hash=records[0].text_hash,
                                  position=2, metadata_json={})
        session.add(duplicate_record)
        session.flush()
        duplicate_selection = Selection(project_id=project.id, version_id=dataset_version.id,
                                        name="Duplicate-text development", purpose="development", seed=4,
                                        record_ids=[records[0].id, duplicate_record.id])
        session.add(duplicate_selection)
        session.flush()
        with pytest.raises(ValueError, match="Duplicate text"):
            create_development_example_source_version(
                session, project.id, study, duplicate_selection, annotator.id,
                source_name="Duplicate text source",
            )

        other_project = Project(name="Other synthetic project", owner_id=annotator.id, draft={}, revision=0)
        session.add(other_project)
        session.flush()
        other_selection = Selection(project_id=other_project.id, version_id=dataset_version.id,
                                    name="Foreign development", purpose="development", seed=5,
                                    record_ids=[records[0].id])
        session.add(other_selection)
        session.flush()
        with pytest.raises(ValueError, match="belong to this project"):
            create_development_example_source_version(
                session, project.id, study, other_selection, annotator.id,
                source_name="Cross-project source",
            )

        heldout = Selection(project_id=project.id, version_id=dataset_version.id,
                            name="Invalid heldout overlap", purpose="heldout", seed=2,
                            record_ids=[records[0].id])
        session.add(heldout)
        session.flush()
        with pytest.raises(ValueError, match="Held-out texts"):
            create_development_example_source_version(
                session, project.id, study, selection, annotator.id, source_name="Should fail"
            )

        unlabelled = Selection(project_id=project.id, version_id=dataset_version.id,
                               name="Unlabelled development", purpose="development", seed=3,
                               record_ids=[records[1].id])
        session.add(unlabelled)
        session.flush()
        with pytest.raises(ValueError, match="submitted label for every development record"):
            create_development_example_source_version(
                session, project.id, study, unlabelled, annotator.id, source_name="Should also fail"
            )
        assert session.scalar(select(RetrievalSource.id).where(
            RetrievalSource.project_id == project.id
        )) is None
