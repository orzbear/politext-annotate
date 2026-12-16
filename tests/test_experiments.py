from __future__ import annotations

import pytest
from sqlalchemy import inspect, select

from political_annotator.db import (
    Annotation,
    Assignment,
    Attempt,
    Base,
    Dataset,
    DatasetVersion,
    Evaluation,
    Experiment,
    ExperimentRun,
    Item,
    Job,
    Migration,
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
    add_experiment_run,
    create_evaluation,
    create_experiment,
    create_experiment_comparison,
    select_records,
)


def test_schema_v1_upgrades_to_experiments_without_changing_existing_rows(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'schema-v1.db'}")
    legacy_tables = [table for table in Base.metadata.sorted_tables
                     if table.name not in {"experiments", "experiment_runs", "attempts",
                                           "retrieval_sources", "retrieval_source_versions",
                                           "retrieval_queries"}]
    Base.metadata.create_all(engine, tables=legacy_tables)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE attempts (id VARCHAR(36) PRIMARY KEY, created FLOAT NOT NULL, "
            "item_id VARCHAR(36) NOT NULL REFERENCES job_items(id), number INTEGER NOT NULL, "
            "request JSON NOT NULL, response JSON NOT NULL, status VARCHAR(30) NOT NULL)"
        )
    with factory.begin() as session:
        user = User(username="legacy-owner", password="test-password")
        session.add(user)
        session.flush()
        project = Project(name="Legacy project", owner_id=user.id, draft={}, revision=0)
        session.add_all([project, Migration(version=1)])
        session.flush()
        project_id = project.id

    migrate(engine)
    migrate(engine)

    assert {"experiments", "experiment_runs", "adjudications", "adjudication_revisions",
            "retrieval_sources", "retrieval_source_versions", "retrieval_queries"} <= set(inspect(engine).get_table_names())
    assert "completed_at" in {column["name"] for column in inspect(engine).get_columns("attempts")}
    assert {"parent_record_id", "segment_index", "start_offset", "end_offset",
            "segmentation_sha256"} <= {
        column["name"] for column in inspect(engine).get_columns("records")
    }
    with factory() as session:
        assert set(session.scalars(select(Migration.version))) == {1, 2, 3, 4, 5, 6, 7, 8, 9, 10}
        project = session.get(Project, project_id)
        assert project and project.name == "Legacy project"


def test_experiment_groups_only_runs_from_its_frozen_development_sample(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'experiment.db'}")
    migrate(engine)
    with factory.begin() as session:
        user = User(username="experiment-owner", password="test-password")
        session.add(user)
        session.flush()
        project = Project(name="Experiment project", owner_id=user.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 2})
        session.add(version)
        session.flush()
        records = [
            Record(version_id=version.id, external_id=f"r{i}", text=f"Synthetic text {i}",
                   text_hash=f"{i:064x}", position=i, metadata_json={})
            for i in range(2)
        ]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=version.id, name="Development",
                              purpose="development", seed=1, record_ids=[record.id for record in records])
        alternate_selection = Selection(project_id=project.id, version_id=version.id, name="Other development",
                                        purpose="development", seed=2, record_ids=[records[1].id])
        session.add_all([selection, alternate_selection])
        session.flush()
        study_config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=study_config, sha256=digest(study_config))
        session.add(study)
        session.flush()
        config = {"selection_id": selection.id, "record_ids": [record.id for record in records],
                  "study_id": study.id, "study_sha256": study.sha256, "study": study_config,
                  "prompt_version": "prompt-v1", "prompt_sha256": "p" * 64,
                  "request_sha256_by_record": {record.id: f"{index + 1:064x}" for index, record in enumerate(records)},
                  "provider": {"provider": "openai", "model": "model-a",
                               "generation": {"max_output_tokens": 128},
                               "pricing": {"input_per_million": 1.0, "output_per_million": 2.0}}}
        baseline = Job(project_id=project.id, kind="annotation", status="completed", config=config, result={})
        comparison_config = {**config, "prompt_sha256": "p" * 64,
                             "request_sha256_by_record": {record.id: f"{index + 3:064x}" for index, record in enumerate(records)},
                             "provider": {**config["provider"], "model": "model-b"}}
        comparison = Job(project_id=project.id, kind="annotation", status="completed", config=comparison_config, result={})
        repeated = Job(project_id=project.id, kind="annotation", status="completed", config=config, result={})
        changed_study_config = {**study_config, "question": "A different codebook question."}
        changed_study = Study(project_id=project.id, number=2, config=changed_study_config,
                              sha256=digest(changed_study_config))
        session.add(changed_study)
        session.flush()
        codebook_variant_config = {**config, "study_id": changed_study.id,
                                   "study_sha256": changed_study.sha256, "study": changed_study_config}
        codebook_variant = Job(project_id=project.id, kind="annotation", status="completed",
                               config=codebook_variant_config, result={})
        other_sample = Job(project_id=project.id, kind="annotation", status="completed",
                           config={**config, "selection_id": alternate_selection.id,
                                   "record_ids": [records[1].id]}, result={})
        session.add_all([baseline, comparison, repeated, codebook_variant, other_sample])
        session.flush()
        for index, job in enumerate((baseline, comparison, repeated, codebook_variant)):
            for record in records:
                repeated_failure = index == 2 and record == records[0]
                session.add(Item(job_id=job.id, record_id=record.id,
                                 status="invalid" if repeated_failure else "success",
                                 result={"values": None if repeated_failure else {"label": "category_a" if index == 0 else "category_b"},
                                         "request_sha256": job.config["request_sha256_by_record"][record.id]}))
        for record in records:
            assignment = Assignment(project_id=project.id, study_id=study.id, record_id=record.id,
                                    user_id=user.id, revision=1, status="submitted")
            session.add(assignment)
            session.flush()
            values = {"label": "category_a"}
            session.add(Annotation(assignment_id=assignment.id, revision=1, values=values,
                                   status="submitted", sha256=digest(values)))
        session.flush()
        for job in (baseline, comparison):
            for item in session.scalars(select(Item).where(Item.job_id == job.id)):
                session.add(Attempt(item_id=item.id, number=1,
                                    request={"synthetic": True},
                                    response={"usage": {"input": 100, "output": 50}},
                                    status="success", completed_at=item.created + 2))
        session.flush()
        project_id, user_id, baseline_id, comparison_id, repeated_id, codebook_variant_id, other_sample_id = (
            project.id, user.id, baseline.id, comparison.id, repeated.id, codebook_variant.id, other_sample.id
        )

    with factory.begin() as session:
        baseline = session.get(Job, baseline_id)
        assert baseline
        experiment = create_experiment(session, project_id, "Prompt variants", "Synthetic test", baseline)
        experiment_id = experiment.id
        comparison = session.get(Job, comparison_id)
        assert comparison
        add_experiment_run(session, project_id, experiment, comparison)
        repeated = session.get(Job, repeated_id)
        assert repeated
        add_experiment_run(session, project_id, experiment, repeated)
        other_sample = session.get(Job, other_sample_id)
        assert other_sample
        with pytest.raises(ValueError, match="exact development selection"):
            add_experiment_run(session, project_id, experiment, other_sample)
        comparison_report = create_experiment_comparison(session, project_id, experiment, user_id)
        session.flush()
        comparison_report_id = comparison_report.id

        codebook_baseline = session.get(Job, baseline_id)
        codebook_variant = session.get(Job, codebook_variant_id)
        assert codebook_baseline and codebook_variant
        codebook_experiment = create_experiment(
            session, project_id, "Codebook sensitivity", "Synthetic codebook test", codebook_baseline
        )
        add_experiment_run(session, project_id, codebook_experiment, codebook_variant)
        with pytest.raises(ValueError, match="different codebook definitions"):
            create_experiment_comparison(session, project_id, codebook_experiment, user_id)
        codebook_report = create_experiment_comparison(session, project_id, codebook_experiment)
        session.flush()
        codebook_report_id = codebook_report.id

    with factory() as session:
        experiment = session.get(Experiment, experiment_id)
        memberships = list(session.scalars(select(ExperimentRun).where(
            ExperimentRun.experiment_id == experiment_id
        ).order_by(ExperimentRun.position)))
        assert experiment and experiment.name == "Prompt variants"
        assert len(memberships) == 3
        assert memberships[0].job_id == baseline_id and memberships[1].job_id == comparison_id
        comparison_report = session.get(Evaluation, comparison_report_id)
        codebook_report = session.get(Evaluation, codebook_report_id)
        assert comparison_report and codebook_report
        assert comparison_report.manifest["reference_versions"]
        assert comparison_report.report["label_metrics_comparable"] is True
        assert comparison_report.report["runs"][0]["metrics"]["fields"]["label"]["accuracy"] == 1
        assert comparison_report.report["runs"][1]["metrics"]["fields"]["label"]["accuracy"] == 0
        assert comparison_report.report["runs"][0]["cost_estimate_usd_from_reported_usage"] == pytest.approx(0.0004)
        assert comparison_report.report["runs"][0]["mean_attempt_latency_seconds"] == pytest.approx(2, abs=0.02)
        assert comparison_report.report["runs"][2]["comparison_type"] == "repeated_run"
        assert comparison_report.report["runs"][2]["counts"]["invalid"] == 1
        assert comparison_report.report["runs"][2]["invalid_output_rate"] == pytest.approx(0.5)
        assert comparison_report.report["runs"][2]["missing_output_rate"] == 0
        assert comparison_report.report["differences_from_baseline"][0]["changed_request_hash_count"] == 2
        robustness_pairs = comparison_report.report["robustness"]["pairs"]
        assert len(robustness_pairs) == 3
        baseline_repeat = next(pair for pair in robustness_pairs
                               if {pair["left_job_id"], pair["right_job_id"]} == {baseline_id, repeated_id})
        assert baseline_repeat["same_codebook"] is True
        assert baseline_repeat["jointly_valid_count"] == 1
        assert baseline_repeat["label_stability_by_field"]["label"]["agreement_rate"] == 0
        assert baseline_repeat["status_agreement_count"] == 1
        assert codebook_report.report["label_metrics_comparable"] is False
        assert codebook_report.report["runs"][1]["metrics"] is None
        codebook_pair = codebook_report.report["robustness"]["pairs"][0]
        assert codebook_pair["same_codebook"] is False
        assert codebook_pair["label_stability_by_field"] == {}
        assert "hashes differ" in codebook_pair["label_stability_note"]


def test_heldout_evaluation_is_frozen_flagged_and_requires_fresh_sample_after_tuning(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'heldout.db'}")
    migrate(engine)
    with factory.begin() as session:
        user = User(username="holdout-reference", password="test-password")
        session.add(user)
        session.flush()
        project = Project(name="Holdout project", owner_id=user.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 5})
        session.add(version)
        session.flush()
        records = [Record(version_id=version.id, external_id=f"h{i}", text=f"Text {i}",
                          text_hash=f"{i:064x}", position=i, metadata_json={}) for i in range(5)]
        session.add_all(records)
        session.flush()
        development = Selection(project_id=project.id, version_id=version.id, name="Development",
                                purpose="development", seed=1, record_ids=[records[0].id])
        heldout = Selection(project_id=project.id, version_id=version.id, name="Heldout first",
                            purpose="heldout", seed=2, record_ids=[records[1].id])
        session.add_all([development, heldout])
        study_config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=study_config, sha256=digest(study_config))
        session.add(study)
        session.flush()
        assignment = Assignment(project_id=project.id, study_id=study.id, record_id=records[1].id,
                                user_id=user.id, revision=1, status="submitted")
        session.add(assignment)
        session.flush()
        values = {"label": "category_a"}
        session.add(Annotation(assignment_id=assignment.id, revision=1, values=values,
                               status="submitted", sha256=digest(values)))
        project_id, user_id, study_id, selection_id, version_id = (
            project.id, user.id, study.id, heldout.id, version.id
        )

    with factory.begin() as session:
        first = create_evaluation(session, project_id, session.get(Study, study_id),
                                  session.get(Selection, selection_id), user_id)
        session.flush()
        first_id = first.id
        assert first.report["heldout_first_evaluation"] is True
        assert first.report["missing_output_count"] == 1
    with factory.begin() as session:
        repeated = create_evaluation(session, project_id, session.get(Study, study_id),
                                     session.get(Selection, selection_id), user_id)
        assert repeated.report["heldout_reused"] is True
        assert repeated.report["heldout_first_evaluation_id"] == first_id
        project = session.get(Project, project_id)
        assert project
        project.revision += 1
        with pytest.raises(ValueError, match="fresh held-out selection"):
            create_evaluation(session, project_id, session.get(Study, study_id),
                              session.get(Selection, selection_id), user_id)
        fresh = select_records(session, project, version_id, "heldout", 1, 77, "Heldout after tuning")
        assert set(fresh.record_ids).isdisjoint({records[0].id, records[1].id})
