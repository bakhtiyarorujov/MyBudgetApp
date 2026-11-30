from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.forms import A11yFormMixin

from .models import CashEntry, ExchangeRate
from .services import RESERVES, to_amount_from_rate

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
AMOUNT = {"step": "0.01", "inputmode": "decimal"}
RESERVE_CHOICES = [(a, CashEntry.Account(a).label) for a in RESERVES]


def _style(form, skip=()):
    for name, f in form.fields.items():
        if name not in skip:
            f.widget.attrs["class"] = "field-input"


class MovementForm(A11yFormMixin, forms.Form):
    """Add investment / cash out: an amount into or out of one reserve."""
    account = forms.ChoiceField(label=_("Reserve"), choices=RESERVE_CHOICES)
    amount = forms.DecimalField(label=_("Amount"), max_digits=14, decimal_places=2, min_value=0.01, widget=forms.NumberInput(attrs=AMOUNT))
    date = forms.DateField(label=_("Date"), widget=DATE)
    note = forms.CharField(label=_("Note"), max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date"].initial = timezone.localdate
        _style(self)


class TransferForm(A11yFormMixin, forms.Form):
    from_account = forms.ChoiceField(label=_("From"), choices=CashEntry.Account.choices)
    to_account = forms.ChoiceField(label=_("To"), choices=CashEntry.Account.choices)
    from_amount = forms.DecimalField(label=_("Amount sent"), max_digits=14, decimal_places=2, min_value=0.01, widget=forms.NumberInput(attrs=AMOUNT))
    rate = forms.DecimalField(label=_("Rate"), max_digits=12, decimal_places=6, min_value=0.000001, widget=forms.NumberInput(attrs={"step": "any", "inputmode": "decimal"}))
    rate_direction = forms.ChoiceField(choices=[("forward", "forward"), ("inverse", "inverse")], initial="forward", widget=forms.HiddenInput)
    date = forms.DateField(label=_("Date"), widget=DATE)
    note = forms.CharField(label=_("Note"), max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date"].initial = timezone.localdate
        _style(self, skip=("rate_direction",))

    def clean(self):
        data = super().clean()
        if data.get("from_account") and data.get("from_account") == data.get("to_account"):
            self.add_error("to_account", _("Choose two different pots."))
        if all(k in data for k in ("from_amount", "rate")) and not self.errors:
            data["to_amount"] = to_amount_from_rate(data["from_amount"], data["rate"], inverse=data["rate_direction"] == "inverse")
            if data["to_amount"] <= 0:
                self.add_error("from_amount", _("The amount received would be zero."))
        return data


class ManualRateForm(A11yFormMixin, forms.Form):
    currency = forms.ChoiceField(label=_("Currency"), choices=ExchangeRate.Currency.choices)
    azn_per_unit = forms.DecimalField(label=_("AZN per 1 unit"), max_digits=12, decimal_places=6, min_value=0.000001, widget=forms.NumberInput(attrs={"step": "any", "inputmode": "decimal"}))
    date = forms.DateField(label=_("Date"), widget=DATE)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date"].initial = timezone.localdate
        _style(self)
