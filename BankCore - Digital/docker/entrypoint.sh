#!/bin/sh
set -e
cd /app/bankcore

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
  python manage.py migrate --noinput
  python manage.py createcachetable bankcore_cache 2>/dev/null || true
  python manage.py seed_rbac
  python manage.py seed_banking
  if [ -n "${BOOTSTRAP_ADMIN_EMAIL:-}" ] && [ -n "${BOOTSTRAP_ADMIN_PASSWORD:-}" ]; then
    python manage.py bootstrap_admin
  fi
fi

exec "$@"
