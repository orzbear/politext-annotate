from __future__ import annotations

import pytest

from political_annotator.db import (
    Annotation,
    Assignment,
    Dataset,
    DatasetVersion,
    Project,
    Record,
    Selection,
    Study,
    User,
    database,
    digest,
    migrate,
)
from political_annotator.presets import starter_config
from political_annotator.services import adjudication_queue, create_evaluation


def test_disagreement_queue_filters_fields_and_uses_frozen_annotation_revisions(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'adjudication.db'}")
    migrate(engine)
    with factory.begin() as session:
        owner = User(username="queue-owner", password="test-password")
        first_annotator = User(username="queue-first", password="test-password")
        second_annotator = User(username="queue-second", password="test-password")
        session.add_all([owner, first_annotator, second_annotator])
        session.flush()
        project = Project(name="Queue project", owner_id=owner.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 2})
        session.add(version)
        session.flush()
        records = [Record(version_id=version.id, external_id=f"q{index}", text=f"Synthetic text {index}",
                          text_hash=f"{index:064x}", position=index, metadata_json={}) for index in range(2)]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=version.id, name="Agreement sample",
                              purpose="annotation", seed=17, record_ids=[record.id for record in records])
        config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, study])
        session.flush()
        annotations = {}
        for record_index, record in enumerate(records):
            first_value = "category_a"
            second_value = "category_b" if record_index == 0 else "category_a"
            for user, value in ((first_annotator, first_value), (second_annotator, second_value)):
                assignment = Assignment(project_id=project.id, study_id=study.id, record_id=record.id,
                                        user_id=user.id, revision=1, status="submitted")
                session.add(assignment)
                session.flush()
                values = {"label": value}
                annotation = Annotation(assignment_id=assignment.id, revision=1, values=values,
                                        status="submitted", sha256=digest(values))
                session.add(annotation)
                annotations[(record.id, user.id)] = annotation
        session.flush()
        evaluation = create_evaluation(session, project.id, study, selection,
                                      first_annotator.id, comparison_user_id=second_annotator.id)
        session.flush()
        evaluation_id, project_id = evaluation.id, project.id
        first_reference = annotations[(records[0].id, first_annotator.id)]
        first_record_id = records[0].id

    with factory.begin() as session:
        queue = adjudication_queue(session, project_id, evaluation_id)
        assert len(queue["rows"]) == 1
        row = queue["rows"][0]
        assert row["record_id"] == first_record_id
        assert row["disagreements"] == [{
            "key": "label", "label": "Label", "type": "single_choice",
            "reference_value": "category_a", "comparison_value": "category_b",
        }]
        filtered = adjudication_queue(session, project_id, evaluation_id, "label")
        assert [item["record_id"] for item in filtered["rows"]] == [first_record_id]
        with pytest.raises(ValueError, match="field in the frozen codebook"):
            adjudication_queue(session, project_id, evaluation_id, "not_a_field")

        reference_assignment = session.get(Assignment, first_reference.assignment_id)
        assert reference_assignment
        reference_assignment.revision = 2
        revised_values = {"label": "category_b"}
        session.add(Annotation(assignment_id=reference_assignment.id, revision=2, values=revised_values,
                               status="submitted", sha256=digest(revised_values)))
        session.flush()
        still_frozen = adjudication_queue(session, project_id, evaluation_id)
        assert still_frozen["rows"][0]["reference_annotation_id"] == first_reference.id
        assert still_frozen["rows"][0]["disagreements"][0]["reference_value"] == "category_a"

    with factory() as session:
        with pytest.raises(ValueError, match="frozen two-annotator evaluation"):
            adjudication_queue(session, project_id, "evaluation-from-another-project")
