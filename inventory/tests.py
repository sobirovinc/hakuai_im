from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory.models import Medicine, StockTransaction


class WorkflowModeTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='test_user',
            password='test_password'
        )
        self.client.login(username='test_user', password='test_password')
        self.medicine = Medicine.objects.create(
            name='Test Medicine',
            barcode='123456',
            current_stock=10,
            minimum_stock=5
        )

    def test_default_mode_is_sell(self):
        # Default behavior should fallback to 'sell'
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['workflow_mode'], 'sell')

    def test_set_workflow_mode(self):
        # Set mode to 'receive'
        response = self.client.get(reverse('set_workflow_mode') + '?mode=receive')
        self.assertRedirects(response, reverse('dashboard'))
        self.assertEqual(self.client.session['workflow_mode'], 'receive')

        # Check dashboard page has workflow_mode set to 'receive'
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['workflow_mode'], 'receive')

    def test_switch_mode_on_dashboard(self):
        # Set mode to 'sell'
        self.client.get(reverse('set_workflow_mode') + '?mode=sell')
        
        # Check dashboard has workflow_mode set to 'sell'
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['workflow_mode'], 'sell')

    def test_perform_transaction_in_receive_mode(self):
        # Set mode to 'receive'
        self.client.get(reverse('set_workflow_mode') + '?mode=receive')
        
        # Submit transaction to receive_stock
        response = self.client.post(reverse('receive_stock', args=[self.medicine.pk]), {
            'quantity': 5,
            'note': 'Received shipment'
        })
        self.assertEqual(response.status_code, 302)
        
        # Verify stock and transaction type
        self.medicine.refresh_from_db()
        self.assertEqual(self.medicine.current_stock, 15)
        tx = StockTransaction.objects.latest('created_at')
        self.assertEqual(tx.transaction_type, StockTransaction.ADD)
        self.assertEqual(tx.quantity, 5)

    def test_perform_transaction_in_sell_mode(self):
        # Set mode to 'sell'
        self.client.get(reverse('set_workflow_mode') + '?mode=sell')
        
        # Verify that posting to detail view has no effect (read-only)
        response = self.client.post(reverse('medicine_detail', args=[self.medicine.pk]), {
            'quantity': 3,
            'note': 'Should be ignored'
        })
        self.assertEqual(response.status_code, 200)
        
        self.medicine.refresh_from_db()
        self.assertEqual(self.medicine.current_stock, 10)


from unittest.mock import patch
import time
from django.test import TransactionTestCase
from inventory.models import TelegramQueue, TelegramSettings

class TelegramQueueTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='test_user_queue',
            password='test_password'
        )
        self.medicine = Medicine.objects.create(
            name='Queue Test Med',
            current_stock=10,
            minimum_stock=5
        )
        self.telegram_settings = TelegramSettings.load()
        self.telegram_settings.bot_token = '123456:ABC'
        self.telegram_settings.chat_id = '987654'
        self.telegram_settings.notifications_enabled = True
        self.telegram_settings.save()

    @patch('inventory.signals.send_telegram_message')
    def test_telegram_alert_buffering(self, mock_send):
        mock_send.return_value = (True, 'ok')
        # Override the delay to 0.1 seconds
        with self.settings(TELEGRAM_QUEUE_DELAY_SECONDS=0.1):
            # Create first ADD transaction
            self.medicine.adjust_stock(
                quantity=5,
                transaction_type=StockTransaction.ADD,
                user=self.user,
                note='First batch'
            )
            
            # Create second ADD transaction immediately
            self.medicine.adjust_stock(
                quantity=10,
                transaction_type=StockTransaction.ADD,
                user=self.user,
                note='Second batch'
            )
            
            # Verify they are queued in the database and not sent yet
            self.assertEqual(TelegramQueue.objects.count(), 2)
            mock_send.assert_not_called()
            
            # Wait for the background timer to fire
            time.sleep(0.3)
            
            # Verify they were processed and the queue is cleared
            self.assertEqual(TelegramQueue.objects.count(), 0)
            mock_send.assert_called_once()
            
            # Verify content of the message
            sent_message = mock_send.call_args[0][0]
            self.assertIn('Medicines Received', sent_message)
            self.assertIn('First batch', sent_message)
            self.assertIn('Second batch', sent_message)


import json

class TelegramWebhookTests(TransactionTestCase):
    def setUp(self):
        self.telegram_settings = TelegramSettings.load()
        self.telegram_settings.bot_token = '123456:ABC'
        self.telegram_settings.chat_id = '987654'
        self.telegram_settings.notifications_enabled = True
        self.telegram_settings.save()
        
        # Create some test medicines
        self.low_med = Medicine.objects.create(
            name='Low Stock Med',
            current_stock=2,
            minimum_stock=5
        )
        self.out_med = Medicine.objects.create(
            name='Out of Stock Med',
            current_stock=0,
            minimum_stock=5
        )
        self.healthy_med = Medicine.objects.create(
            name='Healthy Med',
            current_stock=10,
            minimum_stock=5
        )

    @patch('inventory.views.send_telegram_bot_message')
    def test_start_command(self, mock_send):
        payload = {
            'message': {
                'chat': {'id': 987654},
                'text': '/start'
            }
        }
        response = self.client.post(
            reverse('telegram_webhook'),
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        mock_send.assert_called_once()
        self.assertIn('Welcome to the Clinic Inventory Bot', mock_send.call_args[0][1])
        self.assertIn('reply_markup', mock_send.call_args[1])

    @patch('inventory.views.handle_telegram_command')
    @patch('inventory.views.urlopen')
    def test_callback_query_trigger(self, mock_urlopen, mock_handle):
        payload = {
            'callback_query': {
                'id': '12345',
                'message': {
                    'chat': {'id': 987654}
                },
                'data': 'request_lows'
            }
        }
        response = self.client.post(
            reverse('telegram_webhook'),
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        mock_handle.assert_called_once_with(987654, 'request_lows')

    @patch('inventory.telegram.send_telegram_bot_message')
    def test_request_lows_logic(self, mock_send):
        from inventory.telegram import handle_telegram_command, get_control_buttons
        handle_telegram_command(987654, 'request_lows')
        
        mock_send.assert_called_once()
        sent_msg = mock_send.call_args[0][1]
        self.assertIn('Low Stock Medicines', sent_msg)
        self.assertIn('Low Stock Med', sent_msg)
        self.assertNotIn('Healthy Med', sent_msg)
        self.assertNotIn('Out of Stock Med', sent_msg)
        self.assertEqual(mock_send.call_args[1]['reply_markup'], get_control_buttons())

    @patch('inventory.telegram.send_telegram_bot_message')
    def test_request_outs_logic(self, mock_send):
        from inventory.telegram import handle_telegram_command, get_control_buttons
        handle_telegram_command(987654, 'request_outs')
        
        mock_send.assert_called_once()
        sent_msg = mock_send.call_args[0][1]
        self.assertIn('Out of Stock Medicines', sent_msg)
        self.assertIn('Out of Stock Med', sent_msg)
        self.assertNotIn('Healthy Med', sent_msg)
        self.assertNotIn('Low Stock Med', sent_msg)
        self.assertEqual(mock_send.call_args[1]['reply_markup'], get_control_buttons())


from django.core.management import call_command
from unittest.mock import MagicMock
from inventory.telegram import get_control_buttons

class RunTelegramBotCommandTests(TransactionTestCase):
    def setUp(self):
        self.telegram_settings = TelegramSettings.load()
        self.telegram_settings.bot_token = '123456:ABC'
        self.telegram_settings.chat_id = '987654'
        self.telegram_settings.notifications_enabled = True
        self.telegram_settings.save()

    @patch('inventory.management.commands.run_telegram_bot.urlopen')
    @patch('inventory.management.commands.run_telegram_bot.Command.send_message')
    @patch('inventory.management.commands.run_telegram_bot.Command.handle_lows')
    @patch('inventory.management.commands.run_telegram_bot.Command.handle_outs')
    def test_run_telegram_bot_loop(self, mock_outs, mock_lows, mock_send, mock_urlopen):
        mock_response = MagicMock()
        mock_response.__enter__.return_value = mock_response
        mock_response.read.return_value = json.dumps({
            'ok': True,
            'result': [
                {
                    'update_id': 100,
                    'message': {
                        'chat': {'id': 987654},
                        'text': '/start'
                    }
                },
                {
                    'update_id': 101,
                    'message': {
                        'chat': {'id': 987654},
                        'text': '/low'
                    }
                },
                {
                    'update_id': 102,
                    'message': {
                        'chat': {'id': 987654},
                        'text': '/out'
                    }
                },
                {
                    'update_id': 103,
                    'callback_query': {
                        'id': '999',
                        'message': {
                            'chat': {'id': 987654}
                        },
                        'data': 'request_lows'
                    }
                }
            ]
        }).encode('utf-8')
        
        mock_ans_response = MagicMock()
        mock_ans_response.__enter__.return_value = mock_ans_response
        mock_ans_response.read.return_value = b'{"ok": true}'
        
        mock_urlopen.side_effect = [mock_response, mock_ans_response, KeyboardInterrupt("Break loop")]
        
        try:
            call_command('run_telegram_bot')
        except KeyboardInterrupt as e:
            self.assertEqual(str(e), "Break loop")
            
        mock_send.assert_called_once_with(
            '123456:ABC',
            987654,
            "👋 Welcome to the Clinic Inventory Bot!\n\nUse buttons or commands to check stock status:\n/low - Show low stock items\n/out - Show out of stock items",
            reply_markup=get_control_buttons()
        )
        # Lows is called twice: once for text '/low', once for callback_query 'request_lows'
        self.assertEqual(mock_lows.call_count, 2)
        mock_outs.assert_called_once_with('123456:ABC', 987654)

    @patch('inventory.telegram.urlopen')
    def test_multi_settings_broadcast(self, mock_urlopen):
        # Create a second active Telegram settings with a distinct name
        TelegramSettings.objects.create(
            name='Second named Settings',
            bot_token='789:XYZ',
            chat_id='111222',
            notifications_enabled=True
        )
        
        mock_response = MagicMock()
        mock_response.__enter__.return_value = mock_response
        mock_response.read.return_value = b'{"ok": true}'
        mock_urlopen.return_value = mock_response
        
        from inventory.telegram import send_telegram_message
        success, details = send_telegram_message("Test broadcast message")
        
        self.assertTrue(success)
        self.assertEqual(len(details), 2)
        self.assertEqual(mock_urlopen.call_count, 2)


class AutocompleteTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='staff', password='pwd')
        self.client.login(username='staff', password='pwd')
        self.med1 = Medicine.objects.create(name='Aspirin', barcode='999888', current_stock=10, is_active=True)
        self.med2 = Medicine.objects.create(name='Paracetamol', barcode='777666', current_stock=20, is_active=True)
        
    def test_autocomplete_empty(self):
        response = self.client.get(reverse('medicine_autocomplete') + '?q=')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'results': []})
        
    def test_autocomplete_matching(self):
        response = self.client.get(reverse('medicine_autocomplete') + '?q=Asp')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['results']), 1)
        self.assertEqual(data['results'][0]['name'], 'Aspirin')
        self.assertEqual(data['results'][0]['barcode'], '999888')


from inventory.models import Prescription

class PrescriptionCartTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='staff2', password='pwd')
        self.client.login(username='staff2', password='pwd')
        self.med = Medicine.objects.create(name='Ibuprofen', current_stock=10, is_active=True)

    def test_cart_lifecycle(self):
        # 1. Start Cart
        res = self.client.post(reverse('cart_start'), {'patient_id': 'P-123', 'patient_name': 'Ken'})
        self.assertEqual(res.status_code, 302)
        session = self.client.session
        self.assertEqual(session['cart_patient_id'], 'P-123')
        self.assertEqual(session['cart_patient_name'], 'Ken')

        # 2. Add to Cart
        res = self.client.post(reverse('cart_add'), {'medicine_id': str(self.med.pk)})
        self.assertEqual(res.status_code, 200)
        session = self.client.session
        self.assertEqual(session['cart_items'], {str(self.med.pk): 1})

        # 3. Update Cart
        res = self.client.post(reverse('cart_update'), {'medicine_id': str(self.med.pk), 'quantity': 5})
        self.assertEqual(res.status_code, 200)
        session = self.client.session
        self.assertEqual(session['cart_items'], {str(self.med.pk): 5})

        # 4. Details
        res = self.client.get(reverse('cart_details'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['items'][0]['quantity'], 5)

        # 5. Checkout
        res = self.client.post(reverse('cart_checkout'))
        self.assertEqual(res.status_code, 302)
        
        # Verify DB changes
        self.med.refresh_from_db()
        self.assertEqual(self.med.current_stock, 5)
        
        prescription = Prescription.objects.first()
        self.assertIsNotNone(prescription)
        self.assertEqual(prescription.patient_id, 'P-123')
        self.assertEqual(prescription.patient_name, 'Ken')
        
        tx = StockTransaction.objects.filter(medicine=self.med).first()
        self.assertEqual(tx.prescription, prescription)
        self.assertEqual(tx.quantity, 5)

    def test_cart_checkout_insufficient_stock(self):
        # Start cart
        self.client.post(reverse('cart_start'), {'patient_id': 'P-123', 'patient_name': 'Ken'})
        # Add to cart
        self.client.post(reverse('cart_add'), {'medicine_id': str(self.med.pk)})
        # Update quantity to 15 (stock is 10)
        self.client.post(reverse('cart_update'), {'medicine_id': str(self.med.pk), 'quantity': 15})
        # Checkout should redirect with error
        res = self.client.post(reverse('cart_checkout'))
        self.assertEqual(res.status_code, 302)
        
        # Stock should not change
        self.med.refresh_from_db()
        self.assertEqual(self.med.current_stock, 10)
        self.assertEqual(Prescription.objects.count(), 0)


from inventory.models import Patient

class PatientDatabaseTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='staff3', password='pwd')
        self.client.login(username='staff3', password='pwd')
        self.med = Medicine.objects.create(name='Aspirin', current_stock=10, is_active=True)

    def test_patient_created_and_updated_on_checkout(self):
        # 1. Start Cart & Checkout to create Patient
        self.client.post(reverse('cart_start'), {'patient_id': 'P-555', 'patient_name': 'Ken Tanaka'})
        self.client.post(reverse('cart_add'), {'medicine_id': str(self.med.pk)})
        self.client.post(reverse('cart_checkout'))
        
        # Verify patient is in database
        pat = Patient.objects.get(patient_id='P-555')
        self.assertEqual(pat.name, 'Ken Tanaka')

        # 2. Checkout again with same ID but different name to verify update
        self.client.post(reverse('cart_start'), {'patient_id': 'P-555', 'patient_name': 'Kenji Tanaka'})
        self.client.post(reverse('cart_add'), {'medicine_id': str(self.med.pk)})
        self.client.post(reverse('cart_checkout'))
        
        pat.refresh_from_db()
        self.assertEqual(pat.name, 'Kenji Tanaka')

    def test_patient_autocomplete(self):
        # Create some patients
        Patient.objects.create(patient_id='P-777', name='Alice')
        Patient.objects.create(patient_id='P-888', name='Bob')

        # Search for Alice
        response = self.client.get(reverse('patient_autocomplete') + '?q=777')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['results']), 1)
        self.assertEqual(data['results'][0]['patient_id'], 'P-777')
        self.assertEqual(data['results'][0]['name'], 'Alice')

        # Search for non-existent
        response = self.client.get(reverse('patient_autocomplete') + '?q=999')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'results': []})

    def test_patient_history_api(self):
        # 1. Start Cart & Checkout to generate a history order
        self.client.post(reverse('cart_start'), {'patient_id': 'P-555', 'patient_name': 'Ken Tanaka'})
        self.client.post(reverse('cart_add'), {'medicine_id': str(self.med.pk)})
        self.client.post(reverse('cart_checkout'))

        # 2. Query history API
        response = self.client.get(reverse('patient_history_api', kwargs={'patient_id': 'P-555'}))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['results']), 1)
        self.assertEqual(len(data['results'][0]['items']), 1)
        self.assertEqual(data['results'][0]['items'][0]['medicine_name'], 'Aspirin')




