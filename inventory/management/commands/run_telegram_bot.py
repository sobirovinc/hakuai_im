import time
import json
from urllib.request import Request, urlopen
from django.core.management.base import BaseCommand
from django.db import models
from inventory.models import TelegramSettings, Medicine
from inventory.telegram import get_control_buttons


class Command(BaseCommand):
    help = 'Runs the Telegram bot long-polling worker'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS('Starting Telegram Bot long-polling...'))
        offsets = {}
        
        while True:
            active_settings = TelegramSettings.objects.filter(notifications_enabled=True)
            tokens = set(settings.bot_token for settings in active_settings if settings.bot_token)
            if not tokens:
                self.stdout.write(self.style.WARNING('No active Telegram settings configured. Retrying in 10s...'))
                time.sleep(10)
                continue
                
            for token in tokens:
                url = f'https://api.telegram.org/bot{token}/getUpdates'
                params = {'timeout': 5}
                offset = offsets.get(token)
                if offset is not None:
                    params['offset'] = offset
                    
                payload = json.dumps(params).encode('utf-8')
                req = Request(url, data=payload, method='POST')
                req.add_header('Content-Type', 'application/json')
                
                try:
                    with urlopen(req, timeout=10) as response:
                        res_data = json.loads(response.read().decode('utf-8'))
                        if res_data.get('ok'):
                            updates = res_data.get('result', [])
                            for update in updates:
                                update_id = update.get('update_id')
                                offsets[token] = update_id + 1
                                
                                # Handle Callback Queries (Inline Button Clicks)
                                if 'callback_query' in update:
                                    callback = update['callback_query']
                                    chat_id = callback.get('message', {}).get('chat', {}).get('id')
                                    data = callback.get('data')
                                    callback_id = callback.get('id')
                                    
                                    # Answer callback query
                                    answer_url = f'https://api.telegram.org/bot{token}/answerCallbackQuery'
                                    answer_payload = json.dumps({'callback_query_id': callback_id}).encode('utf-8')
                                    req_ans = Request(answer_url, data=answer_payload, method='POST')
                                    req_ans.add_header('Content-Type', 'application/json')
                                    try:
                                        with urlopen(req_ans, timeout=5) as r:
                                            pass
                                    except Exception:
                                        pass
                                        
                                    if chat_id and data:
                                        if data == 'request_lows':
                                            self.handle_lows(token, chat_id)
                                        elif data == 'request_outs':
                                            self.handle_outs(token, chat_id)
                                
                                # Handle incoming text messages
                                elif 'message' in update:
                                    message = update['message']
                                    chat_id = message.get('chat', {}).get('id')
                                    text = message.get('text', '').strip()
                                    
                                    if not chat_id or not text:
                                        continue
                                        
                                    text_lower = text.lower()
                                    if text_lower == '/start':
                                        self.send_message(
                                            token,
                                            chat_id,
                                            "👋 Welcome to the Clinic Inventory Bot!\n\nUse buttons or commands to check stock status:\n/low - Show low stock items\n/out - Show out of stock items",
                                            reply_markup=get_control_buttons()
                                        )
                                    elif text_lower in ['/low', '/lows']:
                                        self.handle_lows(token, chat_id)
                                    elif text_lower in ['/out', '/outs']:
                                        self.handle_outs(token, chat_id)
                except Exception as e:
                    self.stdout.write(self.style.ERROR(f'Error in long-polling loop for token {token[:10]}...: {e}'))
            
            # Simple sleep between bot sweeps to avoid spamming the CPU
            time.sleep(1)

    def handle_lows(self, token, chat_id):
        lows = Medicine.objects.filter(is_active=True, current_stock__gt=0, current_stock__lte=models.F('minimum_stock'))
        if lows.exists():
            lines = ["⚠️ <b>Low Stock Medicines:</b>\n"]
            for med in lows:
                lines.append(f"• {med}: <b>{med.current_stock}</b> {med.unit} (Min: {med.minimum_stock})")
            msg = "\n".join(lines)
        else:
            msg = "✅ No medicines are currently low on stock."
        self.send_message(token, chat_id, msg, reply_markup=get_control_buttons())

    def handle_outs(self, token, chat_id):
        outs = Medicine.objects.filter(is_active=True, current_stock=0)
        if outs.exists():
            lines = ["🚨 <b>Out of Stock Medicines:</b>\n"]
            for med in outs:
                lines.append(f"• {med}: <b>{med.current_stock}</b> {med.unit}")
            msg = "\n".join(lines)
        else:
            msg = "✅ No medicines are currently out of stock."
        self.send_message(token, chat_id, msg, reply_markup=get_control_buttons())

    def send_message(self, token, chat_id, text, reply_markup=None):
        url = f'https://api.telegram.org/bot{token}/sendMessage'
        data = {
            'chat_id': chat_id,
            'text': text,
            'parse_mode': 'HTML'
        }
        if reply_markup:
            data['reply_markup'] = reply_markup
        payload = json.dumps(data).encode('utf-8')
        req = Request(url, data=payload, method='POST')
        req.add_header('Content-Type', 'application/json')
        try:
            with urlopen(req, timeout=10) as response:
                pass
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Failed to send message: {e}'))
