# Analysis: failure behaviour and production monitoring

## What happens when one service goes down

Take the default configuration — three services, a 15 second interval and a 5
second timeout — and assume Service B stops accepting connections.

**Within the current cycle.** The probe for Service B fails. Which failure it
is decides how long that takes: a refused connection returns in milliseconds, a
DNS failure likewise, but a black-holed host (the packets vanish rather than
being rejected) burns the full 5 second timeout. Because the three probes run
concurrently, Service B's timeout does not delay A or C — the cycle takes about
5 seconds instead of the 15 it would take if the checks were sequential.

**At the end of the cycle.** The monitor publishes all three results as one
atomic replacement. Service B is now `DOWN` with `responseTimeMs: null` and an
error such as `connection failed: [Errno 111] Connection refused`. A `WARNING`
log line is emitted carrying the service name and reason as structured fields.

**At the API.** `overallStatus` becomes `DEGRADED` and `/health` returns **200**
with the per-service detail. Service A and C still report `UP` with their real
response times. The endpoint responds just as fast as before, because it reads
memory and never touches the network.

**Every cycle after that**, the failure is re-checked and re-logged until the
service recovers. On recovery the next cycle reports `UP` again and logs a
single `service recovered` line at `INFO`; `overallStatus` returns to `UP`.

**Blast radius.** Deliberately, almost none:

| Concern | Effect |
|---|---|
| Other services' checks | Unaffected — probes are concurrent and independent |
| `/health` latency | Unaffected — no I/O on the read path |
| `/health` availability | Unaffected — a partial outage is still a successful report |
| Monitor process | Unaffected — a failed probe returns a result, it never raises |

That last row is the important one. `HealthChecker.check()` catches
`Exception` at the boundary and converts it into a `DOWN` result, and the
scheduler additionally guards the whole cycle. A dependency failing is normal
operation for a monitor, not an error condition. It catches `Exception` rather
than `BaseException` precisely so that `CancelledError` still propagates and
shutdown stays clean.

## How the system detects failures

Detection is **active polling**, not passive observation. The monitor does not
wait for a user request to discover a problem; it asks on a schedule.

A check is judged failed when any of these occur:

| Failure | Detected as | Reported error |
|---|---|---|
| No response within the budget | `httpx.TimeoutException` | `connection timeout after 5s` |
| Port closed | `httpx.ConnectError` | `connection failed: ... Connection refused` |
| Hostname does not resolve | `httpx.ConnectError` | `connection failed: ... getaddrinfo failed` |
| HTTP 5xx (or any non-2xx) | Status inspection | `unexpected status 503` |
| Anything unforeseen | Catch-all | `unexpected error: ...` |

httpx reports both refused connections and DNS failures as `ConnectError` with
the unhelpful message "All connection attempts failed". The checker unwraps the
exception chain to the underlying OS error, so the log says *refused* or
*getaddrinfo failed* rather than something an on-call engineer has to guess at.

### Detection latency

Worst case is **interval + timeout** — 20 seconds on the defaults. A service
that fails immediately after a successful check waits up to 15 seconds for the
next cycle, and that cycle takes up to 5 seconds to conclude it has failed.
Lowering the interval reduces detection latency at the cost of more traffic
against the monitored services.

### Known limitation: no flap protection

One failed probe marks a service `DOWN`. A single dropped packet or a
one-off 502 during a deploy is therefore indistinguishable from a real outage.
This is the first thing I would change (see improvements) and the reason the
production design below alerts on *consecutive* failures rather than on a
single check.

## What production monitoring would look like

This service answers "are my dependencies up right now?" for one process. A
production setup needs history, alerting, and a view that does not depend on
the health of any single monitor. Concretely:

**1. Export metrics, do not scrape JSON.** Add a `/metrics` endpoint in
Prometheus format:

```
service_up{service="service-b"}                  0
service_check_duration_seconds{service="..."}    0.043
service_check_failures_total{service="...",reason="timeout"}  17
```

Prometheus scrapes it every 15–30 seconds and now the data has history:
trends, percentiles, and correlation with deploys. The current `/health` JSON
remains as the human-readable view.

**2. Alert on sustained failure, not on single checks.** Alerting rules should
require a condition to hold for a few minutes to survive transient blips:

```yaml
- alert: ServiceDown
  expr: service_up == 0
  for: 2m
  labels:   { severity: page }
  annotations:
    summary: "{{ $labels.service }} has been unreachable for 2 minutes"
    runbook: "https://wiki/runbooks/service-down"
```

Page on total outage; raise a ticket, do not wake anyone, for a single degraded
dependency that has a fallback. Alert on the *symptom* users feel, with these
checks as supporting detail for diagnosis.

**3. Ship the logs.** The JSON lines this service already emits go to Loki,
CloudWatch or an ELK stack, where `event="check_failed"` and `service="..."`
are queryable fields. That answers "when did this start and what was the
error?" without SSH access to a box.

**4. Do not trust a single vantage point.** A monitor reports on its own
network path as much as on the target. Two or three probes from different
zones, with alerts requiring agreement, prevent a local network blip from
paging the team. This is also where a managed prober (Prometheus Blackbox
Exporter, Pingdom, Grafana Synthetic Monitoring) earns its keep — including
checking this service itself, since a monitor nobody monitors is a blind spot.

**5. Dashboard and runbook.** One dashboard showing current status, check
latency percentiles and failure rate per service over time; every alert links
to a runbook with the first three things to check.

**6. Distinguish liveness from dependency health.** Kubernetes should not
restart this pod because a dependency is down — that fixes nothing and loses
the reporting. A separate `/livez` returning 200 whenever the process can serve
belongs on the liveness probe; `/health` is for humans and alerting.

## Improvements

In priority order:

1. **Consecutive-failure threshold** (`FAILURE_THRESHOLD=3`) so a service is
   `DOWN` only after N failed cycles. Removes the flapping weakness above.
2. **Prometheus metrics endpoint**, for the reasons above.
3. **Track state transitions with timestamps** — "down since 11:42" is more
   useful during an incident than "down now", and enables uptime percentages.
4. **Per-service timeouts and intervals.** A payments API and a static asset
   host do not deserve the same budget. This is the point at which the
   `SERVICE_*` convention should become a small YAML file.
5. **Shared snapshot across workers** (Redis) so N workers do not each generate
   their own probe traffic and disagree during a transition.
6. **Richer health assertions** — expected status codes, or a JSON path that
   must hold — for services whose 200 does not mean healthy.
7. **Jitter on the interval**, so restarting many instances does not
   synchronise their probes into a thundering herd.

## Tradeoffs

**In-memory state, not a database.** Health data is rewritten every cycle and
worthless after a restart, so persistence would add migrations and a
dependency for no benefit. The cost is that history lives only in the logs and
that each worker holds its own view — which is exactly what a metrics backend
is for.

**A thread, not Celery or a cron job.** Three HTTP requests every 15 seconds do
not justify a broker and a worker fleet. A daemon thread keeps deployment to a
single process. The cost is that each web worker runs its own monitor, which is
wasteful at scale; the fix at that point is a separate monitor process writing
to shared storage, not a bigger scheduler.

**Polling, not push.** Polling detects failures the monitored service cannot
report itself — a crashed process cannot send you a "I am down" event. The cost
is detection latency bounded by the interval, and constant background traffic
whether or not anything is wrong.

**`DEGRADED` returns 200.** A partial outage is a successful, accurate report,
and a 5xx would let a load balancer evict the monitor for the crime of
reporting bad news. The risk is a naive consumer that only checks the status
code seeing "fine" during a partial outage. Documented in the README, and a
one-line change for teams that disagree.

**No authentication on `/health`.** It exposes internal service names and
failure detail, which is useful internally and mildly informative to an
attacker. The assumption is that it is not internet-facing; if it were, it
should sit behind network policy or a token.

**A 2xx means healthy.** Simple, universal, and wrong for services that return
200 while broken internally. Body assertions are listed above as an
improvement, deliberately not built until a service needs one.
