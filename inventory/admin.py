from django.contrib import admin

from .models import Medicine, MedicineAlias, Patient, Prescription, StockTransaction, TelegramSettings, UserProfile


class MedicineAliasInline(admin.TabularInline):
    model = MedicineAlias
    extra = 1


@admin.register(Medicine)
class MedicineAdmin(admin.ModelAdmin):
    list_display = ('name', 'strength', 'barcode', 'current_stock', 'minimum_stock', 'stock_status', 'is_active')
    list_filter = ('is_active', 'dosage_form')
    search_fields = ('name', 'generic_name', 'barcode', 'search_text', 'aliases__name')
    readonly_fields = ('current_stock', 'normalized_name', 'hiragana_name', 'romaji_name', 'search_text', 'created_at', 'updated_at')
    inlines = [MedicineAliasInline]


@admin.register(StockTransaction)
class StockTransactionAdmin(admin.ModelAdmin):
    list_display = ('medicine', 'transaction_type', 'quantity', 'stock_before', 'stock_after', 'user', 'created_at')
    list_filter = ('transaction_type', 'created_at')
    search_fields = ('medicine__name', 'medicine__barcode', 'user__username', 'note')
    readonly_fields = ('medicine', 'transaction_type', 'quantity', 'stock_before', 'stock_after', 'user', 'note', 'created_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


from django.conf import settings
from .telegram import setup_telegram_webhook


@admin.register(TelegramSettings)
class TelegramSettingsAdmin(admin.ModelAdmin):
    list_display = ('name', 'notifications_enabled', 'chat_id', 'notify_low_stock', 'notify_out_of_stock', 'notify_daily_summary', 'updated_at')

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.is_configured:
            # Look for a valid public domain in ALLOWED_HOSTS (e.g. ngrok tunnel)
            domain = None
            for host in getattr(settings, 'ALLOWED_HOSTS', []):
                if host not in ['*', 'localhost', '127.0.0.1', 'testserver']:
                    domain = host
                    break
            if domain:
                try:
                    setup_telegram_webhook(domain)
                except Exception:
                    pass


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'role')
    list_filter = ('role',)


@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = ('patient_id', 'patient_name', 'user', 'created_at')
    search_fields = ('patient_id', 'patient_name')


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ('patient_id', 'name', 'created_at')
    search_fields = ('patient_id', 'name')
