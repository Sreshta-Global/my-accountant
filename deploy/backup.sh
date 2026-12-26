#!/usr/bin/env bash
# Nightly backup, run by the "backup" service: a database dump into ./backups, keeping BACKUP_KEEP_DAYS days,
# and the uploaded files into ./backups/uploads. A file never changes once uploaded, so each is copied once; one that
# was deleted in the app stays there as NAME.gone for BACKUP_KEEP_DAYS more days. Run once now with:
#   docker compose -f docker-compose.prod.yml exec backup bash /backup.sh now
set -uo pipefail
umask 077  # backups hold client data: readable by the owner only

copy_uploads() {
  local from=/data/uploads to=/backups/uploads f new=0
  mkdir -p "$to"
  while IFS= read -r -d '' f; do
    [[ -e "$to/$f" ]] && continue
    mkdir -p "$to/$(dirname "$f")"
    if cp -p "$from/$f" "$to/$f.part" && mv "$to/$f.part" "$to/$f"; then new=$((new + 1)); else echo "$(date) FILE BACKUP FAILED: $f"; fi
  done < <(cd "$from" && find . -type f -print0)
  while IFS= read -r -d '' f; do
    [[ -e "$from/$f" ]] || { mv "$to/$f" "$to/$f.gone" && touch "$to/$f.gone"; }
  done < <(cd "$to" && find . -type f ! -name '*.gone' ! -name '*.part' -print0)
  find "$to" -type f -name '*.gone' -mtime +"$BACKUP_KEEP_DAYS" -delete
  echo "$(date) files backup: $new new"
}

backup_once() {
  local ts; ts=$(date +%Y%m%d-%H%M)
  if pg_dump -h db -U postgres -Fc my_accountant -f "/backups/my_accountant-$ts.dump.part"; then
    mv "/backups/my_accountant-$ts.dump.part" "/backups/my_accountant-$ts.dump"
    echo "$(date) database backup my_accountant-$ts.dump"
  else
    rm -f "/backups/my_accountant-$ts.dump.part"; echo "$(date) DATABASE BACKUP FAILED"
  fi
  copy_uploads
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
