"""WSGI entry point that gunicorn serves in the core container."""

from __future__ import annotations

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ops_desk.settings")

application = get_wsgi_application()
