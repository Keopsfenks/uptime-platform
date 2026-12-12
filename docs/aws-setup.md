# Going live on AWS

Everything in this guide is code that already runs or validates locally: Terraform `validate`, the AWS overlay and `deploy.sh` tested end to end on k3d. What is left are the steps only an account owner can do.

**Prerequisite:** the GitHub repository must be **public**. The node clones it anonymously at boot, and `deploy.sh` fetches each commit the same way.

**Region:** `eu-north-1` (Stockholm). My account's default project region is eu-north-1, and `aws login` refused other regions. Stockholm is also one of the cheaper EU regions.

**Expected cost:** about 21 USD/month, paid from the new-account credits. On-demand prices come from the AWS Pricing API for eu-north-1, December 2026:
- t3.small: 0.0216 USD/h → ~15.8 USD
- 20 GB gp3: 0.0836 USD/GB-month → ~1.7 USD
- public IPv4: 0.005 USD/h → ~3.7 USD
- ECR and S3: cents

When I wrote this, new accounts on the AWS Free plan got 100 USD in credits, plus up to 100 USD more for completing activities, valid for 6 months.
- Running all 6 months costs ~127 USD. That is more than the guaranteed 100 USD, so I either earn some of the activity credits or `terraform destroy` when I am not using it.
- `c7i-flex.large` (4 GiB) is also on the Free plan list and would fit Grafana, but at 0.0908 USD/h (~66 USD/month) it would burn the credits in about 3 months.

## 0. Account hygiene (before any Terraform)

1. Create the account on the **Free plan** and turn on **MFA for the root user**. After that I do not use root again.
2. **Do not enable AWS Organizations or IAM Identity Center.** Either one moves the account to the paid plan, and the Free plan credits are lost.
3. Create an IAM user for myself with console access and MFA. For the setup phase it gets `AdministratorAccess`.
4. Sign in from the CLI with short-lived credentials instead of access keys. This needs AWS CLI ≥ 2.32:

   ```bash
   aws login --profile uptime
   export AWS_PROFILE=uptime
   ```

   If Terraform cannot pick these credentials up, export them for the current shell:

   ```powershell
   aws configure export-credentials --profile uptime --format powershell | Invoke-Expression
   ```

## 1. Bootstrap: budget alarm + state bucket

```bash
cd infra/bootstrap
cp terraform.tfvars.example terraform.tfvars      # my e-mail, gitignored
terraform init
terraform apply
```

The budget alarm is applied first, so every later mistake costs an e-mail, not money. The output `state_bucket` is needed in the next step.

## 2. Main stack

```bash
cd ../terraform
cp terraform.tfvars.example terraform.tfvars
terraform init -backend-config="bucket=<state_bucket>"
terraform plan -out tfplan        # read it: ~30 resources, 1 instance, 1 EIP
terraform apply tfplan
```

- Confirm the SNS subscription e-mail. Without that, CloudWatch alarms go nowhere.
- The instance needs about 2 minutes to install k3s.

```bash
aws ssm start-session --target <instance_id>
sudo cloud-init status --wait            # "status: done"
sudo k3s kubectl get nodes               # Ready
```

## 3. Platform add-ons (once, in the SSM session)

```bash
sudo -i
cd /opt/uptime-platform
kubectl apply -k platform/cert-manager
kubectl -n cert-manager wait --for=condition=complete job/cert-manager-startupapicheck --timeout=300s
kubectl apply -k platform/issuers

# monitoring: AWS overrides first (Grafana off on 2 GB, optional Telegram), then the stack
cp monitoring/stack/aws-values.example.yaml monitoring/stack/secrets/aws-values.yaml   # edit if needed
kubectl apply -f monitoring/stack/secrets/aws-values.yaml
printf 'admin-user=admin
admin-password=%s
' "$(openssl rand -hex 16)" > monitoring/stack/secrets/grafana.env
kubectl apply -k monitoring/stack
until kubectl get crd prometheusrules.monitoring.coreos.com; do sleep 5; done
kubectl apply -k monitoring/uptime
```

**Memory budget, measured on k3d with everything running:**
- The pods use about 1.35 GiB in total. Grafana takes ~0.5 GiB of that (sidecars included) and Prometheus ~0.4 GiB.
- k3s, containerd and the OS need roughly 0.5 GiB more.
- That adds up to the whole 2 GiB of a t3.small. So on AWS I turn Grafana off: `aws-values.yaml` sets `grafana.enabled: false`.
- **CPU was the real limit, not memory.** A T3 instance starts with zero CPU credits, and with `cpu_credits = "standard"` it is held at 20% CPU until it earns more. Installing the monitoring stack on the fresh node took the live site down ([postmortem](postmortems/2026-12-12-node-out-of-cpu-credits.md)). Right now the live node runs only the app, and the monitoring stack is not installed there.
- My options to bring it back: wait a day for the credit balance to fill (up to 576 credits) and try again, switch to `cpu_credits = "unlimited"` (surplus CPU is billed), or use a `t3.medium`.
- Prometheus and Alertmanager stay, so every alert still works.
- If I want dashboards on AWS, I would switch `instance_type` to `t3.medium`. That costs about 16 USD/month more.

To look at metrics, I run a Prometheus port-forward in two hops:

```bash
# on the node (SSM session):
kubectl -n monitoring port-forward svc/kps-prometheus 9090:9090
# on my laptop, second terminal:
aws ssm start-session --target <instance_id> --document-name AWS-StartPortForwardingSession   --parameters portNumber=9090,localPortNumber=9090
```

## 4. Connect GitHub Actions

In the repository settings:

- **Environments → New environment → `production`.** Optionally add myself as a required reviewer, so every deploy waits for my approval.
- **Variables:**

  | Variable | Value |
  |---|---|
  | `AWS_DEPLOY_ROLE_ARN` | `terraform output github_deploy_role_arn` |
  | `AWS_INSTANCE_ID` | `terraform output instance_id` |
  | `AWS_REGION` | `eu-north-1` |
  | `APP_URL` | `terraform output app_url` |

No secrets are needed: the workflow gets temporary AWS credentials through OIDC.

**The OIDC subject must match exactly.** My first deploy failed with `Not authorized to perform sts:AssumeRoleWithWebIdentity`. The trust policy expected `repo:Keopsfenks/uptime-platform:environment:production`, but this repository uses GitHub's immutable subjects. The token actually says `repo:Keopsfenks@51726168/uptime-platform@1485100657:environment:production`. The numbers are the owner and repository IDs, so a repository deleted and recreated under the same name cannot assume the role. I check what GitHub sends before applying:

```bash
gh api repos/OWNER/REPO/actions/oidc/customization/sub
```

and put the `sub_claim_prefix` from that output into `github_oidc_subject_prefix`.

The next push to `main` runs these steps:
1. Test.
2. Build and push `uptime-platform:<sha>` to ECR.
3. Run `deploy.sh <sha>` on the node through SSM. On the first run it generates the database password and the API key.
4. Smoke-test `/readyz`.

## 5. After the first deploy

```bash
# API key, generated on the node, root-only:
aws ssm start-session --target <instance_id>
sudo cat /etc/uptime-platform/app.env
```

```bash
curl -X POST https://<ip-with-dashes>.sslip.io/api/targets \
  -H "X-API-Key: <key>" -H "Content-Type: application/json" \
  -d '{"name":"Example","url":"https://example.com"}'
```

Checks:
- The certificate is a real Let's Encrypt certificate (cert-manager uses the HTTP-01 challenge on port 80).
- `kubectl -n uptime get certificate` shows READY = True.
- `kubectl -n uptime create job --from=cronjob/postgres-backup backup-first` produces an object under `postgres/` in the backup bucket.

## 6. Alerts to Telegram (optional)

1. Create a bot with @BotFather and get your chat id.
2. Uncomment the `alertmanager` block in `monitoring/stack/secrets/aws-values.yaml` and fill in the bot token and chat id.
3. Run `kubectl apply -f` on it again. The file is gitignored, so the token never reaches Git.

## Teardown

```bash
cd infra/terraform && terraform destroy
```

- This removes everything except the bootstrap stack.
- The state bucket has `prevent_destroy`.
- The budget alarm stays on as well, which is what I want.
