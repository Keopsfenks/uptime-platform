# Postmortem: the migration Job could not log in to Postgres

- **Date:** 6–7 December 2026 (times are Istanbul time, approximate where marked)
- **Environment:** local k3d cluster. No users were affected, but the same mistake would have blocked the first production deploy.
- **Impact:** the schema migration failed. Nothing that depends on the schema could be deployed for about 2 hours.

## Summary

The migration Job failed with `FATAL: password authentication failed for user "uptime"`. The password in my secrets file contained spaces, and the app builds its connection string as a URL:

```
postgresql://$(POSTGRES_USER):$(POSTGRES_PASSWORD)@postgres:5432/$(POSTGRES_DB)
```

I fixed it by rotating to a URL-safe password. The incident took longer than it needed to for three reasons:
- One of my diagnostic checks gave a false "the password works".
- The secret had to be changed in two places.
- My second attempt introduced trailing whitespace.

## Timeline

| Time | Event |
|---|---|
| 6 Dec, evening | `kubectl apply -k k8s` creates the `migrate` Job. All retries fail with `password authentication failed`. |
| shortly after | **Check 1:** log in from inside the Postgres pod with the same password, using `psql -h 127.0.0.1`. It works. **Conclusion (wrong in the details):** the password is fine, so the transport must be the problem. The characters of the password are inspected without printing it: 14 characters, 4 of them spaces. |
| ~+10 min | The failed Job is gone. `ttlSecondsAfterFinished: 600` removed it, together with its logs. |
| 7 Dec 01:13 | The Job is re-applied without changing the password. It fails the same way. The secret's hash suffix (`cdtm6ggc9m`) had not changed, which shows the file was never edited. |
| ~01:20 | Password rotated:<br>1. Generated with `secrets.token_urlsafe(24)`.<br>2. `ALTER USER` in the database.<br>3. Secrets file updated.<br>4. `delete job` and `apply`.<br>Migration succeeds. |
| ~01:25 | **Check 2**, this time against the pod IP instead of `127.0.0.1`: the password in the secret is rejected. The new value had been pasted with **two trailing spaces**, so the database and the secret still disagreed. The migration had passed by luck. |
| ~01:45 | Trailing whitespace removed. `kubectl apply` shows a new secret name (`…-8859f988ff`). The pod-IP check passes, and so does the migration. **Resolved.** |

## Root cause

**Most likely:** the spaces in the password, placed into a URL without percent-encoding.

**Not proven.** I have to be honest about the evidence:
- The only check that said "the database accepts this password" went through `127.0.0.1`, which does not check passwords at all (see below). So I never confirmed that the database and the secret agreed before the rotation.
- During the second attempt, a URL with two *trailing* spaces in the password still logged in, against a database password without them. The client's URL parsing is more forgiving than I assumed, at least at the end of the password.
- So a second explanation is possible: the database and the secret were already out of sync from first initialisation. The Postgres image only reads `POSTGRES_PASSWORD` when it initialises an **empty** data directory, so editing the secret after that changes nothing in the database.

I can no longer tell the two apart, because the old password is gone. The fixes below cover both:
- A URL-safe alphabet removes the encoding question.
- The two-step rotation (`ALTER USER` first, then the secret) removes the drift.
- The pod-IP check detects either problem in seconds.

## Why diagnosis was slow

The check from inside the pod used `127.0.0.1`. The Postgres image's `pg_hba.conf` contains:

```
host all all 127.0.0.1/32 trust          # no password asked
host all all all          scram-sha-256  # everyone else
```

So that check would have succeeded with **any** password. It proved nothing. The app connects over the pod network, so the check has to take the same path: `psql -h $(hostname -i)`.

## What went well

- Kustomize `secretGenerator` puts a hash of the content into the secret name. "`secret/... unchanged`" in the apply output showed immediately that my edit had not been saved.
- `backoffLimit` let the migration retry by itself after the Postgres pod restarted. The pod restart briefly removed its DNS record, because a headless Service only publishes ready pods.

## Action items

| Action | Status |
|---|---|
| Generate passwords from a URL-safe alphabet only. `deploy/aws/deploy.sh` uses `openssl rand -hex`. | Done |
| Runbook for this symptom, with the correct (pod IP) check | Done: [database-auth-failed](../runbooks/database-auth-failed.md) |
| Keep failed Job logs longer than 10 minutes, or ship logs off the node (Loki) | Open |
| Build the URL from separate `PG*` variables instead of string interpolation, so no encoding is needed | Open |
