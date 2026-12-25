#!/bin/sh
# Edit 62: return freed heap to the OS (OOM 137 loop) and cap PHP.
export MALLOC_TRIM_THRESHOLD_=16384
export MALLOC_MMAP_THRESHOLD_=65536
export MALLOC_ARENA_MAX=1
export PYTHONMALLOC=malloc
export PYTHONDONTWRITEBYTECODE=1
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
# Edit 119: purge Ali-deleted selves (Ali112287888 + Raven)
# BEFORE setup/helper/selfbot spawn, so their rows/processes
# never come up and RAM stays under the Free cap. Idempotent
# (purge119 flag); logs purge119 lines. Best-effort.
echo "purge119 deleted selves (Edit 119)..."
python3 -u -c "import sys; sys.path.insert(0, 'selfbot'); import main; print('purge119 result:', main.purge_deleted_selves118())" || true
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
# single-threaded by default; webhook + miniapp api serialized
# on ONE worker queued and the fetch died. Edit 102 RAM
# (983MB/1GB): 2 workers (sync is gone since Edit 92, so
# webhook+api is the whole load) and opcache shared memory
# capped at 32MB (default 128MB sat in RAM forever).
export PHP_CLI_SERVER_WORKERS=1
# Edit 115 deeper RAM (Free 512MB, Edit114 peak 511MB):
# PHP workers 2->1 (one less PHP process; webhook/miniapp/dl
# queue behind each other — dl streams in 64KB chunks with
# Connection: close in router.php to bound the block), opcache
# 12->8MB, interned 2->1, files 800->500, realpath 256->128k.
exec php -d memory_limit=64M -d opcache.enable_cli=1 -d opcache.memory_consumption=8 -d opcache.interned_strings_buffer=1 -d opcache.max_accelerated_files=500 -d opcache.jit=0 -d realpath_cache_size=128k -d realpath_cache_ttl=120 -S 0.0.0.0:${PORT:-8080} router.php
