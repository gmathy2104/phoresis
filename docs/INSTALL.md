# Windows server installation

[Home](../README.md) · [Mac installation](INSTALL-MAC.md) · [Maintenance](DEPLOYMENT.md)

**Already have a Phoresis server?** Open its address in your browser and sign in.
The following steps create an independent Windows site at `https://phoresis/`.
Each site has its own accounts, database and media.

## Prepare the host

- Use Windows 10 or 11, administrator PowerShell, Git, Git LFS and a working Docker
  Desktop installation with Linux containers. The [installer](../scripts/install.ps1)
  can use `winget` to install missing tools. Allow time for WSL2 setup and a sign-out
  or restart if requested.
- PostgreSQL runs directly on Windows. The installer targets PostgreSQL 17 when it
  needs to install the server. Have the administrator password for the correct
  PostgreSQL instance ready. If several versions are installed, check the selected
  `psql` and server port first.
- Reserve ports 80 and 443 for Caddy. Allow space for Docker images, the Docker
  data disk, PostgreSQL and separate backups. The installer's free-space check on
  the user profile drive does not measure free space inside Docker.
- First setup needs access to GitHub, Git LFS, installer downloads and container
  registries. If a private package requires access, authenticate Git and Docker
  separately using the account authorized by the site owner. Test Docker access with
  `docker pull ghcr.io/gmathy2104/phoresis-app:latest-cpu`. Never commit credentials.

## Clone and check files

```powershell
git clone https://github.com/gmathy2104/phoresis.git
Set-Location phoresis
git lfs install --local
git lfs pull
git lfs ls-files -s
```

If Git LFS is missing, install it first or let `install.ps1` repair the clone when
it detects incomplete assets. Expect four ONNX models and the WASM runtime.
[Models and hardware](MODELS.md) lists the expected sizes and download behavior.

## Choose a server build

For the prebuilt CPU image, run the following from the repository root in an
administrator PowerShell window.

```powershell
.\scripts\install.ps1 -Variant cpu
```

| Option | Effect on the host |
|---|---|
| `-Variant cpu` | Pulls the published CPU image. Recommended for serving browser clients. |
| No `-Variant` | Auto mode checks `nvidia-smi`. A reported minimum compute capability of 7.5 or greater selects CUDA. Missing or unsuccessful detection falls back to CPU. |
| `-Variant cuda` | Builds locally from this checkout. Requires working NVIDIA GPU access from Docker. The [GPU overlay](../docker/compose.gpu.yml) requests one device for web and worker. |
| `-DBPort 5433` | Example for a PostgreSQL server listening on 5433. Default is 5432. |
| `-SkipBrowserOpen` | Leaves the browser closed after installation. |

Server CUDA is optional. None of these options chooses the browser's WebGPU device.
A fresh `.env` records the chosen variant. On a rerun the installer keeps the existing
file, so check that `PHORESIS_IMAGE_VARIANT` and the requested build agree.

## What changes

1. The installer checks Windows, elevation, LFS, Docker Desktop and PostgreSQL. If it
   installs Docker or PostgreSQL and asks you to return, open a fresh administrator
   shell in the clone, make sure Docker is running and repeat the same command.
2. It provisions the PostgreSQL role and database, configures the local `phoresis`
   name and creates the external Docker volume `phoresis_phoresis_media`. The volume
   holds uploaded images and generated media.
3. It creates `.env` on first setup. Supply the administrator email and password.
   The second, non-admin account is optional. Protect this file separately as it
   contains database, application and initial account secrets.
4. Compose starts Redis, web, worker, scheduler, Caddy and Watchtower. The web
   [entrypoint](../docker/entrypoint.sh) migrates, collects static files, seeds groups
   and ladder templates, then creates any missing initial accounts.
5. The installer checks liveness, attempts to trust the local Caddy authority and
   creates a desktop shortcut. Review warnings before continuing.

## Verify the installation

```powershell
.\scripts\phoresis.ps1 ps
.\scripts\phoresis.ps1 images
curl.exe -fsS https://phoresis/healthz/
docker volume inspect phoresis_phoresis_media
```

Look for `overall` equal to `ok`. Open `https://phoresis/welcome/`, sign in with email
or username and check that the dashboard is styled. The Windows default for
`PHORESIS_REQUIRE_2FA` is `off`. See the [accounts guide](../src/accounts/docs/README.md)
for enrollment and site policy. Existing passwords are preserved on restart.
A superuser can create accounts from **Users**.

## Daily operation

```powershell
.\scripts\start.ps1
.\scripts\phoresis.ps1 logs --tail 80 web worker
.\scripts\stop.ps1
```

Use these commands individually. The plain stop command preserves volumes.
The [Compose wrapper](../scripts/phoresis.ps1) supplies the root `.env`, the project
Compose file and the matching GPU overlay. Use it for diagnostics.

Before adding important data, configure and test [backups](DEPLOYMENT.md#backup-and-recovery).
For connection issues, missing assets and failed updates see
[troubleshooting](DEPLOYMENT.md#troubleshooting).
