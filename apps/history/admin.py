from django.contrib import admin

from .models import HistoryRecord


@admin.register(HistoryRecord)
class HistoryRecordAdmin(admin.ModelAdmin):
    list_display = ("model", "group", "rx_ic", "charger_ic", "updated_at", "updated_by")
    search_fields = ("model", "group", "rx_ic__model_number", "charger_ic__model_number")
