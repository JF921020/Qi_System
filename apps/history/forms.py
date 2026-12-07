from typing import ClassVar

from django import forms

from apps.ICmanage.models import ICSetting

from .images import ACCEPT, read_attachment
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
    # Values are IC codes, the same keys the calculation page uses, so a new record can
    # default to whatever IC is selected there.
    rx_ic = ICChoiceField(ICSetting.objects.filter(kind="rx"), label="Rx IC 型號", required=False,
                          to_field_name="code", empty_label="— 未關聯 —",
                          help_text="紀錄時預設為效能計算頁目前選擇的型號；歷史卡片依此設定查表效率。")
    charger_ic = ICChoiceField(ICSetting.objects.filter(kind="charger"), label="Charger IC 型號", required=False,
                               to_field_name="code", empty_label="— 未關聯 —")
    images = MultipleImageField(
        label="新增線圈圖片／文件", required=False,
        widget=MultipleImageInput(attrs={"accept": ACCEPT}),
        help_text="可一次選取多個，數量不限。圖片（PNG、JPEG、WebP、GIF，單張 3 MB 以內）可預覽；"
                  "PDF、Word、Excel、PowerPoint 文件（單檔 20 MB 以內）不提供預覽，只能下載。檔案存放於資料庫。")

    class Meta:
        model = HistoryRecord
        fields = ("model", "rx_ic", "charger_ic",
                  "capacity_mah", "voltage_v", "c_rate", "charge_time", "shield", "ls_uh", "q_value", "dcr_mohm",
                  "coil_eff_pct", "coil_type", "size")
        widgets: ClassVar = {
            field: forms.NumberInput(attrs={"min": 0, "step": "any"})
            for field in ("capacity_mah", "voltage_v", "c_rate", "ls_uh", "q_value", "dcr_mohm")
        } | {"coil_eff_pct": forms.NumberInput(attrs={"min": 0, "max": 100, "step": "any"})}
        help_texts: ClassVar = {
            "c_rate": "充電電流＝電池容量 × C-rate，功率＝電流 × 電池電壓，由系統計算。",
            "size": "例如 32.0×35.0mm。",
            "coil_eff_pct": "0～100%。紀錄時帶入效能計算頁目前的線圈效率，可再修改。",
        }

    # 紀錄視窗依資料類型分區塊顯示；未列入的欄位會自動放到「其他」區塊，避免新增欄位時漏掉。
    SECTIONS: ClassVar = (
        ("📝 基本資料", ("model",)),
        ("🔋 電池與充電", ("capacity_mah", "voltage_v", "c_rate", "charge_time")),
        ("🔌 IC 設定", ("rx_ic", "charger_ic")),
        ("🌀 線圈規格", ("coil_type", "size", "ls_uh", "q_value", "dcr_mohm", "coil_eff_pct", "shield")),
        ("🖼 線圈圖片／文件", ("images",)),
    )

    def sections(self):
        placed = {name for _, names in self.SECTIONS for name in names}
        groups = [(title, [self[name] for name in names if name in self.fields]) for title, names in self.SECTIONS]
        others = [self[name] for name in self.fields if name not in placed]
        if others:
            groups.append(("其他", others))
        return groups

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
        errors = []
        for upload in files:
            try:
                self.images_data.append((upload.name[:200], *read_attachment(upload)))
            except ValueError as error:
                errors.append(str(error))
        if errors:
            raise forms.ValidationError(errors)
        return files
