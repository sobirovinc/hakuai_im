from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db.models import Count, F, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .decorators import is_admin, role_required
from .forms import MedicineForm, StockChangeForm
from .models import Medicine, Patient, Prescription, StockTransaction, TelegramSettings, UserProfile


def inventory_stats():
    medicines = Medicine.objects.filter(is_active=True)
    return {
        'total_medicines': medicines.count(),
        'healthy_count': medicines.filter(current_stock__gt=F('minimum_stock')).count(),
        'low_count': medicines.filter(current_stock__gt=0, current_stock__lte=F('minimum_stock')).count(),
        'out_count': medicines.filter(current_stock=0).count(),
        'total_units': medicines.aggregate(total=Sum('current_stock'))['total'] or 0,
    }


@login_required
def dashboard(request):
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', '').strip()
    exact = request.GET.get('exact') == '1'
    medicines = Medicine.objects.filter(is_active=True).prefetch_related('aliases')

    if query:
        barcode_match = medicines.filter(barcode__iexact=query).first()
        if barcode_match and exact:
            return redirect('medicine_detail', pk=barcode_match.pk)
        medicines = medicines.search(query)
        if exact and medicines.count() == 1:
            return redirect('medicine_detail', pk=medicines.first().pk)

    if status == 'healthy':
        medicines = medicines.filter(current_stock__gt=F('minimum_stock'))
    elif status == 'low':
        medicines = medicines.filter(current_stock__gt=0, current_stock__lte=F('minimum_stock'))
    elif status == 'out':
        medicines = medicines.filter(current_stock=0)

    if not query:
        medicines = medicines.order_by('name')
        limit = 50 if status else 12
        medicines = medicines[:limit]
    else:
        medicines = medicines[:50]

    workflow_mode = request.session.get('workflow_mode', 'sell')

    if workflow_mode == 'sell' and (request.session.get('cart_patient_id') or request.session.get('cart_patient_name')):
        return render(request, 'inventory/dashboard_cart.html', {
            'patient_id': request.session.get('cart_patient_id', ''),
            'patient_name': request.session.get('cart_patient_name', ''),
            'workflow_mode': workflow_mode,
            'medicines': medicines[:12] if not query else medicines,
            'query': query,
        })

    return render(request, 'inventory/dashboard.html', {
        'query': query,
        'status': status,
        'medicines': medicines,
        'stats': inventory_stats(),
        'workflow_mode': workflow_mode,
        'can_admin': request.user.is_superuser or getattr(getattr(request.user, 'profile', None), 'role', '') == 'admin',
        'status': status,
    })


@login_required
def medicine_list(request):
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    medicines = Medicine.objects.filter(is_active=True).prefetch_related('aliases')
    if query:
        medicines = medicines.search(query)
    if status == 'healthy':
        medicines = medicines.filter(current_stock__gt=F('minimum_stock'))
    elif status == 'low':
        medicines = medicines.filter(current_stock__gt=0, current_stock__lte=F('minimum_stock'))
    elif status == 'out':
        medicines = medicines.filter(current_stock=0)
    return render(request, 'inventory/medicine_list.html', {'medicines': medicines, 'query': query, 'status': status})


@login_required
def barcode_lookup(request):
    query = request.GET.get('q', '').strip()
    if not query:
        return JsonResponse({'found': False})
    barcode_match = Medicine.objects.filter(is_active=True, barcode__iexact=query).first()
    if barcode_match:
        return JsonResponse({'found': True, 'url': barcode_match.get_absolute_url() if hasattr(barcode_match, 'get_absolute_url') else f'/medicines/{barcode_match.pk}/'})
    match = Medicine.objects.filter(is_active=True).search(query).first()
    if match and Medicine.objects.filter(is_active=True).search(query).count() == 1:
        return JsonResponse({'found': True, 'url': f'/medicines/{match.pk}/'})
    return JsonResponse({'found': False})


@login_required
def medicine_detail(request, pk):
    medicine = get_object_or_404(Medicine.objects.prefetch_related('aliases'), pk=pk)
    transactions = medicine.transactions.select_related('user')[:20]
    return render(request, 'inventory/medicine_detail.html', {
        'medicine': medicine,
        'transactions': transactions,
        'can_admin': request.user.is_superuser or getattr(getattr(request.user, 'profile', None), 'role', '') == 'admin',
    })


@login_required
@require_POST
def receive_stock(request, pk):
    medicine = get_object_or_404(Medicine, pk=pk)
    quantity_str = request.POST.get('quantity', '').strip()
    note = request.POST.get('note', '').strip()
    
    try:
        quantity = int(quantity_str)
        if quantity < 1:
            raise ValueError()
    except ValueError:
        messages.error(request, '受領数量が正しくありません。')
        return redirect('dashboard')
        
    medicine.adjust_stock(
        quantity=quantity,
        transaction_type=StockTransaction.ADD,
        user=request.user,
        note=note,
    )
    
    messages.success(request, f'{medicine.name}を{quantity} {medicine.get_unit_display()}受領しました。')
    return redirect('dashboard')


@role_required(UserProfile.ADMIN)
def medicine_create(request):
    form = MedicineForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        medicine = form.save()
        messages.success(request, 'Medicine created.')
        return redirect('medicine_detail', pk=medicine.pk)
    return render(request, 'inventory/medicine_form.html', {'form': form, 'title': 'Add Medicine'})


@role_required(UserProfile.ADMIN)
def medicine_update(request, pk):
    medicine = get_object_or_404(Medicine, pk=pk)
    form = MedicineForm(request.POST or None, instance=medicine)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Medicine updated.')
        return redirect('medicine_detail', pk=medicine.pk)
    return render(request, 'inventory/medicine_form.html', {'form': form, 'title': 'Edit Medicine', 'medicine': medicine})


@login_required
def history(request):
    transactions = StockTransaction.objects.select_related('medicine', 'user')
    query = request.GET.get('q', '').strip()
    action = request.GET.get('action', '')
    if query:
        transactions = transactions.filter(medicine__in=Medicine.objects.search(query))
    if action:
        transactions = transactions.filter(transaction_type=action)
    return render(request, 'inventory/history.html', {
        'transactions': transactions[:250],
        'query': query,
        'action': action,
        'types': StockTransaction.TYPE_CHOICES,
    })




@login_required
def set_workflow_mode(request):
    mode = request.GET.get('mode')
    if mode in ['receive', 'sell']:
        request.session['workflow_mode'] = mode
    next_url = request.GET.get('next', 'dashboard')
    if next_url.startswith('//') or ('://' in next_url):
        next_url = 'dashboard'
    return redirect(next_url)


from django.views.decorators.csrf import csrf_exempt
from urllib.request import Request, urlopen
import json
from .telegram import get_control_buttons, handle_telegram_command, send_telegram_bot_message

@csrf_exempt
def telegram_webhook(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'invalid method'}, status=405)

    try:
        update = json.loads(request.body.decode('utf-8'))
    except (json.JSONDecodeError, AttributeError, UnicodeDecodeError):
        return JsonResponse({'status': 'invalid json'}, status=400)

    # Handle Callback Queries (Button Clicks)
    if 'callback_query' in update:
        callback = update['callback_query']
        chat_id = callback.get('message', {}).get('chat', {}).get('id')
        data = callback.get('data')
        callback_id = callback.get('id')

        # Answer Callback Query to dismiss loading wheel on client app
        settings = TelegramSettings.load()
        if settings.is_configured:
            answer_url = f'https://api.telegram.org/bot{settings.bot_token}/answerCallbackQuery'
            answer_payload = json.dumps({'callback_query_id': callback_id}).encode('utf-8')
            req = Request(answer_url, data=answer_payload, method='POST')
            req.add_header('Content-Type', 'application/json')
            try:
                urlopen(req, timeout=5)
            except Exception:
                pass

        if chat_id and data:
            handle_telegram_command(chat_id, data)

    # Handle Standard Text Messages
    elif 'message' in update:
        message = update['message']
        chat_id = message.get('chat', {}).get('id')
        text = message.get('text', '').strip()

        if chat_id and text:
            if text == '/start':
                send_telegram_bot_message(
                    chat_id,
                    "👋 Welcome to the Clinic Inventory Bot!\n\nUse buttons or commands to check stock status:\n/low - Show low stock items\n/out - Show out of stock items",
                    reply_markup=get_control_buttons()
                )
            elif text in ['/lows', '/low']:
                handle_telegram_command(chat_id, 'request_lows')
            elif text in ['/out', '/outs']:
                handle_telegram_command(chat_id, 'request_outs')

    return JsonResponse({'status': 'ok'})


from django.urls import reverse

@login_required
def medicine_autocomplete(request):
    query = request.GET.get('q', '').strip()
    if not query:
        return JsonResponse({'results': []})
    
    medicines = Medicine.objects.filter(is_active=True).search(query)[:10]
    results = []
    for med in medicines:
        results.append({
            'id': med.pk,
            'name': med.name,
            'generic_name': med.generic_name,
            'barcode': med.barcode,
            'current_stock': med.current_stock,
            'unit': med.get_unit_display(),
            'url': reverse('medicine_detail', kwargs={'pk': med.pk})
        })
    return JsonResponse({'results': results})


from django.db import transaction
from django.views.decorators.http import require_POST

@login_required
@require_POST
def cart_start(request):
    patient_id = request.POST.get('patient_id', '').strip()
    patient_name = request.POST.get('patient_name', '').strip()
    
    if not patient_id and not patient_name:
        messages.error(request, '患者IDまたは氏名を入力してください。')
        return redirect('dashboard')
        
    request.session['cart_patient_id'] = patient_id
    request.session['cart_patient_name'] = patient_name
    request.session['cart_items'] = {}
    return redirect('dashboard')


@login_required
def cart_cancel(request):
    had_cart = 'cart_patient_id' in request.session or 'cart_patient_name' in request.session
    request.session.pop('cart_patient_id', None)
    request.session.pop('cart_patient_name', None)
    request.session.pop('cart_items', None)
    if had_cart and request.GET.get('silent') != '1':
        messages.info(request, '処方をキャンセルしました。')
    return redirect('dashboard')


@login_required
@require_POST
def cart_add(request):
    medicine_id = request.POST.get('medicine_id', '').strip()
    if not medicine_id:
        return JsonResponse({'status': 'error', 'message': 'Medicine ID is required'}, status=400)
        
    cart_items = request.session.get('cart_items', {})
    cart_items[medicine_id] = cart_items.get(medicine_id, 0) + 1
    request.session['cart_items'] = cart_items
    request.session.modified = True
    return JsonResponse({'status': 'ok'})


@login_required
@require_POST
def cart_update(request):
    medicine_id = request.POST.get('medicine_id', '').strip()
    quantity_str = request.POST.get('quantity', '').strip()
    
    if not medicine_id or not quantity_str:
        return JsonResponse({'status': 'error', 'message': 'Medicine ID and quantity are required'}, status=400)
        
    try:
        quantity = int(quantity_str)
        if quantity < 1:
            raise ValueError()
    except ValueError:
        return JsonResponse({'status': 'error', 'message': 'Invalid quantity'}, status=400)
        
    cart_items = request.session.get('cart_items', {})
    if medicine_id in cart_items:
        cart_items[medicine_id] = quantity
        request.session['cart_items'] = cart_items
        request.session.modified = True
        return JsonResponse({'status': 'ok'})
    return JsonResponse({'status': 'error', 'message': 'Item not in cart'}, status=404)


@login_required
@require_POST
def cart_remove(request):
    medicine_id = request.POST.get('medicine_id', '').strip()
    if not medicine_id:
        return JsonResponse({'status': 'error', 'message': 'Medicine ID is required'}, status=400)
        
    cart_items = request.session.get('cart_items', {})
    if medicine_id in cart_items:
        del cart_items[medicine_id]
        request.session['cart_items'] = cart_items
        request.session.modified = True
        return JsonResponse({'status': 'ok'})
    return JsonResponse({'status': 'error', 'message': 'Item not in cart'}, status=404)


@login_required
def cart_details(request):
    cart_items = request.session.get('cart_items', {})
    patient_id = request.session.get('cart_patient_id', '')
    patient_name = request.session.get('cart_patient_name', '')
    
    results = []
    for med_id, qty in cart_items.items():
        try:
            med = Medicine.objects.get(pk=med_id)
            results.append({
                'id': med.pk,
                'name': med.name,
                'generic_name': med.generic_name,
                'current_stock': med.current_stock,
                'unit': med.get_unit_display(),
                'quantity': qty
            })
        except Medicine.DoesNotExist:
            continue
            
    return JsonResponse({
        'patient_id': patient_id,
        'patient_name': patient_name,
        'items': results
    })


@login_required
@require_POST
def cart_checkout(request):
    cart_items = request.session.get('cart_items', {})
    patient_id = request.session.get('cart_patient_id', '')
    patient_name = request.session.get('cart_patient_name', '')
    
    if not cart_items:
        messages.error(request, 'カートが空です。')
        return redirect('dashboard')
        
    # Validate stock levels
    validation_errors = []
    items_to_process = []
    for med_id, qty in cart_items.items():
        try:
            med = Medicine.objects.get(pk=med_id)
            if qty > med.current_stock:
                validation_errors.append(f'{med.name}の在庫が不足しています（現在庫: {med.current_stock}）。')
            items_to_process.append((med, qty))
        except Medicine.DoesNotExist:
            continue
            
    if validation_errors:
        for err in validation_errors:
            messages.error(request, err)
        return redirect('dashboard')
        
    # Process within transaction block
    try:
        with transaction.atomic():
            prescription = Prescription.objects.create(
                patient_id=patient_id,
                patient_name=patient_name,
                user=request.user
            )
            
            if patient_id:
                patient, created = Patient.objects.get_or_create(
                    patient_id=patient_id,
                    defaults={'name': patient_name}
                )
                if not created and patient.name != patient_name:
                    patient.name = patient_name
                    patient.save()
            for med, qty in items_to_process:
                stock_before = med.current_stock
                med.current_stock -= qty
                med.save()
                
                StockTransaction.objects.create(
                    medicine=med,
                    transaction_type=StockTransaction.REMOVE,
                    quantity=qty,
                    stock_before=stock_before,
                    stock_after=med.current_stock,
                    user=request.user,
                    prescription=prescription,
                    note=f'処方（患者: {patient_name}、ID: {patient_id}）'
                )
    except Exception as e:
        messages.error(request, f'エラーが発生しました: {str(e)}')
        return redirect('dashboard')
        
    # Clear cart session
    request.session.pop('cart_patient_id', None)
    request.session.pop('cart_patient_name', None)
    request.session.pop('cart_items', None)
    
    messages.success(request, f'{patient_name}様への処方（{len(items_to_process)}件）が完了しました。')
    return redirect('dashboard')


@login_required
def patient_autocomplete(request):
    query = request.GET.get('q', '').strip()
    if not query:
        return JsonResponse({'results': []})
    
    patients = Patient.objects.filter(patient_id__icontains=query)[:10]
    results = []
    for pat in patients:
        results.append({
            'patient_id': pat.patient_id,
            'name': pat.name,
        })
    return JsonResponse({'results': results})


def get_japanese_weekday(dt):
    weekdays = ['月', '火', '水', '木', '金', '土', '日']
    return weekdays[dt.weekday()]

@login_required
def patient_history_api(request, patient_id):
    prescriptions = Prescription.objects.filter(patient_id=patient_id).prefetch_related('transactions__medicine')[:10]
    results = []
    for p in prescriptions:
        items = []
        for tx in p.transactions.all():
            items.append({
                'medicine_id': tx.medicine.pk,
                'medicine_name': tx.medicine.name,
                'quantity': tx.quantity,
                'unit': tx.medicine.get_unit_display()
            })
        
        created_at = timezone.localtime(p.created_at)
        formatted_date = f"{created_at.strftime('%Y/%m/%d')}({get_japanese_weekday(created_at)}) {created_at.strftime('%H:%M')}"
        
        results.append({
            'id': p.pk,
            'created_at': formatted_date,
            'items': items
        })
    return JsonResponse({'results': results})
