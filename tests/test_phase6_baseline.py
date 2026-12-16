from __future__ import annotations

import hashlib

from sqlalchemy import select

from political_annotator.db import (
    Assignment,
    Dataset,
    DatasetVersion,
    Item,
    Job,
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
from political_annotator.services import create_evaluation, plan_run, save_annotation
from political_annotator.worker import tick


def test_synthetic_no_retrieval_baseline_uses_labeled_development_sample(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'phase6-baseline.db'}")
    migrate(engine)
    with factory.begin() as session:
        annotator = User(username="phase6-baseline-annotator", password="test-password")
        session.add(annotator)
        session.flush()
        project = Project(name="Synthetic Phase 6 baseline", owner_id=annotator.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic acceptance corpus")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 2})
        session.add(version)
        session.flush()
        texts = ["Synthetic text supports category A.", "Synthetic text supports category B."]
        records = [
            Record(version_id=version.id, external_id=f"synthetic-{index}", text=text,
                   text_hash=hashlib.sha256(text.encode()).hexdigest(), position=index, metadata_json={})
            for index, text in enumerate(texts)
        ]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=version.id,
                              name="Synthetic labelled development sample", purpose="development",
                              seed=17, record_ids=[record.id for record in records])
        config = starter_config("blank")
        assert config["examples"] == [] and config["example_ids"] == []
        assert not config.get("retrieved_context")
        project.draft = config
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, study])
        session.flush()

        labels = ["category_a", "category_b"]
        for record, label in zip(records, labels):
            assignment = Assignment(project_id=project.id, study_id=study.id, record_id=record.id,
                                    user_id=annotator.id)
            session.add(assignment)
            session.flush()
            save_annotation(session, assignment, {"label": label}, expected_revision=0,
                            submitted=True, actor_id=annotator.id)

        baseline = plan_run(
            session, project.id, study, selection,
            {"provider": "openai", "model": "synthetic-baseline-model",
             "generation": {"max_output_tokens": 128}},
        )
        baseline.status = "queued"
        session.flush()
        baseline_id, project_id = baseline.id, project.id
        sample_ids = list(selection.record_ids)

    def mocked_provider(_provider, _request):
        return {"complete": True, "values": {"label": "category_a"}}

    with factory() as session:
        item_count = len(list(session.scalars(select(Item).where(Item.job_id == baseline_id))))
    assert item_count == len(sample_ids) == 2
    for _ in range(item_count):
        assert tick(factory, mocked_provider)

    with factory.begin() as session:
        baseline = session.get(Job, baseline_id)
        study = session.scalar(select(Study).where(Study.project_id == project_id))
        selection = session.scalar(select(Selection).where(Selection.project_id == project_id))
        annotator = session.scalar(select(User).where(User.username == "phase6-baseline-annotator"))
        assert baseline and study and selection and annotator
        assert baseline.status == "completed"
        assert baseline.config["record_ids"] == sample_ids == selection.record_ids
        assert baseline.config["study_sha256"] == study.sha256
        assert baseline.config["study"]["examples"] == []
        assert baseline.config["study"]["example_ids"] == []
        assert not baseline.config["study"].get("retrieved_context")
        evaluation = create_evaluation(session, project_id, study, selection, annotator.id, job=baseline)
        session.flush()
        assert evaluation.manifest["kind"] == "model_evaluation"
        assert evaluation.manifest["job_id"] == baseline.id
        assert evaluation.manifest["record_ids"] == sample_ids
        assert set(evaluation.manifest["reference_versions"]) == set(sample_ids)
        assert evaluation.report["reference_count"] == 2
        assert evaluation.report["valid_prediction_count"] == 2
        assert evaluation.report["heldout"] is False
