# doco-cd UI

A small, read-only web UI for [doco-cd](https://doco.cd/latest/) | [doco-cd @ GitHub](https://github.com/kimdre/doco-cd).
It runs as a separate container next to doco-cd and shows:

- **Dashboard**: doco-cd health, running projects, recent failures, sync status, upcoming jobs
- **Projects**: Compose projects with container state, health, image and deployed commit.
  By default only projects deployed by doco-cd are listed (detected by their
  `cd.doco.*` container labels, cached for `PROJECT_CACHE_SECONDS`); switch to *All projects* to
  see every Compose project on the host
- **Stacks**: Swarm stacks and services (when Docker runs in Swarm mode)
- **Runs**: deployment runs with status/trigger filters and details
- **Jobs**: scheduled jobs with their next and last run
- **Sync windows**: whether deployments are currently allowed or blocked

Pages are rendered on the server (Flask + Jinja) and refresh themselves in
place with [htmx](https://htmx.org). There is no JavaScript build step, no
database and no state: every request reads live data from doco-cd.

## How it works

The UI talks only to the doco-cd [REST API](https://doco.cd/latest/Endpoints/REST-API/)
(`/v1/api`) with an API key. It does **not** need the Docker socket.

```
browser ──Basic Auth──▶ doco-cd-ui ──x-api-key──▶ doco-cd ──▶ Docker
```

## Requirements

**doco-cd v0.134.0 or later.** That release introduced `API_KEYS` with roles,
which lets you give the UI a read-only key (`inspect` role). Tested with
doco-cd v0.140.1.

Older releases are not supported. From v0.123.0 on, doco-cd provides all
endpoints the UI reads, but its only key (`API_SECRET`) has full write access.
Before v0.126.0 the Jobs page also cannot show a job's last run.

## Quick start

1. Add a read-only API key to doco-cd. The `inspect` role covers everything
   the UI shows and cannot change anything:

   ```yaml
   services:
     doco-cd:
       environment:
         API_KEYS: |
           - key: <random-key>
             role: inspect
   ```

   doco-cd reads `API_KEYS` only at startup, so recreate its container
   (`docker compose up -d`) after the change.

2. Run the UI next to doco-cd in the same Compose project or network.
   See [`compose.example.yaml`](compose.example.yaml) for a complete example:

   ```yaml
   services:
     doco-cd-ui:
       image: ghcr.io/basster/doco-cd-ui:latest
       environment:
         DOCO_URL: http://doco-cd:80
         DOCO_API_KEY: <random-key>
         UI_USERNAME: admin
         UI_PASSWORD_FILE: /run/secrets/ui_password
       ports:
         - "127.0.0.1:8080:8080"
   ```

3. Open http://localhost:8080 and log in.

## Configuration

| Variable                | Default    | Description                                                                          |
|-------------------------|------------|--------------------------------------------------------------------------------------|
| `DOCO_URL`              | (required) | Base URL of doco-cd, e.g. `http://doco-cd:80`.                                       |
| `DOCO_API_KEY`          | (required) | doco-cd API key, ideally with the `inspect` role.                                    |
| `DOCO_CONTEXT`          |            | Docker context to query (doco-cd `?context=`). Defaults to doco-cd's default.        |
| `DOCO_TIMEOUT_SECONDS`  | `10`       | Timeout for requests to doco-cd.                                                     |
| `UI_USERNAME`           | `admin`    | Basic Auth user name.                                                                |
| `UI_PASSWORD`           | (required) | Basic Auth password.                                                                 |
| `UI_AUTH_DISABLED`      | `false`    | Set to `true` to run without authentication, e.g. behind an authenticating proxy.    |
| `REFRESH_SECONDS`       | `10`       | Auto-refresh interval of the pages. `0` disables auto-refresh.                       |
| `PROJECT_CACHE_SECONDS` | `60`       | How long to cache whether a project was deployed by doco-cd. `0` disables the cache. |
| `PORT`                  | `8080`     | Port the container listens on.                                                       |
| `WEB_CONCURRENCY`       | `2`        | Number of gunicorn worker processes.                                                 |
| `GUNICORN_THREADS`      | `4`        | Threads per worker.                                                                  |

`DOCO_API_KEY` and `UI_PASSWORD` can also be read from a file by appending
`_FILE` (e.g. `UI_PASSWORD_FILE=/run/secrets/ui_password`), which works with
Docker secrets. The container exits with an error message if the
configuration is invalid.

`GET /healthz` reports whether the UI process is up and needs no authentication.
It does not check doco-cd.

### API key permissions

With a key that lacks a permission, the UI still works and shows a hint on the
affected page. If you prefer explicit permissions over the `inspect` role,
these are used:

| Page              | Permission          |
|-------------------|---------------------|
| Runs, Dashboard   | `runs:read`         |
| Jobs, Dashboard   | `jobs:read`         |
| Sync windows      | `sync_windows:read` |
| Projects          | `projects:inspect`  |
| Stacks            | `stacks:inspect`    |

## Security notes

- **Put TLS in front.** The UI serves plain HTTP. Expose it through a
  TLS-terminating reverse proxy (Traefik, Caddy, ...) or bind it to localhost
  or a private network only. Basic Auth sends credentials with every request.
- **Inspection data is sensitive.** doco-cd's project and stack endpoints
  return raw Docker configuration (environment variables, labels, mounts,
  commands). The UI renders only an explicit allowlist of fields (names, state,
  health, image, doco-cd deployment metadata) and strips credentials from
  repository URLs. Anyone with access to the API key can still read the raw
  data, so treat the key like a secret.
- **Read-only.** The UI only sends `GET` requests to doco-cd. Use a key without
  `write` permissions so a compromised UI cannot change deployments.
- The image runs as a non-root user and works with a read-only root filesystem
  (`read_only: true` plus a `tmpfs` on `/tmp`).

## Development

Requirements: [uv](https://docs.astral.sh/uv/) and Docker. The
[`Makefile`](Makefile) wraps the common tasks (`make help` lists them):

```sh
make sync       # create .venv with all dependencies (uv sync)
make test       # run the tests (TEST=tests/test_views.py for a subset)
make lint       # ruff check
make format     # ruff format
make check      # lint + format check + tests, like CI
```

### Dev stack

[`compose.yaml`](compose.yaml) starts a complete environment:

```sh
make up         # docker compose up -d --build
make logs       # follow the logs
```

| What            | Where                                                          |
|-----------------|----------------------------------------------------------------|
| UI              | http://localhost:8080 (`admin` / `dev`)                        |
| doco-cd API     | http://localhost:8081/v1/api (`x-api-key: dev-inspect-key`)    |
| doco-cd Swagger | http://localhost:8081/docs/                                    |

- The UI runs the Flask dev server and reloads on changes to `doco_ui/`.
- doco-cd (published image) deploys the sample stack from
  [`dev/sample-stack/`](dev/sample-stack) as Compose project `doco-ui-sample`,
  including a scheduled job. The `seed` service commits that directory into a
  local Git repository, which doco-cd polls via `file://`.
- To produce a new deployment run, edit `dev/sample-stack/` and run
  `make seed` (`docker compose up seed`).
- Set `DEV_API_KEY=dev-read-key` to see how the UI behaves with a key that
  lacks `projects:inspect`.
- Override ports with `UI_PORT` and `DOCO_PORT`, and the doco-cd version with
  `DOCO_CD_VERSION`.

Stop the stack with `make down`. `make clean` removes everything, including
the sample stack, volumes, caches and `.venv`.

To develop against another, already running doco-cd instead, run the UI
locally:

```sh
DOCO_URL=http://my-doco-cd:80 DOCO_API_KEY=... UI_PASSWORD=dev \
  uv run flask --app 'doco_ui:create_app()' run --debug --port 8080
```

### Project layout

```
doco_ui/
  __init__.py      app factory, security headers
  config.py        environment configuration
  auth.py          Basic Auth
  doco_client.py   doco-cd REST API client and error mapping
  models.py        view models with field allowlists
  formatting.py    Jinja filters
  views.py         pages and htmx partials (/partials/...)
  templates/       Jinja templates; partials/ hold the refreshable sections
  static/          app.css and vendored htmx / Pico CSS
tests/             pytest suite (doco-cd API mocked with respx)
dev/sample-stack/  sample deployment for the dev stack
```

Each page is served twice: as a full page (`/runs`) and as an HTML fragment
(`/partials/runs`) that htmx polls to refresh the page in place. Both render
the same template, so the UI also works without JavaScript.

## License

[Apache-2.0](LICENSE)
