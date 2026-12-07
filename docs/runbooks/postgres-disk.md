# Runbook: UptimePostgresVolumeFilling

**Alert:** less than 15% free on `data-postgres-0` for 10 minutes (warning).

**Why it matters:** when the volume is full, Postgres stops accepting writes. The worker's inserts fail, and the status page freezes.

## Triage

```bash
kubectl -n uptime exec postgres-0 -- df -h /var/lib/postgresql/data
kubectl -n uptime exec postgres-0 -- psql -U uptime -d uptime -c \
  "SELECT relname, pg_size_pretty(pg_total_relation_size(relid)) FROM pg_statio_user_tables ORDER BY pg_total_relation_size(relid) DESC;"
```

`checks` grows by one row per target per minute. That is about 1,440 rows per target per day.

## Options, fastest first

1. **Delete old checks.** The status page only uses the last 24 hours:

   ```bash
   kubectl -n uptime exec postgres-0 -- psql -U uptime -d uptime -c \
     "DELETE FROM checks WHERE checked_at < now() - interval '30 days';"
   kubectl -n uptime exec postgres-0 -- psql -U uptime -d uptime -c "VACUUM (ANALYZE) checks;"
   ```

   Plain `VACUUM` makes the space reusable but does not shrink the files. `VACUUM FULL` does shrink them, but it locks the table.

2. **Grow the volume.** k3s `local-path` volumes live on the node's disk and cannot be resized through the PVC. On AWS, grow the EBS root volume (`volume_size` in `infra/terraform/compute.tf`), then run `growpart` and `resize2fs` on the node.

3. **Long term:** a retention job (CronJob running the delete above nightly), or RDS with storage autoscaling (see the production design).
