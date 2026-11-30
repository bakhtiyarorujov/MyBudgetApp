from django.db import models
from django.utils.translation import gettext_lazy as _


class CashEntry(models.Model):
    """The ledger: one row per money movement. A pot's balance is SUM(amount) of its rows."""

    class Account(models.TextChoices):
        LENDING = "LENDING", _("Available AZN")
        AZN = "AZN", _("AZN reserve")
        USD = "USD", _("USD reserve")
        EUR = "EUR", _("EUR reserve")

    class Kind(models.TextChoices):
        INVESTMENT = "investment", _("Investment")
        CASH_OUT = "cash_out", _("Cash out")
        TRANSFER_OUT = "transfer_out", _("Transfer out")
        TRANSFER_IN = "transfer_in", _("Transfer in")
        LOAN_DISBURSED = "loan_disbursed", _("Loan disbursed")
        PAYMENT_RECEIVED = "payment_received", _("Payment received")
        ADJUSTMENT = "adjustment", _("Adjustment")

    account = models.CharField(max_length=7, choices=Account.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2, help_text="Signed: + in, − out, in the account's currency")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    date = models.DateField()
    loan = models.ForeignKey("loans.Loan", null=True, blank=True, on_delete=models.CASCADE, related_name="cash_entries")
    payment = models.ForeignKey("loans.Payment", null=True, blank=True, on_delete=models.CASCADE, related_name="cash_entries")
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["account", "date"])]
        verbose_name_plural = "cash entries"

    def __str__(self):
        return f"{self.account} {self.amount:+} ({self.kind})"
