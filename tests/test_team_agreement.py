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
from political_annotator.services import create_team_agreement, team_agreement_report


def test_team_agreement_freezes_all_human_pairs_and_annotation_versions(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'team-agreement.db'}")
    migrate(engine)
    with factory.begin() as session:
        users = [User(username=f"team-person-{index}", password="test-password") for index in range(3)]
        session.add_all(users)
        session.flush()
        project = Project(name="Synthetic team study", owner_id=users[0].id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 2})
        session.add(version)
        session.flush()
        records = [Record(version_id=version.id, external_id=f"synthetic-{i}", text="Synthetic text.",
                          text_hash=f"{i}" * 64, position=i, metadata_json={}) for i in range(2)]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=version.id, name="Synthetic sample",
                              purpose="development", seed=8, record_ids=[record.id for record in records])
        config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, study])
        session.flush()
        expected_ids = {}
        values = {
            users[0].id: ["category_a", "category_b"],
            users[1].id: ["category_a", "category_a"],
            users[2].id: ["category_b", "category_b"],
        }
        for user in users:
            for record, label in zip(records, values[user.id]):
                assignment = Assignment(project_id=project.id, study_id=study.id, record_id=record.id,
                                        user_id=user.id, revision=1, status="submitted")
                session.add(assignment)
                session.flush()
                annotation = Annotation(assignment_id=assignment.id, revision=1, values={"label": label},
                                        status="submitted", sha256=digest({"label": label}))
                session.add(annotation)
                session.flush()
                expected_ids[(user.id, record.id)] = annotation.id

        evaluation = create_team_agreement(session, project.id, study, selection)
        session.flush()
        evaluation_id, project_id = evaluation.id, project.id
        assert evaluation.report["annotator_count"] == 3
        assert evaluation.report["pair_count"] == 3
        assert evaluation.report["pairwise_compared_record_count"] == 6
        assert evaluation.report["fields"]["label"]["defined_pair_count"] == 3
        assert evaluation.manifest["study_sha256"] == study.sha256
        assert evaluation.manifest["record_ids"] == selection.record_ids
        assert len(evaluation.manifest["pair_annotation_versions"]) == 3
        assert sum(len(pair) * 2 for pair in evaluation.manifest["pair_annotation_versions"].values()) == 12
        assert all(annotation_id in expected_ids.values()
                   for pair in evaluation.manifest["pair_annotation_versions"].values()
                   for versions in pair.values() for annotation_id in versions.values())

        report = team_agreement_report(session, project_id, evaluation_id)
        assert report["evaluation"].id == evaluation_id
        assert report["study"].id == study.id
        assert report["selection"].id == selection.id

        # A later submitted revision does not rewrite this report's frozen values.
        frozen_mean = evaluation.report["fields"]["label"]["mean_pairwise_score"]
        source_assignment = session.query(Assignment).filter_by(user_id=users[0].id, record_id=records[0].id).one()
        revised_values = {"label": "category_b"}
        source_assignment.revision = 2
        revised = Annotation(assignment_id=source_assignment.id, revision=2, values=revised_values,
                             status="submitted", sha256=digest(revised_values))
        session.add(revised)
        session.flush()
        assert team_agreement_report(session, project_id, evaluation_id)["evaluation"].report["fields"]["label"]["mean_pairwise_score"] == frozen_mean
        assert revised.id not in [annotation_id for pair in evaluation.manifest["pair_annotation_versions"].values()
                                  for versions in pair.values() for annotation_id in versions.values()]


def test_team_agreement_requires_three_human_annotators(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'team-minimum.db'}")
    migrate(engine)
    with factory.begin() as session:
        owner = User(username="team-owner", password="test-password")
        session.add(owner)
        session.flush()
        project = Project(name="Synthetic", owner_id=owner.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 1})
        session.add(version)
        session.flush()
        record = Record(version_id=version.id, external_id="only", text="Synthetic.",
                        text_hash="a" * 64, position=0, metadata_json={})
        session.add(record)
        session.flush()
        selection = Selection(project_id=project.id, version_id=version.id, name="Sample",
                              purpose="annotation", seed=1, record_ids=[record.id])
        config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, study])
        session.flush()
        with pytest.raises(ValueError, match="at least three annotators"):
            create_team_agreement(session, project.id, study, selection)
