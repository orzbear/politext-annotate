# Reusable Codex prompt

Open Codex in the repository root. Paste the short prompt below to continue. For a specific request, replace the second line with one of the alternatives below. Keep this file unchanged between sessions.

~~~text
Read CODEX_PROMPT.md and follow its working instructions for this task.
Implement the next eligible unchecked item in IMPLEMENTATION_CHECKLIST.md, verify it, record evidence and stop at the end of that item.
~~~

## Alternative task lines

- **Specific change** — Implement [behaviour] in [scope]. Acceptance requires [observable outcome]. Preserve [constraints].
- **Review only** — Review [scope] against [phase or criterion]. Report findings with file references and missing evidence. Make no edits.
- **Verify only** — Run safe checks for [item]. Report results and remaining gaps. Leave code and documentation unchanged.
- **Documentation only** — Update [documents] to reflect [decision]. Check links and consistency. Leave application code and tests unchanged.

## Working instructions for Codex

### 1. Establish the starting point

Read these files in full before editing. Treat the current checkout as the source of evidence for implementation claims.

| File | What to establish |
|---|---|
| [README.md](README.md) | Supported workflow and local setup |
| [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) | Existing behaviour, limitations and handoff |
| [PRODUCT_PLAN.md](PRODUCT_PLAN.md) | Product scope and research safeguards |
| [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) | Current phase, prerequisites, unchecked work, exit criteria and evidence log |

Read relevant sections of [NEXT_STEPS.md](NEXT_STEPS.md) and [ACCEPTANCE_TESTING.md](ACCEPTANCE_TESTING.md). Inspect affected source, tests and [CI configuration](.github/workflows/ci.yml). Check applicable AGENTS.md instructions, Git status, staged and unstaged changes, and relevant untracked files. Preserve existing work.

Before editing, briefly name the files read, the selected item, one concrete constraint found in the repository, the expected outcome and the checks you will use. Continue without waiting for routine confirmation.

### 2. Keep the task bounded

- Follow the user's stated task and mode. For automatic selection, start with the earliest incomplete phase. Check its entry criteria and previous evidence. Address a missing prerequisite first. If an item already appears implemented, verify it before changing anything.
- For implementation, make one coherent change and add regression coverage. Identify effects on stored data, migrations, old study versions, exports and privacy before changing persisted behaviour.
- Keep held-out records out of tuning and retrieval examples. Preserve independent human labels, AI predictions and revision history. Check failure paths as well as successful results.
- Use synthetic fixtures, isolated test storage and mocked providers by default. Keep credentials and private corpus content out of logs and evidence. Obtain explicit authorisation before sending research data externally, incurring provider charges or publishing.

### 3. Verify the result

For code changes, run focused tests first, then the repository checks below from the root in PowerShell. Use the project environment and an isolated test database. Check the test setup before running against any configured database.

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m compileall -q src tests
~~~

Use the matching acceptance workflow for changed behaviour. Check browser interactions for UI changes, PostgreSQL for database behaviour, provider fixtures for API changes, and archive contents and checksums for exports. State exactly which environment ran. SQLite and mocked responses provide limited evidence for deployment and live-provider behaviour.

For documentation changes, verify local links, commands against repository configuration, and consistency across the plan, checklist and handoff. For all edits, inspect the final diff, run `git diff --check`, and inspect new files separately because Git omits untracked files from the diff.

### 4. Record evidence and hand off

For implementation tasks, update the checklist evidence log with date, item, owner, commands or workflow, results, evidence location and limitations. Update the README or development status when behaviour or known gaps change. Respect read-only requests.

Check off only verified criteria. If a check fails, investigate and fix in-scope causes, then rerun it. Leave unresolved items open and distinguish failed, blocked and unrun checks. Advance only when every exit criterion has evidence.

Finish with the outcome, changed files, checks and actual results, remaining limitations, and the next eligible item. State whether the phase gate passed or remains open.
