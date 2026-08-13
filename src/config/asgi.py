"""ASGI entry point.

Importing this module is the signal that the process is going to serve
requests, so this is where background monitoring starts.
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "src.config.settings")

application = get_asgi_application()

from src.monitoring.bootstrap import start_monitoring  # noqa: E402 - needs apps loaded

start_monitoring()
