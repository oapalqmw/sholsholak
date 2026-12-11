FROM php:8.4-cli

# Dev libraries needed to build the extensions below (first Railway deploy failed without these)
# python3 + pip are for the self attacker (Telethon MTProto user client, Edit 27).
RUN apt-get update && apt-get install -y libsqlite3-dev libcurl4-openssl-dev libonig-dev python3 python3-pip ffmpeg && rm -rf /var/lib/apt/lists/*

# Extensions the bot needs: pdo_sqlite (attack.db), curl + mbstring (Telegram API calls, Persian text)
RUN docker-php-ext-install pdo_sqlite mbstring curl

# Telethon (MTProto user client for the self attacker) + Pillow (the
# self attacker converts photos to stickers/GIFs, Edit 31). `requests`
# is for the gfwdev Shorts API (Edit 38 — plain urllib truncates that
# host's response behind some proxies; requests does not). `curl-cffi`
# is for yt-dlp's Chrome impersonation (Edit 41 — the downloader bot's
# structure). One purpose-built container, so --break-system-packages
# is fine here.
RUN pip3 install --break-system-packages --no-cache-dir telethon pillow yt-dlp requests curl-cffi

WORKDIR /app

COPY . /app

# Railway gives the port in $PORT; default 8080 for local runs.
# start.sh: 1) syntax-check every PHP file so a typo fails the deploy
# loudly, not silently at runtime 2) create the SQLite tables if the
# DB file is fresh (idempotent) 3) start the self attacker (Telethon)
# in the background 4) serve the webhook with PHP's built-in server.
CMD ["sh", "start.sh"]
