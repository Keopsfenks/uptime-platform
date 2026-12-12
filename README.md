# uptime-platform

> **TR özet:** Bu projeyi bulut ve platform mühendisliğini uçtan uca öğrenmek için yaptım.
>
> - Uygulama, URL'leri izleyen küçük bir servis ve durum sayfası: Python, FastAPI ve Postgres.
> - Asıl iş, uygulamanın çevresindeki platform:
>   - Kubernetes (k3s): probe'lar, sıfır kesintili rolling update, güvenlik sertleştirmesi
>   - Prometheus, Grafana ve Alertmanager ile izleme ve alarmlar
>   - Terraform ile AWS altyapısı: VPC, EC2, ECR, S3, IAM, GitHub OIDC, bütçe alarmı
>   - GitHub Actions ile test, build ve deploy
>   - Gerçek olaylardan yazılmış runbook'lar ve postmortem'ler
> - Her şeyi önce kendi bilgisayarımda k3d üzerinde çalıştırdım. 12 Aralık'ta AWS'de canlıya aldım ve doğruladım; hesabım ücretli planda çıktığı için sonra `terraform destroy` ile kaldırdım.

A small uptime monitor and public status page, and, more importantly, the platform around it. I built it to learn cloud and platform engineering by doing: running a service on Kubernetes, watching it, breaking it on purpose and writing down what happened.

**Status:** on 12 December 2026 I took it live on AWS: one EC2 `t3.small` in eu-north-1, real Let's Encrypt certificate, deploys from GitHub Actions through OIDC and SSM, and a nightly backup to S3 that I tested by hand. It ran for about an hour, and I learned two things the local cluster could not teach me ([postmortem](docs/postmortems/2026-12-12-node-out-of-cpu-credits.md)). Then I ran `terraform destroy`, because my account turned out to be on the paid plan with no credits. Bringing it back takes `terraform apply` and four repository variables, see [docs/aws-setup.md](docs/aws-setup.md).

## What it does

- `POST /api/targets` (API key protected) adds a URL to watch.
- A worker checks every URL once a minute and stores status code and latency in Postgres.
- `/` is a public status page with the current state and the 24-hour uptime of each URL.

## Architecture

```mermaid
flowchart LR
  user([Visitor]) -->|HTTPS| traefik[Traefik Ingress]
  subgraph node[k3s node]
    traefik --> api1[api pod]
    traefik --> api2[api pod]
    api1 & api2 --> pg[(Postgres<br/>StatefulSet + PVC)]
    worker[worker pod] --> pg
    worker -->|HTTP checks| internet((Internet))
    prom[Prometheus] -.scrapes :9100.-> api1 & api2 & worker
    prom --> am[Alertmanager] --> tg([Telegram])
    graf[Grafana] --> prom
    backup[CronJob pg_dump] --> pg
  end
  backup -->|nightly| s3[(S3)]
  gha[GitHub Actions] -->|OIDC| ecr[(ECR)]
  gha -->|SSM Run Command| node
  node -.pulls images.-> ecr
  cw[CloudWatch] -.status checks, auto-recover.-> node
```

| Layer | Locally (k3d) | On AWS |
|---|---|---|
| Kubernetes | k3d (k3s in Docker) | k3s on one EC2 `t3.small` |
| Images | k3d registry | ECR, pulled with `ecr-credential-provider` (no stored tokens) |
| TLS | – | cert-manager + Let's Encrypt, `sslip.io` hostname |
| Backups | – | CronJob `pg_dump` → S3 (14-day lifecycle) |
| Monitoring | Prometheus, Alertmanager, Grafana | Prometheus + Alertmanager. Grafana is off: I measured the pods at ~1.35 GiB, which does not fit next to k3s in 2 GiB |
| Access | kubectl | SSM Session Manager, no SSH port |
| CI/CD | – | GitHub Actions → OIDC role → ECR → SSM runs `deploy.sh` |

## Repository layout

```
app/                 FastAPI app, worker, migrations, tests, Dockerfile
k8s/base/            Deployments, StatefulSet, Job, Service, Ingress (environment independent)
k8s/overlays/local/  k3d: local registry, local secrets
k8s/overlays/aws/    EC2: TLS, backup CronJob, host from site config
monitoring/          kube-prometheus-stack (k3s HelmChart), alert rules, Grafana dashboard
platform/            cert-manager and Let's Encrypt issuers
infra/bootstrap/     budget alarm + Terraform state bucket (applied first)
infra/terraform/     VPC, EC2, ECR, S3, IAM, GitHub OIDC, CloudWatch alarms
infra/terraform-prod/ EKS + RDS design, validated only, never applied
deploy/aws/          deploy script that runs on the node
docs/                runbooks, postmortems, setup guides, production design
```

## Decisions I can explain

- **Readiness and liveness are different probes.** `/readyz` checks the database: if it fails, the pod stops getting traffic but is not restarted. `/healthz` checks only the process. Putting the database into liveness would restart every API pod during a database outage and make it worse.
- **Zero-downtime rollouts.** `maxUnavailable: 0`, two replicas and a 5-second `preStop` sleep. I measured the difference: without the sleep, 1 of 200 requests got a 502 while a pod was being killed. With it, 0 of 450 did. See [the postmortem](docs/postmortems/2026-12-07-502-during-pod-termination.md).
- **Hardened pods.** Non-root, read-only root filesystem, all Linux capabilities dropped, `RuntimeDefault` seccomp, memory limits. I left out CPU limits on purpose to avoid throttling on a small node.
- **Metrics on a private port.** `/metrics` is served on `:9100`, which the Ingress never routes to. The worker exposes `uptime_worker_last_round_timestamp_seconds`, so an alert fires if the watcher itself stops working.
- **One image, two processes.** The API and the worker run the same image with different commands, so they cannot drift apart in version.
- **No long-lived cloud credentials anywhere.**
  - GitHub Actions assumes an IAM role through OIDC, and only from the `production` environment of this repository.
  - The node pulls from ECR with its instance role.
  - I reach the node through SSM, not SSH.
- **Cost guardrails come first.** The budget alarm is part of the bootstrap stack, which is applied before anything else. It excludes credits, so it tracks how fast the credits are burning instead of staying at $0. t3 CPU credits are set to `standard` so the instance cannot run up surplus charges.
- **Secrets never touch Git.** Locally they come from gitignored `.env` files through Kustomize `secretGenerator`. The hashed names restart pods when a secret changes. On AWS, `deploy.sh` generates them once on the node (hex only, see the first postmortem), and k3s encrypts Secrets at rest.

## Run it locally

Requirements: Docker Desktop, k3d, kubectl, Python 3.13.

```bash
k3d registry create registry.localhost --port 5050
k3d cluster create uptime --registry-use k3d-registry.localhost:5050 -p "8080:80@loadbalancer"

# secrets (gitignored): copy the examples and set real values
cp k8s/overlays/local/secrets/postgres.env.example k8s/overlays/local/secrets/postgres.env
cp k8s/overlays/local/secrets/app.env.example      k8s/overlays/local/secrets/app.env

docker build -t localhost:5050/uptime-platform:0.2.2 app
docker push localhost:5050/uptime-platform:0.2.2
kubectl apply -k k8s/overlays/local
# open http://localhost:8080
```

Monitoring (optional; the pods use about 1.35 GiB of RAM, measured):

```bash
cp monitoring/stack/secrets/grafana.env.example monitoring/stack/secrets/grafana.env
kubectl apply -k monitoring/stack     # wait until the CRDs exist
kubectl apply -k monitoring/uptime
kubectl -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80   # http://localhost:3000
```

Tests:

```bash
cd app && pip install -r requirements-dev.txt
ruff check . && pytest              # integration tests run when TEST_DATABASE_URL is set
```

## Docs

- [AWS setup](docs/aws-setup.md): the steps to go from zero to a live URL
- Runbooks:
  - [target down](docs/runbooks/target-down.md)
  - [worker stale](docs/runbooks/worker-stale.md)
  - [API not ready](docs/runbooks/api-not-ready.md)
  - [Postgres disk](docs/runbooks/postgres-disk.md)
  - [database auth failed](docs/runbooks/database-auth-failed.md)
  - [bad deploy / rollback](docs/runbooks/rollback.md)
  - [restore a backup](docs/runbooks/restore-backup.md)
- Postmortems:
  - [migration could not log in to Postgres](docs/postmortems/2026-12-06-migration-password.md)
  - [502 while a pod was terminating](docs/postmortems/2026-12-07-502-during-pod-termination.md)
  - [live site down after installing monitoring on a node with no CPU credits](docs/postmortems/2026-12-12-node-out-of-cpu-credits.md)
- [Production design](docs/production-design.md): how I would run this on EKS and RDS, with a cost estimate

## Known limitations

These are choices I made on purpose for a single-node, near-zero-budget setup. Each one comes with what I would do instead.

- **Single node.** If the EC2 instance dies, the site is down until CloudWatch recovers it. Postgres lives on the node's disk, and the nightly S3 dump is the safety net. → EKS across 3 AZs plus RDS Multi-AZ (see the production design).
- **Sequential checks.** The worker checks one URL after another. A slow target delays the round. The timeout in `urllib` applies per socket operation, not to the whole request: I saw one check take 13 s with a 10 s timeout. → A thread pool with an overall deadline.
- **No connection pool.** Each request opens a Postgres connection. Fine at this scale. → `psycopg_pool`, or PgBouncer in front of RDS.
- **Pods share the node's IAM role** through IMDS (hop limit 2), because the backup job needs S3 access. → EKS Pod Identity, one role per workload.
- **The worker requests whatever URL it is given.** Only `http(s)` is allowed and only status codes are stored, but an API key holder could point it at internal addresses. → Block private and link-local ranges before connecting.
- **Kustomize does not prune.** Removed objects and old hashed Secrets stay in the cluster until I delete them. → Argo CD or Flux with pruning.
