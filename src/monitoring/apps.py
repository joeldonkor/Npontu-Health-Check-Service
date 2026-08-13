"""Django application hook for the monitoring subsystem.

`AppConfig.ready()` is the one place Django guarantees to run once per process
after settings are loaded, which makes it the natural place to start the
background monitor.
"""

import atexit
import logging
import os
import sys
from pathlib import Path

from django.apps import AppConfig
from django.conf import settings

logger = logging.getLogger(__name__)

RUNSERVER_COMMAND = "runserver"
NO_RELOAD_FLAG = "--noreload"


class MonitoringConfig(AppConfig):
    name = "src.monitoring"
    label = "monitoring"
    verbose_name = "Health Monitoring"

    def ready(self) -> None:
        if not _should_autostart(sys.argv):
            return

        from src.monitoring.bootstrap import runtime

        runtime.start(os.environ)
        atexit.register(runtime.stop)


def _should_autostart(argv: list[str]) -> bool:
    """Decide whether this process is one that should be probing services.

    Management commands (`migrate`, `check`, `shell`) and the autoreloader's
    supervisor process must not start a monitor: the first would emit pointless
    traffic, the second would double every check.
    """
    if not settings.MONITOR_AUTOSTART:
        return False

    invoked_via_manage_py = bool(argv) and Path(argv[0]).name == "manage.py"
    if not invoked_via_manage_py:
        # A WSGI/ASGI server (gunicorn, uvicorn) imported us: this is a server.
        return True

    if argv[1:2] != [RUNSERVER_COMMAND]:
        return False

    if NO_RELOAD_FLAG in argv:
        # No reloader, so this single process is the server.
        return True

    # runserver forks a reloader; only the child process has RUN_MAIN set.
    return os.environ.get("RUN_MAIN") == "true"
