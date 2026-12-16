# Phase 7 real-text pilot evidence

## Scope and provenance

This is a retrospective audit of a completed Australian Hansard policy-domain evaluation in the sibling `parliament speech annotator` project. It reuses already stored human annotations, model outputs, metrics, and provenance. No new model request was made, no provider was contacted, and no speech text or record-level material was copied into this repository.

The source package is `../parliament speech annotator/scripts/conference-codebook-pilot-01-ai-codebook-input-d1d13e895705/`. Its manifest identifies 150 distinct Australian House of Representatives speeches with submitted human annotation revisions. The split recorded in `../parliament speech annotator/data/review/phase4a-development-record-ids.txt` has 30 development records and 120 separate evaluation records. The evaluation set was held back until `phase4a-policy-v2` was frozen. Each human revision has a stored values hash.

The package snapshot hash is `d1d13e8957052622ba5dfc552dcef28888e42dab67bce321fcd63e8e9461b31a`. The task schema hash is `9c94bab9cd2976559c79b1c31991aef4138a2071a5d3b3d6186a26448f117126`. The frozen system-prompt hash is `a41027b001f10b61074c196996606c86b5dac4c0788ae185a05ff68fcf3b7cc6`.

## Integrity and reconstruction checks

- The prior project's strict evaluation-package loader accepted all 150 records, schema `australian_policy_annotation` version `0.2.0`, and 15 domain codes. To respect the Windows checkout's CRLF conversion, the two line-ending-sensitive text files were normalized in a temporary directory; their canonical LF byte counts and SHA-256 values then matched the manifest. The original package was not modified.
- The five complete v2 model runs each contain 120 successful predictions, with unique IDs exactly matching the held-back 120-record set. All five pin the same package snapshot, schema hash, prompt version, and prompt hash. Their recorded source Git revisions exist in the sibling repository, and the stored prompt hash was rebuilt from its versioned prompt code.
- The export package, frozen codebook context, manifest, held-out ID list, model run metadata/predictions, per-run metrics, and the prior project's methods and comparison reports together identify the sample, labels, schema, prompt, settings, models, and outcomes. The underlying files remain private in the sibling project.

## Measurement results

All models use the same frozen prompt and 120 records. Policy accuracy/F1 use all 120; primary-domain exact match and macro-F1 use the 103 records with a human policy label.

| Provider/model | Policy accuracy | Policy F1 | Primary-domain exact match | Primary-domain macro-F1 |
|---|---:|---:|---:|---:|
| Gemini 3.5 Flash Lite | 93.33% | 95.96% | 80.58% | 72.05% |
| Gemini 3.1 Flash Lite | 96.67% | 98.02% | 85.44% | 74.33% |
| Gemini 2.5 Flash | 95.83% | 97.56% | 85.44% | 77.29% |
| GPT-5.4 mini | 93.33% | 95.96% | 77.67% | 70.75% |
| GPT-6 Luna | 95.00% | 97.00% | 76.70% | 66.74% |

Across these configurations, policy accuracy ranges by 3.33 percentage points, primary-domain exact match by 8.74 points, and primary-domain macro-F1 by 10.55 points. This is descriptive sensitivity across provider/model/generation configurations, not a causal estimate of any single setting. The stored runs report 120/120 valid outputs per model. No model is selected as a winner here.

The prior project's detailed two-model pairwise report is `../parliament speech annotator/data/review/phase4a-v2-heldout-model-comparison/pairwise_analysis.md` (Gemini 2.5 Flash vs GPT-6 Luna); the five-row results above were cross-checked against the five run-level `metrics.json` files. The broader methods and limitations are documented in `../parliament speech annotator/docs/PHASE_4A_LLM_EVALUATION.md` and `../parliament speech annotator/docs/ANNOTATION_VALIDATION_REPORT.md`.

## Limits and handling

- This is a formative/model-selection evaluation: the same 120-record set was compared across several configurations and is no longer an untouched final-validation set. Do not present these figures as an unbiased final test or as evidence of generalization beyond this corpus/task.
- The saved human reference labels are independent of the model predictions in timing and source, but this package does not establish double-coding or inter-annotator reliability. The labels are references, not adjudicated ground truth; the prior report explicitly cautions that either a human/model disagreement may reflect human error or codebook ambiguity.
- The source project's licensing policy says processed-text redistribution is pending review and raw Hansard is private. Keep the corpus and full exports local; obtain appropriate source/licensing and institutional review before publication. This report intentionally contains only aggregate results and hashes, with no speech text, speaker names, record IDs, raw model output, or provider response bodies.
- The separate 50-record target-identification batch was not used: its runbook is stale (a `submission.json` and successful status now exist), and its review CSV has no human-label fields. It cannot support this human-referenced measurement pilot.

## Evidence locations

- Input and references: `../parliament speech annotator/scripts/conference-codebook-pilot-01-ai-codebook-input-d1d13e895705/`
- Development/evaluation split: `../parliament speech annotator/data/review/phase4a-development-record-ids.txt`
- Five run outputs: `../parliament speech annotator/data/review/phase4a-gemini-3-5-flash-lite-v2-heldout-full-20261009/`, `../parliament speech annotator/data/review/phase4a-gemini-3.1-flash-lite-v2-120-minimal/`, `../parliament speech annotator/data/review/phase4a-gemini-v2-heldout-thinking-0/`, `../parliament speech annotator/data/review/phase4a-gpt-5-4-mini-v2-heldout-full-20261009/`, and `../parliament speech annotator/data/review/phase4a-gpt-6-luna-v2-heldout-full-20261009/`
- Pairwise and annotation validation reports: `../parliament speech annotator/data/review/phase4a-v2-heldout-model-comparison/` and `../parliament speech annotator/docs/ANNOTATION_VALIDATION_REPORT.md`
- Procedure and sampling notes: `../parliament speech annotator/docs/PHASE_4A_LLM_EVALUATION.md`
