# Development guide

[Architecture](ARCHITECTURE.md) · [Contributing](../CONTRIBUTING.md) · [UI](DESIGN.md) · [Models](MODELS.md)

Use a separate clone or worktree with its own environment, database, broker and
media. The checkout of an installed Mac service is live. Keep tests and local
development away from its `.env`, ports, launchd agents and storage.

## Prepare a checkout

The [CI workflow](../.github/workflows/ci.yml) uses Python 3.12 and Node 20.
Install Git LFS, uv, Node and npm. From a new clone run these commands.

```sh
git lfs install --local
git lfs pull
git lfs ls-files -s
uv sync --frozen --extra dev --python 3.12
npm ci
npm run build:css
```

The `dev` extra covers normal Django development and tests. The browser runs
the editor models. For server builds requiring PyTorch, select at most one
of `--extra cpu` and `--extra cuda`. See [pyproject.toml](../pyproject.toml)
and the [separate export environment](MODELS.md#sam-21-provenance-and-export).
Keep the build CSS local. Run `npm run watch:css` in a second terminal while
editing templates and styles.

## Choose a development database

| Environment | Names to set | Defaults or example |
|---|---|---|
| Host `phoresis.settings.dev` | `PHORESIS_DB_HOST`, `PHORESIS_DB_PORT`, `PHORESIS_DB_NAME`, `PHORESIS_DB_USER`, `PHORESIS_DB_PASSWORD` | `127.0.0.1:5432`, database `phoresis_dev` |
| Host development Redis | `PHORESIS_REDIS_HOST`, `PHORESIS_REDIS_PORT` | `127.0.0.1:16379` |
| Tests, CI and containers | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `REDIS_HOST`, `REDIS_PORT` | Set explicitly for your isolated services |

[Host development settings](../src/phoresis/settings/dev.py) deliberately override
generic DB and Redis values. [Test settings](../src/phoresis/settings/test.py) use
eager tasks, a memory cache and faster password hashing. Use a PostgreSQL role with
permission to create the test database. Set `MEDIA_ROOT` to disposable storage.
`manage.py` defaults to dev. Pytest selects test settings via `pyproject.toml` unless
the shell overrides them.

### Windows development stack

With Docker running, the [devstack](../docker/compose.devstack.yml) publishes
PostgreSQL on 15432 and Redis on 16379. Its separate worker and scheduler use
the development services. Source the environment file in each new PowerShell.

```powershell
.\scripts\devstack.ps1 up
.\scripts\devstack.ps1 ps
. .\scripts\dev-env.ps1
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_groups
.\.venv\Scripts\python.exe manage.py seed_ladder_templates
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

The leading dot and space load environment variables into the current shell.
For **tests**, use a fresh shell pointing at the development stack. This avoids
inheriting the dev settings module from `dev-env.ps1`.

```powershell
$env:DJANGO_SETTINGS_MODULE = 'phoresis.settings.test'
$env:DB_HOST = '127.0.0.1'
$env:DB_PORT = '15432'
$env:DB_NAME = 'phoresis'
$env:DB_USER = 'phoresis'
$env:DB_PASSWORD = 'phoresis'
$env:REDIS_HOST = '127.0.0.1'
$env:REDIS_PORT = '16379'
$env:MEDIA_ROOT = Join-Path $PWD '_dev_media\tests'
.\.venv\Scripts\python.exe -m pytest --create-db
```

Stop the development stack with `.\scripts\devstack.ps1 down`. Use the
[production guide](INSTALL.md) only to install a separate production site.

### Native development

Provision a disposable PostgreSQL database and dedicated Redis instance first.
Set the variables above to match their ports and credentials. Run migrations,
seeds and account creation as in the Windows sequence, replacing
`.\.venv\Scripts\python.exe` with `.venv/bin/python`. Start the server on a
free local port. Run a worker in another shell with the same dev variables
for asynchronous operations.

```sh
.venv/bin/python manage.py runserver 127.0.0.1:8085
# Separate terminal, same database, broker and media
PYTHONPATH=src .venv/bin/python -m celery -A phoresis_core.celery_app worker -l info -Q default,heavy
```

## Verification

Run the following from the root with a dedicated test database configured.

```sh
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m pytest --create-db
npm run build:css
for test in src/gel_analyzer/static/gel_analyzer/js/gel-viewer/__tests__/*.test.js
do
    node "$test" || exit 1
done
```

- Use `--reuse-db` for repeats and `--create-db` after schema changes.
  `-x` stops at the first failure. `--cov=src --cov-report=html` writes a coverage report.
- Run the [optional Chrome suite](DESIGN.md#11-browser-checks) explicitly. It lives in
  `tools/`, outside the default `src/` test discovery. The outline test needs real LFS files.
- Follow [AGENTS.md](../AGENTS.md) for template comments, self-hosted assets, guarded
  storage, PowerShell compatibility and service boundaries. Check the rendered result
  in both themes and with long names.
- Adding an app involves settings, URLs, navigation, tests and a package README.
  See [core services](../src/phoresis_core/docs/README.md) for task registration and
  [UI components](../src/phoresis_ui/docs/README.md) for common templates.
