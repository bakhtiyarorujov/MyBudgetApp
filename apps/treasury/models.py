from django.core.validators import MinValueValidator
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
    transfer = models.ForeignKey("treasury.Transfer", null=True, blank=True, on_delete=models.CASCADE, related_name="cash_entries")
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["account", "date"])]
        verbose_name_plural = "cash entries"

    def __str__(self):
        return f"{self.account} {self.amount:+} ({self.kind})"


CURRENCY_OF = {"LENDING": "AZN", "AZN": "AZN", "USD": "USD", "EUR": "EUR"}


class Transfer(models.Model):
    """Money moved between two pots. Saving one creates two CashEntry rows in one transaction."""

    from_account = models.CharField(max_length=7, choices=CashEntry.Account.choices)
    to_account = models.CharField(max_length=7, choices=CashEntry.Account.choices)
    from_amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0.01)])
    to_amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0.01)])
    rate = models.DecimalField(max_digits=12, decimal_places=6, help_text="to_amount ÷ from_amount")
    date = models.DateField()
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(from_account=models.F("to_account")), name="transfer_accounts_differ")
        ]

    def __str__(self):
        return f"{self.from_account} → {self.to_account}"


class ExchangeRate(models.Model):
    """AZN per one unit of USD / EUR. One row per currency per day."""

    class Currency(models.TextChoices):
        USD = "USD", "USD"
        EUR = "EUR", "EUR"

    class Source(models.TextChoices):
        CBAR = "cbar", "CBAR"
        OPEN_ER_API = "open_er_api", "open.er-api.com"
        MANUAL = "manual", "Manual"

    currency = models.CharField(max_length=3, choices=Currency.choices)
    azn_per_unit = models.DecimalField(max_digits=12, decimal_places=6)
    date = models.DateField()
    source = models.CharField(max_length=12, choices=Source.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "currency"]
        constraints = [models.UniqueConstraint(fields=["currency", "date"], name="one_rate_per_currency_per_day")]

    def __str__(self):
        return f"{self.currency} {self.azn_per_unit} ({self.date})"
