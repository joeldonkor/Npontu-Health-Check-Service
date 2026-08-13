"""Test configuration applied before Django is initialised.

Lives at the repository root so it is imported before pytest-django calls
`django.setup()`, which is the only point at which these settings can still be
influenced.
"""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "src.config.settings")
# Monitoring starts from the WSGI/ASGI entry points, which tests never import,
# so this is belt and braces: tests wire their own monitors and must never
# probe real endpoints.
os.environ["MONITOR_AUTOSTART"] = "false"
