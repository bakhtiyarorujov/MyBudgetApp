import re

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.forms import A11yFormMixin

from .models import Customer


class CustomerForm(A11yFormMixin, forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["first_name", "last_name", "fin", "phone", "city", "notes", "is_archived"]
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 4}),
            "is_archived": forms.CheckboxInput(),
        }

    def __init__(self, *args, creating=False, **kwargs):
        super().__init__(*args, **kwargs)
        if creating:
            del self.fields["is_archived"]
        for name, f in self.fields.items():
            if name == "is_archived":
                continue
            f.widget.attrs["class"] = "field-input" + (" h-auto py-3" if name == "notes" else "")

    def clean_first_name(self):
        return self.cleaned_data["first_name"].strip()

    def clean_last_name(self):
        return self.cleaned_data["last_name"].strip()

    def clean_fin(self):
        fin = self.cleaned_data.get("fin", "").strip().upper()
        if fin and not re.fullmatch(r"[A-Z0-9]{7}", fin):
            raise forms.ValidationError(_("FIN must be 7 letters or digits."))
        return fin
