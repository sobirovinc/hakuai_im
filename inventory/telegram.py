import json
from urllib.error import URLError
from urllib.request import Request, urlopen

from django.db import models
from django.utils import timezone

from .models import Medicine, StockTransaction, TelegramSettings


def send_telegram_message(message, reply_markup=None, alert_type=None):
    active_settings = TelegramSettings.objects.filter(notifications_enabled=True)
    if alert_type == 'low_stock':
        active_settings = active_settings.filter(notify_low_stock=True)
    elif alert_type == 'out_of_stock':
        active_settings = active_settings.filter(notify_out_of_stock=True)
    elif alert_type == 'daily_summary':
        active_settings = active_settings.filter(notify_daily_summary=True)

    if not active_settings.exists():
        return False, 'No Telegram notifications are enabled or configured for this alert type.'

    success = False
    details = []
    for settings in active_settings:
        if not settings.bot_token or not settings.chat_id:
            continue
        url = f'https://api.telegram.org/bot{settings.bot_token}/sendMessage'
        data = {
            'chat_id': settings.chat_id,
            'text': message,
            'parse_mode': 'HTML',
        }
        if reply_markup:
            data['reply_markup'] = reply_markup

        payload = json.dumps(data).encode('utf-8')
        request = Request(url, data=payload, method='POST')
        request.add_header('Content-Type', 'application/json')
        try:
            with urlopen(request, timeout=10) as response:
                body = json.loads(response.read().decode())
                if body.get('ok'):
                    success = True
                details.append((settings.name, True, body))
        except Exception as exc:
            details.append((settings.name, False, str(exc)))
    return success, details


def send_telegram_bot_message(chat_id, message, reply_markup=None):
    settings = TelegramSettings.load()
    if not settings.bot_token:
        return False, 'Bot token is not set.'

    url = f'https://api.telegram.org/bot{settings.bot_token}/sendMessage'
    data = {
        'chat_id': chat_id,
        'text': message,
        'parse_mode': 'HTML',
    }
    if reply_markup:
        data['reply_markup'] = reply_markup

    payload = json.dumps(data).encode('utf-8')
    request = Request(url, data=payload, method='POST')
    request.add_header('Content-Type', 'application/json')
    try:
        with urlopen(request, timeout=10) as response:
            body = json.loads(response.read().decode())
            return bool(body.get('ok')), body
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        return False, str(exc)


def get_control_buttons():
    return {
        'inline_keyboard': [
            [
                {'text': '⚠️ Show Low Stock', 'callback_data': 'request_lows'},
                {'text': '🚨 Show Out of Stock', 'callback_data': 'request_outs'}
            ]
        ]
    }


def handle_telegram_command(chat_id, command):
    if command == 'request_lows':
        lows = Medicine.objects.filter(is_active=True, current_stock__gt=0, current_stock__lte=models.F('minimum_stock'))
        if lows.exists():
            lines = ["⚠️ <b>Low Stock Medicines:</b>\n"]
            for med in lows:
                lines.append(f"• {med}: <b>{med.current_stock}</b> {med.unit} (Min: {med.minimum_stock})")
            msg = "\n".join(lines)
        else:
            msg = "✅ No medicines are currently low on stock."
        send_telegram_bot_message(chat_id, msg, reply_markup=get_control_buttons())
        
    elif command == 'request_outs':
        outs = Medicine.objects.filter(is_active=True, current_stock=0)
        if outs.exists():
            lines = ["🚨 <b>Out of Stock Medicines:</b>\n"]
            for med in outs:
                lines.append(f"• {med}: <b>{med.current_stock}</b> {med.unit}")
            msg = "\n".join(lines)
        else:
            msg = "✅ No medicines are currently out of stock."
        send_telegram_bot_message(chat_id, msg, reply_markup=get_control_buttons())


def setup_telegram_webhook(domain_name):
    active_settings = TelegramSettings.objects.filter(notifications_enabled=True)
    if not active_settings.exists():
        return False, 'No active Telegram settings configured.'

    tokens = set(settings.bot_token for settings in active_settings if settings.bot_token)
    results = []
    for token in tokens:
        url = f'https://api.telegram.org/bot{token}/setWebhook'
        webhook_url = f'https://{domain_name}/telegram/webhook/'
        payload = json.dumps({'url': webhook_url}).encode('utf-8')
        request = Request(url, data=payload, method='POST')
        request.add_header('Content-Type', 'application/json')
        try:
            with urlopen(request, timeout=10) as response:
                body = json.loads(response.read().decode())
                results.append((token, bool(body.get('ok')), body))
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            results.append((token, False, str(exc)))
    return any(r[1] for r in results), results


def low_stock_message(medicine):
    return (
        f'⚠️ LOW STOCK\n\n'
        f'{medicine}\n\n'
        f'Current: {medicine.current_stock} {medicine.unit}\n'
        f'Minimum: {medicine.minimum_stock} {medicine.unit}'
    )


def out_of_stock_message(medicine):
    return (
        f'🚨 OUT OF STOCK\n\n'
        f'{medicine}\n\n'
        f'Current stock: {medicine.current_stock} {medicine.unit}'
    )


def daily_summary_message(day=None):
    day = day or timezone.localdate()
    transactions = StockTransaction.objects.filter(created_at__date=day)
    added = sum(tx.quantity for tx in transactions.filter(transaction_type=StockTransaction.ADD))
    removed = sum(tx.quantity for tx in transactions.filter(transaction_type=StockTransaction.REMOVE))
    low_count = Medicine.objects.filter(is_active=True, current_stock__gt=0, current_stock__lte=models.F('minimum_stock')).count()
    out_count = Medicine.objects.filter(is_active=True, current_stock=0).count()
    return (
        f'📊 Daily Summary\n\n'
        f'Added today: {added}\n'
        f'Removed today: {removed}\n'
        f'Low stock medicines: {low_count}\n'
        f'Out of stock medicines: {out_count}'
    )
