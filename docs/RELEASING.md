# Releasing Code Compass

Code Compass is developed as four workspace packages (`packages/core`, `mcp`, `server`
and `cli`) but published to PyPI as **one** package, **`code-compass`**. Its wheel is built
from `packages/cli` and bundles the other three (`packages/cli/hatch_build.py`), including
the web UI that `make web-static` exports into `compass_server/static`. Users install it
with `uv tool install code-compass` or `pipx install code-compass`.

Because the wheel bundles the other packages, `packages/cli/pyproject.toml` lists their
third-party dependencies too. When you add or change a dependency in `core`, `mcp` or
`server`, copy it there; `python scripts/release_version.py check` (run by CI) fails until
you do. Only the wheel is published; an sdist cannot carry the sibling folders.

## Versioning

[Semantic Versioning](https://semver.org): `MAJOR.MINOR.PATCH`, tagged `vMAJOR.MINOR.PATCH`.

- While the version is `0.x`, a **minor** bump (`0.2.0` → `0.3.0`) may break the CLI flags,
  MCP tool names or JSON shapes; a **patch** bump (`0.2.0` → `0.2.1`) is fixes only.
- `1.0.0` is the promise that those stay stable until `2.0.0`.
- Pre-releases are `0.4.0rc1` (tag `v0.4.0rc1`); PyPI and GitHub mark them as pre-releases,
  and `uv tool install code-compass` skips them unless asked.
- The index format has its own number (`SCHEMA_VERSION` in
  `compass_core/index/metadata.py`). When a release bumps it, say so in the release notes:
  users must re-run `compass ingest`.

## Cutting a release

The steps use `0.4.0` as an example; put the version you are releasing in its place.

1. On a branch from `main`, set the version of `code-compass` and refresh the lockfile:

   ```bash
   python scripts/release_version.py set 0.4.0
   uv lock
   ```

2. Open a PR titled `Release 0.4.0` and merge it once CI is green. CI already builds the
   wheel and smoke-tests it on Linux with Python 3.11 and 3.13. To check macOS too, run
   *Actions → macOS → Run workflow* on the branch (it also runs every Monday on `main`).
3. Tag the merge commit on `main` and push the tag:

   ```bash
   git checkout main && git pull
   git tag v0.4.0
   git push origin v0.4.0
   ```

The tag starts `.github/workflows/release.yml`, which:

1. checks the tag matches the version of `code-compass`,
2. runs all of CI (lint, types, tests, web build, wheel build, smoke tests on Linux),
3. publishes the wheel to PyPI through Trusted Publishing (no API token is stored),
4. creates a GitHub release with generated notes and the wheel attached.

If any step fails nothing is published. Do not re-run the old run; fix it on `main`, delete the tag
(`git push --delete origin v0.4.0 && git tag -d v0.4.0`) and tag again. A version that
reached PyPI can never be uploaded again; release the fix as the next patch version.

## One-time setup (before the first release)

**PyPI**: sign in at https://pypi.org, open
https://pypi.org/manage/project/code-compass/settings/publishing/ and add a trusted
publisher (GitHub):

| Field | Value |
|---|---|
| Owner | `NIKU-SINGH` |
| Repository name | `code-compass` |
| Workflow name | `release.yml` |
| Environment name | `pypi` |

Remove any publisher there that is not this repository: a publisher can upload even when
its owner is no longer a collaborator.

Do not add this same publisher to `compass-code` as well: with both in place, uploads to
`code-compass` failed with `403 OIDC scoped token is not valid for project`.

An earlier owner published and deleted files on this project, up to 0.2.0. PyPI never
accepts a deleted filename again, so our versions here start at 0.3.0.

**GitHub**: in the repository's *Settings → Environments*, create an environment named
`pypi`. Optionally add yourself as a required reviewer, so every publish waits for your
approval.

## The old name, `compass-code`

Version 0.1.0 was published as `compass-code`. Keep that PyPI project, so nobody else can
take the name. Both packages install the same `compass` command and modules, so users must
remove the old one first:

```bash
uv tool uninstall compass-code
uv tool install code-compass
```

## Checking a build locally

```bash
make install-web && make web-static     # bundle the web UI into compass_server
uv build --wheel packages/cli -o dist   # the one wheel, with every package inside
scripts/smoke_test.sh dist 3.11         # install it fresh and run every command
```
