from political_annotator.metrics import evaluate, wilson_interval
from political_annotator.study import DEFAULT


def test_wilson_interval_handles_empty_and_small_samples():
    assert wilson_interval(0, 0) is None
    interval = wilson_interval(1, 1)
    assert interval and interval["lower"] < 1 and interval["upper"] == 1


def test_evaluation_reports_invalid_abstained_missing_and_confidence_intervals():
    record_ids = ["valid", "invalid", "abstained", "refused", "missing"]
    references = {record_id: {"topic": "public_policy"} for record_id in record_ids}
    predictions = {
        "valid": {"status": "success", "values": {"topic": "public_policy"}},
        "invalid": {"status": "invalid", "values": None},
        "abstained": {"status": "abstained", "values": {"topic": None}},
        "refused": {"status": "refused", "values": None},
    }

    report = evaluate(DEFAULT, references, predictions, record_ids)

    assert report["requested_count"] == 5
    assert report["valid_output_count"] == 1
    assert report["invalid_output_count"] == 1
    assert report["abstained_count"] == 1
    assert report["refused_count"] == 1
    assert report["missing_output_count"] == 1
    assert report["prediction_coverage"] == 0.2
    assert report["coverage"] == {"success": 1, "invalid": 1, "abstained": 1, "refused": 1, "missing": 1}
    assert report["fields"]["topic"]["accuracy_ci95"]
