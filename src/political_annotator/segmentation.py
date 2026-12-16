"""Create immutable structural text segments and bounded parent context windows."""
from __future__ import annotations

import hashlib
import re
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from political_annotator.db import Dataset, DatasetVersion, Record, digest, uid

SegmentationUnit = Literal["paragraph", "sentence"]
SEGMENTATION_VERSION = "structural-v1"


def _spans(text: str, unit: SegmentationUnit) -> list[tuple[int, int]]:
    if unit == "paragraph":
        spans = []
        start = 0
        for separator in re.finditer(r"(?:\r?\n)[ \t\r]*(?:\r?\n)+", text):
            left, end = start, separator.start()
            while left < end and text[left].isspace():
                left += 1
            while end > left and text[end - 1].isspace():
                end -= 1
            if left < end:
                spans.append((left, end))
            start = separator.end()
        left, end = start, len(text)
        while left < end and text[left].isspace():
            left += 1
        while end > left and text[end - 1].isspace():
            end -= 1
        if left < end:
            spans.append((left, end))
        return spans
    if unit == "sentence":
        spans = []
        start = 0
        for match in re.finditer(r"(?<=[.!?])(?:[\"'”’)}\]]*)\s+", text):
            end = match.start() + len(match.group().rstrip())
            left, right = start, end
            while left < right and text[left].isspace():
                left += 1
            while right > left and text[right - 1].isspace():
                right -= 1
            if left < right:
                spans.append((left, right))
            start = match.end()
        left, right = start, len(text)
        while left < right and text[left].isspace():
            left += 1
        while right > left and text[right - 1].isspace():
            right -= 1
        if left < right:
            spans.append((left, right))
        return spans
    raise ValueError("Choose paragraph or sentence segmentation")


def create_segmented_dataset_version(
    session: Session,
    project_id: str,
    source_version_id: str,
    *,
    unit: SegmentationUnit,
) -> DatasetVersion:
    """Create a new immutable dataset version containing child segment records."""
    dataset = session.scalar(
        select(Dataset)
        .join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
        .where(DatasetVersion.id == source_version_id, Dataset.project_id == project_id)
    )
    if not dataset:
        raise ValueError("Source dataset version does not belong to this project")
    if unit not in {"paragraph", "sentence"}:
        raise ValueError("Choose paragraph or sentence segmentation")
    parents = list(session.scalars(
        select(Record).where(Record.version_id == source_version_id).order_by(Record.position)
    ))
    if not parents:
        raise ValueError("Source dataset version contains no records")
    config = {"algorithm": SEGMENTATION_VERSION, "unit": unit}
    config_hash = digest(config)
    children: list[Record] = []
    manifest_rows = []
    for parent in parents:
        for segment_index, (start, end) in enumerate(_spans(parent.text, unit)):
            segment_text = parent.text[start:end]
            text_hash = hashlib.sha256(segment_text.encode()).hexdigest()
            child = Record(
                id=uid(), version_id="",
                external_id=f"{parent.external_id}#{unit}-{segment_index + 1:06d}",
                text=segment_text, text_hash=text_hash, position=len(children),
                metadata_json=dict(parent.metadata_json), parent_record_id=parent.id,
                segment_index=segment_index, start_offset=start, end_offset=end,
                segmentation_sha256=config_hash,
            )
            children.append(child)
            manifest_rows.append({
                "record_id": child.id, "external_id": child.external_id,
                "parent_record_id": parent.id,
                "parent_text_sha256": parent.text_hash, "segment_index": segment_index,
                "start_offset": start, "end_offset": end, "text_sha256": text_hash,
            })
    if not children:
        raise ValueError("Segmentation produced no non-whitespace text units")
    number = (session.scalar(select(func.max(DatasetVersion.number)).where(
        DatasetVersion.dataset_id == dataset.id
    )) or 0) + 1
    manifest = {
        "source": {"type": "structural_segmentation", "dataset_version_id": source_version_id},
        "count": len(children), "segmentation": config,
        "segmentation_sha256": config_hash, "records": manifest_rows,
    }
    manifest["sha256"] = digest(manifest)
    version = DatasetVersion(dataset_id=dataset.id, number=number, manifest=manifest)
    session.add(version)
    session.flush()
    for child in children:
        child.version_id = version.id
    session.add_all(children)
    session.flush()
    return version


def structural_context_window(
    session: Session,
    segment_record_id: str,
    *,
    before: int = 1,
    after: int = 1,
) -> dict:
    """Return adjacent sibling units and exact parent offsets for one segment."""
    if any(not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 10
           for value in (before, after)):
        raise ValueError("Context window before/after must be integers between 0 and 10")
    target = session.get(Record, segment_record_id)
    if (not target or not target.parent_record_id or target.segment_index is None
            or target.start_offset is None or target.end_offset is None):
        raise ValueError("Record is not a structurally segmented child")
    parent = session.get(Record, target.parent_record_id)
    if not parent:
        raise ValueError("Segment parent record is missing")
    version = session.get(DatasetVersion, target.version_id)
    if not version:
        raise ValueError("Segment dataset version is missing")
    manifest = version.manifest
    manifest_rows = manifest.get("records", [])
    manifest_body = {key: value for key, value in manifest.items() if key != "sha256"}
    pinned = next((row for row in manifest_rows
                   if isinstance(row, dict) and row.get("record_id") == target.id), None)
    if (manifest.get("sha256") != digest(manifest_body)
            or digest(manifest.get("segmentation", {})) != manifest.get("segmentation_sha256")
            or target.segmentation_sha256 != manifest.get("segmentation_sha256")
            or manifest.get("source", {}).get("dataset_version_id") != parent.version_id
            or not pinned or pinned.get("parent_record_id") != parent.id
            or pinned.get("parent_text_sha256") != parent.text_hash
            or pinned.get("text_sha256") != target.text_hash
            or pinned.get("segment_index") != target.segment_index
            or pinned.get("start_offset") != target.start_offset
            or pinned.get("end_offset") != target.end_offset
            or hashlib.sha256(parent.text.encode()).hexdigest() != parent.text_hash):
        raise ValueError("Segment lineage does not match its immutable dataset manifest")
    siblings = list(session.scalars(
        select(Record).where(
            Record.version_id == target.version_id,
            Record.parent_record_id == target.parent_record_id,
        ).order_by(Record.segment_index)
    ))
    if not siblings or any(
        sibling.segmentation_sha256 != target.segmentation_sha256
        or sibling.start_offset is None or sibling.end_offset is None
        or sibling.start_offset < 0 or sibling.end_offset > len(parent.text)
        or sibling.start_offset >= sibling.end_offset
        or parent.text[sibling.start_offset:sibling.end_offset] != sibling.text
        or hashlib.sha256(sibling.text.encode()).hexdigest() != sibling.text_hash
        for sibling in siblings
    ):
        raise ValueError("Segment lineage does not match its parent text")
    position = next((index for index, sibling in enumerate(siblings)
                     if sibling.id == target.id), None)
    if position is None:
        raise ValueError("Segment is absent from its sibling sequence")
    chosen = siblings[max(0, position - before):min(len(siblings), position + after + 1)]
    start, end = chosen[0].start_offset, chosen[-1].end_offset
    return {
        "parent_record_id": parent.id,
        "parent_text_sha256": parent.text_hash,
        "segment_record_id": target.id,
        "unit": target.external_id.rsplit("#", 1)[-1].rsplit("-", 1)[0],
        "start_offset": start,
        "end_offset": end,
        "text": parent.text[start:end],
        "segments": [{
            "record_id": sibling.id,
            "segment_index": sibling.segment_index,
            "start_offset": sibling.start_offset,
            "end_offset": sibling.end_offset,
            "text_sha256": sibling.text_hash,
        } for sibling in chosen],
        "segmentation_sha256": target.segmentation_sha256,
    }
