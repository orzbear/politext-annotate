from __future__ import annotations

import pytest
from sqlalchemy import inspect, select

from political_annotator.db import (
    Base,
    Dataset,
    DatasetVersion,
    Experiment,
    ExperimentRun,
    Job,
    Migration,
    Project,
    Record,
    Selection,
    User,
    database,
    migrate,
)
from political_annotator.services import add_experiment_run, create_experiment


def test_schema_v1_upgrades_to_experiments_without_changing_existing_rows(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'schema-v1.db'}")
    legacy_tables = [table for table in Base.metadata.sorted_tables
                     if table.name not in {"experiments", "experiment_runs"}]
    Base.metadata.create_all(engine, tables=legacy_tables)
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

    assert {"experiments", "experiment_runs"} <= set(inspect(engine).get_table_names())
    with factory() as session:
        assert set(session.scalars(select(Migration.version))) == {1, 2}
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
        config = {"selection_id": selection.id, "record_ids": [record.id for record in records],
                  "study_sha256": "a" * 64, "provider": {"provider": "openai", "model": "test"}}
        baseline = Job(project_id=project.id, kind="annotation", status="completed", config=config, result={})
        comparison = Job(project_id=project.id, kind="annotation", status="completed",
                         config={**config, "study_sha256": "b" * 64}, result={})
        other_sample = Job(project_id=project.id, kind="annotation", status="completed",
                           config={**config, "selection_id": alternate_selection.id,
                                   "record_ids": [records[1].id]}, result={})
        session.add_all([baseline, comparison, other_sample])
        session.flush()
        project_id, baseline_id, comparison_id, other_sample_id = (
            project.id, baseline.id, comparison.id, other_sample.id
        )

    with factory.begin() as session:
        baseline = session.get(Job, baseline_id)
        assert baseline
        experiment = create_experiment(session, project_id, "Prompt variants", "Synthetic test", baseline)
        experiment_id = experiment.id
        comparison = session.get(Job, comparison_id)
        assert comparison
        add_experiment_run(session, project_id, experiment, comparison)
        other_sample = session.get(Job, other_sample_id)
        assert other_sample
        with pytest.raises(ValueError, match="exact development selection"):
            add_experiment_run(session, project_id, experiment, other_sample)

    with factory() as session:
        experiment = session.get(Experiment, experiment_id)
        memberships = list(session.scalars(select(ExperimentRun).where(
            ExperimentRun.experiment_id == experiment_id
        ).order_by(ExperimentRun.position)))
        assert experiment and experiment.name == "Prompt variants"
        assert len(memberships) == 2
        assert memberships[0].job_id == baseline_id and memberships[1].job_id == comparison_id
