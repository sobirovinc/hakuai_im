import threading
from django.contrib.auth import get_user_model
from django.conf import settings
from django.db import transaction, close_old_connections
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import StockTransaction, TelegramSettings, UserProfile, TelegramQueue
from .telegram import low_stock_message, out_of_stock_message, send_telegram_message


_timer_lock = threading.Lock()
_timer = None


def send_queued_receipt_alerts():
    global _timer
    with _timer_lock:
        _timer = None

    close_old_connections()
    with transaction.atomic():
        items = list(TelegramQueue.objects.select_for_update().select_related('transaction', 'transaction__medicine').all())
        if not items:
            return

        lines = ["📥 <b>Medicines Received (Summary)</b>\n"]
        for item in items:
            tx = item.transaction
            med = tx.medicine
            note_str = f" ({tx.note})" if tx.note else ""
            lines.append(f"• <b>{med}</b>: +{tx.quantity} {med.unit}{note_str}")

        message = "\n".join(lines)
        send_telegram_message(message)
        
        # Clean up database queue
        TelegramQueue.objects.filter(id__in=[i.id for i in items]).delete()


def queue_receipt_alert(transaction_instance):
    global _timer
    TelegramQueue.objects.create(transaction=transaction_instance)
    
    with _timer_lock:
        if _timer is None:
            delay = getattr(settings, 'TELEGRAM_QUEUE_DELAY_SECONDS', 300)
            _timer = threading.Timer(delay, send_queued_receipt_alerts)
            _timer.daemon = True
            _timer.start()


@receiver(post_save, sender=get_user_model())
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(
            user=instance,
            defaults={'role': UserProfile.ADMIN if instance.is_superuser else UserProfile.STAFF},
        )


@receiver(post_save, sender=StockTransaction)
def send_stock_alert(sender, instance, created, **kwargs):
    if not created:
        return
    if not TelegramSettings.objects.filter(notifications_enabled=True).exists():
        return
        
    if instance.transaction_type == StockTransaction.ADD:
        # Buffer the received alert for 5 minutes
        queue_receipt_alert(instance)
    else:
        # Send immediate alerts for REMOVE/ADJUST if stock drops to low or out-of-stock
        medicine = instance.medicine
        if medicine.current_stock == 0:
            send_telegram_message(out_of_stock_message(medicine), alert_type='out_of_stock')
        elif 0 < medicine.current_stock <= medicine.minimum_stock:
            send_telegram_message(low_stock_message(medicine), alert_type='low_stock')
