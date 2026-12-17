# Deployment and operations

This runbook describes the supported private deployment shape: Docker Compose, PostgreSQL 16, one web service, and one background worker. It does not certify the application for public or regulated-data deployment. Complete the pilot, institutional review, security review, and restore drill before inviting external researchers.

## Initial setup

Use a trusted host with Docker Engine and the Compose plugin. Keep the host firewall closed to the database port. The Compose web port binds to `127.0.0.1` by default, so users reach it through a local tunnel or a separately configured HTTPS reverse proxy.

In PowerShell from the repository root:

```powershell
Copy-Item .env.example .env
```

Edit `.env` with unique, randomly generated values for `POSTGRES_PASSWORD` and `PTA_SECRET` (at least 32 characters for the application secret). Leave provider keys empty until a manager explicitly starts a provider job. Keep `.env`, database and artifact volumes, and backups private; never print resolved secrets into logs or issue reports.

Initialize the database and create the first administrator before starting the application:

```powershell
docker compose --profile setup run --rm init
docker compose run --rm web pta create-user owner --admin
docker compose up -d web worker
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
```

The health endpoint confirms that the database is reachable and initialized. It does not establish that the worker is running; inspect `docker compose ps` and `docker compose logs worker` separately. Apply schema upgrades explicitly with the `init` service after backing up and before starting the updated web/worker image. The application does not migrate the database automatically.

## HTTPS and access controls

- Do not publish port 5432 or expose the app directly to an untrusted network. Keep the published web port bound to loopback and put a maintained TLS reverse proxy in front of it.
- Set `PTA_COOKIE_SECURE=true` when the browser reaches the app through HTTPS. Set `PTA_ALLOWED_HOSTS` to the exact public host names; do not use a wildcard.
- Configure the proxy to pass the original host and HTTPS scheme, enforce request/body limits consistent with the upload limits, and restrict administrative access. Do not enable proxy trust for untrusted clients.
- Use individual accounts, grant manager roles only where required, remove access promptly, and use long unique passwords. The app has no built-in MFA or SSO in this release.
- Restrict Docker access: membership in the Docker group can effectively grant host-level control. Store `.env` and backup files with owner-only access.
- Provider opt-out and literal message redaction are not a substitute for a data-sharing review. Schema keys and choice labels are still sent; inspect prompts and provider terms before starting a job.
- A manager may explicitly apply the configured literal redaction terms to existing project metadata, prompts, provider history, and retrieval events. This rewrites historical content, removes generated files, and invalidates unstarted jobs. It does not alter independent database or artifact backups; restore those copies only under a separately reviewed deletion/redaction procedure. Historical hashes and frozen reports may no longer describe rewritten values.
- Treat exports, provider attempts, database backups, and artifact backups as sensitive research data. Export-artifact retention expires export directories only; whole-project retention can erase application-held database rows and job files, but neither policy expires separate backups.

## Routine checks and updates

```powershell
docker compose ps
docker compose logs --since 1h web worker db
Invoke-RestMethod http://127.0.0.1:8000/health
```

Keep PostgreSQL and the application image patched. Review release notes and migration code before upgrading. Take and verify a backup before running `docker compose --profile setup run --rm init`. Keep the previous image available until the upgraded service and acceptance workflow have been checked. Schema downgrades are not provided; recovery from a failed migration means restoring the pre-upgrade database and matching artifact backup.

The worker checks export-file and whole-project retention every five minutes. A stopped worker delays physical deletion; expired project access/downloads are denied by the web app meanwhile. Whole-project expiry pauses new work and waits for in-flight items before erasing project rows and files. Monitor worker/database logs, disk space, failed jobs, and failed backups. Logs should not be supplemented with source text, API keys, or provider response bodies.

## Backup

Back up the database and `/data` artifact volume together. Stop web and worker services first so an export cannot be changing while its files are copied; leave PostgreSQL running. Run from a POSIX shell (for example WSL or Git Bash) in the repository root:

```sh
mkdir -p backups
docker compose stop web worker
docker compose exec -T db pg_dump -U pta -d pta -Fc -f /tmp/pta.dump
docker compose cp db:/tmp/pta.dump ./backups/pta.dump
docker compose exec -T db rm -f /tmp/pta.dump
docker compose cp web:/data ./backups/artifacts
docker compose start web worker
```

Restrict backup access and copy backups to encrypted, access-controlled storage separate from the deployment host. Define backup frequency and retention from the institution's recovery objectives and data policy. The application does not manage or expire backups. Keep a checksum and backup timestamp with each backup set.

## Restore drill

Use a clean, isolated deployment and a known backup pair. Do not restore over a live research database without an approved outage and recovery plan. Start PostgreSQL and create the web container without starting application services, then restore both components:

```sh
docker compose up -d db
docker compose create web worker
docker compose cp ./backups/pta.dump db:/tmp/pta.dump
docker compose exec -T db pg_restore --clean --if-exists --no-owner --no-acl -U pta -d pta /tmp/pta.dump
docker compose exec -T db rm -f /tmp/pta.dump
docker compose cp ./backups/artifacts/. web:/data/
docker compose up -d web worker
docker compose ps
docker compose logs --since 10m web worker db
```

Confirm health, login, expected projects and latest completed exports, and download/check a known research package. Verify its ZIP manifest checksums. Confirm that worker queues and artifact paths match the restored database. Record restore duration and any missing files. A disposable synthetic PostgreSQL 16 and artifact-volume restore drill passed on 2026-12-17; this verifies the mechanics only. It does not verify restoration of the user's real deployment or encrypted off-host backups.

## Incident and recovery notes

- If the app is unavailable, inspect service health and logs without dumping environment variables or database rows containing corpus text.
- If a migration fails, stop web and worker, preserve logs, and restore the pre-migration database/artifacts pair into an isolated environment before deciding on recovery.
- If a provider request may have reached the provider before failure, inspect the attempt and follow the app's explicit ambiguous-retry workflow; a retry may incur another charge.
- If a credential is suspected exposed, revoke/replace it at the provider and update the private deployment secret store. Do not put the credential in issue reports or this repository.
- Report suspected data exposure through the institution's security/privacy process; preserve relevant logs and limit further access.

## Verification status

The repository CI builds the image, validates Compose, runs tests with PostgreSQL 16 and Chromium, and runs Ruff and compilation. Local evidence includes the full synthetic workflow against disposable PostgreSQL 16, a v9-to-v10 migration check, and a synthetic database/artifact restore drill. This checkout has not established a production HTTPS deployment, container restart recovery, encrypted off-host backups, or a restore of the user's real workspace. Those remain deployment acceptance tasks in [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md).
