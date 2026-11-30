from datetime import date
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.dates import add_months

MONEY = {"max_digits": 14, "decimal_places": 2}


class Loan(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        COMPLETED = "completed", _("Completed")
        CANCELLED = "cancelled", _("Cancelled")

    code = models.CharField(max_length=12, unique=True, editable=False)
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="loans")
    principal = models.DecimalField(_("Principal"), validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    term_months = models.PositiveSmallIntegerField(
        _("Term (months)"), validators=[MinValueValidator(1), MaxValueValidator(60)]
    )
    monthly_payment = models.DecimalField(_("Monthly payment"), validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    start_date = models.DateField(_("Start date"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    completed_at = models.DateField(null=True, blank=True)
    purpose = models.CharField(_("Collateral & purpose"), max_length=200, blank=True)
    note = models.TextField(_("Note"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_date", "-id"]

    def __str__(self):
        return self.code

    def get_absolute_url(self):
        return reverse("loans:detail", args=[self.code])

    # ── pure computed values ──
    @property
    def total_repayable(self) -> Decimal:
        return self.monthly_payment * self.term_months

    @property
    def revenue(self) -> Decimal:
        return self.total_repayable - self.principal

    @property
    def markup_pct(self) -> Decimal:
        return (self.revenue / self.principal * 100) if self.principal else Decimal("0")

    @property
    def first_due_date(self) -> date:
        return add_months(self.start_date, 1)

    @property
    def maturity_date(self) -> date:
        return add_months(self.start_date, self.term_months)

    def due_date(self, installment_no: int) -> date:
        return add_months(self.start_date, installment_no)

    # ── payment-derived values: use query annotations when present (list pages), else query ──
    def _payment_stat(self, annotated: str, compute):
        value = getattr(self, annotated, None)
        return compute() if value is None else value

    @property
    def paid_count(self) -> int:
        return self._payment_stat("n_paid", lambda: self.payments.count())

    @property
    def paid_amount(self) -> Decimal:
        return self._payment_stat(
            "amount_paid", lambda: self.payments.aggregate(s=models.Sum("amount"))["s"] or Decimal("0.00")
        )

    @property
    def late_count(self) -> int:
        return self._payment_stat("n_late", lambda: self.payments.filter(is_late=True).count())

    @property
    def remaining(self) -> Decimal:
        return self.total_repayable - self.paid_amount

    @property
    def months_left(self) -> int:
        return max(self.term_months - self.paid_count, 0)

    @property
    def progress_pct(self) -> int:
        return int(self.paid_count * 100 / self.term_months) if self.term_months else 0

    @property
    def next_due_date(self) -> date | None:
        if self.status != self.Status.ACTIVE or self.paid_count >= self.term_months:
            return None
        return self.due_date(self.paid_count + 1)


class Payment(models.Model):
    loan = models.ForeignKey(Loan, on_delete=models.CASCADE, related_name="payments")
    installment_no = models.PositiveSmallIntegerField()
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    paid_on = models.DateField()
    due_date = models.DateField()
    is_late = models.BooleanField(_("Paid late"), default=False)
    note = models.CharField(_("Note"), max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["loan", "installment_no"]
        constraints = [
            models.UniqueConstraint(fields=["loan", "installment_no"], name="payment_unique_installment")
        ]

    def __str__(self):
        return f"{self.loan.code} #{self.installment_no}"

    @property
    def days_after_due(self) -> int:
        """Informational only; whether a payment is 'late' is the manual is_late flag."""
        return (self.paid_on - self.due_date).days
