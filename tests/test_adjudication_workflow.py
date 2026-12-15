from __future__ import annotations

import pytest
from sqlalchemy import select

from political_annotator.db import (
    Adjudication,
    AdjudicationRevision,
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
from political_annotator.services import (
    assign_adjudication,
    create_evaluation,
    save_adjudication,
)


def test_third_party_adjudicator_saves_immutable_drafts_and_final_revision(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'adjudication-workflow.db'}")
    migrate(engine)
    with factory.begin() as session:
        owner = User(username="adjudication-owner", password="test-password")
        first = User(username="adjudication-first", password="test-password")
        second = User(username="adjudication-second", password="test-password")
        session.add_all([owner, first, second])
        session.flush()
        project = Project(name="Adjudication project", owner_id=owner.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 1})
        session.add(version)
        session.flush()
        record = Record(version_id=version.id, external_id="adjudication-record",
                        text="Synthetic source text.", text_hash="a" * 64, position=0, metadata_json={})
        session.add(record)
        session.flush()
        selection = Selection(project_id=project.id, version_id=version.id, name="Agreement sample",
                              purpose="annotation", seed=1, record_ids=[record.id])
        config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, study])
        session.flush()
        annotation_ids = []
        source_assignment_ids = []
        original_annotation_snapshots = {}
        for user, code in ((first, "category_a"), (second, "category_b")):
            assignment = Assignment(project_id=project.id, study_id=study.id, record_id=record.id,
                                    user_id=user.id, revision=2, status="submitted")
            session.add(assignment)
            session.flush()
            source_assignment_ids.append(assignment.id)
            prior_values = {"label": "category_b" if code == "category_a" else "category_a"}
            prior = Annotation(assignment_id=assignment.id, revision=1, values=prior_values,
                               status="draft", sha256=digest(prior_values))
            session.add(prior)
            session.flush()
            original_annotation_snapshots[(assignment.id, prior.revision)] = (
                prior.status, prior.values, prior.sha256
            )
            values = {"label": code}
            annotation = Annotation(assignment_id=assignment.id, revision=2, values=values,
                                    status="submitted", sha256=digest(values))
            session.add(annotation)
            session.flush()
            original_annotation_snapshots[(assignment.id, annotation.revision)] = (
                annotation.status, annotation.values, annotation.sha256
            )
            annotation_ids.append(annotation.id)
        evaluation = create_evaluation(session, project.id, study, selection, first.id,
                                       comparison_user_id=second.id)
        session.flush()
        project_id, evaluation_id, record_id = project.id, evaluation.id, record.id
        owner_id, first_id = owner.id, first.id

    with factory.begin() as session:
        with pytest.raises(ValueError, match="did not provide either source label"):
            assign_adjudication(session, project_id, evaluation_id, record_id, first_id, owner_id)
        adjudication = assign_adjudication(session, project_id, evaluation_id, record_id, owner_id, owner_id)
        session.flush()
        adjudication_id = adjudication.id
        assert adjudication.reference_annotation_id == annotation_ids[0]
        assert adjudication.comparison_annotation_id == annotation_ids[1]
        assert assign_adjudication(session, project_id, evaluation_id, record_id, owner_id, owner_id).id == adjudication_id
        with pytest.raises(ValueError, match="not assigned to you"):
            save_adjudication(session, project_id, adjudication, first_id, {"label": "category_a"}, "", 0, False)

        draft = save_adjudication(session, project_id, adjudication, owner_id,
                                  {"label": "category_a"}, "Reviewing the two submitted labels.", 0, False)
        session.flush()
        assert draft.revision == 1 and draft.status == "draft"
        with pytest.raises(ValueError, match="changed in another window"):
            save_adjudication(session, project_id, adjudication, owner_id,
                              {"label": "category_b"}, "stale", 0, False)
        with pytest.raises(ValueError, match="rationale"):
            save_adjudication(session, project_id, adjudication, owner_id,
                              {"label": "category_a"}, "", 1, True)
        final = save_adjudication(session, project_id, adjudication, owner_id,
                                  {"label": "category_a"}, "The text directly supports category A.", 1, True)
        session.flush()
        assert final.revision == 2 and final.status == "submitted"
        with pytest.raises(ValueError, match="final and cannot be changed"):
            save_adjudication(session, project_id, adjudication, owner_id,
                              {"label": "category_b"}, "Changed mind", 2, True)

    with factory() as session:
        adjudication = session.get(Adjudication, adjudication_id)
        revisions = list(session.scalars(select(AdjudicationRevision).where(
            AdjudicationRevision.adjudication_id == adjudication_id
        ).order_by(AdjudicationRevision.revision)))
        assert adjudication and adjudication.status == "submitted" and adjudication.revision == 2
        assert [(revision.revision, revision.status) for revision in revisions] == [(1, "draft"), (2, "submitted")]
        assert revisions[0].values == revisions[1].values == {"label": "category_a"}
        assert revisions[0].sha256 != revisions[1].sha256
        source = list(session.scalars(select(Annotation).where(
            Annotation.assignment_id.in_(source_assignment_ids)
        ).order_by(Annotation.assignment_id, Annotation.revision)))
        assert len(source) == 4
        assert {(item.assignment_id, item.revision): (item.status, item.values, item.sha256)
                for item in source} == original_annotation_snapshots
        source_assignments = list(session.scalars(select(Assignment).where(
            Assignment.id.in_(source_assignment_ids)
        )))
        assert {(item.id, item.revision, item.status) for item in source_assignments} == {
            (assignment_id, 2, "submitted") for assignment_id in source_assignment_ids
        }
