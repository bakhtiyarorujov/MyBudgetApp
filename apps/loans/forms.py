from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.forms import A11yFormMixin
from apps.customers.models import Customer

from .models import Loan

TERM_CHOICES = [6, 10, 12, 18, 24]


class LoanForm(A11yFormMixin, forms.ModelForm):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none(), label=_("Customer"))

    class Meta:
        model = Loan
        fields = ["customer", "principal", "term_months", "monthly_payment", "start_date", "purpose", "note"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "note": forms.Textarea(attrs={"rows": 3}),
            "principal": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "monthly_payment": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "term_months": forms.NumberInput(attrs={"min": 1, "max": 60}),
        }

    def __init__(self, *args, default_term=None, **kwargs):
        super().__init__(*args, **kwargs)
        keep = [self.instance.customer_id] if self.instance.pk else []
        self.fields["customer"].queryset = Customer.objects.filter(is_archived=False) | Customer.objects.filter(pk__in=keep)
        if not self.instance.pk:
            self.fields["start_date"].initial = timezone.localdate
            if default_term:
                self.fields["term_months"].initial = default_term
        for name, f in self.fields.items():
            f.widget.attrs["class"] = "field-input" + (" h-auto py-3" if name == "note" else "")
        self.fields["purpose"].widget.attrs["placeholder"] = _("e.g. car, salary, equipment")

    def clean_term_months(self):
        term = self.cleaned_data["term_months"]
        paid = self.instance.paid_count if self.instance.pk else 0
        if term < paid:
            raise forms.ValidationError(_("Term cannot be shorter than the %(n)s payments already recorded.") % {"n": paid})
        return term


class PaymentForm(A11yFormMixin, forms.Form):
    loan = forms.ModelChoiceField(queryset=Loan.objects.none(), label=_("Loan"), required=False)
    amount = forms.DecimalField(label=_("Amount"), max_digits=14, decimal_places=2, min_value=0.01,
                                widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}))
    paid_on = forms.DateField(label=_("Date"), widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    is_late = forms.BooleanField(label=_("Paid late"), required=False)
    note = forms.CharField(label=_("Note"), max_length=200, required=False)

    def __init__(self, *args, loan=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fixed_loan = loan
        if loan is None:
            self.fields["loan"].required = True
            self.fields["loan"].queryset = Loan.objects.filter(status=Loan.Status.ACTIVE).select_related("customer")
            self.fields["loan"].label_from_instance = lambda l: f"{l.code} · {l.customer.full_name}"
        else:
            del self.fields["loan"]
        self.fields["paid_on"].initial = timezone.localdate
        for name, f in self.fields.items():
            if name != "is_late":
                f.widget.attrs["class"] = "field-input"

    def clean(self):
        data = super().clean()
        loan = self.fixed_loan or data.get("loan")
        if loan is not None and loan.status != Loan.Status.ACTIVE:
            raise forms.ValidationError(_("Payments can only be recorded on an active loan."))
        data["target_loan"] = loan
        return data
