# Deployment and recovery

[Home](../README.md) · [Mac installation](INSTALL-MAC.md) · [Windows installation](INSTALL.md) · [Architecture](ARCHITECTURE.md)

## Which version is running?

A commit on `main`, a GitHub release, a published container and a running installation
can all have different revisions. Check the one you intend to change.

| Target | Check |
|---|---|
| Source | `git status --short --branch` and `git log -1 --oneline` |
| Mac service | `make mac-status` compares the checkout with the installed revision recorded in `run/deployed-rev`. |
| Windows site | `.\scripts\phoresis.ps1 images` shows the running image IDs. Inspect the variant and any explicit image pin in the local configuration. |
| Release | Check the [release notes](../CHANGELOG.md), GitHub tag, [workflow runs](https://github.com/gmathy2104/phoresis/actions/workflows/release.yml) and registry tag. |

Upgrading from 1.5.0? Check the [1.6.0 compatibility notes](releases/1.6.0.md#upgrade-notes)
before updating, especially if another application uses the old editor API.

## Update the Mac

Wait for ongoing jobs to finish and check the last successful backup. Run from the
installed main checkout, with a clean tracked tree and the archive disk connected if used.

```sh
make mac-status
scripts/mac/phoresis.sh update
make mac-status
```

The [script](../scripts/mac/phoresis.sh) pulls the current branch with `--ff-only`,
compares it with the installed revision, checks LFS, attempts a backup, builds the
environment and CSS, stops services, prepares Django and starts services again.
A backup warning can allow the update to continue. Confirm there is a usable snapshot
before an important change. Check the welcome and sign-in pages as well as health
after every build. Pulling files alone can leave templates ahead of the asset manifest.

`update --release` checks out the latest version tag, leaving a detached HEAD.
Return to a tracking branch deliberately before resuming branch updates.
The nightly job can follow `release` or `branch` via `PHORESIS_AUTO_UPDATE`. The
default is `off`. See the [Mac guide](INSTALL-MAC.md#backups) for retention, storage
verification, disk permissions and the separate backup of archived originals.

## Update Windows

First review the host clone, snapshot the database and media and preserve `.env`.
Confirm the intended CPU tag exists, or for CUDA update the **source checkout** to
the intended revision before building. Run the scripts individually and inspect
the result of each step.

```powershell
.\scripts\backup.ps1
.\scripts\update.ps1
.\scripts\phoresis.ps1 images
.\scripts\phoresis.ps1 ps
curl.exe -fsS https://phoresis/healthz/
```

[update.ps1](../scripts/update.ps1) reads `PHORESIS_IMAGE_VARIANT`. It pulls images for
CPU or rebuilds CUDA from the current checkout. It runs Compose up and checks liveness.
A normal update removes `PHORESIS_APP_IMAGE` and previous pin variables from `.env`.
Record custom image settings first. The script does not pull Git changes.

[Watchtower](../docker/docker-compose.yml) runs at 03:00 in the configured time zone
(default `Europe/Brussels`). Only web, worker and scheduler carry the opt-in label.
Check `.\scripts\phoresis.ps1 logs --tail 80 watchtower` to confirm successful updates.
Registry access from the host alone does not demonstrate access from Watchtower.
Plan a manual rebuild for CUDA. Keep backups ahead of scheduled updates.

## Rollback

A previous application image cannot undo a database migration. Review schema
compatibility and have a tested recovery point before changing versions.

- On Windows CPU, `.\scripts\update.ps1 -Rollback vX.Y.Z` accepts a numeric release
  such as `v1.2.3` **if the matching CPU tag exists**. It sets `PHORESIS_APP_IMAGE`
  to that version. This stops following `latest-cpu`. The Compose labels still
  allow Watchtower to monitor the pinned tag. A normal update clears the pin.
- For CUDA, a pin changes the image name while the build still uses the local source.
  Verify the checkout and LFS files for the intended version before rebuilding.
- On the Mac, identify a compatible known-good revision, preserve current data and
  use the installation script to rebuild and prepare that revision. Verify the
  installed commit and pages again. Review automatic updates before leaving a pin.

## Backup and recovery

### Windows

[backup.ps1](../scripts/backup.ps1) uses host `pg_dump` and `gzip` plus an Alpine
container to archive the external volume. Check those tools and Docker first.
Run it during a quiet period. The default destination is
`%USERPROFILE%\Phoresis-Backups\YYYY-MM-DD_HHmmss` with 30 days of retention.
Use `-OutDir` and `-RetentionDays` to change them. Keep another copy off the host.

- Require `db.sql.gz`, `media.tar.gz` and `meta.json`. A media failure can leave a
  database-only snapshot. Verify both archives, including `gzip -t` on the database
  and `tar -tzf` on the media, and rehearse a restore on an isolated host. A file's
  existence alone is insufficient, especially with binary output redirected by PowerShell.
- Back up `.env` separately in a protected location. The snapshot contains metadata
  about the image variant and pin, and excludes the secret file.
- In Windows Task Scheduler, use the account with Docker and database access.
  Run `powershell.exe` with `-NoProfile -File "C:\path\to\phoresis\scripts\backup.ps1"`.
  Replace the path, set a daily trigger before the update window, test it once and
  inspect the resulting archives. Check that the account can run Docker at that time.

**Restoring overwrites data.** [restore.ps1](../scripts/restore.ps1) lets you select a
snapshot, can stop the stack before confirmation, and asks for `RESTORE` before
recreating the database. It replaces the media contents when the archive exists and
starts the stack again. Check Postgres administrator access and the target database,
volume and credentials beforehand. Inspect the result of each stage. A database
restore can succeed while the media restore fails. Verify accounts, a known file,
image access and worker health before reopening the site. GPU operators should also
verify the GPU overlay after recovery.

### Mac

`scripts/mac/phoresis.sh backup` creates a dated PostgreSQL dump. The optional
media mirror tracks the current files on the fast disk when the destination is on
a different disk. Deleted files can disappear from that mirror. Keep a separate
backup of the archive disk, the configuration and any history you need.
Review [storage and backups](INSTALL-MAC.md#backups) before using `restore DIR`.

## Health and logs

| Request | Interpretation |
|---|---|
| `GET /healthz/live/` | Django can respond. The Docker web healthcheck and Caddy probe use this inexpensive endpoint. |
| `GET /healthz/` | Read `overall` and `subsystems`. Database or Redis failure gives 503. Missing workers alone give 200 with `degraded`. The optional archive status is informational. |
| `GET /healthz/celery/` | 200 when a worker replies, 503 otherwise. |
| `GET /welcome/` and `/accounts/login/` | Exercise the templates and static manifest. Check CSS and scripts in the browser as well. |

See [healthz.py](../src/phoresis_core/healthz.py). Use `make mac-logs` on the Mac
or `.\scripts\phoresis.ps1 logs --tail 100 web worker caddy` on Windows.
Superusers can correlate the error reference with grouped events at `/errors/`.
Keep secrets, cookies, filenames and personal information out of public reports.

## Troubleshooting

| Symptom | First checks |
|---|---|
| HTTPS warning or connection refused | Check hostname resolution, the listener on 443 and the trusted local Caddy authority. On Mac use the URL and port shown by `make mac-status`. |
| 502 or 503 | Check web logs, the three probes above and the PostgreSQL host and port. Windows containers reach the host through `host.docker.internal`. |
| 403 after sign-in | Compare the HTTPS origin, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` and proxy headers. Keep the session and media checks in place. |
| Missing media | Check sign-in, the external Windows volume or the Mac archive status and permissions. Avoid recreating storage during diagnosis. |
| Unstyled page or missing model | Check the [asset inventory](MODELS.md), manifest and running revision. Confirm static files and templates were built together. |
| Pending jobs | Inspect the worker and its Redis connection. The worker must consume `default,heavy` on the same broker as Django. |

## Publishing a release

The [release workflow](../.github/workflows/release.yml) runs release-please on
pushes to `main`. Its release PR updates the changelog and version. Before merging,
compare the notes with changes since the previous tag. Run `uv lock --check` in
the release checkout. If the project version differs, run `uv lock`, review the
diff and include the corrected lockfile in the release PR. Both the Mac installer
and the container build use `uv sync --frozen`.

Check the tag and release after merging that PR. The image job runs on a version tag push or manual
dispatch. Check it actually ran. For a manual rebuild select the matching tag as
the workflow reference as well as specifying the version input. The workflow
checks out the selected reference and uses the input for the image name.
A rebuild also publishes `latest-cpu`.

The published image is `ghcr.io/gmathy2104/phoresis-app` with tags `vX.Y.Z-cpu`
and `latest-cpu`. Web, worker and scheduler share it. The tag workflow also has
a job for attaching an SBOM. CUDA builds remain local.
