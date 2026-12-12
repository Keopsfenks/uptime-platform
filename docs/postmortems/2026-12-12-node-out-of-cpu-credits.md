# Postmortem: the live site went down when I installed monitoring on a node with no CPU credits

- **Date:** 12 December 2026, about 05:30–05:49 (Istanbul time), the first day on AWS
- **Environment:** production, the single EC2 `t3.small` in eu-north-1
- **Impact:** https://16-170-50-99.sslip.io did not answer at all (connection timeout on 80 and 443). I don't know the exact start time: I had no external check yet, and I noticed only when I couldn't open the site.

## What happened

About 20 minutes after the instance was created, I installed kube-prometheus-stack (with Grafana disabled) on the node through SSM. The install never finished. Then:

- The site stopped answering. EC2 status checks were still `ok`.
- The SSM agent showed `ConnectionLost`, so I could not get a shell.
- CloudWatch showed the cause:

```
CPUUtilization   ~20% flat for 20 minutes
CPUCreditBalance 0.0
```

## Root cause

A `t3.small` has a baseline of 20% CPU. Above that it spends CPU credits. I set `cpu_credits = "standard"` in Terraform on purpose, so the instance can never create surprise charges. In this mode an instance without credits is held at the baseline.

What I did not know:
- **T3 instances get no launch credits.** The balance starts at zero and fills up at 24 credits per hour.
- Within its first 30 minutes, the node ran cloud-init, the k3s install, image pulls, cert-manager, the first deploy, and then the Prometheus operator, Prometheus, Alertmanager, kube-state-metrics and node-exporter.

So all that work ran on 0.4 of a vCPU. The node became unresponsive and Traefik stopped answering.

**Not ruled out:** memory pressure. Before the install the node had ~517 MiB available. The monitoring stack without Grafana needs roughly that much. The serial console showed no OOM-killer messages, but I could not look inside the node while it was down. So memory may have contributed.

## Second problem, found during recovery

After the reboot, one API pod went into `CrashLoopBackOff`:

```
Liveness probe failed: dial tcp 10.42.0.34:8000: connect: connection refused
Container api failed liveness probe, will be restarted
```

On a starved CPU, uvicorn took longer to start than the liveness probe allowed (5 s initial delay plus 3 × 10 s). The kubelet killed the container before it ever came up, which repeated on every restart.

## Recovery

1. `aws ec2 reboot-instances`. SSM came back after about a minute.
2. Deleted the monitoring HelmChart, its HelmChartConfig and the `monitoring` namespace, so only the app runs on the node.
3. The site returned `200` on `/readyz` again. One API pod served traffic, and the second was still crash-looping.

## Fixes

- **startupProbe on the API.** Liveness only starts after `/healthz` has answered once, and startup may take up to 3 minutes (5 s × 36). A slow start is no longer treated as a dead process.
- **Longer deploy timeouts.** The deploy that shipped the startup probe failed in CI. The migration Job did finish, but on the throttled node it took 3 min 43 s, and `deploy.sh` waited only 180 s. It now waits 300 s for the migration and 240 s per rollout.
- **Re-running a failed deploy works now.** "Re-run failed jobs" failed because the image tag already existed, and ECR tags are immutable. The deploy job now skips the build when the image for that commit is already in ECR.
- **No monitoring stack on this node.** A 2 GiB burstable instance with zero credits cannot run the app, k3s and Prometheus together. My options and their prices are in [aws-setup.md](../aws-setup.md).

## What I learned

- I measured memory before choosing the instance, but I never thought about CPU credits. On burstable instances, CPU is a budget that runs out, not a fixed amount.
- `cpu_credits = "standard"` traded availability for cost protection. That trade was right for my budget, but I made it without seeing what it costs in availability.
- A liveness probe with a fixed delay assumes the start time is always the same. On a throttled node it isn't, and a startupProbe exists for exactly this case.
- I had no external uptime check on my own uptime monitor, so I learned about the outage by trying to open the site myself.
