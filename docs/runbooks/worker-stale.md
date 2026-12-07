# Runbook: UptimeWorkerStale / UptimeWorkerMissing

**Alerts:**
- `time() - uptime_worker_last_round_timestamp_seconds > 300` (critical)
- No healthy worker pod is being scraped (critical)

**Why it is critical:** no new checks are being written, so the status page shows old data as if it were current. This is the alert that watches the watcher.

## Triage

```bash
kubectl -n uptime get pods -l app=worker
kubectl -n uptime logs deploy/worker --tail=50
kubectl -n uptime describe pod -l app=worker | tail -20      # events: OOMKilled, image pull...
```

| What you see | Likely cause | Fix |
|---|---|---|
| `round failed` + `OperationalError` in logs | Postgres unreachable or credentials changed | [database-auth-failed](database-auth-failed.md), check `postgres-0` |
| Pod `CrashLoopBackOff`, reason `OOMKilled` | memory limit (128Mi) too low | raise the limit in `k8s/base/worker.yaml`, redeploy |
| Pod `ImagePullBackOff` | bad image tag | [rollback](rollback.md) |
| Pod Running, logs stop, no `round finished` | a check hangs (urllib timeout is per socket operation) | `kubectl -n uptime rollout restart deploy/worker`, then find the slow target in the last logged URL |
| No pod at all | Deployment scaled to 0 or deleted | `kubectl -n uptime get deploy worker`, re-apply the overlay |

## Verify

```bash
kubectl -n uptime logs deploy/worker -f | grep "round finished"
```

The alert clears when a round finishes. Only one worker should run (`replicas: 1`, `Recreate`). Two workers would double-check every URL.
