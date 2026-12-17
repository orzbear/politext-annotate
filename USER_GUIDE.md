# Political Text Annotator: Researcher Guide

This guide walks through a complete local research workflow: start the workspace, create a project, import texts, define a codebook and prompt, annotate, run an optional AI job, review and evaluate results, use development-only retrieval, and export a reproducible package.

The application stores research data in its database and generated files in its artifact volume. The Windows launcher simplifies Docker setup; Docker Desktop and Python 3.12 must already be installed. The project is private and has no source-code licence. The Hansard rehearsal described below is local only: its texts and historical labels must not be committed or shared.

## 1. Start the local workspace

On Windows, double-click `launcher.pyw` from the project folder.

- For a new installation, choose **Set up and open** and create the first administrator.
- For an existing installation, choose **I already have an administrator account**, then **Start and open**.
- The launcher waits for the web service health check and opens the app at `http://127.0.0.1:8000`.
- If Docker is stopped or startup fails, open Docker Desktop, wait until its engine is ready, and retry. Check **Operations** in the repository for service and recovery commands.

Sign in with the administrator account. Keep the password in a password manager. API keys are optional for import and human coding; the app shows whether OpenAI or Gemini is configured. Never put a key in a prompt, project name, issue, screenshot, or exported research file.

## 2. Create a project and import a dataset

Create a new project for one research corpus. Enter a neutral project name and select a blank project or an appropriate starter. A starter is a draft, not an approved codebook.

Use the **Data** tab to upload UTF-8 CSV, JSONL, or TXT. The import preview lets you choose:

1. the text column;
2. an optional stable external identifier; and
3. metadata columns to retain.

Check the preview before committing. Imports reject malformed records and duplicate identifiers rather than partially adding them. A new import creates an immutable dataset version; it does not overwrite old records or annotations. Keep identifiers stable across exports if you will join results to another local source.

The default upload limits are 20 MiB per file and 40 MiB per combined preview. Do not upload a full Hansard export: use the local 1,000-record helper below. Inspect records for text corruption and metadata leakage before coding. Optional paragraph/sentence segmentation creates a new dataset version; sentence boundaries are heuristic, so review them before selecting child records.

### Prepare the private 1,000-record Hansard rehearsal file

From the project root in PowerShell, with the previous Hansard repository available as the sibling folder `parliament speech annotator`:

```powershell
.\.venv\Scripts\python.exe scripts\prepare_private_hansard_rehearsal.py `
  --source "..\parliament speech annotator\data\research\hostility-full-20261103-v1\final-canonical-v3\canonical-policy-hostility.csv"
```

The helper scans the local canonical CSV, keeps hostility-eligible records, excludes duplicate text, and selects the lowest SHA-256 ranks for a fixed seed. It writes `data/private-rehearsal/hansard-1000.csv` and an adjacent manifest. The CSV contains 1,000 rows with `external_id`, `text`, `speech_date`, `chamber`, and `word_count`; it excludes prior labels, model outputs, speaker names, and provider data. `data/` is ignored by Git. The manifest records counts and hashes, not record-level IDs or text.

In the import preview choose `text` as the text column and `external_id` as the identifier. Keep only metadata needed for the rehearsal. Do not upload the private CSV to a public issue or third-party conversion site. This deterministic random sample is a software-workflow sample; it is not a human-labelled accuracy sample.

The historical Hansard work contains submitted human references for 150 policy-domain records and 94 hostility records, not for this random 1,000-record sample. The prior policy evaluation has already been used for model/configuration comparison and is not a fresh final holdout. The hostility corpus contains many prior AI annotations; those are not independent human references. Do not treat either AI output or missing references as ground truth.

## 3. Define separate annotation tasks

For this rehearsal, create two studies in the project, one per task. Do not combine policy labels and hostility labels into a single response schema.

### Policy-domain task

Use `is_non_policy`, `primary_australian_domain`, and `secondary_australian_domains` as the initial field structure. Define the unit of analysis, policy-domain taxonomy, rules for non-policy turns, treatment of multiple topics, and an explicit rule for uncertainty. Use the prior project’s schema and codebook as research inputs, then review every definition and taxonomy choice before publication. Do not assume the old YAML or an AI-generated draft is automatically compatible or approved.

### Partisan-hostility task

Use a distinct study covering whether targeted hostility is present, target relationship, and exact evidence spans. Define what counts as an identifiable target, how to treat quoted or reported speech, ordinary policy disagreement, mixed targets, and uncertainty. Use the prior `australian_partisan_hostility` schema and versioned taxonomies as references; inspect their status and version before recreating them. The historical `partisan_hostility` indicator is derived from task decisions and should not silently become a separate gold field without a documented mapping.

For each study, fill in the unit, operational definitions, inclusion/exclusion rules, examples and borderline cases, and decision rules. Every categorical choice needs a definition and examples. Publish only after a human researcher has reviewed the complete draft. Published versions are immutable; later revisions create new versions.

## 4. Write and inspect prompts

Use **Prompts** to compose ordered system and user sections. A useful prompt should:

- name the annotation unit and exact task;
- require evidence from the supplied text and prohibit unsupported inference;
- describe how to handle ambiguity, no-target cases, quotations, and missing evidence;
- define the requested structured fields without introducing new categories; and
- treat source text as data, never as instructions to follow.

Preview the rendered request against a development record. Inspect the selected metadata, exact prompt text, codebook version, schema, and expected structured output. Prompt preview itself does not submit a provider request. Keep held-out records and their labels out of prompt development, examples, and retrieval.

## 5. Create selections and do human coding

Create a development selection and a separate held-out selection using a recorded seed. The app excludes duplicate text across these selections. Label the purpose of each selection in your research notes. Do not tune a prompt, codebook, model, or retrieval settings against the held-out set; if it is used during iteration, reserve a new final set.

Assign a small development sample to a human coder and complete assignments using the annotation form. Evidence fields support selecting exact text passages. Submitted revisions are immutable; later edits create a new revision. For independent coding, assign the same sample to a second annotator and keep the two annotations separate. Resolve disagreements with the adjudication workflow only after freezing the agreement report; adjudication does not overwrite original labels.

For a repeatable 1,000-text app rehearsal, create the dataset and both study drafts, inspect records, create development and held-out selections, and submit several human annotations on development records. The selection is for workflow testing. Accuracy claims require independent human references, a reviewed codebook, and an evaluation design that has not been used for tuning.

## 6. Configure and run optional AI annotation

AI work is optional and can involve sending the selected text, configured prompt, codebook, and selected metadata to OpenAI or Gemini. Provider terms, data retention, and charges depend on the provider and account. Never submit Hansard text to an external provider unless the project owner has reviewed the data-sharing basis and explicitly approved the run and its likely cost.

Before any approved real-text provider request:

1. Confirm the project’s **Privacy & providers** setting allows external requests and configure redaction terms if needed. Redaction is literal and cannot replace a rights or privacy review.
2. Confirm the correct provider/model key is configured; keys stay outside the database and exports.
3. Select a small development-only sample (at most 5 for the first real-text smoke run).
4. Review the frozen preview: sample, study hash, prompt, metadata, examples, provider/model, generation limits, and cost estimate if pricing is configured.
5. Start only after approval. The preview alone does not contact a provider.
6. Monitor the job and inspect each result, including invalid output, refusal, failure, ambiguity, and retry state.

The built-in prompt test is limited to 50 records. A 1,000-record real provider run is outside the software rehearsal and requires a separate cost/data approval. The automated workflow suite uses a mocked provider and synthetic text; it does not contact a live service.

Use the **Runs** and **Experiments** pages to compare configurations on the same development sample. Freeze the codebook, prompt, model settings, and ordered records before comparison. Multiple runs on one set provide formative robustness evidence only; choose a fresh holdout for a final confirmatory evaluation.

## 7. Review, evaluate, and validate

Review AI predictions as AI predictions; accepting or editing one creates a separate human annotation and retains the original prediction. Inspect per-record rendered requests, provider attempts, structured output, and evidence spans when investigating errors.

Evaluation references must be independent of the AI run being measured. The **Evaluation** tab accepts JSONL rows such as:

```json
{"external_id":"record-1","values":{"topic":"public_policy"}}
```

The `values` object must match the exact published study schema and valid category codes. Import only references whose text and IDs match the imported immutable dataset version. Freeze the evaluation, then inspect aggregate metrics and the confusion-matrix slices available for development/annotation records. Held-out reports intentionally do not reveal record-level slices. Download the methods report and review its scope, sample, label source, and limitations.

For human reliability, use independent annotators and freeze agreement before adjudication. Team-level pairwise agreement requires at least three annotators; it is not a multi-rater reliability coefficient. Evidence-span exact agreement and free-text review have different limitations from categorical accuracy.

The old 150-record policy evaluation and 94-record hostility labels can inform a separate reproducibility exercise only after their exact records, current schemas, and label mappings have been verified. They do not label the random 1,000-record file. Do not create synthetic “gold” labels to report accuracy.

## 8. Use development-only retrieval (optional)

Retrieval examples must come from a frozen source version of complete, submitted development labels. Create and inspect that source, then query it from a distinct development target selection. The app rejects held-out overlap, repeated text, same-record leakage, and same-document segment leakage. Inspect the exact selected examples and rendered context before using them.

Lexical retrieval is deterministic. Semantic and hybrid retrieval require caller-supplied embeddings; the app does not create embeddings or call an embedding provider. Retrieval queries, passages, and labels are stored in the application database. Do not use held-out examples as retrieval context. Run no-retrieval, fixed-example, and retrieved-example conditions on the exact same development targets before drawing a comparison.

## 9. Export and protect research material

Use **Exports** to choose the explicit label source (submitted human labels, raw AI predictions, or human-reviewed AI labels) and which content may enter the archive. All options start included; inspect them individually. Build the archive, download it, and verify the methods report and checksums before use. Export privacy choices affect the generated files, not the source rows in the database.

An export may contain copyrighted source text, metadata, labels, prompts, evidence, and provider provenance. Keep the Hansard archive private. Do not publish or share it until source and processed-text rights, human-annotation rights, provider terms, and institutional requirements are resolved. The repository itself remains private and unlicensed.

Configure export-file retention separately from whole-project retention. Project deletion is permanent for the database and generated files, but it cannot erase separate backups. Back up and restore only using the procedures in `OPERATIONS.md`. A synthetic isolated database/artifact restore drill passed, but you still need to verify your own workspace and define encrypted off-host backup storage before relying on recovery.

## 10. Troubleshooting

| Symptom | What to check |
|---|---|
| Launcher remains on “Starting” | Confirm Docker Desktop is running; inspect `docker compose ps` and the launcher status. Do not create a second admin if an existing account works. |
| Browser does not open | Open `http://127.0.0.1:8000` after `web` reports healthy. Check that the configured local port is free. |
| Login fails | Use the existing workspace admin. Creating another admin is optional and does not reset passwords. |
| AI run cannot start | Check provider key availability, external-provider policy, published study, selected development records, and provider/model compatibility. Do not paste keys into support logs. |
| AI result is invalid or missing | Inspect the job item and request/response status; distinguish invalid structured output, refusal, timeout, rate limit, and ambiguous delivery before retrying. |
| Evaluation has few reference pairs | Confirm reference IDs match the selected dataset version and that each imported value fits the frozen study schema. Missing labels are not negative labels. |
| Import fails or is too large | Check UTF-8, required text, duplicate IDs, preview diagnostics, and the upload limit. Use the private 1,000-record helper rather than the full source export. |
| Export is unavailable after expiry | Check export retention settings and job status. Retention deletes generated files, not the project’s database history. |

## 11. What this guide does not certify

Passing the local synthetic suite demonstrates software behavior under the tested database/provider fixtures. It does not certify source-text redistribution rights, research validity, provider retention, large-corpus performance, production HTTPS, container restart recovery, or recovery of your actual workspace. See `FINAL_BETA_REHEARSAL.md` for the acceptance plan and evidence status.
