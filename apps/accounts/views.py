from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.views import LoginView
from django.http import HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django.views.i18n import set_language as django_set_language

from django.contrib.auth.decorators import login_not_required

from . import services
from .forms import LoginForm, PreferencesForm, StyledPasswordChangeForm


@method_decorator(login_not_required, name="dispatch")
class SignInView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if not form.cleaned_data.get("remember_me"):
            self.request.session.set_expiry(0)
        return response


@login_not_required
@require_POST
def set_language(request):
    response = django_set_language(request)
    if request.user.is_authenticated:
        services.save_preferences(request.user, language=request.POST.get("language"))
    return response


@require_POST
def set_theme(request):
    services.save_preferences(request.user, theme=request.POST.get("theme"))
    return HttpResponse(status=204)


def settings_view(request):
    prefs = PreferencesForm(instance=request.user)
    pw = StyledPasswordChangeForm(request.user)
    if request.method == "POST":
        if "change_password" in request.POST:
            pw = StyledPasswordChangeForm(request.user, request.POST)
            if pw.is_valid():
                user = pw.save()
                update_session_auth_hash(request, user)
                messages.success(request, _("Password changed."))
                return redirect("accounts:settings")
        else:
            prefs = PreferencesForm(request.POST, instance=request.user)
            if prefs.is_valid():
                prefs.save()
                translation.activate(request.user.language)
                messages.success(request, _("Settings saved."))
                response = redirect("accounts:settings")
                response.set_cookie("django_language", request.user.language, max_age=60 * 60 * 24 * 365)
                return response
    return render(request, "accounts/settings.html", {"prefs": prefs, "pw": pw})
