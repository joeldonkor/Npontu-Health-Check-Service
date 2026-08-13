"""Django application definition for the monitoring subsystem.

Note that the monitor is deliberately *not* started here. `AppConfig.ready()`
runs in every process that loads Django -- management commands, test runners,
the autoreloader's supervisor -- and starting probes in all of them means
pointless traffic and duplicated checks. Startup is triggered from the WSGI and
ASGI entry points instead, which only real server processes import.
"""

from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    name = "src.monitoring"
    label = "monitoring"
    verbose_name = "Health Monitoring"
