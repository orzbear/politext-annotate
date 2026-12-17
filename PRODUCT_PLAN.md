# Political Text Annotator Product and Research Plan

## Status

- **Planning status:** Approved direction for implementation planning
- **Current product state:** Private-development research MVP. Phases 0–7 are complete for their documented acceptance scope; several broader goals below remain planned or partially implemented, and the product is not a public release. See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) and [RELEASE_REVIEW.md](RELEASE_REVIEW.md).
- **Scope:** Text-based LLM annotation research
- **Execution gate:** [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md)

### Implementation alignment

The workflow and product areas below describe the intended product. They do not imply that every capability is already shipped. Current implementation boundaries are:

| Product area | Available in the current private-development MVP | Planned or limited |
|---|---|---|
| Corpus workspace | CSV/JSONL/TXT import, immutable dataset versions, seeded development/held-out selections, paragraph/sentence segmentation, and parent/offset inspection. | General filtering and researcher-defined segmentation units are not complete. Sentence splitting is heuristic and requires review. |
| Codebook Studio | Versioned and hashed studies; field and choice guidance; conditional fields; comparison; editable AI drafting proposals. | Large reusable codebook libraries are deferred. AI proposals never publish automatically. |
| Prompt Studio | Modular prompt sections, exact request inspection, development-sample tests, request hashes, and held-out/duplicate-text protections. | General document-context configuration is not available. Context windows can be inspected but are not automatically added to ordinary prompts. Final held-out validation has safeguards, but lacks a separate explicit, immutable final-validation workflow. |
| Knowledge and retrieval | Frozen labelled-development-example sources, lexical and caller-embedded semantic/hybrid ranking, leakage checks, and controlled no-example/fixed/retrieved comparisons. | Manuals, project documents, and external reference collections are not retrieval sources. Embeddings are caller supplied. Real-corpus retrieval quality has not been validated. |
| Experiment Lab | Frozen same-sample run comparisons, compatible-reference metrics, robustness summaries, and explicit preview/start boundaries. | Repetitions are prepared as separate runs; cost estimates need usage and researcher-supplied pricing. |
| Evaluation and error analysis | Human/AI evaluations, confusion-matrix inspection, frozen revision views, disagreement/adjudication, and pairwise team agreement. | Pairwise means are not a chance-adjusted multi-rater coefficient. Confirmatory validation still needs a fresh locked holdout and double-coded references. |
| Production runs and recovery | Durable worker jobs, progress and pagination, retries and ambiguous-outcome handling, plus explicit same-provider alternative-model previews. | This is not production deployment acceptance. HTTPS hosting, restart recovery, and backup/restore drills remain unverified. |
| Reports and exports | Methods reports, selected frozen provenance, privacy choices, and checksummed ZIP packages. | Experiment-group records and raw retrieval-query/context records are not packaged as complete export entities. Review user-authored material before sharing. |

Keep the wider product goals below as roadmap requirements. Before calling one complete, require the implementation, tests, provenance, documentation, and acceptance evidence described in the scope decision rule.

## 1. Product position

Political Text Annotator is an interactive research platform for developing, testing, validating, and applying LLM-based text measurements.

The platform helps researchers turn a theoretical concept into a defensible annotation procedure. That procedure should be inspectable by other researchers and reproducible after the study has finished.

The first product scope is text. Audio transcription, image analysis, and general-purpose qualitative analysis are deferred.

## 2. Research problem

LLM annotation is easy to demonstrate and difficult to defend. A credible study needs to show how a concept was operationalised, which codebook and prompt versions were tested, which examples and contextual sources were provided, how human reference labels were produced, how model outputs were evaluated, and whether conclusions are sensitive to reasonable changes in the annotation procedure.

The application should make these questions answerable from the project record and its exported research package.

## 3. Product principles

### 3.1 Research configuration is first-class

Codebooks, prompts, retrieval settings, model settings, samples, and evaluation references must be versioned and linked to the run that used them.

### 3.2 Development and validation remain separate

Researchers may iterate on development data. Held-out data must remain protected from prompt, codebook, example, and retrieval tuning until final validation.

### 3.3 Human labels remain identifiable

Human labels, AI predictions, reviewed AI labels, and adjudicated labels must remain distinguishable. Original annotations must survive disagreement resolution.

### 3.4 Retrieval is measurable

RAG is part of an annotation instrument. Retrieved items, retrieval configuration, ordering, and the resulting prompt must be recorded so retrieval can be compared with a no-retrieval baseline.

### 3.5 Failed and uncertain outputs remain visible

Invalid outputs, provider failures, ambiguous network outcomes, abstentions, and unresolved disagreements must not silently become valid labels.

### 3.6 The interface supports inspection

Researchers should be able to move from an aggregate metric to the underlying text, label, evidence, prompt, retrieved context, model output, and revision history.

## 4. Target workflow

```text
Import and version corpus
        |
Define codebook and annotation unit
        |
Create independent development and held-out selections
        |
Collect human reference annotations
        |
Build and test prompt configurations
        |
Run controlled model and retrieval experiments
        |
Inspect errors and revise on development data
        |
Freeze final study configuration
        |
Run independent held-out validation
        |
Approve production configuration
        |
Annotate the target corpus
        |
Review, adjudicate, evaluate, and export
```

## 5. Product areas

### 5.1 Corpus workspace

Support immutable dataset versions, metadata selection, text segmentation, filtering, deterministic samples, and parent-child relationships between documents, paragraphs, sentences, and researcher-defined units.

### 5.2 Codebook Studio

Support concepts, sub-concepts, field types, measurement levels, definitions, inclusion and exclusion rules, decision rules, positive/negative/boundary examples, evidence requirements, abstention rules, conditional fields, version comparison, and validation feedback.

The existing schema model is the starting point. Published versions and their configuration hashes must remain immutable. AI-assisted drafting must remain editable and must never publish automatically.

### 5.3 Prompt Studio

Make prompt construction and testing inspectable through modular sections for role, research question, codebook, instructions, examples, retrieved context, document context, target text, evidence requirements, uncertainty handling, and output schema.

Every test must show the rendered request, selected records, size information where available, provider, model, generation settings, and structured output. Prompt experiments run on development data by default. A held-out run requires an explicit final-validation action and is immutable after execution.

### 5.4 Knowledge and retrieval workspace

Start with labelled development examples to test dynamic few-shot context. Later sources may include codebook manuals, project documents, and researcher-provided reference collections.

Each source must have a frozen version. Record the query, retrieval method, selected items, source identifiers, ranking information where available, and final rendered prompt. Retrieval must enforce record-ID, text-hash, duplicate, and selection leakage protections.

### 5.5 Experiment Lab

An experiment groups comparable runs against the same sample and reference labels. Researchers should be able to vary model, provider, codebook, prompt, example strategy, context window, retrieval configuration, generation settings, and repetition count.

The experiment view should compare performance, coverage, invalid-output rate, cost, latency, and label stability, with every result linked to its frozen run configuration.

### 5.6 Evaluation and error analysis

Distinguish human-human agreement, AI-human validity, AI-AI sensitivity, and repeated-run stability. Support categorical, ordinal, Boolean, multilabel, evidence, and abstention outcomes.

Researchers should be able to select a confusion-matrix cell or metric slice and inspect source text, human labels, AI outputs, evidence, prompt, retrieved context, and revision history.

### 5.7 Production runs and recovery

Large runs must expose progress, failures, retries, ambiguous outcomes, and recovered records. Recovery with another model or configuration must be explicit and visible in the final export.

### 5.8 Reports and exports

Exports should include labels, configuration, prompts, retrieval records, evaluations, provenance, failures, and checksums. A generated methods report should summarise corpus, unit, sampling, codebook, prompts, models, retrieval, validation, and final label source.

## 6. Feature priority

### Foundation gates

- Live PostgreSQL and Docker acceptance.
- Browser-level workflow tests.
- Provider contract tests.
- Project isolation and permission tests.
- Deterministic export and checksum tests.
- Security, privacy, and retention decisions.

### First release after the MVP (through Phase 5)

The first end-to-end demonstration uses one published codebook, one development sample and two prompts. A researcher changes one instruction, reruns the sample, inspects which predictions improved or regressed against the same human labels, and exports the comparison. Keep the held-out sample untouched during this demonstration.

- Codebook Studio improvements and version comparison.
- Prompt Studio with development-sample testing.
- Experiment objects and run comparison.
- Disagreement and adjudication workflow.
- Expanded reliability and validation reports.
- Interactive error inspection.
- Basic methods report and provenance for all inputs used in the comparison.

### Second release (Phases 6 and 7)

- Dynamic example retrieval.
- Retrieval snapshots and leakage checks.
- Text segmentation and contextual annotation.
- Extend the methods report with retrieval and production recovery records. Evaluate codebook and document retrieval as optional follow-ups after labelled-example retrieval.
- Robustness analysis across valid annotation configurations.

### Deferred scope

- Audio, images, and video.
- General-purpose qualitative analysis outside text.
- Large predefined codebook libraries.
- Broad external knowledge search as a default workflow.

## 7. Definition of done

The repositioned product is credible when a researcher can complete a study in which the codebook and prompt are versioned, development and held-out data are protected, human reference labels and adjudications are traceable, multiple configurations can be compared, every prediction is traceable to its exact input and configuration, invalid and uncertain outcomes are reported separately, errors can be inspected at record level, and a third party can reconstruct the final procedure from the export.

## 8. Success measures

- A new researcher can define a study and understand the rendered prompt without reading source code.
- A team can independently annotate, review disagreements, and adjudicate labels.
- A study can compare baseline, revised, and retrieval-augmented prompts on the same development sample.
- Held-out validation cannot be silently reused during development.
- A methods report and export contain enough information to reproduce the final run.
- A pilot political-text study demonstrates how annotation choices affect substantive results.

## 9. Scope decision rule

Add a feature when it improves the development, validation, interpretation, or reproducibility of text annotation studies. Defer a feature when it mainly broadens media types or adds generic analysis without strengthening text measurement.

Do not describe a capability as complete until it has a user workflow, automated tests, provenance coverage, documentation, and an acceptance result recorded in [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md).

