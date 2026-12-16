#!/bin/sh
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
# Self attacker in the background: it stays idle until
# TELETHON_API_ID / TELETHON_API_HASH are set, and restarts itself
# if it ever crashes (10s between restarts).
(while true; do python3 selfbot/main.py; echo "selfbot exited ($?), restarting in 10s"; sleep 10; done) &
# Python helper bot (Edit 45): long-polls every set helper token
# (self_helper rows) and answers the panel inline queries +
# callbacks — same restart loop as the self-bot, no public port.
(while true; do python3 selfbot/helper.py; echo "helper exited ($?), restarting in 10s"; sleep 10; done) &
exec php -d opcache.enable_cli=1 -S 0.0.0.0:${PORT:-8080} router.php
