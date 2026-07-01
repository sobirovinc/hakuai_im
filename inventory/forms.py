from django import forms

from .models import Medicine, MedicineAlias, StockTransaction


class BootstrapFormMixin:
    def _bootstrap(self):
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault('class', 'form-check-input')
            elif isinstance(field.widget, forms.Select):
                field.widget.attrs.setdefault('class', 'form-select form-select-lg')
            else:
                field.widget.attrs.setdefault('class', 'form-control form-control-lg')


class MedicineForm(BootstrapFormMixin, forms.ModelForm):
    aliases = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 3}),
        help_text='1行に1つのエイリアスを入力してください。漢字、かな、ローマ字、バーコード、エイリアスでの検索をサポートしています。',
    )

    class Meta:
        model = Medicine
        fields = [
            'name', 'generic_name', 'strength', 'dosage_form', 'unit', 'barcode',
            'minimum_stock', 'location', 'description', 'is_active',
        ]
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}
        labels = {
            'name': '医薬品名',
            'generic_name': '一般名 (成分名)',
            'strength': '規格',
            'dosage_form': '剤形',
            'unit': '単位',
            'barcode': 'バーコード',
            'minimum_stock': '発注点 (最低在庫)',
            'location': '保管場所',
            'description': '説明',
            'is_active': '有効',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['aliases'].initial = '\n'.join(self.instance.aliases.values_list('name', flat=True))
        self._bootstrap()

    def save(self, commit=True):
        medicine = super().save(commit=commit)
        if commit:
            submitted = [line.strip() for line in self.cleaned_data.get('aliases', '').splitlines() if line.strip()]
            medicine.aliases.exclude(name__in=submitted).delete()
            for alias in submitted:
                MedicineAlias.objects.get_or_create(medicine=medicine, name=alias)
            medicine.refresh_search_text()
        return medicine


class StockChangeForm(BootstrapFormMixin, forms.Form):
    action = forms.ChoiceField(
        choices=[(StockTransaction.ADD, '受領 (在庫追加)'), (StockTransaction.REMOVE, '処方 (在庫減算)')]
    )
    quantity = forms.IntegerField(min_value=1, label='数量')
    note = forms.CharField(required=False, label='備考', widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, **kwargs):
        self.medicine = kwargs.pop('medicine')
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('action') == StockTransaction.REMOVE and cleaned.get('quantity', 0) > self.medicine.current_stock:
            raise forms.ValidationError('在庫数を超える数量は引き出せません。')
        return cleaned


