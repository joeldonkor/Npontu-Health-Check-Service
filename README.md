# Health Check Service

A small Django service that continuously probes a configurable set of HTTP
endpoints and reports their health through a single JSON endpoint:

```
GET /health
```

Built for the Npontu Technologies Platforms Developer assessment.

## Overview

A background thread probes every configured service on an interval and writes
the results to an in-memory snapshot. `GET /health` reads that snapshot and
returns it. The two are deliberately decoupled: **serving `/health` never makes
a network call**, so the endpoint stays fast and available even when every
monitored service is timing out.

- Endpoints, interval and timeout come from the environment; adding a fourth
  service is a configuration change, not a code change.
- All three services are probed concurrently, so a cycle takes as long as the
  slowest service rather than the sum of them.
- Failures are classified (timeout, DNS failure, refused connection, HTTP 5xx)
  and reported per service.
- Logs are structured JSON lines.

## Architecture at a glance

```
HTTP client ──► /health ──► snapshot store ◄── monitor thread ──► monitored services
                (reads)                          (writes)
```

| Layer | Package | Responsibility |
|---|---|---|
| API | `src/api` | Routing, JSON shape, HTTP status codes |
| Services | `src/services` | Probing one endpoint; aggregating results |
| Monitoring | `src/monitoring` | Scheduling cycles; holding the snapshot; wiring |
| Models | `src/models` | Immutable domain types |
| Config | `src/config` | Django settings, environment loading and validation |
| Utils | `src/utils` | Structured logging, typed environment reads |

`docs/architecture.md` covers this in detail.

## Setup

Requires Python 3.12+ (developed on 3.14).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt   # use requirements.txt for runtime only
cp .env.example .env
```

## Running

```bash
python manage.py runserver
curl http://127.0.0.1:8000/health
```

In production, run it under a WSGI or ASGI server:

```bash
gunicorn src.config.wsgi:application --bind 0.0.0.0:8000
```

Monitoring starts when the WSGI/ASGI entry point is imported, which is exactly
the set of processes that serve requests. Management commands and test runs do
not start it.

### Trying it out

Any three HTTP endpoints will do. To watch a service fail, point one at a port
with nothing listening and it will be reported `DOWN` within one interval.

### Tests

```bash
pytest              # 53 tests, no network access
```

## Configuration

All configuration is environment based; see `.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `SERVICE_*` | — | One monitored endpoint each. At least one is required. |
| `HEALTH_CHECK_INTERVAL_SECONDS` | `15` | Gap between the end of one cycle and the start of the next. |
| `HEALTH_CHECK_TIMEOUT_SECONDS` | `5` | Per-request budget. Exceeding it marks the service `DOWN`. |
| `MONITOR_AUTOSTART` | `true` | Set `false` to serve `/health` without background checks. |
| `LOG_LEVEL` | `INFO` | `DEBUG` adds a summary line per cycle. |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | — | Standard Django settings. |

Every variable starting with `SERVICE_` is picked up automatically. The display
name is the variable name humanised, so `SERVICE_A` is reported as `Service A`.
Adding `SERVICE_D=http://localhost:5004` monitors a fourth service on the next
restart.

Invalid configuration — no services, a malformed URL, a non-positive interval —
raises `InvalidConfigurationError` at startup rather than being tolerated. A
misconfigured monitor that silently reports nothing is worse than one that
refuses to boot.

## Example response

```json
{
    "overallStatus": "DEGRADED",
    "services": [
        {
            "name": "Service A",
            "status": "UP",
            "responseTimeMs": 43.2,
            "lastChecked": "2026-08-13T11:47:39.307916Z",
            "error": null
        },
        {
            "name": "Service B",
            "status": "DOWN",
            "responseTimeMs": null,
            "lastChecked": "2026-08-13T11:47:41.048346Z",
            "error": "connection timeout after 5s"
        },
        {
            "name": "Service C",
            "status": "DOWN",
            "responseTimeMs": 282.8,
            "lastChecked": "2026-08-13T11:47:39.309201Z",
            "error": "unexpected status 500"
        }
    ]
}
```

`responseTimeMs` is `null` when no response arrived at all, and a real
measurement when the service answered — even if it answered with a 500.

### Status codes

| `overallStatus` | HTTP | Meaning |
|---|---|---|
| `UP` | 200 | Every service verified healthy |
| `DEGRADED` | 200 | Mixed results, or something not yet checked |
| `DOWN` | 503 | Every service failing |
| `UNKNOWN` | 503 | No results to report yet |

The rule is that 5xx means *this endpoint cannot tell you anything useful*, not
*a dependency is unhealthy* — the body carries that detail. A partial outage is
still a successful, actionable report, so `DEGRADED` stays 2xx and a load
balancer will not evict the monitor for reporting bad news. Teams that prefer
strict `any non-UP → 503` semantics can change the mapping table in
`src/api/views.py`.

## Assumptions

- **A 2xx response means healthy.** Response bodies are not inspected; a
  service that returns 200 with `{"status": "unhealthy"}` is reported `UP`.
- **Redirects are not followed.** A health endpoint that answers with a 3xx is
  not answering, and quietly chasing it would hide the change.
- **State is per process and in memory.** Each worker keeps its own snapshot,
  so two workers may briefly disagree. For a health view of three endpoints
  this is a reasonable trade against introducing a datastore.
- **`GET` only.** The endpoint is read-only and unauthenticated, which assumes
  it is not exposed publicly.
- **Checks are unauthenticated** and send no custom headers.

## Future improvements

Roughly in the order I would do them:

1. **Consecutive-failure threshold.** Mark a service `DOWN` after N failed
   checks rather than one, so a single dropped packet does not page anyone.
2. **Prometheus metrics.** A `/metrics` endpoint exposing check duration,
   status and failure counts, so history and alerting come for free.
3. **Per-service configuration.** Different endpoints deserve different
   timeouts and intervals; the config format would move from `SERVICE_*` to a
   small YAML file once that need appears.
4. **Shared state across workers.** Redis-backed snapshots, if multi-worker
   disagreement ever matters.
5. **Response body assertions.** Optional expected-status or JSON-path checks
   for services whose 200 does not mean healthy.

`docs/analysis.md` explains what happens during an outage and how this would be
monitored in production. `docs/architecture.md` documents the structure and the
request/monitoring flows.
