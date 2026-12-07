"""Historical product specs and their coil drawings (images stored in the database)."""

from django.core.exceptions import ValidationError
from django.db import models

from apps.ICmanage.models import number

from .images import is_image

# (field, label, minimum, maximum, required)
NUMERIC_FIELDS = (
    ("capacity_mah", "電池容量 (mAh)", 0.000001, 1_000_000, True),
    ("voltage_v", "電池電壓 (V)", 0.000001, 1000, True),
    ("c_rate", "C-rate", 0.000001, 100, True),
    ("ls_uh", "Ls (μH)", 0, 100_000, False),
    ("q_value", "Q 值", 0, 100_000, False),
    ("dcr_mohm", "DCR (mΩ)", 0, 1_000_000, False),
    ("coil_eff_pct", "線圈效率 (%)", 0, 100, False),
)


class HistoryRecord(models.Model):
    model = models.CharField("機型", max_length=120, unique=True)
    rx_ic = models.ForeignKey("ICmanage.ICSetting", verbose_name="Rx IC（效率查表）", null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="rx_history", limit_choices_to={"kind": "rx"})
    charger_ic = models.ForeignKey("ICmanage.ICSetting", verbose_name="Charger IC（效率查表）", null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="charger_history",
                                   limit_choices_to={"kind": "charger"})
    capacity_mah = models.FloatField("電池容量 (mAh)")
    voltage_v = models.FloatField("電池電壓 (V)")
    c_rate = models.FloatField("C-rate", default=1.0)
    charge_time = models.CharField("充電時數", max_length=40, blank=True)
    shield = models.CharField("隔磁片材質", max_length=120, blank=True)
    ls_uh = models.FloatField("Ls (μH)", null=True, blank=True)
    q_value = models.FloatField("Q 值", null=True, blank=True)
    dcr_mohm = models.FloatField("DCR (mΩ)", null=True, blank=True)
    coil_eff_pct = models.FloatField("線圈效率 (%)", null=True, blank=True)
    coil_type = models.CharField("線圈 Type（繞線類型）", max_length=120, blank=True)
    size = models.CharField("尺寸 / 面積", max_length=120, blank=True)
    # Set once from the signed-in user when the record is created; never editable in forms.
    measured_by = models.ForeignKey("accounts.PlatformUser", verbose_name="量測人員", null=True, blank=True,
                                    to_field="public_id", editable=False, on_delete=models.SET_NULL,
                                    related_name="measured_history_records")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey("accounts.PlatformUser", verbose_name="最後修改者", null=True, blank=True,
                                   to_field="public_id", editable=False, on_delete=models.SET_NULL,
                                   related_name="history_records")

    class Meta:
        ordering = ("model",)
        verbose_name = verbose_name_plural = "歷史機型資料"

    def __str__(self):
        return self.model

    @property
    def current_a(self):
        return self.capacity_mah * self.c_rate / 1000

    @property
    def power_w(self):
        return self.current_a * self.voltage_v

    def clean(self):
        super().clean()
        errors = {}
        self.model = self.model.strip()
        for field, label, minimum, maximum, required in NUMERIC_FIELDS:
            value = getattr(self, field)
            if value is None:
                if required:
                    errors[field] = f"{label} 不可空白。"
                continue
            try:
                number(value, label, minimum, maximum)
            except ValueError as error:
                errors[field] = str(error)
        for field, kind in (("rx_ic", "rx"), ("charger_ic", "charger")):
            ic = getattr(self, field)
            if ic is not None and ic.kind != kind:
                errors[field] = "IC 類型不符。"
        if self.model and HistoryRecord.objects.filter(model__iexact=self.model).exclude(pk=self.pk).exists():
            errors["model"] = "此機型名稱已被使用（可能是其他量測人員的紀錄），請改用其他名稱或編輯自己的既有資料；不會覆蓋原資料。"
        if errors:
            raise ValidationError(errors)


class CoilImage(models.Model):
    """A coil drawing (previewable image) or a document (PDF / Office, download only); width/height are 0 for documents."""
    record = models.ForeignKey(HistoryRecord, verbose_name="機型", on_delete=models.CASCADE, related_name="images")
    data = models.BinaryField("檔案內容")
    content_type = models.CharField(max_length=100)
    filename = models.CharField("原始檔名", max_length=200, blank=True)
    size = models.PositiveIntegerField("檔案大小 (bytes)")
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    order = models.PositiveSmallIntegerField(default=0)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey("accounts.PlatformUser", null=True, blank=True, to_field="public_id",
                                    editable=False, on_delete=models.SET_NULL, related_name="coil_images")

    class Meta:
        ordering = ("record", "order", "id")
        verbose_name = verbose_name_plural = "線圈圖片／文件"

    @property
    def is_image(self):
        return is_image(self.content_type)

    def __str__(self):
        return f"{self.record_id}:{self.filename or self.pk}"
