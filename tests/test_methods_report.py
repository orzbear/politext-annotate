from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import select

from political_annotator.db import (
    Annotation,
    Assignment,
    Dataset,
    DatasetVersion,
    Evaluation,
    Item,
    Project,
    Record,
    Selection,
    Study,
    User,
    database,
    digest,
    migrate,
)
from political_annotator.methods_report import build_methods_report
from political_annotator.presets import starter_config
from political_annotator.services import create_evaluation, plan_prompt_test


def test_methods_report_matches_frozen_ai_and_human_evaluations_without_corpus_rows(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'methods.db'}")
    migrate(engine)
    with factory.begin() as session:
        owner = User(username="methods-private-owner", password="test-password")
        annotator = User(username="methods-second-annotator", password="test-password")
        session.add_all([owner, annotator])
        session.flush()
        project = Project(name="Synthetic methods project", owner_id=owner.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        other_project = Project(name="Other synthetic project", owner_id=owner.id, draft={}, revision=0)
        session.add(other_project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic corpus")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 3})
        session.add(version)
        session.flush()
        texts = [f"SYNTHETIC PRIVATE ROW TEXT {index}" for index in range(3)]
        records = [Record(version_id=version.id, external_id=f"private-id-{index}", text=text,
                          text_hash=hashlib.sha256(text.encode()).hexdigest(), position=index,
                          metadata_json={}) for index, text in enumerate(texts)]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=version.id, name="Frozen development",
                              purpose="development", seed=23, record_ids=[record.id for record in records[:2]])
        config = starter_config("blank")
        config.update(name="Synthetic stance codebook", question="How is the proposal evaluated?",
                      instructions="Code only the synthetic target statement.")
        project.draft = config
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, study])
        session.flush()

        for index, record in enumerate(records[:2]):
            for user, label in ((owner, "category_a"), (annotator, "category_b" if index == 0 else "category_a")):
                assignment = Assignment(project_id=project.id, study_id=study.id, record_id=record.id,
                                        user_id=user.id, revision=1, status="submitted")
                session.add(assignment)
                session.flush()
                values = {"label": label}
                annotation = Annotation(assignment_id=assignment.id, revision=1, values=values,
                                        status="submitted", sha256=digest(values))
                session.add(annotation)
        provider = {"provider": "openai", "model": "synthetic-methods-model",
                    "generation": {"temperature": 0.15, "max_output_tokens": 512}}
        run = plan_prompt_test(session, project, study, selection, provider, limit=2)
        session.flush()
        items = list(session.scalars(select(Item).where(Item.job_id == run.id)))
        for item in items:
            item.status = "success"
            item.result = {"values": {"label": "category_a"}, "prompt_version": run.config["prompt_version"]}
        ai_evaluation = create_evaluation(session, project.id, study, selection, owner.id, job=run)
        human_evaluation = create_evaluation(session, project.id, study, selection, owner.id,
                                             comparison_user_id=annotator.id)
        session.flush()
        project_id, ai_evaluation_id, human_evaluation_id = project.id, ai_evaluation.id, human_evaluation.id
        study_id, selection_id, run_id = study.id, selection.id, run.id
        expected_sample_sha256 = digest(selection.record_ids)
        expected_report_fields = set(ai_evaluation.report["fields"])
        foreign_evaluation = Evaluation(project_id=other_project.id, manifest={}, report={})
        session.add(foreign_evaluation)
        session.flush()
        foreign_evaluation_id = foreign_evaluation.id

    with factory.begin() as session:
        ai_report = build_methods_report(session, project_id, ai_evaluation_id)
        assert f"`{ai_evaluation_id}`" in ai_report
        assert f"`{study_id}`" in ai_report
        assert f"`{selection_id}`" in ai_report
        assert expected_sample_sha256 in ai_report
        assert f"`{run_id}`" in ai_report
        assert "Synthetic corpus" in ai_report
        assert "Synthetic stance codebook" in ai_report
        assert "synthetic-methods-model" in ai_report
        assert "Run targets overlapping evaluation sample: 2 of 2" in ai_report
        assert "Prompt SHA-256" in ai_report
        assert "Aggregate field metrics" in ai_report
        assert all(key in ai_report for key in expected_report_fields)
        assert all(text not in ai_report for text in texts)
        assert all(record.external_id not in ai_report for record in session.scalars(select(Record)))
        assert "methods-private-owner" not in ai_report
        assert "methods-second-annotator" not in ai_report

        human_report = build_methods_report(session, project_id, human_evaluation_id)
        assert "two-annotator agreement evaluation" in human_report
        assert "Pinned first-annotator revisions: 2" in human_report
        assert "Pinned second-annotator revisions: 2" in human_report
        assert "synthetic-methods-model" not in human_report

        ai_evaluation = session.get(Evaluation, ai_evaluation_id)
        assert ai_evaluation
        original_record_ids = ai_evaluation.manifest["record_ids"]
        ai_evaluation.manifest["record_ids"] = original_record_ids[:1]
        with pytest.raises(ValueError, match="frozen codebook or sample"):
            build_methods_report(session, project_id, ai_evaluation_id)
        ai_evaluation.manifest["record_ids"] = original_record_ids
        with pytest.raises(ValueError, match="from this project"):
            build_methods_report(session, project_id, "not-an-evaluation")
        with pytest.raises(ValueError, match="from this project"):
            build_methods_report(session, project_id, foreign_evaluation_id)
