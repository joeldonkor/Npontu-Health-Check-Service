"""Django application hook for the monitoring subsystem.

`AppConfig.ready()` is the one place Django guarantees to run once per process
after settings are loaded, which makes it the natural place to start the
background monitor.
"""

from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    name = "src.monitoring"
    label = "monitoring"
    verbose_name = "Health Monitoring"
