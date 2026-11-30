from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.utils.translation import gettext_lazy as _

from apps.core.forms import A11yFormMixin

from .models import User

INPUT = "w-full h-12 px-4 rounded-xl bg-surface-container-lowest text-on-surface ring-1 ring-outline-variant/40 focus:outline-none focus:ring-2 focus:ring-primary-container"


class LoginForm(A11yFormMixin, AuthenticationForm):
    remember_me = forms.BooleanField(required=False, initial=True, label=_("Remember me"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = _("Username")
        self.fields["password"].label = _("Password")
        self.fields["username"].widget.attrs.update({"class": INPUT, "autofocus": True})
        self.fields["password"].widget.attrs.update({"class": INPUT + " pr-12"})


class PreferencesForm(A11yFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["language", "theme", "default_term"]
        widgets = {
            "language": forms.Select(attrs={"class": INPUT}),
            "theme": forms.Select(attrs={"class": INPUT}),
            "default_term": forms.NumberInput(attrs={"class": INPUT, "min": 1, "max": 60}),
        }
        labels = {"language": _("Language"), "theme": _("Theme")}


class StyledPasswordChangeForm(A11yFormMixin, PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            f.widget.attrs["class"] = INPUT
