from django.contrib import admin

from .models import CashEntry


@admin.register(CashEntry)
class CashEntryAdmin(admin.ModelAdmin):
    list_display = ("date", "account", "amount", "kind", "loan", "note")
    list_filter = ("account", "kind")
