#!/usr/bin/env bash
# Runs every time the site starts on the server.
set -o errexit

# Print any settings problems (e.g. missing business details) to the log; never blocks start-up.
python manage.py check --deploy --fail-level CRITICAL || true

# Bring the database up to date, and fill it with the starting catalogue if it's empty.
python manage.py migrate --no-input
python manage.py seed_catalog
# Catch any payments confirmed while the site was down (never blocks start-up).
python manage.py reconcile_payments || true

# Create the admin account the first time, from DJANGO_SUPERUSER_* settings, if they are set.
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python manage.py shell -c "
import os
from django.contrib.auth.models import User
u = os.environ['DJANGO_SUPERUSER_USERNAME']
if not User.objects.filter(username=u).exists():
    User.objects.create_superuser(u, os.environ.get('DJANGO_SUPERUSER_EMAIL', ''), os.environ['DJANGO_SUPERUSER_PASSWORD'])
    print('Created admin user', u)
"
fi

exec gunicorn ecommerce.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --access-logfile -
