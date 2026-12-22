#!/usr/bin/env bash
# Nightly backup, run by the "backup" service: a database dump plus the uploaded files,
# into ./backups on the server, keeping BACKUP_KEEP_DAYS days. Run once now with:
#   docker compose -f docker-compose.prod.yml exec backup bash /backup.sh now
set -uo pipefail
umask 077  # backups hold client data: readable by the owner only

backup_once() {
  local ts; ts=$(date +%Y%m%d-%H%M)
  if pg_dump -h db -U postgres -Fc my_accountant -f "/backups/my_accountant-$ts.dump.part"; then
    mv "/backups/my_accountant-$ts.dump.part" "/backups/my_accountant-$ts.dump"
    echo "$(date) database backup my_accountant-$ts.dump"
  else
    rm -f "/backups/my_accountant-$ts.dump.part"; echo "$(date) DATABASE BACKUP FAILED"
  fi
  tar -czf "/backups/uploads-$ts.tgz.part" -C /data uploads && mv "/backups/uploads-$ts.tgz.part" "/backups/uploads-$ts.tgz" \
    && echo "$(date) files backup uploads-$ts.tgz"
  chmod 600 /backups/*.dump /backups/*.tgz 2>/dev/null
  find /backups -maxdepth 1 \( -name 'my_accountant-*.dump' -o -name 'uploads-*.tgz' \) -mtime +"$BACKUP_KEEP_DAYS" -delete
}

if [[ "${1:-}" == "now" ]]; then backup_once; exit; fi

echo "backups run daily at $BACKUP_AT ($(date +%Z))"
while true; do
  now=$(date +%s); next=$(date -d "today $BACKUP_AT" +%s)
  (( next <= now )) && next=$(date -d "tomorrow $BACKUP_AT" +%s)
  sleep $(( next - now ))
  backup_once
done
