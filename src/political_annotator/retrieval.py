"""Deterministic ranking over immutable, labelled development example sources.

Embedding generation deliberately lives outside this module. Callers must supply
vectors for semantic and hybrid retrieval, so ranking never sends corpus text to
an embedding provider implicitly.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Any, Literal, Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from political_annotator.db import (
    Dataset,
    DatasetVersion,
    RetrievalQuery,
    RetrievalSource,
    RetrievalSourceVersion,
    Selection,
    digest,
)
from political_annotator.services import (
    document_root_id,
    project_record,
    require_development_records,
)

RetrievalMethod = Literal["lexical", "semantic", "hybrid"]
_TOKEN = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class RetrievedExample:
    record_id: str
    text: str
    text_sha256: str
    values: dict
    source_version_id: str
    source_version_number: int
    method: RetrievalMethod
    score: float
    pinned: bool = False
    balance_category: str | bool | int | float | None = None
    rank: int = 0


def retrieve_examples(
    session: Session,
    project_id: str,
    source_version_id: str,
    query: str,
    *,
    target_selection_id: str,
    method: RetrievalMethod = "lexical",
    limit: int = 5,
    query_embedding: Sequence[float] | None = None,
    example_embeddings: Mapping[str, Sequence[float]] | None = None,
    lexical_weight: float = 0.5,
    exclude_record_ids: Sequence[str] = (),
    exclude_text_hashes: Sequence[str] = (),
    balance_field: str | None = None,
    pinned_record_ids: Sequence[str] = (),
) -> list[RetrievedExample]:
    """Rank a frozen source, rechecking its provenance and leakage boundaries.

    Semantic/hybrid vectors are supplied by the caller and are never generated
    here. Embedding keys must exactly match eligible candidates after exclusions.
    Pins are returned first in researcher order; remaining slots use ranking order,
    or greedily balance the selected single-choice categories when requested.
    """
    if method not in {"lexical", "semantic", "hybrid"}:
        raise ValueError("Choose lexical, semantic, or hybrid retrieval")
    if not isinstance(query, str) or not query.strip() or len(query) > 10_000:
        raise ValueError("Retrieval query must contain 1 to 10000 characters")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
        raise ValueError("Retrieval limit must be an integer between 1 and 50")
    if not math.isfinite(lexical_weight) or not 0 <= lexical_weight <= 1:
        raise ValueError("Hybrid lexical weight must be between 0 and 1")

    version = session.scalar(
        select(RetrievalSourceVersion)
        .join(RetrievalSource, RetrievalSource.id == RetrievalSourceVersion.source_id)
        .where(RetrievalSourceVersion.id == source_version_id,
               RetrievalSource.project_id == project_id)
    )
    if not version:
        raise ValueError("Unknown retrieval source version for this project")
    manifest = version.manifest
    if version.sha256 != digest(manifest):
        raise ValueError("Retrieval source version hash does not match its manifest")
    if manifest.get("kind") != "labelled_development_examples":
        raise ValueError("Unsupported retrieval source type")

    selection = session.scalar(select(Selection).where(
        Selection.id == manifest.get("selection_id"), Selection.project_id == project_id
    ))
    if (not selection or selection.purpose != "development"
            or selection.version_id != manifest.get("dataset_version_id")
            or selection.record_ids != manifest.get("record_ids")):
        raise ValueError("Retrieval source no longer matches its frozen development selection")
    dataset_project_id = session.scalar(
        select(Dataset.project_id).join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
        .where(DatasetVersion.id == selection.version_id)
    )
    if dataset_project_id != project_id:
        raise ValueError("Retrieval source dataset does not belong to this project")

    items = manifest.get("items")
    record_ids = manifest.get("record_ids")
    if (not isinstance(items, list) or not isinstance(record_ids, list)
            or [item.get("record_id") for item in items if isinstance(item, dict)] != record_ids
            or not record_ids):
        raise ValueError("Retrieval source manifest has invalid ordered items")
    records = require_development_records(session, project_id, record_ids)
    by_id = {record.id: record for record in records}
    if any(by_id[item["record_id"]].text_hash != item.get("text_sha256") for item in items):
        raise ValueError("Retrieval source text hashes no longer match its pinned records")

    target_selection = session.scalar(select(Selection).where(
        Selection.id == target_selection_id, Selection.project_id == project_id
    ))
    if not target_selection or target_selection.purpose != "development":
        raise ValueError("Retrieval targets require a project development selection")
    if target_selection.id == selection.id:
        raise ValueError("Example source and target must use separate development selections")
    if target_selection.version_id != selection.version_id:
        raise ValueError("Example source and target selections must use the same dataset version")
    if (not target_selection.record_ids
            or len(target_selection.record_ids) != len(set(target_selection.record_ids))):
        raise ValueError("Target development selection must contain unique records")
    target_records = require_development_records(
        session, project_id, target_selection.record_ids
    )
    if any(record.version_id != target_selection.version_id for record in target_records):
        raise ValueError("Target records must belong to their frozen dataset version")
    source_ids = set(record_ids)
    target_ids = set(target_selection.record_ids)
    source_hashes = {record.text_hash for record in records}
    target_hashes = {record.text_hash for record in target_records}
    target_document_roots = {
        document_root_id(session, project_id, record) for record in target_records
    }
    if source_ids & target_ids:
        raise ValueError("Example source and target selections overlap by record ID")
    if source_hashes & target_hashes:
        raise ValueError("Example source and target selections overlap by text hash")

    excluded_ids, excluded_hashes = set(exclude_record_ids), set(exclude_text_hashes)
    excluded_ids.update(target_ids)
    excluded_hashes.update(target_hashes)
    excluded_document_roots = set(target_document_roots)
    candidates = [item for item in items
                  if item["record_id"] not in excluded_ids
                  and item["text_sha256"] not in excluded_hashes
                  and document_root_id(session, project_id, by_id[item["record_id"]])
                  not in excluded_document_roots]
    if len({item["text_sha256"] for item in candidates}) != len(candidates):
        raise ValueError("Duplicate text cannot appear more than once in the eligible example pool")
    if not candidates:
        if pinned_record_ids:
            raise ValueError("Pinned examples are not present in the eligible source")
        return []

    lexical = _bm25(query, [by_id[item["record_id"]].text for item in candidates])
    semantic: list[float] | None = None
    if method in {"semantic", "hybrid"}:
        if query_embedding is None or example_embeddings is None:
            raise ValueError("Semantic retrieval requires caller-supplied query and example embeddings")
        candidate_ids = {item["record_id"] for item in candidates}
        if set(example_embeddings) != candidate_ids:
            raise ValueError("Example embeddings must exactly match eligible source records")
        semantic = [
            _cosine(query_embedding, example_embeddings[item["record_id"]])
            for item in candidates
        ]

    if method == "lexical":
        scores = lexical
    elif method == "semantic":
        scores = semantic or []
    else:
        lexical_normalized = _minmax(lexical)
        semantic_normalized = _minmax(semantic or [])
        scores = [lexical_weight * left + (1 - lexical_weight) * right
                  for left, right in zip(lexical_normalized, semantic_normalized, strict=True)]

    ranked = sorted(zip(candidates, scores, strict=True),
                    key=lambda pair: (-pair[1], pair[0]["record_id"]))
    ranked_by_id = {item["record_id"]: (item, score) for item, score in ranked}
    if (len(set(pinned_record_ids)) != len(pinned_record_ids)
            or any(not isinstance(record_id, str) for record_id in pinned_record_ids)):
        raise ValueError("Pinned example IDs must be unique record IDs")
    if len(pinned_record_ids) > limit:
        raise ValueError("Retrieval limit cannot be smaller than the pinned example count")
    if any(record_id not in ranked_by_id for record_id in pinned_record_ids):
        raise ValueError("Pinned examples must be eligible records in this source version")

    pinned_set = set(pinned_record_ids)
    pinned_pairs = [ranked_by_id[record_id] for record_id in pinned_record_ids]
    available = [pair for pair in ranked if pair[0]["record_id"] not in pinned_set]
    if balance_field is not None:
        if not isinstance(balance_field, str) or not balance_field.strip():
            raise ValueError("Choose a non-empty categorical field to balance")
        categories = {
            item["record_id"]: _category_value(item.get("values", {}), balance_field)
            for item, _ in ranked
        }
        category_counts: dict[str, int] = {}
        for item, _ in pinned_pairs:
            category = _category_key(categories[item["record_id"]])
            category_counts[category] = category_counts.get(category, 0) + 1
        balanced = []
        while available and len(pinned_pairs) + len(balanced) < limit:
            remaining_categories = {
                categories[item["record_id"]] for item, _ in available
            }
            minimum_count = min(category_counts.get(_category_key(category), 0)
                               for category in remaining_categories)
            chosen_index = next(
                index for index, (item, _) in enumerate(available)
                if category_counts.get(_category_key(categories[item["record_id"]]), 0)
                == minimum_count
            )
            chosen = available.pop(chosen_index)
            category = _category_key(categories[chosen[0]["record_id"]])
            category_counts[category] = category_counts.get(category, 0) + 1
            balanced.append(chosen)
        selected = pinned_pairs + balanced
    else:
        selected = pinned_pairs + available[:max(0, limit - len(pinned_pairs))]

    return [RetrievedExample(
        record_id=item["record_id"], text=by_id[item["record_id"]].text,
        text_sha256=item["text_sha256"], values=item["values"],
        source_version_id=version.id, source_version_number=version.number,
        method=method, score=float(score), pinned=item["record_id"] in pinned_set,
        balance_category=(categories[item["record_id"]] if balance_field else None),
        rank=rank,
    ) for rank, (item, score) in enumerate(selected, start=1)]


def fixed_development_examples(
    session: Session,
    project_id: str,
    source_version_id: str,
    target_selection_id: str,
    *,
    count: int,
) -> list[dict[str, Any]]:
    """Choose a deterministic source-order example set for a controlled condition."""
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 50:
        raise ValueError("Fixed example count must be between 1 and 50")
    source_version = session.scalar(
        select(RetrievalSourceVersion)
        .join(RetrievalSource, RetrievalSource.id == RetrievalSourceVersion.source_id)
        .where(RetrievalSourceVersion.id == source_version_id,
               RetrievalSource.project_id == project_id)
    )
    if not source_version or source_version.sha256 != digest(source_version.manifest):
        raise ValueError("Unknown or invalid retrieval source version for this project")
    manifest = source_version.manifest
    source_selection = session.scalar(select(Selection).where(
        Selection.id == manifest.get("selection_id"), Selection.project_id == project_id
    ))
    if (not source_selection or source_selection.purpose != "development"
            or source_selection.version_id != manifest.get("dataset_version_id")
            or source_selection.record_ids != manifest.get("record_ids")):
        raise ValueError("Fixed examples must match their frozen development source selection")
    target_selection = session.scalar(select(Selection).where(
        Selection.id == target_selection_id, Selection.project_id == project_id
    ))
    if (not target_selection or target_selection.purpose != "development"
            or target_selection.version_id != source_selection.version_id
            or target_selection.id == source_selection.id):
        raise ValueError("Fixed examples and scored targets require separate same-version development selections")
    source_records = require_development_records(session, project_id, source_selection.record_ids)
    target_records = require_development_records(session, project_id, target_selection.record_ids)
    if (set(source_selection.record_ids) & set(target_selection.record_ids)
            or {record.text_hash for record in source_records}
            & {record.text_hash for record in target_records}):
        raise ValueError("Fixed example pool overlaps scored targets by record ID or text hash")
    target_roots = {document_root_id(session, project_id, record) for record in target_records}
    by_id = {record.id: record for record in source_records}
    items = manifest.get("items", [])
    if [item.get("record_id") for item in items if isinstance(item, dict)] != source_selection.record_ids:
        raise ValueError("Fixed example source manifest has invalid ordered items")
    eligible = [item for item in items
                if item["record_id"] in by_id
                and item.get("text_sha256") == by_id[item["record_id"]].text_hash
                and document_root_id(session, project_id, by_id[item["record_id"]]) not in target_roots]
    if len(eligible) < count:
        raise ValueError("Not enough fixed examples remain after target and sibling-document exclusions")
    return [{
        "record_id": item["record_id"], "text": by_id[item["record_id"]].text,
        "text_sha256": item["text_sha256"], "values": item["values"],
        "annotation_id": item["annotation_id"],
        "annotation_sha256": item["annotation_sha256"],
        "source_version_id": source_version.id,
        "source_version_sha256": source_version.sha256,
        "source_version_number": source_version.number,
        "condition": "fixed", "rank": index + 1,
    } for index, item in enumerate(eligible[:count])]


def render_retrieval_context(examples: Sequence[RetrievedExample]) -> str:
    """Render the deterministic example block a later prompt builder can insert."""
    return json.dumps(
        [{"text": example.text, "labels": example.values} for example in examples],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    )


def retrieve_and_record(
    session: Session,
    project_id: str,
    source_version_id: str,
    query: str,
    *,
    target_selection_id: str,
    actor_id: str | None = None,
    target_record_id: str | None = None,
    method: RetrievalMethod = "lexical",
    limit: int = 5,
    query_embedding: Sequence[float] | None = None,
    example_embeddings: Mapping[str, Sequence[float]] | None = None,
    lexical_weight: float = 0.5,
    balance_field: str | None = None,
    pinned_record_ids: Sequence[str] = (),
    exclude_record_ids: Sequence[str] = (),
    exclude_text_hashes: Sequence[str] = (),
) -> RetrievalQuery:
    """Run retrieval and append a content-hashed event with exact rendered context."""
    target_hash = ""
    effective_ids = list(exclude_record_ids)
    effective_hashes = list(exclude_text_hashes)
    target_selection = session.scalar(select(Selection).where(
        Selection.id == target_selection_id, Selection.project_id == project_id
    ))
    if not target_selection or target_selection.purpose != "development":
        raise ValueError("Retrieval targets require a project development selection")
    target_records = require_development_records(
        session, project_id, target_selection.record_ids
    )
    if any(record.version_id != target_selection.version_id for record in target_records):
        raise ValueError("Target records must belong to their frozen dataset version")
    target_document_roots = {
        document_root_id(session, project_id, record) for record in target_records
    }
    effective_ids.extend(record_id for record_id in target_selection.record_ids
                         if record_id not in effective_ids)
    effective_hashes.extend(record.text_hash for record in target_records
                            if record.text_hash not in effective_hashes)
    if target_record_id:
        if target_record_id not in target_selection.record_ids:
            raise ValueError("Target record must belong to the selected target development sample")
        target = project_record(session, project_id, target_record_id)
        target_hash = target.text_hash
        if target.id not in effective_ids:
            effective_ids.append(target.id)
        if target.text_hash not in effective_hashes:
            effective_hashes.append(target.text_hash)

    examples = retrieve_examples(
        session, project_id, source_version_id, query,
        target_selection_id=target_selection_id, method=method, limit=limit,
        query_embedding=query_embedding, example_embeddings=example_embeddings,
        lexical_weight=lexical_weight, balance_field=balance_field,
        pinned_record_ids=pinned_record_ids, exclude_record_ids=effective_ids,
        exclude_text_hashes=effective_hashes,
    )
    source_version = session.scalar(
        select(RetrievalSourceVersion)
        .join(RetrievalSource, RetrievalSource.id == RetrievalSourceVersion.source_id)
        .where(RetrievalSourceVersion.id == source_version_id,
               RetrievalSource.project_id == project_id)
    )
    if not source_version:
        raise ValueError("Unknown retrieval source version for this project")
    item_by_id = {item["record_id"]: item for item in source_version.manifest["items"]}
    selected_items = [{
        "record_id": example.record_id,
        "text_sha256": example.text_sha256,
        "annotation_id": item_by_id[example.record_id]["annotation_id"],
        "annotation_sha256": item_by_id[example.record_id]["annotation_sha256"],
        "values": item_by_id[example.record_id]["values"],
    } for example in examples]
    ranking = [{
        "record_id": example.record_id,
        "rank": example.rank,
        "score": example.score,
        "pinned": example.pinned,
        "balance_category": example.balance_category,
    } for example in examples]
    rendered_context = render_retrieval_context(examples)
    rendered_context_sha256 = hashlib.sha256(rendered_context.encode("utf-8")).hexdigest()
    parameters: dict[str, Any] = {
        "method": method,
        "target_selection_id": target_selection.id,
        "target_selection_record_ids": list(target_selection.record_ids),
        "target_selection_text_hashes": [record.text_hash for record in target_records],
        "target_selection_sha256": digest({
            "selection_id": target_selection.id,
            "version_id": target_selection.version_id,
            "purpose": target_selection.purpose,
            "record_ids": target_selection.record_ids,
            "text_hashes": [record.text_hash for record in target_records],
        }),
        "limit": limit,
        "lexical_weight": lexical_weight,
        "balance_field": balance_field,
        "pinned_record_ids": list(pinned_record_ids),
        "exclude_record_ids": effective_ids,
        "exclude_text_hashes": effective_hashes,
        "exclude_document_root_ids": sorted(target_document_roots),
        "source_version_number": source_version.number,
    }
    if query_embedding is not None:
        parameters["query_embedding_sha256"] = digest(list(query_embedding))
    if example_embeddings is not None:
        parameters["example_embeddings_sha256"] = digest({
            record_id: list(vector) for record_id, vector in example_embeddings.items()
        })
    event_values = {
        "project_id": project_id,
        "source_version_id": source_version.id,
        "source_version_sha256": source_version.sha256,
        "actor_id": actor_id,
        "target_record_id": target_record_id or "",
        "target_text_sha256": target_hash,
        "query": query,
        "method": method,
        "parameters": parameters,
        "selected_items": selected_items,
        "ranking": ranking,
        "rendered_context": rendered_context,
        "rendered_context_sha256": rendered_context_sha256,
    }
    event = RetrievalQuery(**event_values, sha256=digest(event_values))
    session.add(event)
    session.flush()
    return event


def verify_retrieval_query(event: RetrievalQuery) -> bool:
    """Check the persisted event and rendered context against their digests."""
    event_values = {
        "project_id": event.project_id,
        "source_version_id": event.source_version_id,
        "source_version_sha256": event.source_version_sha256,
        "actor_id": event.actor_id,
        "target_record_id": event.target_record_id,
        "target_text_sha256": event.target_text_sha256,
        "query": event.query,
        "method": event.method,
        "parameters": event.parameters,
        "selected_items": event.selected_items,
        "ranking": event.ranking,
        "rendered_context": event.rendered_context,
        "rendered_context_sha256": event.rendered_context_sha256,
    }
    context_hash = hashlib.sha256(event.rendered_context.encode("utf-8")).hexdigest()
    return (context_hash == event.rendered_context_sha256
            and digest(event_values) == event.sha256)


def verify_retrieval_prediction(
    session: Session,
    project_id: str,
    provenance: dict[str, Any],
    examples: Sequence[dict[str, Any]],
    *,
    selection_id: str,
    record_ids: Sequence[str],
) -> RetrievalQuery:
    """Revalidate query, source, target selection, and prompt passages before use."""
    event = session.get(RetrievalQuery, provenance.get("query_id"))
    if (not event or event.project_id != project_id or not verify_retrieval_query(event)
            or event.sha256 != provenance.get("query_sha256")):
        raise ValueError("Retrieval query provenance is unavailable or invalid")
    source_version = session.scalar(
        select(RetrievalSourceVersion)
        .join(RetrievalSource, RetrievalSource.id == RetrievalSourceVersion.source_id)
        .where(RetrievalSourceVersion.id == event.source_version_id,
               RetrievalSource.project_id == project_id)
    )
    if (not source_version or source_version.sha256 != event.source_version_sha256
            or source_version.sha256 != provenance.get("source_version_sha256")
            or provenance.get("source_version_id") != source_version.id):
        raise ValueError("Retrieved example source version changed after run preparation")
    source_selection = session.scalar(select(Selection).where(
        Selection.id == source_version.manifest.get("selection_id"),
        Selection.project_id == project_id,
    ))
    target_selection = session.scalar(select(Selection).where(
        Selection.id == event.parameters.get("target_selection_id"),
        Selection.project_id == project_id,
    ))
    if (not target_selection or target_selection.purpose != "development"
            or target_selection.id != selection_id
            or not source_selection or source_selection.purpose != "development"
            or source_selection.id == target_selection.id
            or source_selection.version_id != target_selection.version_id
            or source_selection.version_id != source_version.manifest.get("dataset_version_id")
            or source_selection.record_ids != source_version.manifest.get("record_ids")
            or target_selection.record_ids != event.parameters.get("target_selection_record_ids")
            or list(record_ids) != target_selection.record_ids):
        raise ValueError("Retrieval query does not match the run's frozen development target sample")
    target_records = require_development_records(session, project_id, target_selection.record_ids)
    source_records = require_development_records(
        session, project_id, source_selection.record_ids
    )
    target_hashes = [record.text_hash for record in target_records]
    target_digest = digest({
        "selection_id": target_selection.id,
        "version_id": target_selection.version_id,
        "purpose": target_selection.purpose,
        "record_ids": target_selection.record_ids,
        "text_hashes": target_hashes,
    })
    if (target_hashes != event.parameters.get("target_selection_text_hashes")
            or target_digest != event.parameters.get("target_selection_sha256")
            or target_digest != provenance.get("target_selection_sha256")):
        raise ValueError("Retrieval target selection provenance changed after run preparation")
    target_ids = set(target_selection.record_ids)
    target_hash_set = set(target_hashes)
    target_roots = {document_root_id(session, project_id, record) for record in target_records}
    if (target_ids & set(source_selection.record_ids)
            or target_hash_set & {record.text_hash for record in source_records}):
        raise ValueError("Retrieved source and scored target samples now overlap")
    source_items = {item.get("record_id"): item for item in source_version.manifest.get("items", [])}
    expected_ids = [item.get("record_id") for item in event.selected_items]
    if len(examples) != len(expected_ids) or [item.get("record_id") for item in examples] != expected_ids:
        raise ValueError("Prompt examples do not match the recorded retrieval result")
    for example, selected in zip(examples, event.selected_items, strict=True):
        record = project_record(session, project_id, selected["record_id"])
        pinned = source_items.get(selected["record_id"])
        if (not pinned or record.text_hash != selected["text_sha256"]
                or document_root_id(session, project_id, record) in target_roots
                or record.id in target_ids or record.text_hash in target_hash_set
                or example.get("text") != record.text
                or example.get("text_sha256") != record.text_hash
                or example.get("values") != pinned.get("values")
                or example.get("annotation_id") != pinned.get("annotation_id")
                or example.get("annotation_sha256") != pinned.get("annotation_sha256")
                or selected.get("annotation_id") != pinned.get("annotation_id")
                or selected.get("annotation_sha256") != pinned.get("annotation_sha256")):
            raise ValueError("Prompt passage does not match the frozen labelled source item")
    if (provenance.get("selected_items") != event.selected_items
            or provenance.get("rendered_context_sha256") != event.rendered_context_sha256):
        raise ValueError("Prediction retrieval provenance does not match its recorded query")
    return event


def _category_value(values: dict, field: str) -> str | bool | int | float:
    if not isinstance(values, dict):
        raise ValueError("Frozen label values are invalid for category balancing")
    category = values.get(field)
    if (isinstance(category, bool) or isinstance(category, str)
            or isinstance(category, int)
            or isinstance(category, float) and math.isfinite(category)):
        return category
    raise ValueError(f"Balance field {field!r} must have a non-null categorical scalar value")


def _category_key(category: str | bool | int | float) -> str:
    return json.dumps(category, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _tokens(text: str) -> list[str]:
    return [token.casefold() for token in _TOKEN.findall(text)]


def _bm25(query: str, documents: Sequence[str], *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    tokenized = [_tokens(document) for document in documents]
    query_terms = _tokens(query)
    if not tokenized or not query_terms:
        return [0.0] * len(tokenized)
    average_length = sum(map(len, tokenized)) / len(tokenized) or 1.0
    document_frequency: dict[str, int] = {}
    for document in tokenized:
        for term in set(document):
            document_frequency[term] = document_frequency.get(term, 0) + 1
    scores = []
    for document in tokenized:
        frequencies: dict[str, int] = {}
        for term in document:
            frequencies[term] = frequencies.get(term, 0) + 1
        score = 0.0
        for term in query_terms:
            frequency = frequencies.get(term, 0)
            if not frequency:
                continue
            idf = math.log(1 + (len(tokenized) - document_frequency[term] + 0.5)
                           / (document_frequency[term] + 0.5))
            denominator = frequency + k1 * (1 - b + b * len(document) / average_length)
            score += idf * frequency * (k1 + 1) / denominator
        scores.append(score)
    return scores


def _vector(values: Sequence[float]) -> list[float]:
    try:
        vector = [float(value) for value in values]
    except (TypeError, ValueError) as error:
        raise ValueError("Embeddings must be numeric vectors") from error
    if not vector or any(not math.isfinite(value) for value in vector):
        raise ValueError("Embeddings must be non-empty finite vectors")
    return vector


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    left_vector, right_vector = _vector(left), _vector(right)
    if len(left_vector) != len(right_vector):
        raise ValueError("Embedding dimensions must match")
    left_norm = math.sqrt(sum(value * value for value in left_vector))
    right_norm = math.sqrt(sum(value * value for value in right_vector))
    if not left_norm or not right_norm:
        raise ValueError("Embedding vectors cannot be zero vectors")
    return sum(a * b for a, b in zip(left_vector, right_vector, strict=True)) / (left_norm * right_norm)


def _minmax(scores: Sequence[float]) -> list[float]:
    if not scores:
        return []
    low, high = min(scores), max(scores)
    if high == low:
        return [0.0] * len(scores)
    return [(score - low) / (high - low) for score in scores]
