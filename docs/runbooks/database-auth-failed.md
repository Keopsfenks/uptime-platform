# Runbook: "password authentication failed"

**Symptom:** the API, the worker or the migration Job logs `FATAL: password authentication failed for user "uptime"`.

This runbook comes from a real incident: [postmortem 2026-12-06](../postmortems/2026-12-06-migration-password.md).

## 1. Test the password the way the app uses it

```bash
# Over the pod network. NOT 127.0.0.1: the postgres image trusts localhost
# connections without a password, so that test always "works".
kubectl -n uptime exec postgres-0 -- sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" psql -h "$(hostname -i)" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select 1"'
```

- **Fails:** the database and the secret disagree. Go to step 3.
- **Works:** the password is right but gets mangled on the way. Go to step 2.

## 2. Characters that break a URL

The app connects with `postgresql://user:PASSWORD@postgres:5432/db`. Spaces, `@ : / # ? %` and trailing whitespace in the password break that URL. Check without printing the secret:

```bash
kubectl -n uptime get secret -o name | grep postgres-credentials
kubectl -n uptime get secret <name> -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d | \
  python -c "import sys,re; v=sys.stdin.read(); print(len(v), [c for c in v if not re.match(r'[A-Za-z0-9_-]', c)])"
```

## 3. Rotate the password (two steps, in this order)

The Postgres image reads `POSTGRES_PASSWORD` **only** when it initialises an empty data directory. Changing only the secret does nothing to an existing database.

```bash
NEW=$(openssl rand -hex 24)
# 1) database first (the local socket inside the pod does not need the old password)
kubectl -n uptime exec postgres-0 -- psql -U uptime -d uptime -c "ALTER USER uptime PASSWORD '$NEW';"
# 2) then the secret source:
#    local:  k8s/overlays/local/secrets/postgres.env
#    AWS:    /etc/uptime-platform/postgres.env on the node
# 3) re-apply. The secret gets a new hash suffix, so every pod that uses it restarts.
kubectl -n uptime delete job migrate --ignore-not-found   # a Job's template is immutable
kubectl apply -k k8s/overlays/local                       # on AWS: deploy.sh
```

If the apply output says `secret/postgres-credentials-... unchanged`, your file edit was not saved.

## 4. Verify

Repeat step 1. Then check `kubectl -n uptime logs job/migrate` → `schema applied`, and `curl /readyz` → `ready`.
