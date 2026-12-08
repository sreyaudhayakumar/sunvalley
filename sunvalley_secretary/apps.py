from django.apps import AppConfig


class SunValleySecretaryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "sunvalley_secretary"
    # Short app label: database tables are sunvalley_*, and models are
    # referenced as "sunvalley.Model" (e.g. "sunvalley.SunValleyCrop").
    label = "sunvalley"
    verbose_name = "SunValley Secretary"
