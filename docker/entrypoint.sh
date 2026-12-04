#!/bin/sh
# 容器啟動腳本：可選擇先執行 migrate，再以 Waitress 提供服務。
# 傳入其他指令時直接執行，例如：docker compose run --rm web python manage.py migrate
set -e

if [ "${DJANGO_MIGRATE_ON_START:-false}" = "true" ]; then
    echo "Running database migrations..."
    python manage.py migrate --noinput
fi

if [ "$1" = "waitress" ]; then
    set -- python -m waitress \
        --listen=0.0.0.0:8000 \
        --threads="${WAITRESS_THREADS:-8}"
    if [ -n "${WAITRESS_URL_SCHEME}" ]; then
        set -- "$@" --url-scheme="${WAITRESS_URL_SCHEME}"
    fi
    if [ -n "${WAITRESS_TRUSTED_PROXY}" ]; then
        set -- "$@" \
            --trusted-proxy="${WAITRESS_TRUSTED_PROXY}" \
            --trusted-proxy-headers="${WAITRESS_TRUSTED_PROXY_HEADERS:-x-forwarded-proto x-forwarded-for}"
    fi
    set -- "$@" config.wsgi:application
fi

exec "$@"
