# Phoresis on a Mac (Apple Silicon)

How to run Phoresis on a Mac mini (or any Apple Silicon Mac) that stays on, next to other
self-hosted apps such as CamHub. The Windows install ([INSTALL.md](INSTALL.md)) is unchanged: the two
are independent ways to run the same code.

**Connecting from a PC or another Mac?** Use the server's HTTPS address in your browser.
For a shared local site this is usually `https://phoresis.local/`. Trust the site's
local authority as described below, then sign in. The [ONNX files](MODELS.md) load on
demand in the client browser. Only the server needs these installation commands.

## Common Mac service commands

Start in the main checkout with the read-only commands.

| Command | Effect |
|---|---|
| `make mac-help` | List the commands and the guide path. |
| `make mac-doctor` | Check local prerequisites and report fixes. |
| `make mac-preview` | Show the plan and run the same checks without installing. |
| `make mac-install` | Install the service, prepare data and start processes. |
| `make mac-status` | Check installed services. |
| `make mac-logs` | Follow the service log. Press Ctrl+C to exit. |
| `make mac-restart` | Interrupt and restart this app's services. |

The checks include PostgreSQL, Git LFS and the HTTPS proxy. The installer may download model
files through Git LFS. For a trial without the browser models, use `PHORESIS_SKIP_LFS=1` for both
the preview and install commands. Back up the database and media before changing a running
installation. For updates, run `scripts/mac/phoresis.sh update`.

If a check fails, follow the suggested fix and rerun `make mac-doctor`. After installation,
run `make mac-status` and open the service address. Keep credentials and logs private.

For unattended setup, fill in both admin fields in a private `.env` and run
`make mac-preview ARGS=--yes` before `make mac-install ARGS=--yes`. Leave both optional
account fields empty when unused. The example password is rejected. If a PostgreSQL role
or database already exists and `DB_PASSWORD` is missing, restore the original private `.env`
or choose unused `DB_USER` and `DB_NAME`. The installer leaves the existing password intact.

## What is different from Windows

| | Windows | Mac |
|---|---|---|
| Processes | six Docker containers | native processes, no Docker |
| Kept alive by | Docker `restart: unless-stopped` | launchd (`local.phoresis.*` LaunchAgents) |
| PostgreSQL | native, on the host | native (Homebrew), database `phoresis` in the shared server |
| Redis | a container | native, an instance of its own (first available of ports 6390–6392 on loopback, password) |
| HTTPS | Caddy container, `https://phoresis` | the socle's Caddy when the Mac has one (`https://phoresis.local`); else its own, on the first free port of 443, 8443, 8444, 8445 |
| Media | Docker volume `phoresis_phoresis_media` | a folder on the Mac, plus an optional archive on an external disk |
| Updates | Watchtower for published CPU images, manual CUDA rebuild | `phoresis.sh update` (nightly on request) |
| Backups | `scripts/backup.ps1` | nightly, automatic |

The service uses native Apple Silicon builds and reads the Mac's disks directly.
The server stores the images, accounts and saved annotations. For an editor running
on another computer, the browser on that computer supplies the CPU or GPU for inference.
Check the [deployment guide](DEPLOYMENT.md) before updating the service.

## Living next to CamHub

Apps can share a PostgreSQL server and the socle's Caddy. Each app has its own database, role and Redis instance. The ports below are examples. Check `make mac-status` on the installed host.

| | CamHub | Phoresis |
|---|---|---|
| launchd label | `local.camhub.hub` | `local.phoresis.{redis,web,worker,beat,caddy,mdns,nightly}` |
| HTTPS | 443 (`camhub.local`), through the socle | 443 (`phoresis.local`), through the socle; a port of its own without it |
| Django | 127.0.0.1:8000 | 127.0.0.1:8710 |
| Redis | Homebrew service, 6379 | its own, 6390 |
| Database | `camhub` | `phoresis` |
| Data | `var/` in its checkout | `~/Library/Application Support/Phoresis` |

`install` picks free ports itself and writes them to `.env`.

### One address without a port: the socle

One program only can hold port 443. On a Mac that has the **socle** (`~/mac_socle`: one Caddy, one local
certificate authority, a folder where each app drops its site), that program is the socle, and
`install` joins it by itself: Phoresis runs no Caddy of its own, hands its site and its names to
`~/mac_socle/bin/socle add`, and answers on `https://phoresis.local`, without a port. The socle
validates the site with the ones already there, adds the names to its certificate and reloads
without cutting the other apps.

An install made before the socle, or on a port of its own, joins it at any time:

```bash
~/phoresis/scripts/mac/phoresis.sh shared-caddy use ~/mac_socle/var/sites
```

What changes:

- **One authority for every app.** A device that already opens another app of this Mac accepts
  Phoresis with nothing more to install. A new device: `~/mac_socle/bin/socle ca` (`phoresis.sh trust`
  says so).
- **The socle stopped, Phoresis is not reachable.** Its services keep running; `status` shows it.
- `extra-host add`, `archive-disk` and a change of the media or static folders (applied by `restart`)
  are handed to the socle the same way: nothing to restart by hand.
- **The socle's authority only signs names of the local network** (`.local`, private addresses). A
  name it refuses, such as a VPN name, is not added and nothing changes; to answer on such a name,
  keep a Caddy of Phoresis' own.
- `shared-caddy off` goes back to Phoresis' own Caddy and a port, and writes `PHORESIS_OWN_CADDY=1`
  in `.env` so that the next `install` does not join again; `shared-caddy status` tells which.
  Writing that line in `.env` before the first `install` has the same effect.
- Without the socle, Phoresis runs its own Caddy on the first free port of 443, 8443, 8444, 8445,
  with an authority of its own (`phoresis.sh trust`).
- The socle elsewhere than `~/mac_socle`: `PHORESIS_SOCLE_DIR` in `.env`.

Checked on 2026-11-30 with the installer's outside commands replaced (launchd, the database, the
build), against a stand-in for the socle and against the socle's own code on a throw-away folder:
the calls made, the site file it validates, the names, a refused name. A real install joining the
socle that serves a Mac has not been run yet. A folder that is
not the socle's still works with `shared-caddy use`: the site file is written there, and that
Caddy's certificate and restart are then yours to handle (it must import `*.caddy` from the folder
and offer a snippet named `shared_tls` holding its certificate).

### A public name: reached from the Internet through a tunnel

Phoresis can answer under a public name (`phoresis.example.org`) without opening a port on the
router: a Cloudflare Tunnel (`cloudflared`, on the Mac) brings the requests to the socle's Caddy,
which serves them on a local port. Nothing changes at home, and nothing changes at all while
`PHORESIS_PUBLIC_HOSTNAME` is empty.

```
browser ── HTTPS ──> Cloudflare (public certificate, Access)
                        │ outgoing tunnel, opened by cloudflared from the Mac
                        v
              cloudflared ── HTTP ──> the socle's Caddy, 127.0.0.1:8480
                                        │ site "http://phoresis.example.org:8480"
                                        v
                                      Django (gunicorn, 127.0.0.1)
```

```bash
~/phoresis/scripts/mac/phoresis.sh public-host set phoresis.example.org
~/phoresis/scripts/mac/phoresis.sh public-host status      # or: public-host off
```

`public-host set` writes `PHORESIS_PUBLIC_HOSTNAME` in `.env`, adds the name to
`DJANGO_ALLOWED_HOSTS` and `https://<name>` to `DJANGO_CSRF_TRUSTED_ORIGINS`, hands the site to the
socle and restarts the web service (Django reads its hosts at start). Writing the line in `.env` by
hand works too: `install` then applies it.

- **It needs the socle**, recent enough to have a port for public sites (`socle paths` prints
  `public_port=`; 8480, HTTP, on 127.0.0.1 only). With a Caddy of Phoresis' own, another shared
  Caddy or an older socle, the public name is not served, the script says so, and the local site
  is served as before.
- **A second site in the same file, with the same rules.** `site_block` in the script writes both
  from one text: static files, `/media/` behind the sign-in check, the proxy. The public one starts
  with `import public_site` (the socle's snippet: `bind 127.0.0.1`) and has no certificate: the
  socle's authority signs the local network only, so the public name is never given to it
  (`extra-host add` refuses such a name; this is the way).
- **The visitor's address.** On the public site Caddy only sees the tunnel (127.0.0.1, plain
  HTTP). Every request it hands to Django, the media check (`forward_auth`) included, carries the
  address Cloudflare writes in `CF-Connecting-IP` as `X-Forwarded-For` (what
  `accounts.security.client_ip` counts wrong passwords against, and what the error log records),
  and `X-Forwarded-Proto https`. Without it every visitor would be 127.0.0.1. The local site never
  reads `CF-Connecting-IP`: on port 443 any device of the network could write it. On both sites a
  forwarding header sent by the client is discarded.
- **The name is checked**: lower-cased; letters, digits, dots and dashes; no `https://`, no port,
  no address, not a `.local` name. A refused name is said and ignored.
- **At Cloudflare, in this order:** the Access application for the name FIRST (who may enter),
  then the tunnel's route `phoresis.example.org` -> `http://127.0.0.1:8480`. A name published
  without Access is open to the whole Internet; Phoresis' own sign-in and two-factor come after.
- **Uploads over 100 MB do not pass**: Cloudflare refuses a request body larger than 100 MB (free,
  Pro and Business plans alike). Phoresis accepts a gel image up to 100 MB, plus the form around
  it: through the public name the largest images (roughly 95 MB and more) are refused by Cloudflare
  with a 413 before Phoresis sees them. Upload those from the local network.
- `PHORESIS_HOSTNAME` stays the name of the house: the certificate, the page for new devices and
  mDNS do not go through the public name.

Checked on 2026-12-01 against the socle's own code on a throw-away folder and test ports, with a
stand-in for Django that returns the headers it received: the public site passes the address of
`CF-Connecting-IP` (IPv4 and IPv6) and `https` to the proxy, to the media check and to the archive
fallback; a client's own `X-Forwarded-For`, `X-Real-IP` and `X-Forwarded-Proto` are overwritten;
the local site ignores a forged `CF-Connecting-IP`; the public port refuses a connection from the
network; a name no app declared gets 404. Not yet tried through a real tunnel.

## Install

Clone outside Documents, Desktop and Downloads (macOS keeps background services out of them), for
example in `~/phoresis`:

```bash
git clone https://github.com/gmathy2104/phoresis.git ~/phoresis
```

```bash
cd ~/phoresis
make mac-doctor
make mac-preview
# Once the plan and ports look right
make mac-install
```

It asks for the admin account once, and for a second account without admin rights if you want one (Enter
skips it: the admin creates accounts in the app, from the user menu > **Users**), then:

1. installs what is missing with Homebrew (`uv`, `caddy`, `redis`, `node`, `git-lfs`, PostgreSQL),
   after asking. Homebrew does not link `postgresql@18` (`psql` is not on the PATH): the script finds
   its tools in the formula's own folder, no `brew link` is needed. The server must run:
   `brew services start postgresql@18`;
2. fetches the ML models from Git LFS;
3. writes `.env` (secrets generated, ports chosen, mode 600);
4. creates the `phoresis` role and database in the local PostgreSQL;
5. builds the Python environment (Python 3.12, managed by uv) and the stylesheet;
6. migrates, collects static files, seeds groups, ladders and the account(s);
7. hands its site to the socle when the Mac has one, then installs and starts the LaunchAgents
   (seven, six behind the socle: no Caddy of its own).

Then open the address it prints: `https://phoresis.local` on a Mac that has the socle,
`https://phoresis.local:8443` (or the next free port) on one where another program holds 443.
Re-running `install` is safe: it keeps `.env` and only completes it.

### Trust the certificate (once)

Caddy signs the site's certificate with a local authority of its own. Browsers warn until that
authority is trusted (behind the socle, the authority to trust is the socle's instead, once for
every app: `~/mac_socle/bin/socle ca`):

```bash
~/phoresis/scripts/mac/phoresis.sh trust
```

prints the `sudo security add-trusted-cert ...` command to run on the Mac, and the path of the
`root.crt` to copy to other computers.

Behind the socle, or another shared Caddy that publishes a page for new devices, the **Profile** page of Phoresis shows
a card, "Trust this Mac on a new device": the address of that page, its QR code to scan with a
phone, and the authority's SHA-256 fingerprint to compare before trusting it. Phoresis reads two
files next to the sites folder (`PHORESIS_SHARED_CADDY_DIR`): `../welcome.url` (one `http://` address)
and `../www/ca.crt` (the authority). Without them the card is not shown.

### A Mac mini that restarts on its own

LaunchAgents start when the user session opens. For Phoresis to come back after a power cut without
anyone at the keyboard: enable automatic login (System Settings > Users & Groups) and "Start up
automatically after a power failure" (System Settings > Energy). While Phoresis runs, the Mac does
not go to sleep (`caffeinate`, effective on mains power).

## Sign-in security

- **Two-factor is required for the admin account** (`PHORESIS_REQUIRE_2FA=staff` in `.env`). At the
  first sign-in the admin scans a QR code with an authenticator app, then keeps the 10 backup codes
  shown once. Other accounts can turn it on from their profile; `all` in `.env` requires it for
  everyone, `off` for no one (then `restart`).
- **Five wrong passwords** pause that account from that device for 15 minutes.
- **Phone and backup codes lost:** `scripts/mac/phoresis.sh manage reset_two_factor <email>`.
  **Locked out:** `scripts/mac/phoresis.sh manage axes_reset_username <username>`.
- **Gel images need a session too.** Files under `/media/` are only served to a signed-in browser
  (and, with two-factor on, one that has entered its code).
- **Reaching the Mac from outside the house:** open no port on the router. Use a VPN (Tailscale or
  WireGuard) so that Phoresis stays reachable only from your own devices. `phoresis.local` does not
  resolve through a VPN, so give Phoresis the Mac's VPN name (or VPN address) as one more name:

  ```bash
  ~/phoresis/scripts/mac/phoresis.sh extra-host add <mac-name>.<tailnet>.ts.net
  ```

  Phoresis then answers on `https://<that name>:8443` as well, with a certificate from the same
  local authority (`trust` explains how a phone or laptop trusts it). `extra-host list` and
  `extra-host remove NAME` do what they say. This has been tried with a made-up name on one Mac,
  not yet through a real VPN. It needs Phoresis' own Caddy: the socle's authority does not sign a
  VPN name, and `extra-host add` then refuses it and changes nothing (see the socle, above).
  Behind the socle, the way from outside is a public name through a tunnel (above).

## Daily commands

```
scripts/mac/phoresis.sh status         services, URL, sleep, storage, last backup
scripts/mac/phoresis.sh restart        restart everything, migrations included
scripts/mac/phoresis.sh stop | start
scripts/mac/phoresis.sh update         git pull, rebuild, migrate, restart   (--release: latest tag)
scripts/mac/phoresis.sh logs [web|worker|beat|caddy|redis|mdns|nightly]
scripts/mac/phoresis.sh backup         now
scripts/mac/phoresis.sh restore DIR    a dated folder from the backups
scripts/mac/phoresis.sh storage status | archive | restore | verify
scripts/mac/phoresis.sh extra-host add|remove NAME | list    one more name to answer on (VPN)
scripts/mac/phoresis.sh shared-caddy use DIR | off | status   served by the socle's Caddy
scripts/mac/phoresis.sh public-host set NAME | off | status   a public name, through a tunnel
scripts/mac/phoresis.sh manage ...     any manage.py command
scripts/mac/phoresis.sh uninstall      removes the services; data, database and .env stay
```

A service that stops is restarted by launchd. An automatic restart never migrates the database:
only `install`, `restart` and `update` do.

`update` compares this folder with the commit it last built, not with the commit before its pull: code
that arrived another way (a merge made in this folder, a `git pull` by hand) is built at the next
`update`. Until then `status` says the folder is not at the installed commit, and checks that the
welcome page renders, which the health check alone does not prove.

## Storage: the Mac's disk and an external disk

Gel originals are large and are kept for years; the Mac's internal disk is small and shared. Phoresis
therefore uses two places:

- **This Mac** (`~/Library/Application Support/Phoresis/media`): every upload lands here. Display
  images and thumbnails always stay here.
- **The archive disk** (a folder on an external drive): where the *oldest originals* move when gels
  take more than their quota on the Mac.

Set it up once, with the disk plugged in:

```bash
~/phoresis/scripts/mac/phoresis.sh archive-disk "/Volumes/<disk>/Phoresis/media"
```

```bash
~/phoresis/scripts/mac/phoresis.sh disk-access
```

The second command explains the one macOS permission needed: a background service may not read an
external disk until you allow its program to access **removable volumes** (macOS asks once, the
first time the service opens the disk; the answer is kept under Privacy & Security > Files and
Folders). Phoresis is built so that a single program needs it, its Python interpreter. Without it
the app keeps working, reports the archive as unavailable, and archives nothing.

Do not give that Python **Full Disk Access**: it would let it read the whole Mac. macOS only demands
it for a Time Machine volume (APFS role "Backup"), a role that cannot be removed from a volume. Put
the archive on a volume of its own (`diskutil apfs addVolume`, which does not reformat the disk),
never on a Time Machine volume.

What happens then:

- Every night at 04:15, if gels use more than `PHORESIS_MEDIA_HOT_QUOTA_GB` (50) on the Mac, or the
  Mac's disk has less than `PHORESIS_MEDIA_MIN_FREE_GB` (20) free, the oldest originals (older than
  `PHORESIS_MEDIA_ARCHIVE_MIN_AGE_DAYS`, 30) are moved until usage is 10 % under the quota.
- A file is copied, flushed to the disk, re-read and compared before the Mac's copy is deleted.
- Nothing changes in the app: an archived gel opens as before, a little slower.
- **Disk unplugged**: gels still list and display; re-processing an archived gel says to reconnect
  the disk; nothing is ever written to the Mac in the disk's place; archiving resumes when the disk
  is back. The dashboard shows a "Media storage" card to staff, with a warning in that case.
- The archive stops before filling the external disk (`PHORESIS_MEDIA_ARCHIVE_MIN_FREE_GB`, 5).

```
scripts/mac/phoresis.sh storage status           both disks, quota, what is archived
scripts/mac/phoresis.sh storage archive --dry-run
scripts/mac/phoresis.sh storage archive --gb 20   move 20 GB now, whatever the quota
scripts/mac/phoresis.sh storage restore --all     bring everything back to the Mac
scripts/mac/phoresis.sh storage verify --deep     re-read every archived file against its checksum
```

**An archived original exists only on the archive disk.** The archive frees space; it is not a
backup. Back that disk up (Time Machine can include it, or a second disk), and run `storage verify`
from time to time.

## Backups

Every night at 02:30 (`local.phoresis.nightly`), and on demand with `backup`:

- a `pg_dump` of the database into a dated folder, the last `PHORESIS_BACKUP_KEEP` (14) kept;
- a mirror of the media that are on the Mac, when the backup folder is on another disk.

The backup folder is `PHORESIS_BACKUP_DIR`; by default `backups/` next to the media archive (so on
the external disk), else in the data folder. If its disk is not connected the backup is skipped, and
`status` says so. The same job rotates logs above 20 MB. With `PHORESIS_AUTO_UPDATE=release` it also
moves to the latest release tag after the backup. The `branch` setting follows the current tracking branch. Automatic updates default to `off`.

## Files

| Path | What |
|---|---|
| `<checkout>/.env` | configuration and secrets (mode 600); see `.env.mac.example` |
| `~/Library/Application Support/Phoresis/media` | uploads, display images, thumbnails |
| `.../staticfiles`, `.../redis`, `.../caddy`, `.../run` | collected static files, Redis data, Caddy's authority and certificates, generated configs |
| `.../logs/*.log` | one log per service |
| `~/Library/LaunchAgents/local.phoresis.*.plist` | the services (no secret inside) |

## Known limits

- **Band detection is not bit-identical from one machine to another.** One frozen regression test
  of the classical detector (`test_default_hybrid_keeps_the_bands_validated_on_real_gels`) builds a
  band that sits exactly on a floating-point tie in the d1/d2 gap-fill step. Depending on the
  machine, the gap-fill places that band at y=321, 16 rows high, or at y=320, 31 rows high. An
  Apple Silicon Mac returns the second form, but so did one x86-64 CI run out of four on the same
  code, so this is not specific to the Mac; what decides it on x86-64 is not established. The test
  accepts both forms. It is not caused by CLAHE. Separately, OpenCV's CLAHE output differs by one
  grey level on arm64, which changed the result on about 1 % of simulated noisy lanes (a box a few
  rows higher or lower, a centre moved by 3 px at most). The detector has not been re-validated on
  real gels on a Mac.
- **The access to the external disk is tied to the interpreter's path.** A new Python patch version
  installed by uv changes that path; macOS then asks again, `status` reports that the running
  service cannot use the archive disk until you answer, and `disk-access` prints the new path.
  That interpreter is uv's, shared by every project of this Mac that uses the same Python version:
  the permission covers them too.
- **`phoresis.local` is announced by this Mac** (mDNS). Windows computers without Bonjour may need
  the Mac's IP address in their hosts file.
