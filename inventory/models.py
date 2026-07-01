import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

try:
    from pykakasi import kakasi
except ImportError:
    kakasi = None


def normalize_text(value):
    return re.sub(r'\s+', '', (value or '').strip().casefold())


def romaji_search_key(value):
    text = re.sub(r'[^a-z0-9]', '', normalize_text(value))
    return re.sub(r'([aeiou])\1+', r'\1', text)


def japanese_variants(value):
    normalized = normalize_text(value)
    if not normalized or kakasi is None:
        return normalized, normalized
    converter = kakasi()
    converted = converter.convert(value)
    hiragana = ''.join(item.get('hira', '') for item in converted)
    romaji = ''.join(item.get('hepburn', '') for item in converted)
    return normalize_text(hiragana), normalize_text(romaji)


class UserProfile(models.Model):
    ADMIN = 'admin'
    STAFF = 'staff'
    ROLE_CHOICES = [
        (ADMIN, 'Admin'),
        (STAFF, 'Staff'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=STAFF)

    def __str__(self):
        return f'{self.user.username} ({self.get_role_display()})'


class MedicineQuerySet(models.QuerySet):
    def search(self, query):
        normalized = normalize_text(query)
        hira, roma = japanese_variants(query)
        if not normalized:
            return self
        lookup = Q()
        for term in {normalized, hira, roma, romaji_search_key(query), romaji_search_key(roma)}:
            lookup |= (
                Q(name__icontains=query)
                | Q(generic_name__icontains=query)
                | Q(barcode__iexact=query)
                | Q(search_text__icontains=term)
                | Q(aliases__name__icontains=query)
                | Q(aliases__normalized_name__icontains=term)
                | Q(aliases__hiragana_name__icontains=term)
                | Q(aliases__romaji_name__icontains=term)
            )
        return self.filter(lookup).distinct()


class Medicine(models.Model):
    UNIT_CHOICES = [
        ('tablets', '錠'),
        ('gr', 'g'),
        ('ml', 'ml'),
    ]

    name = models.CharField(max_length=200)
    generic_name = models.CharField(max_length=200, blank=True)
    strength = models.CharField(max_length=100, blank=True, help_text='Example: 500mg')
    dosage_form = models.CharField(max_length=100, blank=True, help_text='Example: tablet, capsule, vial')
    unit = models.CharField(max_length=50, choices=UNIT_CHOICES, default='tablets')
    barcode = models.CharField(max_length=120, unique=True, blank=True, null=True)
    description = models.TextField(blank=True)
    current_stock = models.PositiveIntegerField(default=0)
    minimum_stock = models.PositiveIntegerField(default=0)
    location = models.CharField(max_length=120, blank=True)
    search_text = models.TextField(blank=True, editable=False)
    normalized_name = models.CharField(max_length=255, blank=True, editable=False)
    hiragana_name = models.CharField(max_length=255, blank=True, editable=False)
    romaji_name = models.CharField(max_length=255, blank=True, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = MedicineQuerySet.as_manager()

    class Meta:
        ordering = ['name']
        indexes = [
            models.Index(fields=['barcode']),
            models.Index(fields=['normalized_name']),
            models.Index(fields=['hiragana_name']),
            models.Index(fields=['romaji_name']),
        ]

    def __str__(self):
        return ' '.join(part for part in [self.name, self.strength] if part)

    @property
    def stock_status(self):
        if self.current_stock == 0:
            return 'out'
        if self.current_stock <= self.minimum_stock:
            return 'low'
        return 'healthy'

    def save(self, *args, **kwargs):
        identity = ' '.join([self.name, self.generic_name, self.strength, self.dosage_form])
        self.normalized_name = normalize_text(identity)
        self.hiragana_name, self.romaji_name = japanese_variants(' '.join([self.name, self.generic_name]))
        self.search_text = ' '.join(filter(None, [
            self.normalized_name,
            self.hiragana_name,
            self.romaji_name,
            romaji_search_key(self.romaji_name),
            normalize_text(self.barcode),
            normalize_text(self.location),
        ]))
        super().save(*args, **kwargs)

    def refresh_search_text(self):
        values = [
            self.normalized_name,
            self.hiragana_name,
            self.romaji_name,
            romaji_search_key(self.romaji_name),
            normalize_text(self.barcode),
            normalize_text(self.location),
        ]
        values.extend(self.aliases.values_list('normalized_name', flat=True))
        values.extend(self.aliases.values_list('hiragana_name', flat=True))
        values.extend(self.aliases.values_list('romaji_name', flat=True))
        values.extend(romaji_search_key(value) for value in self.aliases.values_list('romaji_name', flat=True))
        self.search_text = ' '.join(filter(None, set(values)))
        super().save(update_fields=['search_text', 'updated_at'])

    def adjust_stock(self, *, quantity, transaction_type, user, note=''):
        quantity = int(quantity)
        if quantity <= 0:
            raise ValidationError('Quantity must be greater than zero.')

        with transaction.atomic():
            medicine = Medicine.objects.select_for_update().get(pk=self.pk)
            before = medicine.current_stock
            if transaction_type == StockTransaction.ADD:
                after = before + quantity
            elif transaction_type == StockTransaction.REMOVE:
                if quantity > before:
                    raise ValidationError('Cannot remove more stock than available.')
                after = before - quantity
            elif transaction_type == StockTransaction.ADJUST:
                after = quantity
                quantity = abs(after - before)
            else:
                raise ValidationError('Invalid transaction type.')

            if after < 0:
                raise ValidationError('Stock cannot be negative.')

            medicine.current_stock = after
            medicine.save(update_fields=['current_stock', 'updated_at'])
            return StockTransaction.objects.create(
                medicine=medicine,
                transaction_type=transaction_type,
                quantity=quantity,
                stock_before=before,
                stock_after=after,
                user=user,
                note=note,
            )


class MedicineAlias(models.Model):
    medicine = models.ForeignKey(Medicine, on_delete=models.CASCADE, related_name='aliases')
    name = models.CharField(max_length=200)
    normalized_name = models.CharField(max_length=255, blank=True, editable=False)
    hiragana_name = models.CharField(max_length=255, blank=True, editable=False)
    romaji_name = models.CharField(max_length=255, blank=True, editable=False)

    class Meta:
        unique_together = ('medicine', 'name')
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.normalized_name = normalize_text(self.name)
        self.hiragana_name, self.romaji_name = japanese_variants(self.name)
        super().save(*args, **kwargs)
        self.medicine.refresh_search_text()


class Patient(models.Model):
    patient_id = models.CharField(max_length=50, unique=True, verbose_name='患者ID')
    name = models.CharField(max_length=100, verbose_name='患者氏名')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='登録日時')

    class Meta:
        ordering = ['patient_id']

    def __str__(self):
        return f"{self.patient_id} - {self.name}"


class Prescription(models.Model):
    patient_id = models.CharField(max_length=50, blank=True, verbose_name='患者ID')
    patient_name = models.CharField(max_length=100, blank=True, verbose_name='患者氏名')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='prescriptions', verbose_name='担当者')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='作成日時')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.patient_name or '不明'} ({self.patient_id or 'IDなし'})"


class StockTransaction(models.Model):
    ADD = 'add'
    REMOVE = 'remove'
    ADJUST = 'adjust'
    TYPE_CHOICES = [
        (ADD, '受領 (追加)'),
        (REMOVE, '処方 (減算)'),
        (ADJUST, '調整'),
    ]

    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name='transactions')
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    quantity = models.PositiveIntegerField()
    stock_before = models.PositiveIntegerField()
    stock_after = models.PositiveIntegerField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='stock_transactions')
    prescription = models.ForeignKey(Prescription, on_delete=models.SET_NULL, null=True, blank=True, related_name='transactions', verbose_name='処方')
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['created_at']),
            models.Index(fields=['transaction_type']),
        ]

    def __str__(self):
        return f'{self.get_transaction_type_display()} {self.quantity} {self.medicine}'

    def clean(self):
        if self.stock_after < 0:
            raise ValidationError('Stock cannot be negative.')


class TelegramSettings(models.Model):
    name = models.CharField(max_length=255, default='Default Settings', verbose_name='Name')
    bot_token = models.CharField(max_length=255, blank=True)
    chat_id = models.CharField(max_length=120, blank=True)
    notifications_enabled = models.BooleanField(default=False)
    notify_low_stock = models.BooleanField(default=True)
    notify_out_of_stock = models.BooleanField(default=True)
    notify_daily_summary = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'Telegram settings'

    def __str__(self):
        return self.name

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1, defaults={'name': 'Default Settings'})
        return obj

    @property
    def is_configured(self):
        return bool(self.bot_token and self.chat_id and self.notifications_enabled)


class TelegramQueue(models.Model):
    transaction = models.ForeignKey(StockTransaction, on_delete=models.CASCADE, related_name='queued_alerts')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'Queued alert for {self.transaction}'
