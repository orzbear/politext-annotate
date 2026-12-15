"""Field-aware metrics with explicit coverage and undefined denominators."""
from __future__ import annotations

from collections import Counter
from math import sqrt
from typing import Any


def ratio(a: float, b: float) -> float | None:
    return a / b if b else None


def prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    return {"precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn)}


def wilson_interval(successes: int, total: int, z: float = 1.959963984540054) -> dict[str, float] | None:
    """Return a two-sided 95% Wilson interval for an observed proportion."""
    if not total:
        return None
    proportion = successes / total
    adjustment = 1 + z * z / total
    center = (proportion + z * z / (2 * total)) / adjustment
    margin = z * sqrt(proportion * (1 - proportion) / total + z * z / (4 * total * total)) / adjustment
    return {"lower": max(0.0, center - margin), "upper": min(1.0, center + margin)}


def categorical(pairs: list[tuple[Any, Any]], labels: list[Any], ordinal: bool = False) -> dict[str, Any]:
    n = len(pairs)
    counts = Counter(pairs)
    actual = Counter(a for a, _ in pairs)
    predicted = Counter(b for _, b in pairs)
    per_label = {str(label): {"support": actual[label], **prf(counts[label, label], predicted[label] - counts[label, label], actual[label] - counts[label, label])} for label in labels}
    accuracy = ratio(sum(a == b for a, b in pairs), n)
    expected = sum(actual[label] * predicted[label] for label in labels) / n**2 if n else 0
    kappa = (accuracy - expected) / (1 - expected) if accuracy is not None and expected < 1 else None
    result = {"n": n, "accuracy": accuracy, "accuracy_ci95": wilson_interval(sum(a == b for a, b in pairs), n),
              "kappa": kappa, "per_label": per_label,
              "confusion": {str(a): {str(b): counts[a, b] for b in labels} for a in labels}}
    defined = [x["f1"] for x in per_label.values() if x["f1"] is not None]
    result["macro_f1"] = sum(defined) / len(defined) if defined else None
    if ordinal:
        ranks = {label: i for i, label in enumerate(labels)}
        observed = sum((ranks[a] - ranks[b])**2 for a, b in pairs)
        chance = sum(actual[a] * predicted[b] * (ranks[a] - ranks[b])**2 for a in labels for b in labels) / n if n else 0
        result["weighted_kappa"] = 1 - observed / chance if chance else None
    return result


def evaluate(config: dict[str, Any], references: dict[str, dict[str, Any]], predictions: dict[str, dict[str, Any]],
             record_ids: list[str] | None = None) -> dict[str, Any]:
    record_ids = record_ids or list(dict.fromkeys([*references, *predictions]))
    pairs = []
    for record_id, reference in references.items():
        prediction = predictions.get(record_id)
        status = prediction.get("status", "missing") if prediction else "missing"
        if status == "success":
            pairs.append((reference, prediction["values"]))
    fields = {}
    for field in config["fields"]:
        key, kind = field["key"], field["type"]
        eligible = [(a[key], b[key]) for a, b in pairs if a.get(key) is not None and b.get(key) is not None]
        if kind in {"single_choice", "boolean", "ordinal"}:
            labels = [False, True] if kind == "boolean" else [c["code"] for c in field["choices"]]
            metric = categorical(eligible, labels, kind == "ordinal")
        elif kind == "multiple_choice":
            per_label = {}
            total_tp = total_fp = total_fn = 0
            for choice in field["choices"]:
                code = choice["code"]
                tp = sum(code in a and code in b for a, b in eligible)
                fp = sum(code not in a and code in b for a, b in eligible)
                fn = sum(code in a and code not in b for a, b in eligible)
                per_label[code] = {"support": tp + fn, **prf(tp, fp, fn)}
                total_tp += tp
                total_fp += fp
                total_fn += fn
            defined = [m["f1"] for m in per_label.values() if m["f1"] is not None]
            exact_matches = sum(set(a) == set(b) for a, b in eligible)
            metric = {"n": len(eligible), "exact_match": ratio(exact_matches, len(eligible)),
                      "exact_match_ci95": wilson_interval(exact_matches, len(eligible)),
                      "micro": prf(total_tp, total_fp, total_fn), "macro_f1": sum(defined) / len(defined) if defined else None, "per_label": per_label}
        elif kind == "evidence":
            def span_set(spans):
                return {(s["start"], s["end"], s["text"]) for s in spans}
            exact_spans = sum(span_set(a) == span_set(b) for a, b in eligible)
            metric = {"n": len(eligible), "exact_span_agreement": ratio(exact_spans, len(eligible)),
                      "exact_span_agreement_ci95": wilson_interval(exact_spans, len(eligible)),
                      "note": "Only structurally valid predictions enter comparisons; invalid evidence is counted under invalid output."}
        else:
            metric = {"n": len(eligible), "note": "Free-text correctness requires manual review"}
        metric["excluded_missing_or_inapplicable"] = len(pairs) - len(eligible)
        fields[key] = metric
    statuses = Counter(predictions.get(record_id, {}).get("status", "missing") for record_id in record_ids)
    requested = len(record_ids)
    valid_count = statuses["success"]
    missing_outputs = statuses["missing"] + statuses["pending"] + statuses["inflight"]
    invalid_count = statuses["invalid"]
    abstained_count = statuses["abstained"]
    refused_count = statuses["refused"]
    failed_count = sum(statuses[status] for status in ("api_failure", "ambiguous", "failed"))
    return {"requested_count": requested, "reference_count": len(references),
            "missing_reference_count": max(0, requested - len(references)),
            "prediction_count": sum(1 for record_id in record_ids if record_id in predictions),
            "valid_output_count": valid_count, "valid_prediction_count": len(pairs),
            "invalid_output_count": invalid_count, "abstained_count": abstained_count,
            "refused_count": refused_count, "failed_count": failed_count,
            "missing_output_count": missing_outputs,
            "prediction_coverage": ratio(valid_count, requested),
            "invalid_output_rate": ratio(invalid_count, requested),
            "abstention_rate": ratio(abstained_count, requested),
            "coverage": dict(statuses),
            "fields": fields, "macro_policy": "Mean over classes with a defined F1; undefined metrics are null."}
