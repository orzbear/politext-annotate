from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import select

from political_annotator.db import (
    Assignment,
    Dataset,
    DatasetVersion,
    Evaluation,
    Experiment,
    Item,
    Job,
    Project,
    Record,
    RetrievalQuery,
    RetrievalSourceVersion,
    Selection,
    Study,
    User,
    database,
    digest,
    migrate,
)
from political_annotator.presets import starter_config
from political_annotator.retrieval import (
    retrieve_and_record,
    retrieve_examples,
    verify_retrieval_query,
)
from political_annotator.retrieval_experiments import prepare_retrieval_comparison
from political_annotator.services import (
    create_development_example_source_version,
    create_experiment_comparison,
    evaluation_record_inspection,
    save_annotation,
)
from political_annotator.worker import tick


@pytest.fixture
def retrieval_store(tmp_path):
    engine, factory = database(f"sqlite:///{tmp_path / 'retrieval.db'}")
    migrate(engine)
    with factory.begin() as session:
        annotator = User(username="retrieval-test", password="test-password")
        session.add(annotator)
        session.flush()
        project = Project(name="Synthetic retrieval", owner_id=annotator.id, draft={}, revision=0)
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic")
        session.add(dataset)
        session.flush()
        dataset_version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 3})
        session.add(dataset_version)
        session.flush()
        texts = [
            "Government policy addresses public housing.",
            "A local sports team won its final match.",
            "Government budget debates public transport.",
        ]
        records = [Record(
            version_id=dataset_version.id, external_id=f"synthetic-{index}", text=text,
            text_hash=hashlib.sha256(text.encode()).hexdigest(), position=index, metadata_json={},
        ) for index, text in enumerate(texts)]
        session.add_all(records)
        session.flush()
        selection = Selection(project_id=project.id, version_id=dataset_version.id,
                              name="Labelled example pool", purpose="development", seed=1,
                              record_ids=[record.id for record in records[:2]])
        target_selection = Selection(project_id=project.id, version_id=dataset_version.id,
                                      name="Separate development targets", purpose="development",
                                      seed=2, record_ids=[records[2].id])
        config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add_all([selection, target_selection, study])
        session.flush()
        for index, record in enumerate(records):
            assignment = Assignment(project_id=project.id, study_id=study.id,
                                    record_id=record.id, user_id=annotator.id)
            session.add(assignment)
            session.flush()
            save_annotation(session, assignment, {"label": "category_a" if index != 1 else "category_b"},
                            expected_revision=0, submitted=True, actor_id=annotator.id)
        _, version = create_development_example_source_version(
            session, project.id, study, selection, annotator.id, source_name="Pinned examples"
        )
        session.flush()
        fixture_values = (factory, project.id, version.id,
                          [record.id for record in records], target_selection.id)
    yield fixture_values
    engine.dispose()


def test_lexical_bm25_ranks_only_separate_target_selection(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory() as session:
        results = retrieve_examples(
            session, project_id, version_id, "government public policy",
            target_selection_id=target_selection_id, limit=2,
        )
    assert results[0].record_id == record_ids[0]
    assert results[1].record_id == record_ids[1]
    assert all(result.method == "lexical" and result.source_version_id == version_id for result in results)
    assert results[0].values == {"label": "category_a"}


def test_semantic_and_hybrid_use_caller_embeddings_without_provider_calls(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    vectors = {record_ids[0]: [1, 0], record_ids[1]: [0, 1]}
    with factory() as session:
        semantic = retrieve_examples(
            session, project_id, version_id, "unrelated query",
            target_selection_id=target_selection_id, method="semantic",
            query_embedding=[1, 0], example_embeddings=vectors, limit=2,
        )
    assert [result.record_id for result in semantic] == [record_ids[0], record_ids[1]]
    assert all(result.method == "semantic" for result in semantic)

    with factory() as session:
        hybrid = retrieve_examples(
            session, project_id, version_id, "government policy",
            target_selection_id=target_selection_id, method="hybrid",
            query_embedding=[1, 0], example_embeddings=vectors, lexical_weight=0, limit=2,
        )
    assert [result.record_id for result in hybrid] == [result.record_id for result in semantic]
    assert all(result.method == "hybrid" for result in hybrid)


def test_category_balancing_and_researcher_pins_are_applied_after_ranking(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory() as session:
        balanced = retrieve_examples(
            session, project_id, version_id, "government public policy",
            target_selection_id=target_selection_id, balance_field="label", limit=2,
        )
    assert [result.record_id for result in balanced] == [record_ids[0], record_ids[1]]
    assert [result.balance_category for result in balanced] == ["category_a", "category_b"]
    assert not any(result.pinned for result in balanced)

    with factory() as session:
        pinned_and_balanced = retrieve_examples(
            session, project_id, version_id, "government public policy",
            target_selection_id=target_selection_id, balance_field="label",
            pinned_record_ids=[record_ids[1]], limit=2,
        )
    assert [result.record_id for result in pinned_and_balanced] == [record_ids[1], record_ids[0]]
    assert [result.pinned for result in pinned_and_balanced] == [True, False]


def test_pins_must_be_unique_eligible_and_fit_the_limit(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory() as session, pytest.raises(ValueError, match="unique"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id,
                          pinned_record_ids=[record_ids[0], record_ids[0]])
    with factory() as session, pytest.raises(ValueError, match="eligible records"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id,
                          pinned_record_ids=["outside-the-source"])
    with factory() as session, pytest.raises(ValueError, match="eligible records"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id,
                          pinned_record_ids=[record_ids[2]])
    with factory() as session, pytest.raises(ValueError, match="smaller than the pinned"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id, limit=1,
                          pinned_record_ids=[record_ids[0], record_ids[1]])
    with factory() as session, pytest.raises(ValueError, match="eligible records"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id, pinned_record_ids=[record_ids[0]],
                          exclude_record_ids=[record_ids[0]])


def test_category_balancing_requires_a_single_categorical_value(retrieval_store):
    factory, project_id, version_id, _, target_selection_id = retrieval_store
    with factory() as session, pytest.raises(ValueError, match="categorical scalar"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id, balance_field="missing")


def test_target_selection_rejects_id_hash_and_heldout_leakage(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory.begin() as session:
        source_version = session.get(RetrievalSourceVersion, version_id)
        assert source_version
        source_selection_id = source_version.manifest["selection_id"]
        source_selection = session.get(Selection, source_selection_id)
        assert source_selection
        with pytest.raises(ValueError, match="separate development selections"):
            retrieve_examples(session, project_id, version_id, "query",
                              target_selection_id=source_selection_id)
        overlapping_by_id = Selection(
            project_id=project_id, version_id=source_selection.version_id,
            name="Overlapping development targets", purpose="development", seed=3,
            record_ids=[record_ids[0]],
        )
        session.add(overlapping_by_id)
        session.flush()
        with pytest.raises(ValueError, match="overlap by record ID"):
            retrieve_examples(session, project_id, version_id, "query",
                              target_selection_id=overlapping_by_id.id)

        duplicate = session.get(Record, record_ids[0])
        assert duplicate
        duplicate_target = Record(
            version_id=duplicate.version_id, external_id="same-text-target",
            text=duplicate.text, text_hash=duplicate.text_hash,
            position=20, metadata_json={},
        )
        session.add(duplicate_target)
        session.flush()
        overlapping_by_hash = Selection(
            project_id=project_id, version_id=source_selection.version_id,
            name="Duplicate text development target", purpose="development", seed=4,
            record_ids=[duplicate_target.id],
        )
        session.add(overlapping_by_hash)
        session.flush()
        with pytest.raises(ValueError, match="overlap by text hash"):
            retrieve_examples(session, project_id, version_id, "query",
                              target_selection_id=overlapping_by_hash.id)

        heldout_target = Selection(
            project_id=project_id, version_id=source_selection.version_id,
            name="Held-out target", purpose="heldout", seed=5,
            record_ids=[record_ids[2]],
        )
        session.add(heldout_target)
        session.flush()
        with pytest.raises(ValueError, match="development selection"):
            retrieve_examples(session, project_id, version_id, "query",
                              target_selection_id=heldout_target.id)


def test_retrieval_excludes_sibling_segments_and_rejects_pinned_siblings(retrieval_store):
    factory, project_id, version_id, record_ids, _ = retrieval_store
    with factory.begin() as session:
        parent = session.get(Record, record_ids[0])
        sibling_text = "Synthetic neighboring segment from the same parent document."
        sibling = Record(
            version_id=parent.version_id, external_id="same-document-sibling",
            text=sibling_text, text_hash=hashlib.sha256(sibling_text.encode()).hexdigest(),
            position=10, metadata_json={}, parent_record_id=parent.id,
            segment_index=0, start_offset=0, end_offset=1, segmentation_sha256="b" * 64,
        )
        session.add(sibling)
        session.flush()
        target = Selection(
            project_id=project_id, version_id=parent.version_id,
            name="Sibling scored target", purpose="development", seed=6,
            record_ids=[sibling.id],
        )
        session.add(target)
        session.flush()
        target_selection_id = target.id
    with factory() as session:
        examples = retrieve_examples(
            session, project_id, version_id, "government", 
            target_selection_id=target_selection_id, limit=2,
        )
        assert [example.record_id for example in examples] == [record_ids[1]]
    with factory() as session, pytest.raises(ValueError, match="eligible records"):
        retrieve_examples(
            session, project_id, version_id, "government",
            target_selection_id=target_selection_id, limit=2,
            pinned_record_ids=[record_ids[0]],
        )


def test_heldout_sibling_document_cannot_enter_retrieval_source(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory.begin() as session:
        parent = session.get(Record, record_ids[0])
        heldout = Record(
            version_id=parent.version_id, external_id="heldout-document-sibling",
            text="Synthetic held-out sibling segment.", text_hash="e" * 64,
            position=11, metadata_json={}, parent_record_id=parent.id,
            segment_index=1, start_offset=1, end_offset=2, segmentation_sha256="c" * 64,
        )
        session.add(heldout)
        session.flush()
        heldout_selection = Selection(
            project_id=project_id, version_id=parent.version_id,
            name="Held-out sibling", purpose="heldout", seed=7,
            record_ids=[heldout.id],
        )
        session.add(heldout_selection)
    with factory() as session, pytest.raises(ValueError, match="sibling segments"):
        retrieve_examples(
            session, project_id, version_id, "government",
            target_selection_id=target_selection_id,
        )


def test_retrieval_event_pins_query_selection_ranking_and_rendered_context(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory.begin() as session:
        event = retrieve_and_record(
            session, project_id, version_id, "government policy",
            target_selection_id=target_selection_id,
            actor_id=session.scalar(select(User.id).where(User.username == "retrieval-test")),
            target_record_id=record_ids[2], limit=2, balance_field="label",
        )
        event_id = event.id
        assert verify_retrieval_query(event)
        assert event.target_record_id == record_ids[2]
        assert len(event.source_version_sha256) == 64
        assert event.target_text_sha256
        assert event.parameters["exclude_record_ids"] == [record_ids[2]]
        assert event.parameters["target_selection_id"] == target_selection_id
        assert all(item["record_id"] != record_ids[2] for item in event.selected_items)
        assert [row["rank"] for row in event.ranking] == [1, 2]
        assert all("annotation_id" in item and "annotation_sha256" in item
                   for item in event.selected_items)
        assert event.rendered_context_sha256
        assert "Government policy" in event.rendered_context
        assert "Government budget" not in event.rendered_context
    with factory() as session:
        stored = session.get(RetrievalQuery, event_id)
        assert stored and verify_retrieval_query(stored)
        stored.rendered_context = "tampered context"
        assert not verify_retrieval_query(stored)


def test_empty_retrieval_is_still_recorded_and_target_must_be_project_scoped(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory.begin() as session:
        text_hashes = [session.get(Record, record_id).text_hash for record_id in record_ids]
        event = retrieve_and_record(session, project_id, version_id, "nothing eligible",
            target_selection_id=target_selection_id,
                                    exclude_text_hashes=text_hashes)
        assert event.selected_items == []
        assert event.ranking == []
        assert event.rendered_context == "[]"
        assert verify_retrieval_query(event)

    with factory.begin() as session:
        other_user = User(username="foreign-target", password="test-password")
        session.add(other_user)
        session.flush()
        other_project = Project(name="Other", owner_id=other_user.id, draft={}, revision=0)
        session.add(other_project)
        session.flush()
        other_dataset = Dataset(project_id=other_project.id, name="Foreign")
        session.add(other_dataset)
        session.flush()
        other_version = DatasetVersion(dataset_id=other_dataset.id, number=1, manifest={"count": 1})
        session.add(other_version)
        session.flush()
        foreign_target = Record(version_id=other_version.id, external_id="foreign",
                                text="Synthetic foreign target", text_hash="f" * 64,
                                position=0, metadata_json={})
        session.add(foreign_target)
        session.flush()
        with pytest.raises(ValueError, match="must belong to the selected target"):
            retrieve_and_record(session, project_id, version_id, "query",
            target_selection_id=target_selection_id,
                                target_record_id=foreign_target.id)


def test_retrieval_rejects_missing_or_mismatched_embeddings_and_invalid_vectors(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory() as session, pytest.raises(ValueError, match="caller-supplied"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id, method="semantic")
    with factory() as session, pytest.raises(ValueError, match="exactly match"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id, method="semantic",
                          query_embedding=[1, 0], example_embeddings={record_ids[0]: [1, 0]})
    with factory() as session, pytest.raises(ValueError, match="zero vectors"):
        retrieve_examples(session, project_id, version_id, "query",
            target_selection_id=target_selection_id, method="semantic",
                          query_embedding=[0, 0],
                              example_embeddings={record_id: [1, 0] for record_id in record_ids[:2]})


def test_retrieval_rechecks_version_integrity_and_text_exclusion(retrieval_store):
    factory, project_id, version_id, record_ids, target_selection_id = retrieval_store
    with factory.begin() as session:
        version = session.get(RetrievalSourceVersion, version_id)
        version.manifest = {**version.manifest, "record_ids": list(reversed(record_ids))}
    with factory() as session, pytest.raises(ValueError, match="hash does not match"):
        retrieve_examples(session, project_id, version_id, "government",
            target_selection_id=target_selection_id,)

    with factory.begin() as session:
        version = session.get(RetrievalSourceVersion, version_id)
        version.manifest = {**version.manifest, "record_ids": record_ids[:2]}
        version.sha256 = digest(version.manifest)
    with factory() as session:
        results = retrieve_examples(session, project_id, version_id, "government",
            target_selection_id=target_selection_id,
                                    exclude_text_hashes=[
                                        session.get(Record, record_ids[0]).text_hash,
                                        session.get(Record, record_ids[1]).text_hash,
                                        session.get(Record, record_ids[2]).text_hash,
                                    ])
    assert results == []


def test_phase6_comparison_pairs_three_conditions_and_inspects_retrieved_passages(retrieval_store):
    factory, project_id, source_version_id, record_ids, target_selection_id = retrieval_store
    with factory.begin() as session:
        study = session.scalar(select(Study).where(Study.project_id == project_id))
        selection = session.get(Selection, target_selection_id)
        actor = session.scalar(select(User).where(User.username == "retrieval-test"))
        assert study and selection and actor
        experiment, jobs = prepare_retrieval_comparison(
            session, project_id, actor.id, "Synthetic controlled comparison", study,
            selection, source_version_id, "government policy", 1,
            {"provider": "openai", "model": "synthetic-comparison-model",
             "generation": {"max_output_tokens": 128},
             "pricing": {"input_per_million": 1.0, "output_per_million": 2.0}},
        )
        assert [job.config["phase6_condition"] for job in jobs] == [
            "no_examples", "fixed_examples", "retrieved_examples",
        ]
        assert [len(job.config["study"]["examples"]) for job in jobs] == [0, 1, 1]
        assert len({tuple(job.config["record_ids"]) for job in jobs}) == 1
        assert len({job.config["provider"]["model"] for job in jobs}) == 1
        assert len({job.config["study"]["instructions"] for job in jobs}) == 1
        assert jobs[2].config["retrieval_provenance"]["query_id"]
        experiment_id = experiment.id
        job_ids = [job.id for job in jobs]

    def mocked_provider(_provider, request):
        examples = request["user"].split("Examples:", 1)[-1].split("Metadata:", 1)[0]
        label = "category_b" if '"values"' in examples else "category_a"
        return {"complete": True, "values": {"label": label},
                "usage": {"input": 120, "output": 20}}

    for job_id in job_ids:
        with factory.begin() as session:
            session.get(Job, job_id).status = "queued"
        assert tick(factory, mocked_provider)

    with factory.begin() as session:
        experiment = session.get(Experiment, experiment_id)
        actor = session.scalar(select(User).where(User.username == "retrieval-test"))
        assert experiment and actor
        report = create_experiment_comparison(session, project_id, experiment, actor.id)
        session.flush()
        report_id = report.id
        retrieved_job = session.get(Job, job_ids[2])
        retrieved_item = session.scalar(select(Item).where(Item.job_id == job_ids[2]))
        assert retrieved_job and retrieved_item
        assert retrieved_item.result["retrieval_provenance"]["query_id"] == retrieved_job.config["retrieval_provenance"]["query_id"]
        inspection = evaluation_record_inspection(
            session, project_id, report.id, retrieved_item.record_id,
            run_job_id=retrieved_job.id,
        )
        assert inspection["retrieval_event"].sha256 == retrieved_job.config["retrieval_provenance"]["query_sha256"]
        assert inspection["retrieval_passages"][0]["annotation_id"]

    with factory() as session:
        report = session.get(RetrievalQuery, jobs[2].config["retrieval_provenance"]["query_id"])
        assert report
        evaluation = session.get(Evaluation, report_id)
        assert evaluation
        paired = evaluation.report["phase6_paired_changes"]
        assert paired["conditions"] == ["no_examples", "fixed_examples", "retrieved_examples"]
        assert len(paired["comparisons"]) == 3
        assert all("prediction_coverage_delta" in comparison
                   and "estimated_cost_delta_usd" in comparison
                   for comparison in paired["comparisons"])
        assert all(run["phase6_condition"] for run in evaluation.report["runs"])


def test_worker_blocks_tampered_retrieval_query_before_provider(retrieval_store):
    factory, project_id, source_version_id, _, target_selection_id = retrieval_store
    with factory.begin() as session:
        study = session.scalar(select(Study).where(Study.project_id == project_id))
        selection = session.get(Selection, target_selection_id)
        actor = session.scalar(select(User).where(User.username == "retrieval-test"))
        assert study and selection and actor
        _, jobs = prepare_retrieval_comparison(
            session, project_id, actor.id, "Tampered event comparison", study,
            selection, source_version_id, "government policy", 1,
            {"provider": "openai", "model": "synthetic-comparison-model",
             "generation": {"max_output_tokens": 128}},
        )
        job_id = jobs[2].id
        query_id = jobs[2].config["retrieval_provenance"]["query_id"]
    with factory.begin() as session:
        job = session.get(Job, job_id)
        query = session.get(RetrievalQuery, query_id)
        job.status = "queued"
        query.rendered_context = "changed after run preview"

    def provider_must_not_run(_provider, _request):
        raise AssertionError("Tampered retrieval query reached provider")

    assert tick(factory, provider_must_not_run)
    with factory() as session:
        job = session.get(Job, job_id)
        item = session.scalar(select(Item).where(Item.job_id == job_id))
        assert job and job.status == "needs_attention"
        assert item and item.status == "invalid"
        assert item.result["error"] == "Invalid provider output or configuration"
