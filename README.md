# Phoresis

Phoresis is a self-hosted web application for viewing, annotating and comparing gel images.
A single server can serve several people, each with a Phoresis account. The editor,
dashboards, guided tours and reports are available through a browser.

**Joining a server that already runs on a Mac mini?** Open the HTTPS address supplied by
the administrator, typically `https://phoresis.local/` on the local network. Sign in with
your email or username and complete the second factor if requested. No Python, Docker,
Git LFS or NVIDIA card is required on the PC or Mac you use to connect.

## What's new in 1.6.0

[Compare 1.5.0 and 1.6.0](docs/releases/1.6.0.md) for a side-by-side summary,
screenshots of the three workbenches and upgrade notes for existing installations.

- **Annotation** moves the desktop tools to the left. Band previews use outlines.
  The editor can run Meta SAM 2.1 on a saved band in the browser.
- **Densitometry and comparison** show more rows and lanes on larger displays.
  Expand a panel and choose **Alongside** to keep a second view in sync. In
  comparison, **Pin trace** keeps a profile visible while you select another lane.
- All three workbenches offer right-click actions. The lane, band and outline
  tools report their execution time and whether they used WebGPU or the CPU.

## Where the work happens

| On the server | In the browser on each computer |
|---|---|
| Django checks access, stores uploads and edits, serves model files, builds reports and queues background work. | The editor downloads ONNX models as needed and runs them locally. |
| PostgreSQL holds accounts, analyses and annotations. Media storage holds the files. | Lane detection, band detection and SAM 2.1 outline previews try WebGPU and fall back to the CPU. Each result shows the device and elapsed time. |

[Model downloads and hardware](docs/MODELS.md) explains the first download, cache,
offline limits and how to verify the active backend. A browser cache is disposable.
Keep the server reachable while working.

## Install a server

Choose **one** installation per site. Installing on a second machine creates an independent
site with its own accounts and data.

| Host | First steps from a clone | Operating guide |
|---|---|---|
| Apple Silicon Mac, including Mac mini | `make mac-help`, `make mac-doctor` and `make mac-preview` are read-only. Run `make mac-install` when ready. | [Native services and backups](docs/INSTALL-MAC.md) |
| Windows 10 or 11 | Open an administrator PowerShell and run `.\scripts\install.ps1 -Variant cpu` for the prebuilt image. | [Docker Desktop and native PostgreSQL](docs/INSTALL.md) |

Verify the welcome and sign-in pages, then check `/healthz/` for `overall: ok`.
An HTTP 200 on its own can also mean a background worker is missing.
Before an update, read the [deployment and recovery guide](docs/DEPLOYMENT.md).

## Find your way around

- The dashboard links to images, analyses, comparison views and guided tours.
- In the editor you can review lane and band proposals, edit annotations and preview a
  contour from **Refine outline with SAM 2.1** in a band’s context menu.
- Analysis pages cover calibration, densitometry and quantification. Comparison pages
  and reports present saved results. The interface supports light and dark themes.
- Superusers manage accounts under **Users** and review grouped errors at `/errors/`.

## Technical reference

- [Architecture](docs/ARCHITECTURE.md) · [Models and provenance](docs/MODELS.md) · [Deployment](docs/DEPLOYMENT.md)
- [Development](docs/DEVELOPMENT.md) · [Design system and browser tests](docs/DESIGN.md) · [Contributing](CONTRIBUTING.md)
- [Accounts](src/accounts/docs/README.md) · [Dashboard](src/dashboard/docs/README.md) · [Tours](src/guided_tours/README.md)
- [Analyzer](src/gel_analyzer/docs/README.md) · [Editor](src/gel_analyzer/static/gel_analyzer/js/gel-viewer/README.md) · [UI](src/phoresis_ui/docs/README.md) · [Core services](src/phoresis_core/docs/README.md)
- [Release notes](CHANGELOG.md) · [Package version](pyproject.toml) · [License](LICENSE)

The design proposals in `docs/specs/` and implementation plans in `docs/superpowers/`
record earlier decisions. Use the linked guides for current procedures.

Phoresis originated in `ds-hub-django`. It uses Django, Caddy, Tailwind, HTMX, Alpine,
Lucide, Bootstrap Icons and ONNX Runtime Web. The [SAM 2.1 exports](docs/MODELS.md)
derive from [Meta's SAM 2](https://github.com/facebookresearch/sam2) under its
[own license](src/gel_analyzer/static/gel_analyzer/ml/sam2/LICENSE.txt).
