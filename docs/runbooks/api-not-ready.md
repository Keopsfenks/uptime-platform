# Runbook: UptimeApiDegraded / UptimeApiDown / UptimeApiHighErrorRate

**Alerts:**
- Fewer than 2 ready API pods (warning)
- 0 ready API pods (critical: the status page is down)
- More than 5% of requests return 5xx (warning)

## Triage

```bash
kubectl -n uptime get pods -l app=api -o wide
kubectl -n uptime describe pod -l app=api | grep -A8 -E "State|Last State|Events"
kubectl -n uptime logs -l app=api --tail=30 --prefix
curl -s http://<host>/readyz          # {"status":"unavailable","reason":"OperationalError"}?
```

## Common causes

**Readiness fails, liveness is fine** (pods `Running`, `0/1`, no restarts)
`/readyz` cannot reach Postgres. This is the designed behaviour: the pods stay alive and simply get no traffic.
- `kubectl -n uptime get pods postgres-0`. Is it ready? Is the PVC full? See [postgres-disk](postgres-disk.md).
- If the logs show `password authentication failed`, see [database-auth-failed](database-auth-failed.md).

**`CrashLoopBackOff`**
- Read the previous container's logs: `kubectl -n uptime logs <pod> --previous`.
- `Last State: OOMKilled` means the 256Mi limit was hit.

**`ImagePullBackOff` after a deploy**
- Bad tag, or ECR permissions. Because of `maxUnavailable: 0` the old pods keep serving. See [rollback](rollback.md).

**`Pending`**
- `kubectl describe pod` shows `Insufficient memory`: the node is full.
- `kubectl top pods -A --sort-by=memory` shows what is using it. Prometheus and Grafana are the biggest.

**5xx with ready pods**
- Look for tracebacks in the logs. Check the Grafana panel "API requests/s by route and status" to see which route is failing.
