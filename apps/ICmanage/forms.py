import re
from pathlib import Path
from typing import ClassVar

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction

from .importer import read_curve
from .models import ICSetting


CONFIRM_MODEL = "confirm_model"


def default_name(model_number, voltage):
    return f"{model_number}_{voltage:.15g}V"


def setting_name(model_number, voltage):
    """設定名稱一律由「IC 型號_電壓V」產生；歷史資料未填電壓時只用型號。"""
    model_number = (model_number or "").strip()
    return model_number if voltage is None else default_name(model_number, voltage)


def confirm_name_key(voltage):
    """Preview row key for one voltage group (names are fixed and not editable)."""
    return f"confirm_name:{voltage:.15g}"


class ICSettingForm(forms.ModelForm):
    # 設定名稱不開放修改：disabled 欄位只顯示，送出的值一律忽略，儲存時依 IC 型號與電壓重新產生。
    name = forms.CharField(label="設定名稱", required=False, disabled=True,
                           widget=forms.TextInput(attrs={"readonly": True, "data-setting-name": True}),
                           help_text="不可手動修改；依「IC 型號_工作電壓V」自動產生，修改 IC 型號或電壓時同步變動。")
    field_order = ("name",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].initial = self.instance.name

    def clean(self):
        data = super().clean()
        if "model_number" not in data or "voltage" not in data:
            return data
        name = setting_name(data["model_number"], data["voltage"])
        if len(name) > ICSetting._meta.get_field("name").max_length:
            self.add_error("model_number", "IC 型號加上電壓後綴後不可超過 120 字。")
        elif ICSetting.objects.filter(kind=self.instance.kind, name__iexact=name).exclude(pk=self.instance.pk).exists():
            self.add_error("model_number", f"此類 IC 已有名稱為「{name}」的設定，請改用其他 IC 型號或電壓。")
        else:
            data["name"] = name
            self.instance.name = name
        return data

    class Meta:
        model = ICSetting
        fields = ("model_number", "voltage", "mode", "axis", "efficiency", "points", "source")
        widgets: ClassVar = {
            "points": forms.Textarea(attrs={"rows": 8, "placeholder": "[[0, 60], [0.5, 85], [1, 90]]"}),
            "efficiency": forms.NumberInput(attrs={"min": 0, "max": 100, "step": "any"}),
            "voltage": forms.NumberInput(attrs={"min": "0.000001", "max": 1000000, "step": "any"}),
        }
        help_texts: ClassVar = {
            "points": "JSON 格式，每點為 [X, 效率%]，至少 3 點，X 需遞增。選 mA 時例如 [[100, 80], [500, 92], [1000, 95]]。固定效率模式可留空。",
            "efficiency": "固定效率模式必填，範圍 0–100%。曲線模式忽略此欄位。",
            "axis": "曲線模式使用；mA 查表電流＝電池容量(mAh) × C-rate，A 則再除以 1000；功率為設定的充電瓦特數。切換單位時請同步換算資料點。",
            "voltage": "量測工作電壓，可填 3.8 等數值；歷史資料未知時可留白。此欄不會自動換算效率。",
        }


class ICImportForm(forms.ModelForm):
    file = forms.FileField(label="效率資料檔案", widget=forms.ClearableFileInput(attrs={"accept": ".xlsx,.csv"}))
    worksheet = forms.CharField(label="要匯入的工作表", required=False, strip=False,
                                widget=forms.Select(choices=[("", "請先選擇 XLSX 檔案")]))
    voltage = forms.FloatField(label="無電壓欄時使用的電壓 (V)", required=False, min_value=0.000001, max_value=1000000,
                               widget=forms.NumberInput(attrs={"step": "any", "placeholder": "留白自動讀取，例如 3.8"}),
                               help_text="檔案有電壓欄時優先 VBAT，其次 VIN／工作電壓，依不同電壓建立多筆資料；此欄只用於檔案沒有電壓欄的情況。")

    class Meta:
        model = ICSetting
        fields = ("file", "worksheet", "voltage", "source")
        help_texts: ClassVar = {"source": "補充資料來源、電池電壓與量測邊界。"}

    def _post_clean(self):
        if self.errors:
            return
        existing_voltages = set(ICSetting.objects.filter(
            kind=self.instance.kind, model_number__iexact=self.instance.model_number,
        ).values_list("voltage", flat=True))
        candidates = self.settings
        self.settings = []
        self.rejected_settings = []
        self.rejected_candidates = []
        for item in candidates:
            if item.voltage in existing_voltages:
                self.rejected_settings.append(f"型號 {item.model_number}／{item.voltage:g}V")
                self.rejected_candidates.append(item)
                continue
            self.settings.append(item)
            try:
                item.full_clean()
            except ValidationError as error:
                self.add_error(None, f'{item.name}：{"；".join(error.messages)}')
        if not self.settings and self.rejected_settings:
            field = "voltage" if self.result["voltage_source"] == "手動設定" else "file"
            for duplicate in self.rejected_settings:
                self.add_error(field, f"此類 IC 的{duplicate} 已存在，拒絕整次匯入；沒有可新增的電壓，既有資料未變動。")

    def preview(self):
        """Describe what would be saved so the manager can confirm names before writing."""
        rejected = {item.voltage for item in getattr(self, "rejected_candidates", [])}
        rows = []
        for item in self.rejected_candidates + self.settings:
            xs = [point[0] for point in item.points]
            etas = [point[1] for point in item.points]
            rows.append({"voltage": item.voltage, "key": confirm_name_key(item.voltage),
                         "name": item.name, "default_name": default_name(item.model_number, item.voltage),
                         "count": len(item.points), "x_min": min(xs), "x_max": max(xs),
                         "eta_min": min(etas), "eta_max": max(etas), "rejected": item.voltage in rejected})
        rows.sort(key=lambda row: row["voltage"])
        return {"model_number": self.instance.model_number, "detected_model_number": self.detected_model_number,
                "model_key": CONFIRM_MODEL, "axis": self.result["axis"],
                "axis_label": dict(ICSetting._meta.get_field("axis").choices)[self.result["axis"]],
                "voltage_source": self.result["voltage_source"], "settings": rows,
                "skipped": self.result["skipped"], "skipped_voltages": self.result["skipped_voltages"]}

    def save(self, commit=True):
        if self.errors:
            raise ValueError("匯入資料驗證失敗，不能儲存。")
        if commit:
            with transaction.atomic():
                for item in self.settings:
                    item.save()
        return self.settings

    def clean(self):
        data = super().clean()
        if any(field not in data for field in ("file", "voltage")):
            return data
        is_excel = Path(data["file"].name).suffix.lower() == ".xlsx"
        worksheet = data.get("worksheet", "") if is_excel else ""
        if is_excel and not worksheet:
            self.add_error("worksheet", "請選擇要匯入的工作表。")
            return data
        origin = worksheet if is_excel else Path(data["file"].name).stem
        name_field = "worksheet" if is_excel else "file"
        data["model_number"] = re.sub(r"^(?:charger|cherger|rx)(?:[\s_-]+|$)", "", origin.strip(), flags=re.IGNORECASE).strip()
        data["model_number"] = re.sub(r"_\d+(?:\.\d+)?V$", "", data["model_number"], flags=re.IGNORECASE).strip()
        self.detected_model_number = data["model_number"]
        if CONFIRM_MODEL in self.data:
            # Second-step confirmation may replace the model parsed from the sheet / file name.
            data["model_number"] = str(self.data.get(CONFIRM_MODEL, "")).strip()
            if not data["model_number"]:
                self.add_error(None, "確認的 IC 型號不可空白。")
                return data
            if len(data["model_number"]) > ICSetting._meta.get_field("model_number").max_length:
                self.add_error(None, "確認的 IC 型號不可超過 120 字。")
                return data
        if not data["model_number"]:
            self.add_error(name_field, "移除前綴後型號不可空白，請調整檔名或工作表名稱。")
            return data
        try:
            self.result = read_curve(data["file"], worksheet, data["voltage"])
        except ValueError as error:
            self.add_error("file", str(error))
            return data
        self.settings = []
        seen_names = {}
        for curve in self.result["curves"]:
            name = default_name(data["model_number"], curve["voltage"])
            # 設定名稱固定為「型號_電壓」，不接受使用者自訂（忽略任何 confirm_name:* 欄位）。
            if len(name) > ICSetting._meta.get_field("name").max_length:
                self.add_error(name_field, "型號加上電壓後綴後不可超過 120 字。")
                return data
            if name.casefold() in seen_names:
                self.add_error(None, f"設定名稱「{name}」在本次匯入中重複（{seen_names[name.casefold()]:.15g}V 與 "
                                     f'{curve["voltage"]:.15g}V），請改成不同名稱。')
                return data
            seen_names[name.casefold()] = curve["voltage"]
            provenance = f'{self.result["voltage_source"]}={curve["voltage"]:.15g}V；{worksheet if is_excel else data["file"].name}'
            source = "；".join(filter(None, [data.get("source"), provenance]))
            if len(source) > 500:
                self.add_error("source", "來源加上檔名／工作表名稱超過 500 字，請縮短來源文字。")
                return data
            self.settings.append(ICSetting(kind=self.instance.kind, name=name, model_number=data["model_number"],
                                           voltage=curve["voltage"], mode="curve", axis=self.result["axis"],
                                           points=curve["points"], source=source))
        self.instance = self.settings[0]
        return data
