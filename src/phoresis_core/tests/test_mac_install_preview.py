"""Mac setup checks with temporary credentials and fake local tools."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS service setup")


@pytest.fixture
def preview(tmp_path):
    root = Path(__file__).resolve().parents[3]
    binary = tmp_path / "bin"
    binary.mkdir()
    target = tmp_path / "scripts/mac/phoresis.sh"
    target.parent.mkdir(parents=True)
    shutil.copy(root / "scripts/mac/phoresis.sh", target)
    shutil.copy(root / "Makefile", tmp_path)
    for name in ("node", "npm", "caddy", "uv", "brew", "redis-server", "git-lfs", "blastn", "launchctl"):
        stub = binary / name
        stub.write_text('#!/bin/bash\ntouch "$HOME/changed"\nexit 1\n')
        stub.chmod(0o700)
    for name, body in {
        "find": "echo vector.control",
        "pg_isready": "exit 0",
        "psql": (
            'echo "$*" >>"$HOME/queries"\n'
            'case "$*" in *"show server_version_num"*) echo 180001 ;; '
            '*"select 1"*) echo "${OCCUPIED:-}" ;; *) exit 2 ;; esac'
        ),
    }.items():
        tool = binary / name
        tool.write_text("#!/bin/bash\n" + body + "\n")
        tool.chmod(0o700)
    env = tmp_path / ".env"
    env.write_text("DB_PORT=5433\nADMIN_EMAIL=admin@example.org\nADMIN_PASSWORD=sample-private\n")
    env.chmod(0o600)

    def run(action, **extra):
        original = env.read_bytes()
        result = subprocess.run(  # noqa: S603
            ["/usr/bin/make", action],
            cwd=tmp_path,
            env={
                "PATH": f"{binary}:/usr/bin:/bin",
                "HOME": str(tmp_path),
                **extra,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        assert env.read_bytes() == original
        assert "sample-private" not in result.stdout + result.stderr
        assert not (tmp_path / "changed").exists()
        return result

    return run


@pytest.mark.parametrize("command", ["mac-preview", "mac-doctor"])
def test_preview_does_not_change_anything(preview, command):
    result = preview(command)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "No changes made" in result.stdout and "5433" in result.stdout


def test_existing_database_without_credentials_is_reported(preview):
    result = preview("mac-preview", OCCUPIED="1")
    assert result.returncode != 0
    assert "Restore .env with DB_PASSWORD" in result.stderr


def test_incomplete_admin_is_rejected_before_installation(preview, tmp_path):
    (tmp_path / ".env").write_text("ADMIN_EMAIL=admin@example.org\n")
    result = preview("mac-install", ARGS="--yes")
    assert result.returncode != 0
    assert "ADMIN_PASSWORD" in result.stderr
    assert not (tmp_path / "queries").exists()
