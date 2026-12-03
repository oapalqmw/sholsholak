FROM php:8.4-cli

# Dev libraries needed to build the extensions below (first Railway deploy failed without these)
RUN apt-get update && apt-get install -y libsqlite3-dev libcurl4-openssl-dev libonig-dev && rm -rf /var/lib/apt/lists/*

# Extensions the bot needs: pdo_sqlite (attack.db), curl + mbstring (Telegram API calls, Persian text)
RUN docker-php-ext-install pdo_sqlite mbstring curl

WORKDIR /app

COPY . /app

# Railway gives the port in $PORT; default 8080 for local runs.
# 1) syntax-check every file so a typo fails the deploy loudly, not silently at runtime
# 2) create the SQLite tables if the DB file is fresh (idempotent)
# 3) serve the webhook with PHP's built-in server
CMD for f in *.php; do php -l "$f" > /dev/null || exit 1; done \
    && php setup_database.php \
    && php -d opcache.enable_cli=1 -S 0.0.0.0:${PORT:-8080}
