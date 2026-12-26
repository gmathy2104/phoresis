# Contributing to Phoresis

Read [AGENTS.md](AGENTS.md) and use the [development guide](docs/DEVELOPMENT.md)
to create an isolated checkout. Use synthetic fixtures. Keep credentials, uploads,
database snapshots, logs and private deployment configuration outside Git.

## Before opening a pull request

1. Run [the checks](docs/DEVELOPMENT.md#verification) for the code you changed.
   For an editor change, exercise the browser with the actual local assets.
2. Review `git diff --check` and `git diff --cached --stat`. Inspect model changes
   with `git lfs ls-files -s`. Include provenance and license for any new artifacts.
3. Use a focused branch and a Conventional Commit such as `fix(ui): preserve focus
   on close`. Describe the affected installations, test environment, remaining
   limitations and any migration or recovery requirements in the pull request.
4. Review the [CI workflow](.github/workflows/ci.yml). It runs Ruff checks, the
   frontend build, pytest with PostgreSQL and Redis, a CPU image build and Trivy.
   A successful CPU build leaves Windows, CUDA and native Mac behavior to verify separately.

## Documentation

Update the owning guide with each behavior change. Keep the [README](README.md) as
the entry point. Link to commands and source files instead of duplicating version
numbers, test counts or installer instructions. Keep historical release notes,
plans and specifications identifiable as such. Use only synthetic or explicitly
approved content for screenshots. See [image guidance](docs/images/README.md).

## Release flow

The [release configuration](.github/release-please-config.json) maps commit types
to release notes. The release PR is distinct from a feature PR. Follow
[the release checklist](docs/DEPLOYMENT.md#publishing-a-release) to verify tags,
published CPU images and the SBOM. The Mac can follow a branch or a tag.

## Scheduled backups

[Windows backup, restore and scheduling](docs/DEPLOYMENT.md#backup-and-recovery)
and [Mac nightly backups](docs/INSTALL-MAC.md#backups) have different formats
and retention. Check the intended host before running any maintenance command.
