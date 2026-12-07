# Runbook: restore Postgres from a backup

Backups are written nightly at 03:00 Istanbul time by the `postgres-backup` CronJob. Format: `pg_dump --format=custom`. Location: `s3://uptime-platform-backups-<account>/postgres/`. They expire after 14 days.

## Take a backup now

```bash
kubectl -n uptime create job --from=cronjob/postgres-backup backup-manual-$(date +%s)
kubectl -n uptime logs job/<name> -c dump      # file name and size
kubectl -n uptime logs job/<name> -c upload    # upload result
```

## Restore drill (safe: restores into a scratch database)

I practised this locally. Restored into a second database, the row counts matched the original (`targets=3, checks=158`).

```bash
# on the node (SSM session), or anywhere with the instance role:
aws s3 ls s3://uptime-platform-backups-<account>/postgres/
aws s3 cp s3://uptime-platform-backups-<account>/postgres/<file>.dump /tmp/restore.dump
kubectl -n uptime cp /tmp/restore.dump postgres-0:/tmp/restore.dump

kubectl -n uptime exec postgres-0 -- sh -c '
  psql -U uptime -d uptime -c "CREATE DATABASE uptime_restore_check" &&
  pg_restore -U uptime -d uptime_restore_check --no-owner /tmp/restore.dump &&
  psql -U uptime -d uptime_restore_check -c "select count(*) from targets"'
```

## Real restore (data loss on the live database)

1. Stop writers: `kubectl -n uptime scale deploy/worker deploy/api --replicas=0`.
2. Restore over the live database:

   ```bash
   kubectl -n uptime exec postgres-0 -- pg_restore -U uptime -d uptime --clean --if-exists --no-owner /tmp/restore.dump
   ```

3. Start the API and the worker again: `kubectl apply` the overlay, or scale them back to 2 and 1.
4. Expect a gap in the data. Everything after the dump's timestamp is lost.

**RPO:** up to 24 hours (nightly dump). **RTO:** minutes. RDS point-in-time recovery would bring the RPO down to about 5 minutes (see the production design).
