from django.apps import AppConfig


class NdasConfig(AppConfig):
    name = 'ndas'

    def ready(self):
        from ndas import checks  # noqa: F401  registers the system checks
