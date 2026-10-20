from typing import ClassVar

from django import forms

from apps.ICmanage.models import ICSetting

from .images import MAX_IMAGES_PER_RECORD, read_image
from .models import HistoryRecord


class ICChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name}（{obj.model_number}）"


class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.FileField):
    widget = MultipleImageInput

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        return [super(MultipleImageField, self).clean(item, initial) for item in files]


class HistoryRecordForm(forms.ModelForm):
    # Values are IC codes, the same keys the calculation page remembers, so a new record can
    # default to whatever IC the user last picked there.
    rx_ic = ICChoiceField(ICSetting.objects.filter(kind="rx"), label="Rx IC 型號", required=False,
                          to_field_name="code", empty_label="— 未關聯 —",
                          widget=forms.Select(attrs={"data-follow-main": "rxIcSelect"}),
                          help_text="新增時預設為效能計算頁目前選擇的型號；歷史卡片依此設定查表效率。")
    charger_ic = ICChoiceField(ICSetting.objects.filter(kind="charger"), label="Charger IC 型號", required=False,
                               to_field_name="code", empty_label="— 未關聯 —",
                               widget=forms.Select(attrs={"data-follow-main": "chargerIcSelect"}))
    images = MultipleImageField(
        label="新增線圈圖片", required=False,
        widget=MultipleImageInput(attrs={"accept": "image/png,image/jpeg,image/webp,image/gif"}),
        help_text=f"可一次選取多張；單張 3 MB 以內，每個機型最多 {MAX_IMAGES_PER_RECORD} 張。圖片存放於資料庫，僅登入者可檢視。")

    class Meta:
        model = HistoryRecord
        fields = ("model", "group", "rx_ic", "charger_ic",
                  "capacity_mah", "voltage_v", "c_rate", "charge_time", "shield", "ls_uh", "q_value", "dcr_mohm",
                  "coil_type", "size", "notes")
        widgets: ClassVar = {
            field: forms.NumberInput(attrs={"min": 0, "step": "any"})
            for field in ("capacity_mah", "voltage_v", "c_rate", "ls_uh", "q_value", "dcr_mohm")
        } | {"notes": forms.Textarea(attrs={"rows": 3})}
        help_texts: ClassVar = {
            "c_rate": "充電電流＝電池容量 × C-rate，功率＝電流 × 電池電壓，由系統計算。",
            "size": "例如 32.0×35.0mm。",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.images_data = []
        # The model stores IC primary keys, but these selects use IC codes as option values;
        # convert the saved choice so editing shows (and keeps) the current IC.
        for field in ("rx_ic", "charger_ic"):
            ic = getattr(self.instance, field) if getattr(self.instance, f"{field}_id") else None
            if ic is not None and field not in self.data:
                self.initial[field] = ic.code

    def clean_images(self):
        files = self.cleaned_data.get("images") or []
        existing = self.instance.images.count() if self.instance.pk else 0
        if existing + len(files) > MAX_IMAGES_PER_RECORD:
            raise forms.ValidationError(
                f"每個機型最多 {MAX_IMAGES_PER_RECORD} 張圖片（目前 {existing} 張），請先刪除部分圖片。")
        errors = []
        for upload in files:
            try:
                self.images_data.append((upload.name[:200], *read_image(upload)))
            except ValueError as error:
                errors.append(str(error))
        if errors:
            raise forms.ValidationError(errors)
        return files
