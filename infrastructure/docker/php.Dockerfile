FROM php:8.3-cli
RUN apt-get update && apt-get install -y --no-install-recommends cron git unzip libcurl4-openssl-dev libicu-dev libzip-dev \
    && docker-php-ext-install curl intl pdo_mysql zip sockets pcntl \
    && rm -rf /var/lib/apt/lists/*
COPY --from=composer:2 /usr/bin/composer /usr/bin/composer
ENV COMPOSER_ALLOW_SUPERUSER=1
WORKDIR /app/apps/php-worker
COPY apps/php-worker/composer.json apps/php-worker/composer.lock ./
RUN composer install --no-interaction --prefer-dist
COPY apps/php-worker/bin bin
COPY apps/php-worker/src src
COPY apps/php-worker/tests tests
COPY shared /app/shared
COPY database /app/database
CMD ["php", "bin/estatewatch", "sources"]
