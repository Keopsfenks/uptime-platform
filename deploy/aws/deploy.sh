#!/usr/bin/env bash
# Deploys one commit to the k3s node. Run as root on the EC2 instance;
# GitHub Actions calls it through SSM Run Command:
#
#   deploy.sh <git-sha> [image-tag]
#
# Everything environment-specific is discovered on the machine (IMDS) or can
# be overridden with environment variables, which is how I test it on k3d.
set -euo pipefail

SHA=${1:?usage: deploy.sh <git-sha> [image-tag]}
TAG=${2:-$SHA}
REPO_DIR=${REPO_DIR:-/opt/uptime-platform}
SECRETS_DIR=${SECRETS_DIR:-/etc/uptime-platform}
export KUBECONFIG=${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}

log() { echo "[deploy] $*"; }

# --- 1. Facts about this machine -------------------------------------------
imds() {
  local token
  token=$(curl -sf -X PUT http://169.254.169.254/latest/api/token \
    -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
  curl -sf -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/$1"
}
if [[ -z "${HOST:-}" || -z "${IMAGE:-}" || -z "${BACKUP_BUCKET:-}" || -z "${AWS_REGION:-}" ]]; then
  identity=$(imds dynamic/instance-identity/document)
  account=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["accountId"])' <<<"$identity")
  region=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["region"])' <<<"$identity")
  public_ip=$(imds meta-data/public-ipv4)
  HOST=${HOST:-${public_ip//./-}.sslip.io}
  IMAGE=${IMAGE:-$account.dkr.ecr.$region.amazonaws.com/uptime-platform}
  BACKUP_BUCKET=${BACKUP_BUCKET:-uptime-platform-backups-$account}
  AWS_REGION=${AWS_REGION:-$region}
fi
log "commit=$SHA image=$IMAGE:$TAG host=$HOST"

# --- 2. The manifests of exactly this commit -------------------------------
if [[ "${SKIP_FETCH:-0}" != "1" ]]; then
  git -C "$REPO_DIR" fetch --quiet --depth 1 origin "$SHA"
  git -C "$REPO_DIR" checkout --quiet --force --detach FETCH_HEAD
fi
OVERLAY=$REPO_DIR/k8s/overlays/aws

# --- 3. Secrets: generated once, kept on the node, never in git ------------
# Hex only: the password ends up inside a postgresql:// URL, where characters
# like spaces, @ or / would break it (see docs/postmortems/).
mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"
if [[ ! -f "$SECRETS_DIR/postgres.env" ]]; then
  log "generating database credentials (first deploy)"
  printf 'POSTGRES_USER=uptime\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=uptime\n' "$(openssl rand -hex 24)" \
    > "$SECRETS_DIR/postgres.env"
fi
if [[ ! -f "$SECRETS_DIR/app.env" ]]; then
  log "generating API key (first deploy)"
  printf 'API_KEY=%s\n' "$(openssl rand -hex 32)" > "$SECRETS_DIR/app.env"
fi
chmod 600 "$SECRETS_DIR"/*.env
install -m 600 "$SECRETS_DIR/postgres.env" "$SECRETS_DIR/app.env" "$OVERLAY/secrets/"
printf 'HOST=%s\nBACKUP_BUCKET=%s\nAWS_REGION=%s\n' "$HOST" "$BACKUP_BUCKET" "$AWS_REGION" \
  > "$OVERLAY/secrets/site.env"

# --- 4. Pin the image of this release --------------------------------------
# The release directory sits next to the overlay, not inside it: kustomize
# rejects a kustomization that includes one of its own parent directories.
RELEASE=$REPO_DIR/k8s/release
mkdir -p "$RELEASE"
cat > "$RELEASE/kustomization.yaml" <<YAML
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - ../overlays/aws
images:
  - name: uptime-platform
    newName: $IMAGE
    newTag: "$TAG"
YAML

# --- 5. Apply and wait ------------------------------------------------------
# A Job's pod template is immutable; the migration Job is recreated each
# release (the schema is idempotent, so re-running it is safe).
kubectl -n uptime delete job migrate --ignore-not-found
kubectl apply -k "$RELEASE"

# Generous timeouts: with no CPU credits left, the first migration of a new
# image took 3m43s on the t3.small (2026-12-12 postmortem). Worst case is
# 300 + 2 x 240 = 780 s, inside the 900 s SSM execution timeout.
if ! kubectl -n uptime wait --for=condition=complete job/migrate --timeout=300s; then
  log "migration failed"
  kubectl -n uptime logs job/migrate --tail=50 || true
  exit 1
fi
for deploy in api worker; do
  if ! kubectl -n uptime rollout status "deploy/$deploy" --timeout=240s; then
    log "rollout of $deploy did not finish; the previous ReplicaSet keeps serving"
    kubectl -n uptime get pods -o wide
    kubectl -n uptime describe "deploy/$deploy" | tail -20
    exit 1
  fi
done
log "deployed $SHA"
