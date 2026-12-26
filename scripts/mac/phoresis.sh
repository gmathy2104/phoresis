#!/bin/bash
# Phoresis on a Mac (Apple Silicon), without Docker: native processes kept alive by launchd.
# Design and operator guide: docs/INSTALL-MAC.md. The Windows / Docker scripts are untouched.
#
#   scripts/mac/phoresis.sh doctor         check the installation plan without changes
#   scripts/mac/phoresis.sh install --dry-run   preview the same checks, including --yes if requested
#   scripts/mac/phoresis.sh install        first install, or re-run after changing .env (idempotent)
#   scripts/mac/phoresis.sh status         services, URL, sleep, storage, last backup
#   scripts/mac/phoresis.sh restart        restart everything, migrations included
#   scripts/mac/phoresis.sh stop | start   stop / start the services (they stay installed)
#   scripts/mac/phoresis.sh update         pull the code, rebuild, migrate, restart (--release: latest tag)
#   scripts/mac/phoresis.sh logs [NAME]    follow a log: web (default), worker, beat, caddy, redis, mdns, nightly
#   scripts/mac/phoresis.sh backup         database dump + media mirror, now
#   scripts/mac/phoresis.sh restore DIR    restore a backup snapshot (asks for confirmation)
#   scripts/mac/phoresis.sh archive-disk PATH   use PATH (a folder on an external disk) as the media archive
#   scripts/mac/phoresis.sh extra-host add|remove NAME   one more name to answer on (a VPN name); extra-host list
#   scripts/mac/phoresis.sh shared-caddy use DIR [PORT] | off | status   be served by the socle's Caddy (no port in the URL; install does it)
#   scripts/mac/phoresis.sh public-host set NAME | off | status   a public name, reached from the Internet through a tunnel (needs the socle)
#   scripts/mac/phoresis.sh storage ...    manage.py media_storage (status, archive, restore, verify)
#   scripts/mac/phoresis.sh manage ...     any manage.py command, with the service's environment
#   scripts/mac/phoresis.sh trust          how to make this Mac (and others) trust the HTTPS certificate
#   scripts/mac/phoresis.sh disk-access    how to let the services read the external disk (macOS privacy)
#   scripts/mac/phoresis.sh uninstall      remove the services (data, database and .env are kept)
#
# Options of install: --yes (no questions: install missing Homebrew tools, keep defaults)
#
# Runs next to other apps on the same Mac (CamHub): its own ports, its own Redis, its own database
# in the shared Homebrew PostgreSQL, its own launchd labels. One program only can hold port 443:
# the socle (~/mac_socle) holds it and serves every app under its own name; `install` joins it.
# Written for the stock /bin/bash 3.2.
set -euo pipefail
umask 077

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
ENV_FILE="${PHORESIS_ENV_FILE:-$ROOT/.env}"
LABEL_PREFIX="${PHORESIS_LABEL_PREFIX:-local.phoresis}"
DOMAIN="gui/$(id -u)"
AGENTS_DIR="$HOME/Library/LaunchAgents"
# Started in this order, stopped in reverse. `nightly` is a timer, not a daemon.
SERVICES="redis web worker beat caddy mdns"
ALL_AGENTS="$SERVICES nightly"
VENV="$ROOT/.venv/bin"

COMMAND="${1:-}"
[ $# -gt 0 ] && shift

# ───────────────────────── output ─────────────────────────
if [ -t 1 ]; then
  BOLD=$'\033[1m' GREEN=$'\033[32m' YELLOW=$'\033[33m' RED=$'\033[31m' CYAN=$'\033[36m' DIM=$'\033[2m' RESET=$'\033[0m'
else
  BOLD="" GREEN="" YELLOW="" RED="" CYAN="" DIM="" RESET=""
fi
title() { printf '\n%s==> %s%s\n' "$BOLD" "$*" "$RESET"; }
ok() { printf '    %s[OK]%s %s\n' "$GREEN" "$RESET" "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '    %s[WARN]%s %s\n' "$YELLOW" "$RESET" "$*"; }
fail() {
  printf '    %s[ERROR]%s %s\n' "$RED" "$RESET" "$*" >&2
  exit 1
}
usage() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; }

# ───────────────────────── PostgreSQL's tools ─────────────────────────
# Homebrew's postgresql@N formulae are keg-only: installed and started, they put psql-N in Homebrew's
# bin folder, but no psql, pg_isready or pg_dump. Without a `brew link`, take them from the formula's
# own folder: the one install asks for first, else the newest one there. A psql already on PATH wins.
postgres_on_path() { # true when psql can be run; adds the formula's bin folder to PATH when needed
  command -v psql >/dev/null 2>&1 && return 0
  local dir found=""
  for dir in /opt/homebrew/opt/postgresql@*/bin /usr/local/opt/postgresql@*/bin \
    /usr/local/opt/postgresql@18/bin /opt/homebrew/opt/postgresql@18/bin; do
    if [ -x "$dir/psql" ]; then found="$dir"; fi
  done
  [ -n "$found" ] || return 1
  PATH="$PATH:$found"
  export PATH
}
postgres_on_path || true

# ───────────────────────── .env ─────────────────────────
# KEY=VALUE lines; everything after the first "=" is the value (spaces allowed, optional quotes).
env_get() { # env_get KEY [DEFAULT]
  local value=""
  if [ -f "$ENV_FILE" ]; then
    value="$(awk -v key="$1" '
      /^[[:space:]]*#/ { next }
      { eq = index($0, "="); if (eq < 2) next
        k = substr($0, 1, eq - 1); gsub(/^[[:space:]]+|[[:space:]]+$/, "", k)
        if (k == key) { v = substr($0, eq + 1); gsub(/^[[:space:]]+|[[:space:]]+$/, "", v); found = v } }
      END { print found }' "$ENV_FILE")"
    case "$value" in
      \"*\") value="${value#\"}" value="${value%\"}" ;;
      \'*\') value="${value#\'}" value="${value%\'}" ;;
    esac
  fi
  printf '%s' "${value:-${2:-}}"
}

env_set() { # env_set KEY VALUE : replaces the line or appends it; the file stays 0600
  local tmp
  tmp="$(mktemp "$ENV_FILE.XXXXXX")"
  if [ -f "$ENV_FILE" ]; then
    awk -v key="$1" '
      { eq = index($0, "="); k = substr($0, 1, eq - 1); gsub(/^[[:space:]]+|[[:space:]]+$/, "", k)
        if (eq >= 2 && k == key && $0 !~ /^[[:space:]]*#/) next
        print }' "$ENV_FILE" >"$tmp"
  fi
  printf '%s=%s\n' "$1" "$2" >>"$tmp"
  chmod 600 "$tmp"
  mv -f "$tmp" "$ENV_FILE"
}

env_default() { # env_default KEY VALUE : set only when absent or empty
  [ -n "$(env_get "$1")" ] || env_set "$1" "$2"
}

env_default_port() { # env_default_port KEY PORT... : the first free one, looked for only when the key is absent
  # Not env_default KEY "$(pick_port ...)": that looks for a port at every install, ours included, and
  # a failure inside $( ) neither stops the script nor leaves a value.
  [ -z "$(env_get "$1")" ] || return 0
  local key="$1" port
  shift
  port="$(pick_port "$@")" || exit 1
  env_set "$key" "$port"
}

load_env() { # export every key of .env, then the values derived from it
  [ -f "$ENV_FILE" ] || fail "$ENV_FILE not found: run scripts/mac/phoresis.sh install"
  local line key value
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in '' | \#* | [[:space:]]*\#*) continue ;; esac
    case "$line" in *=*) ;; *) continue ;; esac
    key="${line%%=*}"
    key="$(printf '%s' "$key" | tr -d '[:space:]')"
    case "$key" in '' | *[!A-Za-z0-9_]*) continue ;; esac
    value="$(env_get "$key")"
    export "$key=$value"
  done <"$ENV_FILE"
  derive
}

extra_hostnames() { # PHORESIS_EXTRA_HOSTNAMES (comma separated) as words, lower-cased
  printf '%s' "${PHORESIS_EXTRA_HOSTNAMES:-}" | tr 'A-Z,' 'a-z ' | tr -s '[:space:]' ' '
}

all_hostnames() { printf '%s %s' "$HOSTNAME_PUBLIC" "$(extra_hostnames)"; }

origin_of() { # https://NAME, with the port when it is not 443
  if [ "$HTTPS_PORT" = 443 ]; then printf 'https://%s' "$1"; else printf 'https://%s:%s' "$1" "$HTTPS_PORT"; fi
}

# The public name (PHORESIS_PUBLIC_HOSTNAME, docs/INSTALL-MAC.md): Phoresis reached from the Internet
# through a tunnel (cloudflared) that runs on this Mac and calls the socle's Caddy on a local port.
# Never one of the names above: the socle's authority signs the local network only, and the tunnel's
# service holds the public certificate.
public_name_ok() { # public_name_ok NAME : a plain public name (no scheme, no port, no address, not .local)
  case "$1" in
    '' | *[!a-z0-9.-]* | .* | -* | *. | *- | *..* | *.-* | *-.* | *.local) return 1 ;;
    *.*) ;;
    *) return 1 ;;
  esac
  case "$1" in *[!0-9.]*) ;; *) return 1 ;; esac
  local name
  for name in $(all_hostnames); do
    [ "$name" != "$1" ] || return 1
  done
}

public_name() { # the public name when Phoresis can answer on it (a valid name, behind the socle), else nothing
  if public_name_ok "$PUBLIC_NAME" && via_socle; then printf '%s' "$PUBLIC_NAME"; fi
}

public_site_port() { # sets PUBLIC_PORT: the socle's port for public sites, empty (and said) when ours cannot be served
  PUBLIC_PORT=""
  [ -n "$PUBLIC_NAME" ] || return 0
  if ! public_name_ok "$PUBLIC_NAME"; then
    warn "PHORESIS_PUBLIC_HOSTNAME refused ($PUBLIC_NAME): a plain public name is expected (phoresis.example.org), without https://, without a port, not a .local name. Phoresis is served on the local network only."
    return 0
  fi
  if ! via_socle; then
    warn "PHORESIS_PUBLIC_HOSTNAME needs the socle (scripts/mac/phoresis.sh shared-caddy use $SOCLE_HOME/var/sites): $PUBLIC_NAME is not served"
    return 0
  fi
  local port
  port="$(socle paths 2>/dev/null | sed -n 's/^public_port=//p' | head -1)" || true
  case "$port" in
    '' | *[!0-9]*) warn "This socle has no port for public sites (update $SOCLE_HOME): $PUBLIC_NAME is not served, the local site is" ;;
    *) PUBLIC_PORT="$port" ;;
  esac
}

write_host_settings() { # DJANGO_ALLOWED_HOSTS and DJANGO_CSRF_TRUSTED_ORIGINS, from the names and the port
  local name hosts="" origins=""
  for name in $(all_hostnames); do
    hosts="$hosts${hosts:+,}$name"
    origins="$origins${origins:+,}$(origin_of "$name")"
  done
  # The public name: browsers reach it on Cloudflare's port 443, whatever ours is.
  name="$(public_name)"
  if [ -n "$name" ]; then
    hosts="$hosts,$name"
    origins="$origins,https://$name"
  fi
  env_set DJANGO_ALLOWED_HOSTS "$hosts,127.0.0.1"
  env_set DJANGO_CSRF_TRUSTED_ORIGINS "$origins"
}

shared_caddy() { [ -n "${SHARED_DIR:-}" ]; }
# The socle (~/mac_socle): the one Caddy and local authority every app of this Mac is served by.
socle() { "$SOCLE_HOME/bin/socle" "$@"; }
socle_sites() { (cd "$SOCLE_HOME/var/sites" 2>/dev/null && pwd -P) || true; }
socle_active() { [ -x "$SOCLE_HOME/bin/socle" ] && socle active >/dev/null 2>&1; }
via_socle() { shared_caddy && [ "$SHARED_DIR" = "$(socle_sites)" ]; }
shared_site_file() { printf '%s/%s.caddy' "$SHARED_DIR" "${LABEL_PREFIX#local.}"; }

derive() { # paths and ports every command needs; .env wins when it sets them
  DATA_DIR="${PHORESIS_DATA_DIR:-$HOME/Library/Application Support/Phoresis}"
  RUN_DIR="$DATA_DIR/run"
  LOG_DIR="$DATA_DIR/logs"
  export MEDIA_ROOT="${MEDIA_ROOT:-$DATA_DIR/media}"
  export STATIC_ROOT="${STATIC_ROOT:-$DATA_DIR/staticfiles}"
  HOSTNAME_PUBLIC="${PHORESIS_HOSTNAME:-phoresis.local}"
  HTTPS_PORT="${PHORESIS_HTTPS_PORT:-8443}"
  WEB_PORT="${PHORESIS_WEB_PORT:-8710}"
  ARCHIVE_ROOT="${PHORESIS_MEDIA_ARCHIVE_ROOT:-}"
  # Set: no Caddy of our own, our site is a file in that folder, read by another app's Caddy.
  SHARED_DIR="${PHORESIS_SHARED_CADDY_DIR:-}"
  SOCLE_HOME="${PHORESIS_SOCLE_DIR:-$HOME/mac_socle}"
  PUBLIC_NAME="$(printf '%s' "${PHORESIS_PUBLIC_HOSTNAME:-}" | tr 'A-Z' 'a-z' | tr -d '[:space:]')"
  if shared_caddy; then SERVICES="redis web worker beat mdns"; else SERVICES="redis web worker beat caddy mdns"; fi
  ALL_AGENTS="$SERVICES nightly"
  if [ "$HTTPS_PORT" = 443 ]; then BASE_URL="https://$HOSTNAME_PUBLIC"; else BASE_URL="https://$HOSTNAME_PUBLIC:$HTTPS_PORT"; fi
  export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-phoresis.settings.prod}"
  export PYTHONPATH="$ROOT/src"
  export PYTHONUNBUFFERED=1
  # gunicorn --preload and Celery prefork fork after Objective-C frameworks are loaded; macOS kills
  # such a child the first time it resolves a host name over the network. Learned on CamHub.
  export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
}

volume_of() { # /Volumes/<name> for a path on an external volume, else nothing
  case "$1" in /Volumes/*/*) printf '/Volumes/%s' "$(printf '%s' "${1#/Volumes/}" | cut -d/ -f1)" ;; esac
}

volume_mounted() { # true unless PATH is under /Volumes/<name> and that volume is not mounted
  local volume
  volume="$(volume_of "$1")"
  [ -z "$volume" ] || mount | grep -qF " on $volume ("
}

# ───────────────────────── launchd ─────────────────────────
label() { printf '%s.%s' "$LABEL_PREFIX" "$1"; }
plist_path() { printf '%s/%s.plist' "$AGENTS_DIR" "$(label "$1")"; }
loaded() { launchctl print "$DOMAIN/$(label "$1")" >/dev/null 2>&1; }
service_field() { # service_field NAME FIELD
  launchctl print "$DOMAIN/$(label "$1")" 2>/dev/null |
    awk -F' = ' -v key="$2" '$1 == "\t" key { print $2; exit }' || true
}

service_path() { # launchd only gives /usr/bin:/bin:/usr/sbin:/sbin
  local tool found dir path=""
  for tool in uv brew caddy redis-server pg_dump node git; do
    found="$(command -v "$tool" 2>/dev/null || true)"
    [ -n "$found" ] || continue
    dir="$(dirname "$found")"
    case ":$path:" in *":$dir:"*) ;; *) path="${path:+$path:}$dir" ;; esac
  done
  for dir in /opt/homebrew/bin /opt/homebrew/sbin /usr/local/bin /usr/bin /bin /usr/sbin /sbin; do
    case ":$path:" in *":$dir:"*) ;; *) path="${path:+$path:}$dir" ;; esac
  done
  printf '%s' "$path"
}

python_real() { "$VENV/python" -c 'import os, sys; print(os.path.realpath(sys.executable))'; }

xml() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

write_plist() { # write_plist NAME : no secret in it, everything is read from .env at start
  local name="$1" file schedule program extra_env=""
  file="$(plist_path "$name")"
  program="		<string>/bin/bash</string>
		<string>$(xml "$ROOT/scripts/mac/phoresis.sh")</string>
		<string>run</string>
		<string>$name</string>"
  if [ "$name" = nightly ]; then
    # Started THROUGH Phoresis' Python, which stays the parent of bash, rsync and pg_dump: macOS
    # checks the permission to read an external disk against the program launchd started, so the
    # one granted to that Python (disk-access) covers the backup too. web / worker / beat become
    # that same Python by exec.
    program="		<string>$(xml "$(python_real)")</string>
		<string>-c</string>
		<string>import subprocess, sys; sys.exit(subprocess.call(sys.argv[1:]))</string>
$program"
    schedule="	<key>StartCalendarInterval</key>
	<dict><key>Hour</key><integer>2</integer><key>Minute</key><integer>30</integer></dict>"
  else
    schedule="	<key>RunAtLoad</key>
	<true/>
	<key>KeepAlive</key>
	<true/>
	<key>ThrottleInterval</key>
	<integer>15</integer>
	<key>ExitTimeOut</key>
	<integer>30</integer>
	<key>ProcessType</key>
	<string>Interactive</string>"
  fi
  [ "$ENV_FILE" = "$ROOT/.env" ] || extra_env="		<key>PHORESIS_ENV_FILE</key>
		<string>$(xml "$ENV_FILE")</string>
"
  [ "$LABEL_PREFIX" = local.phoresis ] || extra_env="$extra_env		<key>PHORESIS_LABEL_PREFIX</key>
		<string>$(xml "$LABEL_PREFIX")</string>
"
  local tmp
  tmp="$(mktemp "$AGENTS_DIR/.$(label "$name").XXXXXX")"
  cat >"$tmp" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$(label "$name")</string>
	<key>ProgramArguments</key>
	<array>
$program
	</array>
	<key>WorkingDirectory</key>
	<string>$(xml "$ROOT")</string>
$schedule
	<key>Umask</key>
	<integer>63</integer>
	<key>EnvironmentVariables</key>
	<dict>
		<key>PATH</key>
		<string>$(xml "$(service_path)")</string>
		<key>LANG</key>
		<string>en_US.UTF-8</string>
$extra_env	</dict>
	<key>StandardOutPath</key>
	<string>$(xml "$LOG_DIR/$name.log")</string>
	<key>StandardErrorPath</key>
	<string>$(xml "$LOG_DIR/$name.log")</string>
</dict>
</plist>
EOF
  plutil -lint -s "$tmp" || {
    rm -f "$tmp"
    fail "invalid plist for $name (bug in scripts/mac/phoresis.sh)"
  }
  chmod 644 "$tmp"
  mv -f "$tmp" "$file"
}

boot_out() { # boot_out NAME : stop and unload, wait until launchd is done with it
  local i
  loaded "$1" || return 0
  launchctl bootout "$DOMAIN/$(label "$1")" 2>/dev/null || true
  for i in $(seq 1 60); do
    loaded "$1" || return 0
    sleep 0.5
  done
  fail "launchd did not stop $(label "$1") in 30 s: launchctl print $DOMAIN/$(label "$1")"
}

boot_in() { # boot_in NAME
  local file
  file="$(plist_path "$1")"
  [ -f "$file" ] || fail "$(label "$1") is not installed: scripts/mac/phoresis.sh install"
  launchctl enable "$DOMAIN/$(label "$1")"
  launchctl bootstrap "$DOMAIN" "$file" ||
    fail "launchd refused $(label "$1"). Check System Settings > General > Login Items (Allow in the Background)."
}

# The nightly timer is left alone by restart and update: an update started BY the nightly job would
# otherwise unload, and so kill, itself. Only stop / uninstall / install touch it (ALL_AGENTS).
stop_services() { # stop_services [NAMES] (default: the daemons)
  local name reversed=""
  for name in ${1:-$SERVICES}; do reversed="$name $reversed"; done
  for name in $reversed; do boot_out "$name"; done
}

start_services() { # start_services [NAMES] (default: everything installed)
  local name
  mkdir -p "$LOG_DIR"
  for name in ${1:-$ALL_AGENTS}; do
    loaded "$name" || boot_in "$name"
  done
}

wait_ready() {
  local i tries=90
  shared_caddy && tries=30
  printf '    Waiting for the app '
  for i in $(seq 1 "$tries"); do
    # Through Caddy, as a browser does: it only forwards once its own health check has passed.
    if curl -fsSk -o /dev/null --max-time 2 --resolve "$HOSTNAME_PUBLIC:$HTTPS_PORT:127.0.0.1" "$BASE_URL/healthz/live/" 2>/dev/null; then
      printf '\n'
      ok "$BASE_URL answers (${i} s)"
      return 0
    fi
    [ $((i % 5)) = 0 ] && printf '.'
    sleep 1
  done
  printf '\n'
  if shared_caddy; then
    warn "$BASE_URL is not served yet. Phoresis itself: scripts/mac/phoresis.sh status"
    if via_socle; then info "The socle: $SOCLE_HOME/bin/socle status"; fi
    shared_caddy_todo
  else
    warn "Not answering after 90 s: scripts/mac/phoresis.sh logs web"
  fi
}

# ───────────────────────── install pieces ─────────────────────────
missing_tools() {
  local formula missing=""
  for formula in "$@"; do
    case "$formula" in
      uv | caddy) command -v "$formula" >/dev/null 2>&1 || missing="$missing $formula" ;;
      node) { command -v node && command -v npm; } >/dev/null 2>&1 || missing="$missing node" ;;
      redis) command -v redis-server >/dev/null 2>&1 || missing="$missing redis" ;;
      git-lfs) command -v git-lfs >/dev/null 2>&1 || missing="$missing git-lfs" ;;
      postgresql@*) postgres_on_path || missing="$missing $formula" ;;
    esac
  done
  printf '%s' "$missing"
}

need_brew() {
  local missing
  missing="$(missing_tools "$@")"
  [ -n "$missing" ] || return 0
  command -v brew >/dev/null 2>&1 || fail "Homebrew is required (https://brew.sh), then: brew install$missing"
  if [ "$ASSUME_YES" != 1 ]; then
    printf '    Missing tools:%s. Install them with Homebrew now? [Y/n] ' "$missing"
    local answer
    read -r answer || fail "No answer. Install the missing tools with brew install$missing and try again."
    case "$answer" in n | N | no | NO) fail "Install them, then re-run: brew install$missing" ;; esac
  fi
  # shellcheck disable=SC2086
  brew install $missing
  postgres_on_path || true
  missing="$(missing_tools "$@")"
  [ -z "$missing" ] || fail "Still missing$missing. Check your PATH, then run make mac-doctor."
}

random_secret() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-50}" || true; }

port_free() { ! lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

pick_port() { # pick_port PREFERRED... : first free one
  local port
  for port in "$@"; do
    if port_free "$port"; then
      printf '%s' "$port"
      return 0
    fi
  done
  fail "none of these ports is free: $*"
}

ask() { # ask PROMPT [DEFAULT]
  local answer
  printf '    %s%s: ' "$1" "${2:+ [$2]}" >&2
  read -r answer || fail "No terminal input. Set both admin fields in .env before install --yes."
  printf '%s' "${answer:-${2:-}}"
}

ask_secret() {
  local first second
  while :; do
    printf '    %s: ' "$1" >&2
    read -rs first || fail "No password read. Use an interactive terminal."
    printf '\n    Again: ' >&2
    read -rs second || fail "No password confirmation. Use an interactive terminal."
    printf '\n' >&2
    if [ "$first" = change-me ]; then
      printf '    Choose a personal password instead of the example value.\n' >&2
      continue
    fi
    [ -n "$first" ] && [ "$first" = "$second" ] && break
    printf '    They differ (or are empty), try again.\n' >&2
  done
  printf '%s' "$first"
}

psql_admin() { psql -X -q -h 127.0.0.1 -p "$PG_PORT" -d postgres -v ON_ERROR_STOP=1 "$@"; }

find_postgres() { # sets PG_PORT: the port of .env, else the newest server answering on 5432 / 5433
  local port version best=0
  PG_PORT="$(env_get DB_PORT)"
  if [ -n "$PG_PORT" ]; then
    pg_isready -q -h 127.0.0.1 -p "$PG_PORT" || fail "PostgreSQL does not answer on 127.0.0.1:$PG_PORT (DB_PORT of .env)"
    return 0
  fi
  for port in 5432 5433 5434; do
    pg_isready -q -h 127.0.0.1 -p "$port" 2>/dev/null || continue
    version="$(psql -X -w -Atq -h 127.0.0.1 -p "$port" -d postgres -c 'show server_version_num' 2>/dev/null || echo 0)"
    if [ "${version:-0}" -gt "$best" ]; then
      best="$version"
      PG_PORT="$port"
    fi
  done
  [ -n "$PG_PORT" ] || fail "No PostgreSQL answers on 127.0.0.1 (5432-5434) as $(id -un). Start it: brew services start postgresql@18"
}

setup_database() {
  local name user password role_exists database_exists
  find_postgres
  name="$(env_get DB_NAME phoresis)"
  user="$(env_get DB_USER phoresis)"
  password="$(env_get DB_PASSWORD)"
  case "$name$user" in *[!A-Za-z0-9_]*) fail "DB_NAME / DB_USER may only hold letters, digits and _" ;; esac
  role_exists="$(psql_admin -At -c "select 1 from pg_roles where rolname = '$user'")"
  database_exists="$(psql_admin -At -c "select 1 from pg_database where datname = '$name'")"
  if [ -z "$password" ]; then
    if [ -n "$role_exists$database_exists" ]; then
      fail "Existing PostgreSQL role or database. Restore .env with DB_PASSWORD or choose unused DB_NAME and DB_USER. PostgreSQL was left unchanged."
    fi
    password="$(random_secret 32)"
  fi
  if [ -z "$role_exists" ]; then
    # Keep the new password out of command arguments.
    APP_ROLE_PASSWORD="$password" psql_admin -v role="$user" <<'SQL'
\set pw `printf '%s' "$APP_ROLE_PASSWORD"`
CREATE ROLE :"role" LOGIN PASSWORD :'pw';
SQL
  fi
  if [ -z "$database_exists" ]; then
    psql_admin -c "CREATE DATABASE \"$name\" OWNER \"$user\""
  fi
  env_set DB_HOST 127.0.0.1
  env_set DB_PORT "$PG_PORT"
  env_set DB_NAME "$name"
  env_set DB_USER "$user"
  env_set DB_PASSWORD "$password"
  ok "PostgreSQL on port $PG_PORT: database $name, role $user"
}

missing_lfs_asset() {
  local asset="$ROOT/src/gel_analyzer/static/gel_analyzer" file
  for file in "$asset/ml/gel_analysis.onnx" "$asset/ml/gel_analysis_webgpu.onnx" "$asset/ml/bands_2026-10-23.onnx" \
      "$asset/ml/sam2/sam2.1_t_encoder.onnx" "$asset/ml/sam2/sam2.1_t_decoder.onnx" \
      "$asset/js/vendor/onnxruntime/ort-wasm-simd-threaded.jsep.wasm"; do
    if [ ! -f "$file" ] || [ "$(stat -f %z "$file")" -lt 1048576 ]; then
      printf '%s' "$file"
      return 0
    fi
  done
}

lfs_models() {
  local missing
  missing="$(missing_lfs_asset)"
  [ -n "$missing" ] || return 0
  info "Incomplete browser asset: $missing. Fetching Git LFS files"
  (cd "$ROOT" && git lfs install --local >/dev/null && git lfs pull) ||
    fail "Could not fetch browser models. Check Git LFS access and try again."
  missing="$(missing_lfs_asset)"
  [ -z "$missing" ] || fail "Incomplete file after git lfs pull: $missing"
}

build_code() {
  title "Python environment"
  # Python 3.12 like the Docker image; --extra cpu is the Apple Silicon build of torch (MPS included).
  # A uv-managed interpreter, not Homebrew's: `brew upgrade` moves Homebrew's Python, which would break
  # the venv and drop the access to the external disk given to it (disk-access).
  (cd "$ROOT" && UV_PYTHON_PREFERENCE=only-managed uv sync --frozen --no-dev --extra cpu --python 3.12)
  ok ".venv ready"
  title "Stylesheet"
  (cd "$ROOT" && npm ci --no-audit --no-fund && npm run build:css)
  ok "output.css built"
}

prepare() { # same order as docker/entrypoint.sh (AGENTS.md §7)
  title "Database migrations, static files, seeds"
  mkdir -p "$MEDIA_ROOT" "$STATIC_ROOT" "$RUN_DIR" "$LOG_DIR"
  cd "$ROOT"
  "$VENV/python" manage.py migrate --noinput
  "$VENV/python" manage.py collectstatic --noinput --clear --ignore "input.css" --ignore "tokens.css" >/dev/null
  "$VENV/python" manage.py seed_groups
  "$VENV/python" manage.py seed_ladder_templates
  "$VENV/python" manage.py create_initial_users --from-env --skip-existing
  if shared_caddy; then publish_site; else public_site_port; fi
  ok "Application prepared"
}

# The commit the running install was built from. `update` used to compare the commit before and
# after its own pull: code that reached this folder another way (a merge made here, a pull by hand)
# was then "already up to date", never built, and served with the static files of the commit before.
deployed_file() { printf '%s/deployed-rev' "$RUN_DIR"; }
deployed_rev() { cat "$(deployed_file)" 2>/dev/null || true; }
mark_deployed() {
  mkdir -p "$RUN_DIR"
  git -C "$ROOT" rev-parse HEAD >"$(deployed_file)" 2>/dev/null || rm -f "$(deployed_file)"
}

# ───────────────────────── commands ─────────────────────────
install_folder() {
  [ "$(uname -s)" = Darwin ] || fail "This script is for macOS. On Windows: scripts/install.ps1"
  if [ -f "$ROOT/.git" ] && [ "${PHORESIS_ALLOW_WORKTREE:-0}" != 1 ]; then
    fail "This folder is a git worktree: install from the main checkout (the services would point at a temporary folder)."
  fi

  case "$ROOT/" in "$HOME/Documents/"* | "$HOME/Desktop/"* | "$HOME/Downloads/"*)
    fail "macOS keeps background services out of Documents, Desktop and Downloads: move this folder (e.g. ~/phoresis)."
    ;;
  esac
}

install_plan() {
  title "Phoresis installation plan"
  info "1. Check Homebrew tools and configure accounts in the private .env file."
  info "2. Prepare a local PostgreSQL database and dedicated Redis."
  info "3. Build Python dependencies and CSS, then stop this app's services."
  info "4. Apply migrations, collect static files, start services and check HTTPS."
  info "Data folder    $(env_get PHORESIS_DATA_DIR "$HOME/Library/Application Support/Phoresis")"
  if [ "${PHORESIS_SKIP_LFS:-0}" = 1 ]; then
    info "Skipping Git LFS. Band detection will be unavailable without local models."
  else
    info "Git LFS may download model files for band detection during installation."
  fi
  info "Wait for background jobs and verify a backup before reinstalling."
}

check_install_accounts() {
  local email password key
  for key in ADMIN PRIMARY_USER; do
    email="$(env_get "${key}_EMAIL")"
    password="$(env_get "${key}_PASSWORD")"
    if [ "$password" = change-me ]; then
      fail "Replace the example ${key}_PASSWORD in .env with a private password."
    fi
    if { [ -n "$email" ] && [ -z "$password" ]; } || { [ -z "$email" ] && [ -n "$password" ]; }; then
      fail "Set both ${key}_EMAIL and ${key}_PASSWORD in .env or leave both empty."
    fi
    if [ "$key" = ADMIN ] && [ -z "$email" ] && [ "$ASSUME_YES" = 1 ]; then
      fail "--yes needs an existing .env with ADMIN_EMAIL and ADMIN_PASSWORD (see .env.mac.example)"
    fi
  done
}

check_install_address() {
  local shared
  SOCLE_HOME="$(env_get PHORESIS_SOCLE_DIR "$HOME/mac_socle")"
  shared="$(env_get PHORESIS_SHARED_CADDY_DIR)"
  if [ -n "$shared" ] && [ ! -d "$shared" ]; then
    warn "Check PHORESIS_SHARED_CADDY_DIR in .env. The shared sites folder is missing."
    return 1
  fi
  if [ -n "$shared" ] && [ "$shared" != "$(socle_sites)" ]; then
    ok "Using the configured shared Caddy folder"
  elif [ -x "$SOCLE_HOME/bin/socle" ] && { [ -n "$shared" ] || [ "$(env_get PHORESIS_OWN_CADDY 0)" != 1 ]; }; then
    if ! socle_active; then
      warn "Shared Caddy is down. Check $SOCLE_HOME/bin/socle status before installing."
      return 1
    fi
    ok "Shared Caddy is running"
  else
    info "A dedicated Caddy will serve HTTPS on the configured or first free port."
  fi
}

check_install_database() {
  local name user occupied
  find_postgres
  ok "Local PostgreSQL detected on port $PG_PORT"
  name="$(env_get DB_NAME phoresis)"
  user="$(env_get DB_USER phoresis)"
  case "$name$user" in *[!A-Za-z0-9_]*) fail "Check DB_NAME and DB_USER in .env." ;; esac
  if [ -z "$(env_get DB_PASSWORD)" ]; then
    occupied="$(psql_admin -w -At -c "select 1 where exists (select 1 from pg_roles where rolname = '$user')
      or exists (select 1 from pg_database where datname = '$name')")" || fail "Check local PostgreSQL administrator access."
    [ -z "$occupied" ] || fail "Existing PostgreSQL role or database. Restore .env with DB_PASSWORD or choose unused DB_NAME and DB_USER."
  fi
}

cmd_doctor() {
  local issues=0 missing
  title "Preflight (read only)"
  install_plan
  title "Checks"
  (install_folder) || issues=1
  (check_install_accounts) || issues=1
  missing="$(missing_tools "${INSTALL_TOOLS[@]}")"
  if [ -n "$missing" ]; then
    warn "Install missing tools with brew install$missing and check npm on PATH."
    issues=1
  else
    ok "Required commands found"
  fi
  (export PGCONNECT_TIMEOUT=3; check_install_database) </dev/null || issues=1
  check_install_address || issues=1
  if ! git -C "$ROOT" rev-parse --verify --quiet '@{upstream}' >/dev/null 2>&1; then
    warn "Configure a Git upstream before running update."
  fi
  info "No changes made. See docs/INSTALL-MAC.md for setup and recovery."
  [ "$issues" = 0 ] || fail "Resolve the checks above, then run make mac-doctor again."
  ok "Preflight passed. For a first installation, run make mac-install."
}

cmd_install() {
  local preview=0
  local INSTALL_TOOLS=(uv caddy redis node postgresql@18)
  if [ "${PHORESIS_SKIP_LFS:-0}" != 1 ]; then INSTALL_TOOLS+=(git-lfs); fi
  ASSUME_YES=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) preview=1 ;;
      --help | -h) usage; return ;;
      --yes | -y) ASSUME_YES=1 ;;
      *) fail "Unknown option: $1 (scripts/mac/phoresis.sh --help)" ;;
    esac
    shift
  done
  if [ "$preview" = 1 ]; then cmd_doctor; return; fi
  install_folder
  install_plan
  check_install_accounts
  check_install_address

  title "Tools"
  need_brew "${INSTALL_TOOLS[@]}"
  # PHORESIS_SKIP_LFS=1: a trial install that does not need the ML models (band detection disabled).
  if [ "${PHORESIS_SKIP_LFS:-0}" = 1 ]; then
    warn "Git LFS skipped: ML models not fetched"
  else
    lfs_models
  fi
  ok "Tools present"

  title "Configuration ($ENV_FILE)"
  # Asked while .env names no admin, not only while there is no .env: a first run stopped at these
  # questions leaves an empty file, and a .env written beforehand (DB_PORT, DB_NAME) holds no account
  # either. Both used to install an app nobody could sign in to. Nothing already in .env is replaced.
  if [ ! -f "$ENV_FILE" ] || [ -z "$(env_get ADMIN_EMAIL)" ]; then
    [ -f "$ENV_FILE" ] || : >"$ENV_FILE"
    chmod 600 "$ENV_FILE"
    info "First install: the admin account, created at first start."
    local admin_email="" lab_email answer
    while [ -z "$admin_email" ]; do admin_email="$(ask "Admin email")"; done
    answer="$(ask_secret "Admin password")"
    env_set ADMIN_EMAIL "$admin_email"
    env_set ADMIN_PASSWORD "$answer"
    # Optional: the admin can create every other account in /admin/, and create_initial_users
    # skips a lab user that .env does not name.
    info "A second account, without admin rights, is optional: Enter to skip."
    lab_email="$(ask "Lab user email (optional)")"
    if [ -n "$lab_email" ]; then
      answer="$(ask_secret "Lab user password")"
      env_set PRIMARY_USER_EMAIL "$lab_email"
      env_set PRIMARY_USER_PASSWORD "$answer"
      answer="$(ask "Lab user full name" "Lab User")"
      env_set PRIMARY_USER_FULL_NAME "$answer"
    else
      info "No lab account: the admin creates accounts in the app, under /admin/."
    fi
  else
    info ".env exists: kept, missing values completed"
  fi
  chmod 600 "$ENV_FILE"
  env_default DJANGO_SETTINGS_MODULE phoresis.settings.prod
  env_default DJANGO_SECRET_KEY "$(random_secret 50)"
  env_default DJANGO_DEBUG false
  env_default PHORESIS_HOSTNAME phoresis.local
  # Without the socle, 443 belongs to whichever program took it first: Phoresis then answers on 8443.
  # Behind another app's Caddy (PHORESIS_SHARED_CADDY_DIR, see shared-caddy): that Caddy's port.
  # The socle runs on this Mac: be served by it, like every other app (one address without a port, one
  # authority to trust). PHORESIS_OWN_CADDY=1 in .env keeps a Caddy and a port of our own (shared-caddy off).
  local joined=0 port_before
  port_before="$(env_get PHORESIS_HTTPS_PORT)"
  SOCLE_HOME="$(env_get PHORESIS_SOCLE_DIR "$HOME/mac_socle")"
  if [ -z "$(env_get PHORESIS_SHARED_CADDY_DIR)" ] && [ "$(env_get PHORESIS_OWN_CADDY 0)" != 1 ] && socle_active; then
    env_set PHORESIS_SHARED_CADDY_DIR "$(socle_sites)"
    env_set PHORESIS_HTTPS_PORT 443
    joined=1
    info "The socle ($SOCLE_HOME) holds port 443: Phoresis is served by it"
  fi
  if [ -n "$(env_get PHORESIS_SHARED_CADDY_DIR)" ]; then env_default PHORESIS_HTTPS_PORT 443; fi
  env_default_port PHORESIS_HTTPS_PORT 443 8443 8444 8445
  env_default_port PHORESIS_WEB_PORT 8710 8711 8712
  env_default REDIS_HOST 127.0.0.1
  env_default_port REDIS_PORT 6390 6391 6392
  env_default REDIS_PASSWORD "$(random_secret 32)"
  env_default REDIS_DB_CELERY 0
  env_default REDIS_DB_CACHE 1
  env_default TZ Europe/Brussels
  env_default PHORESIS_MEDIA_HOT_QUOTA_GB 50
  env_default PHORESIS_MEDIA_MIN_FREE_GB 20
  env_default PHORESIS_BACKUP_KEEP 14
  # Staff and superusers set up an authenticator app at their first sign-in (accounts/docs/README.md).
  env_default PHORESIS_REQUIRE_2FA staff
  setup_database
  # Derived from the host names and the port, rewritten at each install so they follow a change.
  load_env
  write_host_settings
  load_env
  mkdir -p "$DATA_DIR" "$RUN_DIR" "$LOG_DIR" "$MEDIA_ROOT" "$AGENTS_DIR"
  ok "Data folder: $DATA_DIR"
  # Handed to the socle now, while nothing is stopped yet: a site or a name it refuses (its authority
  # only signs names of the local network) must not leave a running install without its services.
  if via_socle && ! (publish_site); then
    if [ "$joined" = 1 ]; then # .env as it was before this run
      env_set PHORESIS_SHARED_CADDY_DIR ""
      env_set PHORESIS_HTTPS_PORT "$port_before"
      load_env
      write_host_settings
    fi
    fail "Nothing was installed or stopped. Remove the name the socle refuses (scripts/mac/phoresis.sh extra-host remove NAME), or keep a Caddy of our own: PHORESIS_OWN_CADDY=1 in $ENV_FILE. Then re-run install."
  fi

  build_code

  title "Services"
  stop_services "$ALL_AGENTS"
  if shared_caddy; then drop_own_caddy; fi
  prepare
  local name
  for name in $ALL_AGENTS; do write_plist "$name"; done
  start_services
  ok "launchd agents loaded: start now and at every login"
  mark_deployed
  wait_ready

  title "Done"
  info "Verify with make mac-status. Follow the service log with make mac-logs."
  info "Open        $BASE_URL"
  if via_socle; then
    info "Certificate the socle's, one authority for every app of this Mac: scripts/mac/phoresis.sh trust"
  else
    info "Certificate scripts/mac/phoresis.sh trust   (once, so browsers accept it)"
  fi
  if ! shared_caddy && [ "$HTTPS_PORT" != 443 ]; then
    info "No port     another program holds 443. To be served by the socle, as https://$HOSTNAME_PUBLIC:"
    info "            scripts/mac/phoresis.sh shared-caddy use $SOCLE_HOME/var/sites"
  fi
  if [ -z "$ARCHIVE_ROOT" ]; then
    info "Storage     gels stay on this Mac. To move the oldest to an external disk:"
    info "            scripts/mac/phoresis.sh archive-disk \"/Volumes/<disk>/Phoresis/media\""
  fi
  info "macOS may show \"Background Items Added\": leave it allowed."
  info "A Mac mini that restarts alone needs automatic login (System Settings > Users & Groups)."
  printf '\n'
}

cmd_uninstall() {
  load_env
  title "Removing the Phoresis services ($LABEL_PREFIX)"
  stop_services "$ALL_AGENTS"
  local name
  for name in $ALL_AGENTS; do rm -f "$(plist_path "$name")"; done
  ok "launchd agents removed"
  if via_socle; then
    socle remove "${LABEL_PREFIX#local.}"
  elif shared_caddy && [ -f "$(shared_site_file)" ]; then
    rm -f "$(shared_site_file)"
    info "Site file removed from $SHARED_DIR: restart the app that runs the shared Caddy"
  fi
  info "Kept: $DATA_DIR (media, backups, logs), the database, $ENV_FILE"
  printf '\n'
}

cmd_stop() {
  load_env
  stop_services "$ALL_AGENTS"
  ok "Phoresis stopped (it starts again at the next login; uninstall to prevent that)"
}

cmd_start() {
  load_env
  start_services
  wait_ready
}

cmd_restart() {
  load_env
  title "Restarting Phoresis"
  stop_services
  prepare
  start_services
  wait_ready
}

cmd_update() {
  local release=0
  [ "${1:-}" = --release ] && release=1
  load_env
  title "Updating Phoresis"
  cd "$ROOT"
  [ -z "$(git status --porcelain --untracked-files=no)" ] || fail "Local changes in $ROOT: commit or discard them first"
  local after
  if [ "$release" = 1 ]; then
    git fetch --tags --quiet origin
    local tag
    tag="$(git tag --list 'v[0-9]*' --sort=-v:refname | head -1)"
    [ -n "$tag" ] || fail "No release tag found"
    git checkout --quiet "$tag"
    info "Release $tag"
  else
    git pull --ff-only --quiet
  fi
  after="$(git rev-parse HEAD)"
  # Against what is installed, not against the commit before the pull (see deployed_rev).
  if [ "$after" = "$(deployed_rev)" ] && [ "${PHORESIS_FORCE_UPDATE:-0}" != 1 ]; then
    ok "Already up to date ($(git describe --tags --always))"
    return 0
  fi
  if [ "${PHORESIS_SKIP_LFS:-0}" != 1 ]; then lfs_models; fi
  cmd_backup_quiet || warn "Backup before update failed: continuing"
  build_code
  stop_services
  prepare
  start_services
  mark_deployed
  wait_ready
  ok "Updated to $(git describe --tags --always)"
}

backup_dir() { # PHORESIS_BACKUP_DIR, else next to the media archive, else in the data folder
  if [ -n "${PHORESIS_BACKUP_DIR:-}" ]; then
    printf '%s' "$PHORESIS_BACKUP_DIR"
  elif [ -n "$ARCHIVE_ROOT" ]; then
    printf '%s/backups' "$(dirname "$ARCHIVE_ROOT")"
  else
    printf '%s/backups' "$DATA_DIR"
  fi
}

pg_tool() { # pg_tool pg_dump|pg_restore : the binary of the SERVER's major version
  # Several PostgreSQL versions can be installed side by side, and pg_dump refuses a newer server.
  local major dir
  major="$(PGPASSWORD="$DB_PASSWORD" psql -X -Atq -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
    -c 'show server_version_num' 2>/dev/null | cut -c1-2)"
  for dir in "/opt/homebrew/opt/postgresql@$major/bin" "/usr/local/opt/postgresql@$major/bin"; do
    if [ -n "$major" ] && [ -x "$dir/$1" ]; then
      printf '%s' "$dir/$1"
      return 0
    fi
  done
  printf '%s' "$1"
}

same_disk() { [ "$(stat -f %d "$1")" = "$(stat -f %d "$2")" ]; }

cmd_backup() {
  load_env
  title "Backup"
  local dest stamp snapshot keep
  dest="$(backup_dir)"
  # Never create a folder on a disk that is not there: the path would land on the system disk.
  volume_mounted "$dest" || fail "$(volume_of "$dest") is not connected: backup skipped"
  stamp="$(date '+%Y%m%d-%H%M%S')"
  snapshot="$dest/$stamp"
  mkdir -p "$snapshot" "$MEDIA_ROOT"
  if ! PGPASSWORD="$DB_PASSWORD" "$(pg_tool pg_dump)" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -Fc \
    -f "$snapshot/phoresis.dump.part" "$DB_NAME"; then
    rm -rf "$snapshot" # no half snapshot: the newest folder is always a complete one
    fail "pg_dump failed: nothing was backed up"
  fi
  mv "$snapshot/phoresis.dump.part" "$snapshot/phoresis.dump"
  (cd "$ROOT" && git describe --tags --always 2>/dev/null || echo unknown) >"$snapshot/VERSION"
  ok "Database: $snapshot/phoresis.dump ($(du -h "$snapshot/phoresis.dump" | cut -f1 | tr -d ' '))"
  if same_disk "$dest" "$MEDIA_ROOT"; then
    info "Media not copied: the backup folder is on the same disk as the media (set PHORESIS_BACKUP_DIR to another disk)"
  else
    # One mirror, not one copy per night: what is on this Mac, as it is now. Archived originals are
    # not in it (they already live on the archive disk, and only there).
    mkdir -p "$dest/media"
    rsync -a --delete "$MEDIA_ROOT/" "$dest/media/"
    ok "Media mirrored to $dest/media ($(du -sh "$dest/media" | cut -f1 | tr -d ' '))"
  fi
  keep="${PHORESIS_BACKUP_KEEP:-14}"
  # Snapshot folders are named by date: the oldest sort first.
  find "$dest" -mindepth 1 -maxdepth 1 -type d -name '20[0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]' | sort |
    awk -v keep="$keep" '{ lines[NR] = $0 } END { for (i = 1; i <= NR - keep; i++) print lines[i] }' |
    while IFS= read -r old; do rm -rf "$old"; done
  ok "Kept the last $keep database dumps in $dest"
}

cmd_backup_quiet() { (cmd_backup) >/dev/null; }

cmd_restore() {
  local snapshot="${1:-}" answer
  load_env
  [ -n "$snapshot" ] || fail "Usage: scripts/mac/phoresis.sh restore DIR   (a dated folder of $(backup_dir))"
  [ -f "$snapshot/phoresis.dump" ] || fail "$snapshot/phoresis.dump not found"
  title "Restore from $snapshot"
  warn "The database $DB_NAME is replaced by the dump. Media files are copied back, none is deleted."
  printf '    Type RESTORE to continue: '
  read -r answer
  [ "$answer" = RESTORE ] || fail "Cancelled"
  stop_services
  PGPASSWORD="$DB_PASSWORD" "$(pg_tool pg_restore)" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
    --clean --if-exists --no-owner "$snapshot/phoresis.dump"
  ok "Database restored"
  if [ -d "$(dirname "$snapshot")/media" ]; then
    mkdir -p "$MEDIA_ROOT"
    rsync -a "$(dirname "$snapshot")/media/" "$MEDIA_ROOT/"
    ok "Media copied back"
  fi
  prepare
  start_services
  wait_ready
}

cmd_extra_host() { # add or remove a name Phoresis answers to, besides PHORESIS_HOSTNAME
  local action="${1:-}" name kept="" found=0 item
  name="$(printf '%s' "${2:-}" | tr 'A-Z' 'a-z')"
  load_env
  case "$action" in
    list)
      info "Main name:   $HOSTNAME_PUBLIC"
      kept="$(extra_hostnames)"
      info "Extra names: ${kept:-(none)}"
      return
      ;;
    add | remove) ;;
    *) fail "Usage: scripts/mac/phoresis.sh extra-host add|remove NAME   |   extra-host list" ;;
  esac
  case "$name" in
    '' | *[!a-z0-9.-]* | .* | -*) fail "Give a host name or an IP address (letters, digits, dots, dashes), without https:// or a port" ;;
  esac
  [ "$name" != "$HOSTNAME_PUBLIC" ] || fail "$name is already the main name"
  for item in $(extra_hostnames); do
    if [ "$item" = "$name" ]; then found=1; else kept="$kept${kept:+,}$item"; fi
  done
  if [ "$action" = add ]; then
    [ "$found" = 0 ] || { ok "$name is already an extra name"; return; }
    kept="$kept${kept:+,}$name"
  else
    [ "$found" = 1 ] || fail "$name is not an extra name"
  fi
  local before="${PHORESIS_EXTRA_HOSTNAMES:-}"
  env_set PHORESIS_EXTRA_HOSTNAMES "$kept"
  load_env
  write_host_settings
  load_env
  if shared_caddy && ! (publish_site); then
    # Refused, and nothing was restarted: .env goes back to what the running services were started with.
    env_set PHORESIS_EXTRA_HOSTNAMES "$before"
    load_env
    write_host_settings
    if [ "$action" = add ] && via_socle; then
      fail "$name was not added. The socle's authority only signs names of the local network (.local, private addresses): for another name, keep a Caddy of our own (scripts/mac/phoresis.sh shared-caddy off)."
    fi
    fail "Nothing changed: the names are as they were"
  fi
  if loaded web; then
    # Django reads the allowed hosts at start, Caddy its site names and certificates.
    for item in $(shared_caddy || printf caddy) web; do boot_out "$item"; done
    start_services
    wait_ready
  fi
  if [ "$action" = add ] && via_socle; then
    ok "Phoresis now also answers on $(origin_of "$name"): the socle added the name to its certificate and reloaded"
  elif [ "$action" = add ] && shared_caddy; then
    ok "$name added: the shared Caddy serves it once restarted, with a certificate that includes it"
    shared_caddy_todo
  elif [ "$action" = add ]; then
    ok "Phoresis now also answers on $(origin_of "$name")"
    info "The certificate for that name is signed by the same local authority: scripts/mac/phoresis.sh trust"
  else
    ok "$name removed"
  fi
}

public_host_status() { # what the Mac itself can tell: the tunnel and Cloudflare are not asked
  public_site_port
  [ -n "$PUBLIC_PORT" ] || return 0
  if ! grep -q "^http://$PUBLIC_NAME:$PUBLIC_PORT {\$" "$(shared_site_file)" 2>/dev/null; then
    warn "https://$PUBLIC_NAME (public) is not in the site the socle serves: scripts/mac/phoresis.sh public-host set $PUBLIC_NAME"
  elif curl -fsS -o /dev/null --max-time 3 --resolve "$PUBLIC_NAME:$PUBLIC_PORT:127.0.0.1" "http://$PUBLIC_NAME:$PUBLIC_PORT/healthz/live/" 2>/dev/null; then
    ok "https://$PUBLIC_NAME ${DIM}(public: answers the tunnel on 127.0.0.1:$PUBLIC_PORT; the tunnel itself is not checked)${RESET}"
  else
    warn "https://$PUBLIC_NAME (public) does not answer on 127.0.0.1:$PUBLIC_PORT, where the tunnel calls it"
  fi
}

cmd_public_host() { # the name Phoresis is reached under from the Internet, through a tunnel to the socle
  local action="${1:-}" name before
  name="$(printf '%s' "${2:-}" | tr 'A-Z' 'a-z')"
  load_env
  before="${PHORESIS_PUBLIC_HOSTNAME:-}"
  case "$action" in
    status)
      if [ -z "$PUBLIC_NAME" ]; then
        info "No public name: Phoresis is reached on the local network only ($BASE_URL)"
      else
        info "Public name: $PUBLIC_NAME"
        public_host_status
      fi
      return
      ;;
    set)
      public_name_ok "$name" || fail "Give a plain public name (phoresis.example.org): letters, digits, dots and dashes, without https:// or a port, not a .local name and not a name Phoresis already has"
      via_socle || fail "A public name needs the socle: scripts/mac/phoresis.sh shared-caddy use $SOCLE_HOME/var/sites"
      PUBLIC_NAME="$name"
      public_site_port
      [ -n "$PUBLIC_PORT" ] || fail "Nothing changed"
      ;;
    off)
      [ -n "$before" ] || { ok "Phoresis has no public name"; return; }
      name=""
      ;;
    *) fail "Usage: scripts/mac/phoresis.sh public-host set NAME   |   public-host off   |   public-host status" ;;
  esac
  env_set PHORESIS_PUBLIC_HOSTNAME "$name"
  load_env
  write_host_settings
  load_env
  if shared_caddy && ! (publish_site); then
    # Refused, and nothing was restarted: .env goes back to what the running services were started with.
    env_set PHORESIS_PUBLIC_HOSTNAME "$before"
    load_env
    write_host_settings
    fail "Nothing changed: the socle serves what it served before"
  fi
  if loaded web; then
    boot_out web # Django reads its allowed hosts and trusted origins at start
    start_services
    wait_ready
  fi
  if [ -n "$name" ]; then
    ok "Phoresis now answers the tunnel as https://$name (the socle serves it on 127.0.0.1:$PUBLIC_PORT)"
    info "At Cloudflare: the Access application for $name FIRST, then the tunnel's route"
    info "$name -> http://127.0.0.1:$PUBLIC_PORT. A name published without Access is open to the whole Internet."
  else
    ok "Public name removed: Phoresis is reached on the local network only"
    info "Remove the tunnel's route at Cloudflare too."
  fi
}

cmd_archive_disk() {
  local path="${1:-}"
  load_env
  [ -n "$path" ] || fail "Usage: scripts/mac/phoresis.sh archive-disk \"/Volumes/<disk>/Phoresis/media\""
  case "$path" in /*) ;; *) fail "Give an absolute path" ;; esac
  volume_mounted "$path" || fail "$(volume_of "$path") is not connected"
  title "Media archive: $path"
  env_set PHORESIS_MEDIA_ARCHIVE_ROOT "$path"
  load_env
  (cd "$ROOT" && "$VENV/python" manage.py media_storage prepare)
  # The site changes with the archive (media not on this Mac are asked of Django): a shared Caddy
  # gets the new file now, and the socle reloads by itself.
  if shared_caddy; then publish_site; fi
  if loaded web; then
    # Django, Celery and Caddy all read the archive path at start.
    local name
    for name in caddy beat worker web; do boot_out "$name"; done
    start_services
    wait_ready
  fi
  (cd "$ROOT" && "$VENV/python" manage.py media_storage status)
  if volume_of "$path" | grep -q .; then
    info "External disk: allow the services to read it, once -> scripts/mac/phoresis.sh disk-access"
  fi
  info "Every night at 04:15, originals older than ${PHORESIS_MEDIA_ARCHIVE_MIN_AGE_DAYS:-30} days move there once"
  info "gels use more than ${PHORESIS_MEDIA_HOT_QUOTA_GB:-50} GB on this Mac. They exist only on that disk: back it up."
}

cmd_manage() {
  load_env
  cd "$ROOT"
  exec "$VENV/python" manage.py "$@"
}

cmd_logs() {
  load_env
  local name="${1:-web}"
  if [ "$name" = caddy ] && shared_caddy; then
    fail "Phoresis has no Caddy of its own here: read the log of the app that runs the shared one"
  fi
  [ -f "$LOG_DIR/$name.log" ] || fail "No log named $name in $LOG_DIR"
  exec tail -n 100 -F "$LOG_DIR/$name.log"
}

cmd_disk_access() {
  load_env
  title "Access to the external disk"
  info "macOS does not let a background service read an external disk until you allow it."
  info "Phoresis needs it for ONE program, its Python interpreter:"
  printf '\n      %s\n\n' "$(python_real)"
  info "The first time the service opens the disk, macOS asks whether \"$(basename "$(python_real)")\" may"
  info "access files on a removable volume: answer Allow. Nothing else is needed."
  info "Refused, or the question never came: System Settings > Privacy & Security >"
  info "Files and Folders > $(basename "$(python_real)") > switch \"Removable Volumes\" on."
  info "Then: scripts/mac/phoresis.sh restart"
  info "Asked again if that path changes (a new Python version after an update): status says so."
  info "Do NOT give Full Disk Access: it would let that Python read the whole Mac. macOS only"
  info "demands it for a Time Machine volume; put the archive on a volume of its own instead."
}

ca_cert() { printf '%s/caddy/caddy/pki/authorities/local/root.crt' "$DATA_DIR"; }

cmd_trust() {
  load_env
  local cert
  cert="$(ca_cert)"
  title "HTTPS certificate"
  if via_socle; then
    info "Phoresis is served by the socle: one local authority for every app of this Mac."
    info "A device that already opens another of its apps accepts $BASE_URL as it is."
    info "A new device: $SOCLE_HOME/bin/socle ca   (the authority, its fingerprint, a QR code)"
    return
  fi
  if shared_caddy; then
    info "Phoresis is served by another app's Caddy (site file in $SHARED_DIR):"
    info "the certificate comes from that app's local authority, not from Phoresis."
    info "A device that already trusts that app accepts $BASE_URL as it is;"
    info "a new device trusts that app's authority, the way that app documents it."
    return
  fi
  [ -f "$cert" ] || fail "$cert not found yet: start Phoresis and open $BASE_URL once"
  info "Phoresis signs its certificate with its own local authority. To trust it on this Mac"
  info "(asks for your password; run it yourself, the script does not use sudo):"
  printf '\n      sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain "%s"\n\n' "$cert"
  info "On another computer or a phone: copy that root.crt file there and trust it."
  info "Fingerprint: $(openssl x509 -in "$cert" -noout -fingerprint -sha256 | cut -d= -f2)"
}

cmd_status() {
  load_env
  title "Phoresis ($LABEL_PREFIX)"
  local name state pid
  for name in $SERVICES; do
    if ! [ -f "$(plist_path "$name")" ]; then
      warn "$(printf '%-8s' "$name") not installed"
    elif ! loaded "$name"; then
      warn "$(printf '%-8s' "$name") installed, stopped"
    else
      state="$(service_field "$name" state)"
      pid="$(service_field "$name" pid)"
      if [ "$state" = running ]; then
        ok "$(printf '%-8s' "$name") running ${DIM}(pid $pid)${RESET}"
      else
        warn "$(printf '%-8s' "$name") ${state:-?} (last exit: $(service_field "$name" "last exit code")) : scripts/mac/phoresis.sh logs $name"
      fi
    fi
  done
  if shared_caddy; then
    if [ -f "$(shared_site_file)" ]; then
      ok "caddy    $(via_socle && printf 'the socle serves it' || printf 'shared with another app') ${DIM}($(shared_site_file))${RESET}"
    else
      warn "caddy    shared, but $(shared_site_file) is missing: scripts/mac/phoresis.sh restart"
    fi
  fi
  if loaded nightly; then ok "nightly  02:30 backup, log rotation"; else warn "nightly  not loaded"; fi

  local head_rev
  head_rev="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || true)"
  if [ -n "$head_rev" ] && [ "$head_rev" != "$(deployed_rev)" ]; then
    warn "code     this folder is not at the commit that was installed: scripts/mac/phoresis.sh update"
  fi

  title "Access"
  if curl -fsS -o /dev/null --max-time 3 "http://127.0.0.1:$WEB_PORT/healthz/live/" 2>/dev/null; then
    ok "Django answers on 127.0.0.1:$WEB_PORT"
    # A whole page, with its static files: the health check passes without them.
    if ! curl -fsS -o /dev/null --max-time 5 -H "Host: $HOSTNAME_PUBLIC" "http://127.0.0.1:$WEB_PORT/welcome/" 2>/dev/null; then
      warn "The welcome page fails (scripts/mac/phoresis.sh logs web). After new code: scripts/mac/phoresis.sh update"
    fi
  else
    warn "Django does not answer on 127.0.0.1:$WEB_PORT"
  fi
  if curl -fsSk -o /dev/null --max-time 3 --resolve "$HOSTNAME_PUBLIC:$HTTPS_PORT:127.0.0.1" "$BASE_URL/healthz/live/" 2>/dev/null; then
    ok "$BASE_URL"
  else
    warn "$BASE_URL does not answer"
    if shared_caddy; then shared_caddy_todo; fi
  fi
  if [ -n "$PUBLIC_NAME" ]; then public_host_status; fi
  if pmset -g assertions 2>/dev/null | grep -Eq "caffeinate asserting on behalf of Process ID $(service_field web pid)([^0-9]|\$)"; then
    ok "Sleep prevented while Phoresis runs (on mains power)"
  else
    warn "Sleep not prevented (caffeinate only holds on mains power)"
  fi

  title "Storage"
  if [ -x "$VENV/python" ]; then
    (cd "$ROOT" && "$VENV/python" manage.py media_storage status 2>/dev/null |
      grep -v ' | phoresis_core.logging_config | ' | sed 's/^/    /') || warn "media_storage status failed"
  fi
  if [ -n "$ARCHIVE_ROOT" ]; then
    # This terminal may read the disk while the background service may not: ask the service.
    case "$(curl -fsS --max-time 5 "http://127.0.0.1:$WEB_PORT/healthz/" 2>/dev/null)" in
      *'"media_archive": "ready"'*) ok "The running service reads the archive disk" ;;
      *'"media_archive"'*) warn "The running service cannot use the archive disk. If it is plugged in: scripts/mac/phoresis.sh disk-access" ;;
    esac
  fi
  local dest last
  dest="$(backup_dir)"
  if ! volume_mounted "$dest"; then
    warn "Backups: $(volume_of "$dest") is not connected"
  else
    last="$(find "$dest" -mindepth 1 -maxdepth 1 -type d -name '20*' 2>/dev/null | sort | tail -1)"
    if [ -n "$last" ]; then ok "Last backup: $last"; else warn "No backup yet in $dest (scripts/mac/phoresis.sh backup)"; fi
  fi
  printf '\n'
}

# ───────────────────────── launchd entry points ─────────────────────────
perf_cores() { sysctl -n hw.perflevel0.physicalcpu 2>/dev/null || sysctl -n hw.physicalcpu; }

local_addresses() { # one site, every name it answers to: the .local one and the extra ones (a VPN name)
  local site="" name
  for name in $(all_hostnames); do
    site="$site${site:+, }$(origin_of "$name")"
  done
  printf '%s' "$site"
}

# The one source of every Phoresis site: ours (tls internal), the socle's (shared_tls) and the public
# one (public_site). Same rules for all; only the address, the first line and, with `tunnel`, what
# Django is told about the visitor differ.
#
# Django takes the visitor's address from X-Forwarded-For (accounts.security.client_ip for the
# sign-in lockout, phoresis_core.error_handling for the error log) and the scheme from
# X-Forwarded-Proto. On a local site Caddy writes both itself, from the connection, and discards
# what the client sent. On the public site the connection is the tunnel's (127.0.0.1, plain HTTP):
# the visitor's address is the one Cloudflare writes in CF-Connecting-IP, and the request was HTTPS
# up to Cloudflare. A local site never reads that header: any device of the network could write it.
told_to_django() { # told_to_django ADDRESS INDENT : the lines that replace what Caddy saw of the connection
  printf '\n%sheader_up X-Forwarded-For %s\n%sheader_up X-Real-IP %s\n%sheader_up X-Forwarded-Proto https' \
    "$2" "$1" "$2" "$1" "$2"
}

site_block() { # site_block ADDRESSES FIRST_DIRECTIVE [tunnel]
  local visitor auth_told="" fallback_told="" media_fallback="" proxy_told="
		header_up X-Real-IP {remote_host}"
  if [ "${3:-}" = tunnel ]; then
    visitor='{http.request.header.CF-Connecting-IP}'
    # Every request handed to Django says who the visitor is: the proxy, the media check, the archive.
    proxy_told="$(told_to_django "$visitor" "		")"
    auth_told="$(told_to_django "$visitor" "			")"
    fallback_told=" {$(told_to_django "$visitor" "				")
			}"
  fi
  if [ -n "$ARCHIVE_ROOT" ]; then
    # Not on this Mac: Django reads it from the archive disk (phoresis_core.media_tiers.serve_media).
    # Caddy never opens the external disk itself, so only Python needs macOS' permission for it.
    media_fallback="
		handle {
			rewrite * /media{uri}
			reverse_proxy 127.0.0.1:$WEB_PORT$fallback_told
		}"
  fi
  cat <<EOF
$1 {
	$2
	encode gzip zstd

	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options nosniff
		X-Frame-Options DENY
		Referrer-Policy strict-origin-when-cross-origin
		-Server
	}

	handle_path /static/* {
		root * "$STATIC_ROOT"
		file_server {
			precompressed gzip
		}
	}

	# Media, to signed-in users only (Django is asked first: accounts.views.media_auth_view):
	# this Mac first, then the archive disk (phoresis_core/media_tiers.py).
	handle_path /media/* {
		forward_auth 127.0.0.1:$WEB_PORT {
			uri /api/auth/media/$auth_told
		}
		@here file {
			root "$MEDIA_ROOT"
		}
		handle @here {
			root * "$MEDIA_ROOT"
			file_server
		}$media_fallback
	}

	reverse_proxy 127.0.0.1:$WEB_PORT {
		health_uri /healthz/live/
		health_interval 10s
		health_timeout 5s
		health_status 200$proxy_told
	}
}
EOF
}

write_caddyfile() { # our own Caddy: its options, then the site with a certificate of its own authority
  {
    cat <<EOF
# Generated at each start by scripts/mac/phoresis.sh (run caddy): edit the script, not this file.
{
	admin off
	persist_config off
	skip_install_trust
	auto_https disable_redirects
	log {
		format console
		level WARN
	}
}

EOF
    site_block "$(local_addresses)" "tls internal"
  } >"$RUN_DIR/Caddyfile"
}

# ───────────────────────── shared Caddy ─────────────────────────
# One program only can hold port 443. On a Mac that has the socle (~/mac_socle: one Caddy, one local
# authority, a folder of sites), Phoresis hands it a site file instead of running a Caddy of its own:
# `install` does it when the socle runs, `shared-caddy use` at any time. Through `socle add`, which
# also puts our names in its certificate and reloads; a folder that is not the socle's gets the file
# alone, and its Caddy has to be restarted by hand. Phoresis is then https://phoresis.local, no port.
publish_site() { # hand our site to the shared Caddy; 1 when the socle refuses it (nothing changed there)
  local file new
  file="$(shared_site_file)"
  [ -d "$SHARED_DIR" ] || fail "$SHARED_DIR not found (PHORESIS_SHARED_CADDY_DIR): scripts/mac/phoresis.sh shared-caddy off, or put it back"
  # A public name that cannot be served never keeps the local site from being handed over.
  public_site_port
  new="$(printf '# Written by %s (shared-caddy): edit the script, not this file.\n' "$ROOT/scripts/mac/phoresis.sh"
    site_block "$(local_addresses)" "import shared_tls"
    if [ -n "$PUBLIC_PORT" ]; then
      printf '\n# The public site (public-host): the same rules, for the tunnel that runs on this Mac.\n'
      site_block "http://$PUBLIC_NAME:$PUBLIC_PORT" "import public_site" tunnel
    fi)"
  if via_socle; then
    # The socle validates the site with the ones in place, adds our names to its certificate and
    # reloads without a cut. It does nothing when both are already there.
    local draft="$RUN_DIR/site.caddy" handed=0
    mkdir -p "$RUN_DIR"
    (umask 077 && printf '%s\n' "$new" >"$draft")
    socle add "${LABEL_PREFIX#local.}" --site "$draft" --names "$(all_hostnames | tr -s ' ' | sed -e 's/ $//' -e 's/ /,/g')" || handed=1
    rm -f "$draft"
    [ "$handed" = 0 ] || warn "The socle refused the site of Phoresis (its message is above): it serves what it served before"
    if [ "$handed" = 0 ] && [ -n "$PUBLIC_PORT" ]; then
      info "Public site handed to the socle: https://$PUBLIC_NAME, through the tunnel to 127.0.0.1:$PUBLIC_PORT"
    fi
    return "$handed"
  fi
  if [ -f "$file" ] && [ "$(cat "$file")" = "$new" ]; then return 0; fi
  (umask 077 && printf '%s\n' "$new" >"$file.tmp" && mv "$file.tmp" "$file") || return 1
  info "Site file written: $file"
}

shared_caddy_todo() {
  if via_socle; then return 0; fi # publish_site handed the names to the socle, which reloaded
  info "The shared Caddy reads site files when it starts, and its certificate must hold every name"
  info "($(all_hostnames | tr -s ' ' | sed -e 's/ $//' -e 's/ /, /g')): add them the way that app documents it,"
  info "then restart it. The socle needs none of this: shared-caddy use $SOCLE_HOME/var/sites"
}

drop_own_caddy() {
  if [ -f "$(plist_path caddy)" ] || loaded caddy; then
    boot_out caddy
    rm -f "$(plist_path caddy)"
    info "Phoresis' own Caddy removed (the shared one serves it)"
  fi
}

cmd_shared_caddy() {
  local action="${1:-}" dir="${2:-}" port="${3:-443}"
  load_env
  case "$action" in
    status)
      if shared_caddy; then
        info "Shared: site file $(shared_site_file), port $HTTPS_PORT, $BASE_URL"
      else
        info "Not shared: Phoresis runs its own Caddy on $BASE_URL"
      fi
      ;;
    use)
      [ -n "$dir" ] || fail "Usage: scripts/mac/phoresis.sh shared-caddy use DIR [PORT]   (the socle: ~/mac_socle/var/sites)"
      [ -d "$dir" ] || fail "$dir is not a folder: give the one the shared Caddy reads its sites from"
      case "$port" in '' | *[!0-9]*) fail "PORT is the HTTPS port of the shared Caddy (443)" ;; esac
      dir="$(cd "$dir" && pwd -P)"
      title "Phoresis behind the shared Caddy"
      local dir_before="$SHARED_DIR" port_before="$HTTPS_PORT" own_before="${PHORESIS_OWN_CADDY:-}"
      env_set PHORESIS_SHARED_CADDY_DIR "$dir"
      env_set PHORESIS_HTTPS_PORT "$port"
      env_set PHORESIS_OWN_CADDY 0
      load_env
      write_host_settings
      load_env
      if ! (publish_site); then # before our own Caddy goes: a refusal leaves Phoresis as it was
        env_set PHORESIS_SHARED_CADDY_DIR "$dir_before"
        env_set PHORESIS_HTTPS_PORT "$port_before"
        env_set PHORESIS_OWN_CADDY "$own_before"
        load_env
        write_host_settings
        fail "Nothing changed: Phoresis is still $(origin_of "$HOSTNAME_PUBLIC")"
      fi
      drop_own_caddy
      if loaded web; then
        boot_out web # Django reads its allowed hosts and trusted origins at start
        start_services
      fi
      ok "Phoresis is now $BASE_URL, served by the Caddy that reads $dir"
      shared_caddy_todo
      ;;
    off)
      shared_caddy || fail "Phoresis already runs its own Caddy"
      title "Phoresis back on its own Caddy"
      port="$(pick_port 443 8443 8444 8445)" || exit 1 # before anything is removed
      if via_socle; then
        socle remove "${LABEL_PREFIX#local.}"
      else
        rm -f "$(shared_site_file)"
        info "Site file removed: restart the app that runs the shared Caddy, so it stops serving this name"
      fi
      env_set PHORESIS_SHARED_CADDY_DIR ""
      env_set PHORESIS_OWN_CADDY 1 # or the next install would join the socle again
      env_set PHORESIS_HTTPS_PORT "$port"
      load_env
      write_host_settings
      load_env
      write_plist caddy
      if loaded web; then
        boot_out web
        start_services
        wait_ready
      fi
      ok "Phoresis is now $BASE_URL (scripts/mac/phoresis.sh trust)"
      ;;
    *) fail "Usage: scripts/mac/phoresis.sh shared-caddy use DIR [PORT]   |   shared-caddy off   |   shared-caddy status" ;;
  esac
}

lan_ip() { # address of the default route's interface, 127.0.0.1 when offline
  local iface ip=""
  iface="$(route -n get default 2>/dev/null | awk '/interface:/ { print $2 }')"
  [ -n "$iface" ] && ip="$(ipconfig getifaddr "$iface" 2>/dev/null || true)"
  printf '%s' "${ip:-127.0.0.1}"
}

run_mdns() { # announce <hostname>.local on the network; re-announce when the address changes
  case "$HOSTNAME_PUBLIC" in *.local) ;; *)
    echo "mdns: $HOSTNAME_PUBLIC is not a .local name, nothing to announce"
    exec sleep 86400
    ;;
  esac
  local ip current child=""
  trap '[ -n "$child" ] && kill "$child" 2>/dev/null; exit 0' TERM INT
  ip=""
  while :; do
    current="$(lan_ip)"
    if [ "$current" != "$ip" ] || ! kill -0 "$child" 2>/dev/null; then
      [ -n "$child" ] && kill "$child" 2>/dev/null && wait "$child" 2>/dev/null
      ip="$current"
      echo "mdns: $(date '+%Y-%m-%d %H:%M:%S') announcing $HOSTNAME_PUBLIC -> $ip (port $HTTPS_PORT)"
      dns-sd -P Phoresis _https._tcp local "$HTTPS_PORT" "$HOSTNAME_PUBLIC" "$ip" >/dev/null 2>&1 &
      child=$!
    fi
    sleep 30 &
    wait $! || true
  done
}

run_nightly() {
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') nightly ==="
  (cmd_backup) || echo "nightly: backup failed"
  local file
  for file in "$LOG_DIR"/*.log; do
    [ -f "$file" ] || continue
    # copy-truncate: the services keep their (append-mode) file open
    if [ "$(stat -f %z "$file")" -gt $((20 * 1024 * 1024)) ]; then
      cp -f "$file" "$file.1" && : >"$file"
    fi
  done
  case "${PHORESIS_AUTO_UPDATE:-off}" in
    release) (cmd_update --release) || echo "nightly: update failed" ;;
    branch) (cmd_update) || echo "nightly: update failed" ;;
  esac
}

cmd_run() {
  local role="${1:-}"
  load_env
  mkdir -p "$RUN_DIR" "$LOG_DIR" "$MEDIA_ROOT"
  cd "$ROOT"
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') starting $role ==="
  case "$role" in
    redis)
      mkdir -p "$DATA_DIR/redis"
      # The password goes in a 0600 file, never on the command line (ps shows arguments).
      cat >"$RUN_DIR/redis.conf" <<EOF
bind 127.0.0.1
port $REDIS_PORT
requirepass "$REDIS_PASSWORD"
dir "$DATA_DIR/redis"
appendonly yes
save 60 1000
daemonize no
EOF
      exec redis-server "$RUN_DIR/redis.conf"
      ;;
    web)
      # No system sleep on mains power while the app runs; ends with this PID, even killed.
      caffeinate -s -w $$ >/dev/null 2>&1 &
      export GUNICORN_BIND="127.0.0.1:$WEB_PORT"
      export GUNICORN_WORKERS="${GUNICORN_WORKERS:-$(perf_cores)}"
      exec "$VENV/gunicorn" -c "$ROOT/docker/gunicorn.conf.py" phoresis.wsgi:application
      ;;
    worker)
      local cores
      cores="$(perf_cores)"
      exec "$VENV/celery" -A phoresis_core.celery_app worker --loglevel=info -Q default,heavy \
        --concurrency="${PHORESIS_WORKER_CONCURRENCY:-$((cores > 4 ? cores / 2 : 2))}"
      ;;
    beat)
      exec "$VENV/celery" -A phoresis_core.celery_app beat --loglevel=info --schedule "$RUN_DIR/celerybeat-schedule"
      ;;
    caddy)
      write_caddyfile
      # Its own data folder: this Caddy's local authority and certificates never mix with another app's.
      export XDG_DATA_HOME="$DATA_DIR/caddy" XDG_CONFIG_HOME="$DATA_DIR/caddy/config"
      exec caddy run --config "$RUN_DIR/Caddyfile" --adapter caddyfile
      ;;
    mdns) run_mdns ;;
    nightly) run_nightly ;;
    *) fail "Unknown role: $role" ;;
  esac
}

case "$COMMAND" in
  doctor) [ "$#" = 0 ] || fail "Usage: make mac-doctor"; cmd_install --dry-run ;;
  install) cmd_install "$@" ;;
  uninstall) cmd_uninstall ;;
  start) cmd_start ;;
  stop) cmd_stop ;;
  restart) cmd_restart ;;
  status) cmd_status ;;
  update) cmd_update "$@" ;;
  logs) cmd_logs "$@" ;;
  backup) cmd_backup ;;
  restore) cmd_restore "$@" ;;
  archive-disk) cmd_archive_disk "$@" ;;
  extra-host) cmd_extra_host "$@" ;;
  shared-caddy) cmd_shared_caddy "$@" ;;
  public-host) cmd_public_host "$@" ;;
  storage) cmd_manage media_storage "$@" ;;
  manage) cmd_manage "$@" ;;
  trust) cmd_trust ;;
  disk-access) cmd_disk_access ;;
  run) cmd_run "$@" ;;
  -h | --help | help | "") usage ;;
  *) fail "Unknown command: $COMMAND (scripts/mac/phoresis.sh --help)" ;;
esac
