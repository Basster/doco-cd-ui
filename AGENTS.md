# AGENTS.md

Read-only Flask + Jinja web UI (Python, htmx, no JavaScript build step, no
database) for the doco-cd REST API. The UI only sends `GET` requests; keep it
that way unless explicitly asked.

## Commands

```sh
make sync       # create .venv with all deps (incl. dev group)
make test       # run the test suite (TEST=path/to/test.py::name for one test)
make lint       # ruff check
make format     # ruff format
make check      # lint + format check + tests (same checks as CI)
```

Dev stack (`compose.yaml`: doco-cd API + this UI with live reload):

```sh
make up         # docker compose up -d --build; UI at http://localhost:8080 (admin / dev)
make logs       # tail stack logs
make seed       # commit dev/sample-stack/ so doco-cd redeploys it (new run)
make down       # stop the stack
make clean      # stop stack, remove volumes, sample deployment, caches, and .venv
```

doco-cd in the dev stack deploys `dev/sample-stack/` (Compose project
`doco-ui-sample`, including a scheduled job) from a local Git repository that
the `seed` service creates, so all pages have real data.

The equivalent direct commands (no Make):

```sh
uv sync                  # create .venv (all deps, incl. dev group)
uv run pytest             # tests
uv run ruff check .       # lint
uv run ruff format .      # format
```

- Python 3.15 (`.python-version`); toolchain via uv (`uv.lock` is committed).
- CI (`.github/workflows/ci.yml`) runs `uv sync --locked`, `ruff check`,
  `ruff format --check`, and `pytest -q` directly (not via make) on pushes to
  `main` and on PRs. It then builds the multi-arch Docker image; only a
  release (see [Releases](#releases)) pushes it to ghcr.io.
- Run a single test: `make test TEST=tests/test_views.py::test_name`.
- Ruff: line-length 100, rules E/F/I/B/UP/S/SIM; `tests/*` ignores S101/S105/S106.

## Architecture

- `doco_ui/__init__.py` — app factory `create_app()`, security headers and a
  strict Content-Security-Policy. Exits with a readable message on config
  errors.
- `doco_ui/config.py` — frozen `Settings` dataclass from env vars. Any
  secret can instead come from `<NAME>_FILE` (e.g. `UI_PASSWORD_FILE`) for
  Docker secrets; setting both `NAME` and `NAME_FILE` is a config error.
- `doco_ui/doco_client.py` — the only HTTP client to doco-cd (`/v1/api`),
  auth via `x-api-key` header. All failures raise subclasses of `DocoError`
  (`DocoUnreachable`, `DocoUnauthorized`, `DocoForbidden`, `DocoNotFound`).
- `doco_ui/models.py` — view models built via explicit field allowlists from
  raw API payloads. **Never pass raw API payloads to templates.**
- `doco_ui/views.py` — every resource is served twice: as a full page
  (`/runs`) and as an htmx fragment (`/partials/runs`) that renders the same
  partial template. Both paths must keep working (no-JavaScript fallback).
  Partials always answer `200` because htmx only swaps 2xx responses; errors
  are rendered inside the fragment, only full pages return `404`.
- `doco_ui/managed.py` — `ManagedProjectDetector` marks which Compose projects doco-cd
  deployed. `GET /projects` has no labels, so it inspects each project
  (`GET /project/{name}`, in parallel) for `cd.doco.*` labels and caches the
  result in memory for `PROJECT_CACHE_SECONDS` (default 60; doco-cd sends no
  cache headers), failed lookups for at most 5 s. Views filter with
  `Project.possibly_managed` so a failed lookup never hides a project.
- `doco_ui/auth.py` — HTTP Basic Auth for everything except `/healthz`
  (`PUBLIC_ENDPOINTS`).
- `doco_ui/formatting.py` — Jinja filters.

## Conventions

- Keep templates free of raw API field access; add the field to the model's
  allowlist instead (raw Docker inspection data can contain secrets).
- Template structure: `views.render()` renders `templates/page.html` (which
  extends `base.html`) and includes one `templates/partials/*.html`. Partials
  are standalone fragments: they never use `{% extends %}` and import macros
  with `{% import "macros.html" as m with context %}`.
- The refreshable part of a partial carries `{{ m.live() }}`. It renders
  `id="live"` plus the htmx polling attributes, and the refresh picks that
  element via `hx-select="#live"`. Without it the page silently stops
  refreshing.
- The CSP only allows scripts and styles from `/static`: no inline
  `<script>`, no `style="..."` attributes, no `hx-on:*` handlers. Put styles
  in `doco_ui/static/app.css`. htmx and Pico CSS are vendored in
  `doco_ui/static/vendor/`.

## Testing

- `tests/conftest.py` mocks the doco-cd API with `respx`
  (`router.get(...).respond(200, json=...)`); fixtures: `settings`,
  `doco` (mock router), `app` (Flask app), `auth_headers`,
  `http` (pre-authenticated Flask test client).
- Tests construct the app via the `settings` fixture (a `Settings` dataclass,
  never env vars) and use the pre-authenticated `http` test client.

## Commits

- Use [Conventional Commits](https://www.conventionalcommits.org/):
  `<type>(<optional scope>): <summary>`, e.g. `feat(projects): ...`,
  `fix: ...`, `refactor: ...`, `docs: ...`, `chore(release): vX.Y.Z`.
- Common types: `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `ci`,
  `build`, `style`, `perf`. Mark breaking changes with `!` (e.g. `feat!:`)
  or a `BREAKING CHANGE:` footer.
- PRs are squash-merged, so the PR title becomes the commit on `main`;
  `.github/workflows/pr-title.yml` checks that it is a Conventional Commit.

## Releases

Releases are automated with
[release-please](https://github.com/googleapis/release-please-action)
(`release-please-config.json`, `.release-please-manifest.json`):

- On every push to `main`, CI updates the release PR
  `chore(release): vX.Y.Z`. It bumps the version in `pyproject.toml`,
  `uv.lock`, and the manifest and adds the release notes to `CHANGELOG.md`.
- Merging the release PR creates the `vX.Y.Z` tag and the GitHub Release, and
  CI pushes the image to ghcr.io as `X.Y.Z`, `X.Y`, and `latest`.
- Versions follow SemVer and come from the commit types: `feat` bumps the
  minor version, `fix`/`perf` the patch version. Before 1.0.0 a breaking change
  bumps only the minor version (`bump-minor-pre-major`).
- `feat`, `fix`, `perf`, `revert`, and `docs` appear in the changelog; other
  types are hidden. Write commit summaries for that audience.
- Never bump versions, edit released `CHANGELOG.md` entries, or create `v*`
  tags by hand; to force a version, add a `Release-As: X.Y.Z` footer to a
  commit.

## Security

- The UI handles credentials (Basic Auth, API key) and renders raw Docker
  configuration: never log secrets or full payloads.
- `/healthz` must stay unauthenticated (used by the Dockerfile `HEALTHCHECK`);
  everything else goes through `init_auth`.