# Production design: how I would run this for real

The live setup is a single EC2 instance running k3s. I chose it to learn the moving parts on a near-zero budget, and it has real single points of failure: one node, one AZ, and a database on the node's disk.

This document is the design I would propose if the uptime monitor had paying users. The Terraform for it is in [`infra/terraform-prod`](../infra/terraform-prod/main.tf). It passes `terraform validate` in CI, and I have never applied it.

## Target architecture

```mermaid
flowchart TB
  user([Users]) --> waf[AWS WAF] --> alb[ALB + ACM certificate]
  subgraph vpc[VPC, 3 Availability Zones]
    subgraph pub[public subnets]
      alb
      nat[NAT gateway ×3]
    end
    subgraph priv[private subnets]
      eks[EKS managed node group<br/>2–4 × t3.medium]
    end
    subgraph db[database subnets, no internet route]
      rds[(RDS Postgres<br/>Multi-AZ)]
    end
  end
  alb --> eks --> rds
  eks --> nat --> internet((targets on the internet))
  eks -. Pod Identity .-> sm[Secrets Manager]
  eks -. metrics .-> amp[Managed Prometheus / Grafana]
```

## What changes and why

| Today (k3s on EC2) | Production | Why |
|---|---|---|
| 1 node, 1 AZ | EKS, managed node group across 3 AZs, PodDisruptionBudgets | Survives the loss of a node or an AZ; node upgrades without downtime |
| Postgres StatefulSet on node disk, nightly `pg_dump` | RDS Postgres Multi-AZ, automated backups, PITR, storage autoscaling | Synchronous standby with automatic failover. RPO goes from 24 h to about 5 min. The "disk full" runbook is mostly gone |
| Traefik + cert-manager + sslip.io | ALB (AWS Load Balancer Controller) + ACM + Route 53 | Managed TLS and HA load balancing; WAF can sit in front |
| Node role shared by all pods (IMDS hop limit 2) | EKS Pod Identity, one IAM role per workload | Least privilege: only the backup job can write to S3 |
| Secrets generated on the node | Secrets Manager (RDS manages and rotates the master password) + External Secrets Operator | Rotation and an audit trail; no secret files on any disk |
| `kubectl apply` from a script over SSM | Argo CD watching the Git repo | Pull-based GitOps, drift detection, and pruning (the "Kustomize does not prune" limitation) |
| Public subnet only, no NAT | Workloads in private subnets, 1 NAT gateway per AZ | Nodes are not reachable from the internet; egress keeps working in an AZ outage |
| In-cluster Prometheus (3-day retention) | Amazon Managed Prometheus + Managed Grafana, or the same stack with remote write | Metrics survive the cluster; longer retention |

**What stays the same:**
- The container image.
- The Kubernetes manifests in `k8s/base`.
- The probes, resource settings, alert rules and dashboard.

A new `k8s/overlays/eks` would set the image to ECR, switch the Ingress class to `alb`, and replace the Postgres StatefulSet with an `ExternalName` Service pointing to RDS. This is why the base and overlay split exists.

## Cost estimate (Frankfurt eu-central-1 list prices, on-demand, approximate; Stockholm is similar or slightly cheaper)

| Item | Monthly (USD) |
|---|---|
| EKS control plane (0.10/h) | ~73 |
| 2 × t3.medium nodes | ~70 |
| 3 × NAT gateway (hourly only, excl. data) | ~115 |
| RDS db.t4g.medium Multi-AZ + 20 GB | ~115 |
| ALB (hourly + low LCU) | ~22 |
| Route 53, ECR, S3, CloudWatch | ~5 |
| **Total** | **~400** |

These are estimates from public on-demand prices when I wrote this. I would confirm them in the AWS Pricing Calculator before any decision.

**Cost levers, in the order I would pull them:**
1. **One NAT gateway instead of three** saves ~75 USD. The trade-off: egress depends on one AZ.
2. **Savings Plans / Reserved Instances** for nodes and RDS: 30–40% off on a 1-year term.
3. **Graviton** (t4g / m7g nodes) costs ~20% less. The image would need to be built for arm64 as well, with `docker buildx --platform linux/amd64,linux/arm64`.
4. **VPC endpoints** for ECR and S3. They cut NAT data-processing charges when image pulls and backups are frequent.

For comparison, today's single-node setup costs ~21 USD/month: about 19× cheaper, and it fits the budget of a learning project. The price is the availability, which the table above buys back.

## Migration plan

1. Apply `infra/terraform-prod` in a separate account or workspace.
2. Create RDS. Restore the latest `pg_dump` into it ([restore runbook](runbooks/restore-backup.md)).
3. Deploy the app to EKS with the `eks` overlay, pointing at RDS. Test it through the ALB's own DNS name.
4. Freeze writes on the old stack (scale the worker to 0). Take a final dump, restore it, and switch DNS.
5. Keep the old instance for a week as a fallback, then `terraform destroy` it.
