from django.apps import AppConfig


class SelectionConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.selection"
    label = "selection"
    verbose_name = "Content selection"

    def ready(self):
        # System checks, job kinds, and the job bodies (`job_task` registers them on import).
        from . import checks, jobs, tasks  # noqa: F401
