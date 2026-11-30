from django.contrib import admin

from .models import Loan, Payment


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = ("code", "customer", "principal", "monthly_payment", "term_months", "status")
    search_fields = ("code", "customer__first_name", "customer__last_name")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("loan", "installment_no", "amount", "paid_on", "is_late")
