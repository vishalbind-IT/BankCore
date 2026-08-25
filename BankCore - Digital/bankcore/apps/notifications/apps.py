from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.notifications"
    label = "notifications"

    def ready(self) -> None:
        from django.db.models.signals import post_save

        from apps.notifications.models import Notification

        post_save.connect(_on_notification_created, sender=Notification)


def _on_notification_created(sender, instance, created, **kwargs):
    if not created:
        return
    from services.events import queue_event

    queue_event(
        "NOTIFICATION_CREATED",
        {
            "notification_id": str(instance.id),
            "kind": instance.kind,
            "user_id": str(instance.user_id),
            "related_transaction_id": str(instance.related_transaction_id)
            if instance.related_transaction_id
            else None,
            "related_payment_id": instance.related_payment_id,
        },
        user_id=str(instance.user_id),
        aggregate_type="notification",
        aggregate_id=str(instance.id),
    )
