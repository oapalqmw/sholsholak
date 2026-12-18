#!/bin/sh
# Edit 62: return freed heap to the OS (OOM 137 loop) and cap PHP.
export MALLOC_TRIM_THRESHOLD_=65536
export MALLOC_ARENA_MAX=2
export PYTHONMALLOC=malloc
# Sholsholak start: PHP webhook bot + Telethon self attacker (Edit 27).
# Railway gives the port in $PORT; default 8080 for local runs.
for f in *.php; do php -l "$f" > /dev/null || exit 1; done
# Edit 51 — storage self-heal BEFORE setup_database.php writes to
# /data: expired/oversized dl/ links, stale temp downloads and
# over-cap recent caches are pruned, so a full volume (the Errno 28
# on تبدیل به لینک) recovers on deploy instead of failing setup.
# Best-effort: a cleanup failure never blocks startup.
echo "storage cleanup (Edit 60 emergency headroom)..."
python3 -c "import sys; sys.path.insert(0, 'selfbot'); import main; print(main.cleanup_storage())" || true
php setup_database.php
# Edit 94 ROOT («اتکر خاموشه، /start جواب نمیده»): the webhook
# still pointed at the STOPPED second server after the Edit 92
# rollback — nothing ever set it back. Point webhook + menu
# button at THIS server on every boot, in the background with
# retries (Telegram/network may not be ready at second 0; a
# failed attempt must never block the PHP server from starting,
# and setup_menu.php exits non-zero until the webhook verifies).
echo "pointing webhook+menu at this server (Edit 94)..."
( for i in 1 2 3 4 5 6; do
    if php setup_menu.php; then echo "webhook setup ok (Edit 94)"; break; fi
    echo "webhook setup retry $i (Edit 94)"; sleep 10
  done ) &
# Self attacker in the background: it stays idle until
# TELETHON_API_ID / TELETHON_API_HASH are set, and restarts itself
# if it ever crashes (10s between restarts).
echo "starting selfbot supervisor+self (Edit 94, unbuffered)..." 
(while true; do python3 -u selfbot/main.py; echo "selfbot exited ($?), restarting in 10s"; sleep 10; done) &
# Python helper bot (Edit 45): long-polls every set helper token
# (self_helper rows) and answers the panel inline queries +
# callbacks — same restart loop as the self-bot, no public port.
echo "starting helper (Edit 94, unbuffered)..." 
(while true; do python3 -u selfbot/helper.py; echo "helper exited ($?), restarting in 10s"; sleep 10; done) &
# Edit 81 ROOT (miniapp «خطا در اتصال به سرور»): php -S is
# single-threaded by default; webhook + 30s bundle sync +
# miniapp api serialized on ONE worker, so api.php queued
# behind sync/webhook and the fetch died. 4 workers (PHP>=8.1
# non-Windows) keep miniapp responsive.
export PHP_CLI_SERVER_WORKERS=4
exec php -d memory_limit=160M -d opcache.enable_cli=1 -S 0.0.0.0:${PORT:-8080} router.php
