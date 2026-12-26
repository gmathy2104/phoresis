# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Read this first

[`AGENTS.md`](AGENTS.md) holds the **non-negotiable project policies** — no CDNs, Django comment syntax, Git LFS for ML models, Caddy/proxy headers, container init order, PowerShell 5.1 compatibility, media-volume safety, etc. Re-read it before any non-trivial change. The rules in there are scarred-by-incidents lessons; do not relitigate them.

A second, independent deployment exists for Apple Silicon Macs: native processes under launchd, no Docker (`scripts/mac/phoresis.sh`, [`docs/INSTALL-MAC.md`](docs/INSTALL-MAC.md), AGENTS.md §12), with media on two disks (`phoresis_core/media_tiers.py`).

Per-app deep-dives live under `src/<app>/docs/README.md` and architectural detail under `docs/ARCHITECTURE.md`.

## Project shape

Phoresis serves multiple accounts from a native Apple Silicon Mac or a Windows Docker installation.
Django, PostgreSQL, Redis and Celery run on the server. Lane, band and SAM 2.1 model inference runs
in the editor's browser. See [model responsibilities](docs/MODELS.md).

Apps and dependency direction (strict, one-way):

```
phoresis_ui  (leaf design system)  ← imports nothing from feature apps
phoresis_core (loguru, Celery, ErrorLog, robust_task, nav registry)
guided_tours → phoresis_core            (page tours; the page chromes call its {% gt_launcher %} tag)
accounts     → phoresis_core
gel_analyzer → phoresis_core, phoresis_ui, accounts   (the only feature app)
dashboard    → phoresis_core, phoresis_ui, gel_analyzer
```

Nothing imports from `dashboard`. `guided_tours` (ported from ds-hub-django, see its README) is reached only through its template tag, from `phoresis_ui`'s top bar and `gel_analyzer`'s workbench headers; a page gets a tour from `<app>/tours/<tour_id>.json` plus `data-tour` attributes. `gel_analyzer` is theoretically extractable.

Source layout uses a **`src/` layout** with packages flat under it (`src/phoresis/`, `src/gel_analyzer/`, …). `pythonpath = ["src"]` is set in `pyproject.toml` so tests resolve them; the Django project module is `phoresis` (settings at `phoresis.settings.{base,dev,prod,test}`).

## Common commands

Follow [development setup](docs/DEVELOPMENT.md). Host `settings.dev` uses `PHORESIS_DB_*`
and `PHORESIS_REDIS_*`. The test settings read `DB_*` and `REDIS_*`. Use isolated resources.

| Task | Command |
|---|---|
| Install Python deps | `uv sync --extra dev` |
| Install Node deps | `npm ci` |
| CSS rebuild (watch) | `npm run watch:css` |
| CSS one-shot build | `npm run build:css` (output: `src/phoresis_ui/static/phoresis_ui/css/output.css`) |
| Dev server | `… manage.py runserver` |
| Celery worker | `… python -m celery -A phoresis_core.celery_app worker --loglevel=info -Q default,heavy` |
| Migrations | `… manage.py migrate` / `makemigrations <app>` |
| Seed groups + ladders | `… manage.py seed_groups && … manage.py seed_ladder_templates` |
| Lint + format | `uv run ruff check .` and `uv run ruff format .` |
| Complexity audit (Python + JS) | `uv run lizard src -l python -l javascript -x '*/vendor/*' -x '*.min.js' -x '*/migrations/*' -x '*/tests/*' -x '*/__tests__/*' -C 15 -w` (lists the functions over 15; a report, not a gate) |
| Pre-commit (full) | `uv run pre-commit run --all-files` |
| Full test suite | `… python -m pytest -v` |
| Single app | `… python -m pytest src/gel_analyzer/ -v` |
| Single test | `… python -m pytest src/gel_analyzer/tests/test_x.py::TestY::test_z -v` |
| Speed-up (re-use DB) | add `--reuse-db`; use `--create-db` once after a new migration |
| Coverage | `… python -m pytest --cov=src --cov-report=html` |
| Playwright (opt-in) | [Browser checks](docs/DESIGN.md#11-browser-checks) |
| Production-like stack | `pwsh scripts/phoresis.ps1 <up|down|logs|…>` (always passes `--env-file <root>/.env -f docker/docker-compose.yml`) |

Pytest defaults (`pyproject.toml`): `DJANGO_SETTINGS_MODULE=phoresis.settings.test`, `pythonpath=["src"]`, `-m "not e2e"`. There are 4 intentional **xfails** documenting upstream scipy 1.14 + a `BandDetectionParams` quirk — do not "fix" them without coordination (see commit `2b4d527`).

## Async / Celery

Wrap every Celery task with `@robust_task(...)` from `phoresis_core.celery_utils` — it adds structured loguru logging, writes failures to `ErrorLog`, and emits a `PHOR-` reference id surfaced to the user on the 500 page. Tasks that flip a model status to `RUNNING` must register in `STALE_TASK_REGISTRY` (same module) so the periodic janitor can reset stuck rows. Heavy work (band detection) goes on the `heavy` queue so it never blocks the `default` queue.

Long-running endpoints follow the **enqueue + poll** pattern: HTTP 202 + `task_id` returned synchronously; browser polls `/api/tasks/<task_id>/status/` every 1s; tasks publish progress via `update_state(state="PROGRESS", meta={"percent": …})`.

## Settings & path conventions

- Anything pointing at a writable filesystem path (`STATIC_ROOT`, `MEDIA_ROOT`, log dirs, ML model dirs) **must** be `os.environ`-overridable with a sensible local-dev fallback. Hard-coding `BASE_DIR / "X"` breaks the moment the container runs read-only — see AGENTS.md §5.
- ML model paths anchor on `SRC_DIR` (`= BASE_DIR / "src"`), **not** `BASE_DIR`, because source is `COPY`d to `/app/src/...` in the image.
- `accounts.backends.EmailOrUsernameModelBackend` accepts both username and email (case-insensitive on email). The installer always asks for an email; users naturally try logging in with it.

## Release flow

See [release verification and deployment](docs/DEPLOYMENT.md#publishing-a-release). Only CPU images are published.

Direct pushes to `main` were authorised for the v1.0.x bug-hunt cycle. From v1.1.x onward, prefer PRs unless the user explicitly says otherwise.

## Reminders that keep biting

- `{# … #}` is **single-line only** in Django templates. Multi-line means `{% comment %} … {% endcomment %}`. Run `grep -rn '{#[^#]*$' src/` before committing template changes (AGENTS.md §2 — shipped 3× already).
- Never reference a CDN. Vendor everything under `src/<app>/static/<app>/{js,css}/vendor/` and reference via `{% static %}`. For dynamic ES `import()`, expose the URL through `window.PHORESIS_URLS.<key>` in `base.html` so WhiteNoise's manifest hash applies (AGENTS.md §1).
- Wrap every `localStorage` / `sessionStorage` access in `try/catch` — Edge Tracking Prevention / Safari Lockdown / Firefox Strict throw `SecurityError` and an unguarded throw inside `alpine:init` kills every `$store.*` on the page (AGENTS.md §3). Reference helpers: `safeLocalGet` / `safeLocalSet` in `src/phoresis_ui/static/phoresis_ui/js/alpine-init.js`.
- Media lives in the **external named volume** `phoresis_phoresis_media`, not a host bind-mount. `docker compose down -v` cannot wipe it; the only supported wipe path is `scripts/wipe-media.ps1` (auto-backs up + 3 confirmations). Don't change the `external: true` declaration (AGENTS.md §9).
- Git LFS supplies the five ONNX files and WASM runtime. See [model checks](docs/MODELS.md).
- Media is read and written through the storage (`field.open()`, `storage.size()`), never through a `MEDIA_ROOT` path: on the Mac install an archived original lives on an external disk (AGENTS.md §12).
- `/welcome/` is the one page open without signing in (an anonymous `/` lands there). It draws a computed gel only (`dashboard/welcome.py`); counts and links into the pages are for a signed-in account.
- The API authenticates by the browser session only, and `TwoFactorMiddleware` + django-axes guard sign-in: no Basic/token auth, no per-address lockout (AGENTS.md §13).
- PowerShell scripts must run on **Windows PowerShell 5.1** (no em-dashes/smart quotes in source, no `-SkipCertificateCheck`, use `curl.exe -k` and `-o NUL`). See AGENTS.md §10.
