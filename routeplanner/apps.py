from django.apps import AppConfig


class RouteplannerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "routeplanner"
    verbose_name = "Fuel route planner"

    def ready(self):
        # Warm the offline city gazetteer (file only, no DB) so the first request is fast.
        from .services.geocoding import gazetteer

        try:
            gazetteer()
        except FileNotFoundError:  # data folder missing: surfaced on first request instead
            pass
