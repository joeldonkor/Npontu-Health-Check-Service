# Architecture

## Guiding idea

Reading health and collecting health are separate concerns running at different
rates. Collection is slow, periodic and I/O bound; reading is fast, on demand
and must never block. The design keeps them apart, with one small piece of
shared state between them.

```
                    writes                     reads
monitor thread ────────────► snapshot store ◄──────── /health view
      │                                                    │
      │ probes concurrently                                │ returns JSON
      ▼                                                    ▼
monitored services                                    HTTP client
```

Everything else follows from that split: the scheduler never touches HTTP
responses, and the view never touches the network.

## Folder structure

```
manage.py                   Django entry point
conftest.py                 Test-time environment, loaded before Django
pyproject.toml              pytest configuration
.env.example                Documented configuration template

src/
    api/                    HTTP boundary
        urls.py             Route table
        views.py            /health view, status code mapping
        presenters.py       Domain objects -> public JSON shape
    services/               Business logic, no framework dependencies
        health_checker.py   Probes one endpoint, classifies failures
        status_aggregator.py Reduces results to one system status
        protocols.py        EndpointProbe abstraction
    monitoring/             Collection and lifecycle
        scheduler.py        Background thread, cycle timing
        store.py            Thread-safe snapshot
        bootstrap.py        Composition root, start/stop
        apps.py             Django app definition
    models/                 Immutable domain types
        health.py           HealthStatus, SystemStatus, ServiceHealth, SystemHealth
        service.py          ServiceEndpoint
    config/                 Framework and environment
        settings.py         Django settings, logging configuration
        monitoring.py       Loads and validates monitor configuration
        exceptions.py       InvalidConfigurationError
        urls.py, wsgi.py, asgi.py
    utils/
        logging.py          JSON log formatter
        env.py              Typed environment reads

tests/
    unit/                   Checker, aggregator, config, store
    integration/            Scheduler over mocked HTTP; endpoint contract
docs/
```

## Component responsibilities

| Component | Owns | Deliberately does not |
|---|---|---|
| `HealthChecker` | Turning one HTTP request into one `ServiceHealth`, including failure classification | Know about scheduling, storage, or logging policy |
| `HealthMonitor` | Cycle timing, concurrency, thread lifecycle, deciding what is log-worthy | Know how a service is probed, or what "healthy" means |
| `HealthSnapshotStore` | Publishing whole cycles atomically | Interpret or aggregate results |
| `status_aggregator` | The rules reducing results to `UP`/`DEGRADED`/`DOWN`/`UNKNOWN` | Perform I/O or read a clock |
| `presenters` | The public JSON shape | Decide status codes |
| `views` | HTTP concerns: method, status code, cache headers | Contain business rules |
| `bootstrap` | Wiring concrete implementations together, process lifecycle | Contain logic worth testing |
| `config/monitoring` | Parsing and validating the environment | Know how configuration is used |

### Dependency direction

`api` and `monitoring` both depend on `services` and `models`. Nothing depends
on `api`. `models` depends on nothing. The scheduler depends on the
`EndpointProbe` protocol rather than `HealthChecker`, so probing can be
replaced without touching scheduling.

Only `bootstrap.py` knows which concrete classes are used. Every other module
receives its collaborators as constructor arguments, which is why the checker
can be tested against a mock transport and the scheduler against a stub probe.

## Request flow

`GET /health`

1. `src/config/urls.py` delegates to `src/api/urls.py`, which routes to the
   view. `@require_GET` rejects other methods with 405.
2. The view asks `runtime` for the snapshot store. If monitoring is not
   running, it returns `UNKNOWN` with 503 rather than pretending.
3. `store.snapshot()` returns the latest complete cycle under a lock.
4. `aggregate()` reduces the results to a `SystemHealth`.
5. `present_system_health()` renders the camelCase JSON body.
6. The view maps the system status to an HTTP code and sets `Cache-Control:
   no-store`.

No step performs I/O, so response time is independent of the health, or the
latency, of the monitored services.

## Monitoring flow

Startup, in the process that serves requests:

1. `wsgi.py` (or `asgi.py`) is imported and calls `start_monitoring()`.
2. `load_monitor_settings()` reads `SERVICE_*` and the tuning values, and
   raises `InvalidConfigurationError` if the environment is unusable.
3. The store is created with one `UNKNOWN` entry per service, so `/health`
   answers correctly before the first cycle finishes.
4. `HealthMonitor.start()` launches a daemon thread running its own asyncio
   event loop; `runtime.stop` is registered with `atexit`.

Each cycle:

1. `asyncio.gather` probes every endpoint concurrently over a pooled HTTP
   client, so the cycle costs the slowest service, not the sum.
2. Each probe returns a `ServiceHealth` — success, timeout, DNS failure,
   refused connection or non-2xx — and never raises.
3. The results are published to the store as one atomic replacement.
4. Failures are logged at `WARNING`; a `DOWN` to `UP` transition is logged
   once at `INFO`; the cycle summary sits at `DEBUG`.
5. The loop waits on a stop event with the interval as its timeout, so
   shutdown is prompt instead of taking up to a full interval.

Shutdown sets the stop event from the main thread via `call_soon_threadsafe`
and joins the thread. A cycle already in flight runs to completion, bounding
shutdown by the check timeout — a deliberate trade for predictability over
cancelling probes mid-flight.

## Concurrency model

| Runs where | What |
|---|---|
| Request threads (WSGI) | Read the snapshot under a lock |
| One daemon thread | The asyncio loop driving all probing |
| Inside that loop | One concurrent task per service, per cycle |

The store is the only mutable shared state, and it only ever swaps one
immutable tuple for another. Results are frozen dataclasses, so nothing a
reader holds can change underneath it.
