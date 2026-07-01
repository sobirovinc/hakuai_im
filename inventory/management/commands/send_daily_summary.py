from django.core.management.base import BaseCommand

from inventory.models import TelegramSettings
from inventory.telegram import daily_summary_message, send_telegram_message


class Command(BaseCommand):
    help = 'Send the daily inventory summary to Telegram.'

    def handle(self, *args, **options):
        settings = TelegramSettings.load()
        if not settings.is_configured or not settings.notify_daily_summary:
            self.stdout.write(self.style.WARNING('Telegram daily summary is disabled or not configured.'))
            return
        ok, response = send_telegram_message(daily_summary_message())
        if ok:
            self.stdout.write(self.style.SUCCESS('Daily summary sent.'))
        else:
            self.stderr.write(f'Failed to send daily summary: {response}')
