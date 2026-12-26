# Phoresis architecture

[Home](../README.md) · [Client models](MODELS.md) · [Deployment](DEPLOYMENT.md) · [Developer setup](DEVELOPMENT.md)

One site serves multiple accounts. Each browser connects to the same application,
database and media store. The host can be an Apple Silicon Mac running native
services or a Windows machine running Docker Desktop and native PostgreSQL.

## Runtime

```mermaid
flowchart TD
    Client["Browser · SVG editor and ONNX workers"] -->|HTTPS| Caddy
    Caddy -->|Static assets| Files["Collected CSS, JS, WASM and ONNX"]
    Caddy -->|Session check for media| Auth["Django /api/auth/media/"]
    Caddy -->|Authorized reads| Media[(Media)]
    Caddy -->|Pages and APIs| Web["Django and Gunicorn"]
    Web --> DB[(PostgreSQL)]
    Web --> Media
    Web --> Redis[(Redis)]
    Beat["Celery beat"] --> Redis
    Redis --> Worker["Celery worker"]
    Worker --> DB
    Worker --> Media
```

| Component | [Mac](INSTALL-MAC.md) | [Windows](INSTALL.md) |
|---|---|---|
| Supervision | Per-user launchd agents | [Compose services](../docker/docker-compose.yml) with restart policies |
| HTTPS | Shared Caddy when joined to the local socle, otherwise a dedicated instance | [Caddy container](../docker/Caddyfile) on 80 and 443 |
| Web, worker and beat | Native processes in the project environment | `web`, `worker` and `scheduler` share one application image |
| Database | Own role and database on the local PostgreSQL server | Native PostgreSQL reached via `host.docker.internal` |
| Broker and cache | Dedicated password-protected Redis on a selected local port | Internal Redis service and named data volume |
| Media | Fast local disk, optional archive with Django fallback | External Docker volume `phoresis_phoresis_media` shared by web, worker and read-only Caddy |
| Updates | [Mac script](../scripts/mac/phoresis.sh) and optional nightly policy | Published CPU image or local CUDA build, [update procedures](DEPLOYMENT.md) |

Keep PostgreSQL and media together in the recovery plan. The database references
stored files. Use Django's storage interface for reads so an archived file can be
located on either disk. On Windows the static volume is regenerated during deployment.
The Caddy volumes contain the local authority and configuration. Preserving these
avoids disrupting clients that already trust the site.

## Request paths

- `/` sends anonymous visitors to `/welcome/`. The welcome illustration is generated.
  The home dashboard, images and analyses require a session.
- [Accounts](../src/accounts/docs/README.md) supports email or username, failed
  sign-in limits and second-factor verification. The REST API uses the browser
  session. The reverse proxy asks Django to authorize access before serving media.
- The [root routes](../src/phoresis/urls.py) mount [analyzer routes](../src/gel_analyzer/urls.py)
  and the [REST router](../src/gel_analyzer/api/urls.py). The versioned API is under
  `/api/v1/`. Signed-in users can inspect `/api/schema/`, `/api/docs/` and `/api/redoc/`.
  Editor-specific JSON endpoints also exist outside the versioned router.
- `/healthz/live/` is the process probe. Use [the complete checks](DEPLOYMENT.md#health-and-logs)
  for database, queue, archive, templates and CSS.

## Where an edit goes

1. An upload creates image metadata in PostgreSQL and files in storage. Separate
   analysis records refer to the image. Edits use the coordinate system of the
   displayed image. The authenticated image proxy provides same-origin pixel access.
2. Django renders the editor. Its JavaScript loads local models on demand, runs
   them in browser workers and shows results for review. Each worker checks for
   a hardware WebGPU adapter on the client and can retry a failed run on the CPU. The [model guide](MODELS.md)
   distinguishes local inference from server-side checks. An accepted outline follows
   the same band edit route as a manual change.
3. Django checks editability and persists the change. Reloading reads saved geometry
   from the server. An open preview is temporary.
4. Dedicated server operations, including classical detection and densitometry jobs,
   can be queued in Redis. Workers consume `default` and `heavy`. For async detection
   the browser requests task status at `/api/tasks/<task_id>/status/`. See the
   [task definitions](../src/gel_analyzer/tasks.py).

## Code map

| Package | Responsibility |
|---|---|
| [phoresis](../src/phoresis/settings/base.py) | Settings, middleware, storage configuration and URL composition |
| [phoresis_core](../src/phoresis_core/docs/README.md) | Health, logging, Celery, navigation, error grouping and media tiers |
| [accounts](../src/accounts/docs/README.md) | Profiles, sign-in, two-factor policy and user administration |
| [dashboard](../src/dashboard/docs/README.md) | Welcome, home and superuser error review |
| [gel_analyzer](../src/gel_analyzer/docs/README.md) | Images, annotations, analyses, comparison, reports, APIs and tasks |
| [phoresis_ui](../src/phoresis_ui/docs/README.md) | Shared templates, design tokens, icons, HTMX and Alpine stores |
| [guided_tours](../src/guided_tours/README.md) | Versioned walkthroughs and per-user progress |

## Static assets and startup

The [Tailwind build](DESIGN.md#2-tokens) generates `output.css`. Vendored dependencies
and models are served by the site. Production uses a static manifest. Each template
uses Django static URLs for its assets, including the URLs passed to dynamic workers.
Workers locate the local ONNX runtime relative to their own URL.

The [Docker entrypoint](../docker/entrypoint.sh) runs migrations, then the web process
collects static files with `input.css` and `tokens.css` excluded, seeds groups and
ladder templates, creates missing initial accounts, and starts Gunicorn. Worker and
scheduler skip collection and seeds. On Mac the installer performs the preparation
during install, restart and update. A launchd process relaunch does not migrate.
