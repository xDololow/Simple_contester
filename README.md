# Simple Contester

Closed platform for local olympiads and training contests.

Russian documentation: [README.ru.md](README.ru.md).

## Stack

- Backend: FastAPI + SQLAlchemy
- Frontend: React + Vite, primary development runtime is Bun, fallback is Node.js/npm
- Database: MariaDB
- Judger: Python worker, multiple instances can be started through Docker Compose

## Requirements

- Git
- Docker Engine with the Compose plugin
- 4 GB+ free RAM for the full stack and judger toolchains
- Optional for running scripts outside Docker: Python 3.12+, Bun, Node.js/npm

## Quick Start

```bash
git clone https://github.com/xDololow/Simple_contester.git
cd Simple_contester
cp .env.example .env
docker compose up --build
```

Default addresses:

- Frontend: http://localhost:5173
- Backend API docs: http://localhost:8001/docs
- MariaDB on the host: `3307`, inside the container `3306`

Default administrator:

```text
username: admin
password: admin
```

After the first login, change the administrator password and the secrets in `.env`.

Useful commands after the first start:

```bash
# Run the stack in the background.
docker compose up -d

# Watch API and judger logs.
docker compose logs -f backend judger

# Stop containers and keep MariaDB data.
docker compose down
```

## Main Features

- Login with `username` and password, no email.
- Roles `admin` and `participant`.
- Manual user creation and bulk import from CSV, JSON, and YAML.
- Teams, with participant search when adding members.
- A task library separate from contests.
- One task can be attached to several contests.
- Markdown task statements and preview.
- ZIP import of tests with `*.in` and `*.out` files.
- Contests with a fixed window or an individual participant timer.
- Open contests, manual access lists, and participation requests.
- Submissions in Python, Java, JavaScript, TypeScript, C, C++, C#, Object Pascal, Fortran, Go, and Lua.
- Live submission and scoreboard updates over SSE, with polling fallback.
- Admin view of submissions, per-test results, judger worker status, and site statistics.
- Admin rejudge after tests change.
- Test groups with a minimum number of accepted tests and a point cap. ECOO uses the best score for a task and the time penalty of the first Accepted.
- Python checker, validator, and interactor. They read JSON from stdin and print `OK` or `WA`.
- Restore a previous task version from the admin UI. History is kept.
- Scoreboard freeze hides verdicts after the freeze and shows the number of hidden submissions as `?`.
- `GET /health` checks the backend without authentication.
- Docker startup for backend, frontend, MariaDB, and judger.

## Environment Settings

The main settings are in `.env.example`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `MARIADB_DATABASE` | `simple_contester` | MariaDB database name. |
| `MARIADB_USER` | `contestant` | Application database user. |
| `MARIADB_PASSWORD` | `contestant` | Application database password. |
| `MARIADB_ROOT_PASSWORD` | `root` | MariaDB root password. |
| `BACKEND_PORT` | `8001` | Backend port on the host. |
| `FRONTEND_PORT` | `5173` | Frontend port on the host. |
| `VITE_API_BASE` | empty | API address in the browser. Empty calls the API on the same host as the site. |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Browser origins allowed to call the API. `*` allows any origin. `https://*.example.com` is a glob. |
| `CORS_ORIGIN_REGEX` | empty | Optional Python regular expression for the `Origin` header. |
| `FRONTEND_ALLOWED_HOSTS` | `*` | Domains Vite answers. `*` allows any domain. |
| `SITE_TIMEZONE` | `Asia/Krasnoyarsk` | IANA timezone for display and time selection in the UI. |
| `DATABASE_URL` | `mysql+pymysql://contestant:contestant@mariadb:3306/simple_contester` | Database URL for backend and judger inside Docker. |
| `JWT_SECRET` | `change-me-in-production` | JWT signing secret. Must be changed. |
| `ADMIN_USERNAME` | `admin` | Bootstrap administrator username. |
| `ADMIN_PASSWORD` | `admin` | Bootstrap administrator password. |
| `JUDGER_SANDBOX_MODE` | `subprocess` | How solutions are run: `subprocess` or `docker`. |
| `SUBMISSION_LEASE_SECONDS` | `60` | How long a judger worker holds a submission. |
| `SUBMISSION_MAX_ATTEMPTS` | `3` | Maximum retries for a stuck submission. |

`SITE_TIMEZONE` must be a valid IANA zone, for example `Asia/Krasnoyarsk`, `Europe/Moscow`, or `UTC`. The backend exposes it through `GET /api/config`, and the frontend uses it for every `datetime-local` form so the chosen time does not depend on the browser timezone.

## Production-style Launch

For a closed installation on a server, use the override:

```bash
cp .env.example .env
$EDITOR .env
bash scripts/check-env.sh .env
docker compose -f docker-compose.yml -f docker-compose.prod.yml config
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
```

Minimum checklist:

- Replace `JWT_SECRET`, `ADMIN_PASSWORD`, `MARIADB_PASSWORD`, and `MARIADB_ROOT_PASSWORD`.
- Set `VITE_API_BASE`, `CORS_ORIGINS`, and `SITE_TIMEZONE`.
- Do not publish MariaDB externally.
- Keep `.env`, SQL dumps, TLS private keys, and backup archives out of git.
- Test backup and restore on a separate Docker Compose project.

## Reverse Proxy

In production, TLS is usually terminated by Caddy, nginx, Traefik, or another proxy. With `docker-compose.prod.yml`, the backend listens only on `127.0.0.1:${BACKEND_PORT}`.

### Caddy

```caddyfile
contest.example.com {
  encode zstd gzip

  reverse_proxy /api/* 127.0.0.1:8001
  reverse_proxy /docs* 127.0.0.1:8001
  reverse_proxy /openapi.json 127.0.0.1:8001

  reverse_proxy 127.0.0.1:5173
}
```

### Nginx

```nginx
server {
  listen 80;
  server_name contest.example.com;
  client_max_body_size 100m;

  location /api/ {
    proxy_pass http://127.0.0.1:8001;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 3600s;
  }

  location /docs {
    proxy_pass http://127.0.0.1:8001;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
  }

  location = /openapi.json {
    proxy_pass http://127.0.0.1:8001;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
  }

  location / {
    proxy_pass http://127.0.0.1:5173;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
}
```

`proxy_buffering off` is required for fast live updates over Server-Sent Events.

## Language Check

On the server, from the repository root:

```bash
sh scripts/check_languages.sh
```

The script runs every language inside the judger and writes `language-check.txt`. Errors such as `EAGAIN`, `pthread_create`, and `ppcx64 can't be executed` mean the judger installed a process limit shared by that uid, not that a compiler is missing. Update the code and rebuild the image: subprocess mode no longer sets `RLIMIT_NPROC`.

## Judger

By default one `judger` starts in subprocess mode:

```bash
docker compose up --scale judger=3
```

This starts several worker instances. Submissions are claimed atomically through a MariaDB lease, so two judgers should not process the same submission.

For stronger isolation there is a Docker sandbox profile:

```bash
docker compose --profile docker-sandbox up --build judger-docker-sandbox
```

Before enabling it, check `DOCKER_SOCK_GID` and the limits in `.env`.

## Backup and Restore

```bash
bash scripts/backup.sh
bash scripts/restore.sh backups/<file>.sql.gz
```

Before restore, stop `backend`, `judger`, and `judger-docker-sandbox` so workers do not write results into the database during recovery.

## Demo

```bash
bash scripts/demo.sh
```

The script creates demo users, a contest, a task, tests, and submissions through the API. A judger must be running to process the queue.

## Load Testing

`scripts/load_test.py` creates a closed contest, several participants, an A+B task, and then continuously submits solutions while polling the live snapshot, scoreboard, and submission history. By default the script cycles through every supported language: Python, Java, JavaScript, TypeScript, C11, C++17, C++20, C#, Object Pascal, Fortran, Go, and Lua.

First start the stack and one or more judgers:

```bash
docker compose up --build -d
docker compose up -d --scale judger=3
```

Run until `Ctrl+C`:

```bash
python3 scripts/load_test.py
```

A short check of every language:

```bash
python3 scripts/load_test.py --iterations 1 --interval 0
```

Useful settings:

```bash
API_BASE=http://localhost:8001 \
ADMIN_USERNAME=admin \
ADMIN_PASSWORD=admin \
LOAD_PARTICIPANTS=5 \
LOAD_LANGUAGES=python,cpp17,go \
LOAD_WRONG_EVERY=10 \
LOAD_REJUDGE_EVERY=25 \
python3 scripts/load_test.py
```

`LOAD_WRONG_EVERY` intentionally submits a wrong solution every N submissions.
`LOAD_REJUDGE_EVERY` periodically sends a random older submission for rejudge through the admin API.

## Checks

```bash
bash scripts/ci.sh
```

Also useful locally:

```bash
python -m pytest
cd frontend && bun run build
```

To compare IOI, ECOO, ICPC, and AtCoder scoring on the same submissions:

```bash
docker build -f backend/Dockerfile -t simple-contester-backend-ci:local .
docker run --rm \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/workspace/backend:/workspace/judger \
  -v "$PWD:/workspace" \
  -w /workspace \
  --entrypoint python \
  simple-contester-backend-ci:local \
  -m pytest tests/test_scoring_modes_comparison.py -q
```
