# Postmortem: a request failed with 502 while an API pod was terminating

- **Date:** 7 December 2026, 01:55 (Istanbul time)
- **Environment:** local k3d cluster, found during a planned failure test (I deleted a pod on purpose)
- **Impact:** 1 of 200 requests (0.5%) returned `502 Bad Gateway` during the test

## What I was testing

The API runs 2 replicas behind a Service and the Traefik Ingress. My expectation was that losing one pod is invisible to clients.

Test setup:
- A loop sent `GET /healthz` every 0.1 s for about 20 s.
- During the loop I ran `kubectl delete pod` on one API pod.

```
199 200
  1 502
```

## Root cause

When a pod is deleted, two things happen **in parallel**, not one after the other:

1. The kubelet sends `SIGTERM` to the container. Uvicorn stops accepting connections and exits within milliseconds.
2. The pod is removed from the Service's EndpointSlice. Traefik watches that and updates its list of backends a little later.

In the gap between 1 and 2, Traefik still sent a request to a pod that had already closed its socket. That request returned a 502. `maxUnavailable: 0` does not help here: it protects rollouts, not the shutdown of an individual pod.

## Fix

The container now waits before it receives `SIGTERM`:

```yaml
lifecycle:
  preStop:
    sleep:
      seconds: 5      # native sleep action, no shell needed in the image
terminationGracePeriodSeconds: 30
```

The pod keeps serving for 5 more seconds. That is enough time for the endpoint removal to reach Traefik, and only then does the process shut down.

## Verification

I ran the same test three times after the change: 150 requests each, one pod deleted each time.

```
run 1: 150 200
run 2: 150 200
run 3: 150 200
```

A race like this does not show up on every run. Before the fix it appeared once in a single run, so "0 of 450" means "much less likely", not "proven impossible".

## Action items

| Action | Status |
|---|---|
| `preStop` sleep on the API Deployment | Done |
| Same pod-kill test as a step in my release checklist | Done (documented in [rollback](../runbooks/rollback.md)) |
| PodDisruptionBudget (`minAvailable: 1`) once there is more than one node to drain | Open: pointless on a single node |
