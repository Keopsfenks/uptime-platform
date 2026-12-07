# Runbook: bad deploy and rollback

## How a bad deploy looks

The rollout never finishes. `kubectl rollout status` times out, and in CI the deploy step fails. Because of `maxUnavailable: 0`, the **old pods keep serving**: the new pod is never ready, so no old pod is removed.

I tested this on purpose. I deployed a tag that does not exist (`0.9.9-typo`): the new pod stayed in `ImagePullBackOff`, and all 400 requests sent during the test returned 200.

```bash
kubectl -n uptime rollout status deploy/api --timeout=60s
kubectl -n uptime get pods -l app=api                 # ImagePullBackOff / CrashLoopBackOff / 0/1
kubectl -n uptime rollout history deploy/api
```

## Option A: fix forward (preferred)

Revert the commit in Git and let CI deploy it. Git stays the source of truth.

```bash
git revert <bad-sha> && git push
```

## Option B: immediate rollback

```bash
kubectl -n uptime rollout undo deploy/api
kubectl -n uptime rollout status deploy/api
```

After an `undo`, the cluster no longer matches Git. kubectl warns that the `last-applied-configuration` annotation is not updated. Always follow up with option A. Otherwise the next deploy brings the bad version back.

## Release checklist (what I run after a deploy)

1. `kubectl -n uptime rollout status deploy/api deploy/worker`
2. `curl https://<host>/readyz` returns `ready`
3. **Pod-kill test:** request `/healthz` in a loop and delete one API pod. Expect 0 errors (see the [502 postmortem](../postmortems/2026-12-07-502-during-pod-termination.md)).
4. Grafana: 5xx ratio is 0, and the worker's "seconds since last round" stays under 120.
