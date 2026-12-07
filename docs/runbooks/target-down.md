# Runbook: UptimeTargetDown

**Alert:** `uptime_target_up == 0` for 3 minutes (severity: warning).

**What it means:** a URL that I monitor failed its last checks. Usually the problem is on **their** side, not mine. The job here is to confirm that and to rule out my own network.

## 1. Is it them or me?

```bash
# What did the worker see?
kubectl -n uptime logs deploy/worker --since=10m | grep "<url>"
```

- **`code=5xx` / `code=4xx`:** the site answered with an error, so it is their problem. Done.
- **`code=None` with a DNS error or timeout:** check from inside the cluster. If **every** target shows `code=None` at the same time, the problem is mine, so go to step 2.

```bash
kubectl -n uptime run curl-check --rm -it --restart=Never --image=curlimages/curl -- \
  curl -sS -o /dev/null -w '%{http_code} %{time_total}s\n' --max-time 10 <url>
```

## 2. The node's outbound path is broken (all targets down)

```bash
kubectl -n kube-system get pods -l k8s-app=kube-dns    # CoreDNS healthy?
kubectl -n uptime run dns --rm -it --restart=Never --image=busybox -- nslookup example.com
```

On AWS, also check the security group's egress rule and the route table (0.0.0.0/0 → internet gateway).

## 3. Close

- The alert resolves by itself after the next successful round (60 s).
- If the target was removed on purpose: `DELETE /api/targets/{id}`. The worker drops its metric on the next round.
