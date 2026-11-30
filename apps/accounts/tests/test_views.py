import pytest
from django.urls import reverse

from .factories import UserFactory

pytestmark = pytest.mark.django_db


def test_everything_except_login_requires_login(client):
    for name in ["dashboard", "accounts:settings"]:
        r = client.get(reverse(name))
        assert r.status_code == 302 and r["Location"].startswith("/login/")


def test_login_page_is_public(client):
    r = client.get(reverse("login"))
    assert r.status_code == 200
    assert "Forgot" not in r.content.decode()


def test_login_and_logout(client):
    UserFactory(username="owner")
    r = client.post(reverse("login"), {"username": "owner", "password": "pass12345!x", "remember_me": "on"})
    assert r.status_code == 302 and r["Location"] == reverse("dashboard")
    assert client.get(reverse("dashboard")).status_code == 200
    client.post(reverse("logout"))
    assert client.get(reverse("dashboard")).status_code == 302


def test_login_without_remember_me_expires_with_browser(client):
    UserFactory(username="owner")
    client.post(reverse("login"), {"username": "owner", "password": "pass12345!x"})
    assert client.session.get_expire_at_browser_close() is True


def test_login_with_remember_me_lasts_two_weeks(client):
    UserFactory(username="owner")
    client.post(reverse("login"), {"username": "owner", "password": "pass12345!x", "remember_me": "on"})
    assert client.session.get_expiry_age() == 60 * 60 * 24 * 14


def test_bad_login_rejected(client):
    UserFactory(username="owner")
    r = client.post(reverse("login"), {"username": "owner", "password": "wrong"})
    assert r.status_code == 200 and r.context["form"].errors


def test_logout_is_post_only(logged_in):
    assert logged_in.get(reverse("logout")).status_code == 405


def test_dashboard_and_settings_render(logged_in):
    assert logged_in.get(reverse("dashboard")).status_code == 200
    assert logged_in.get(reverse("accounts:settings")).status_code == 200


def test_theme_is_remembered(logged_in, user):
    r = logged_in.post(reverse("accounts:set_theme"), {"theme": "dark"})
    assert r.status_code == 204
    user.refresh_from_db()
    assert user.theme == "dark"
    assert 'data-theme="dark"' in logged_in.get(reverse("dashboard")).content.decode()


def test_invalid_theme_ignored(logged_in, user):
    logged_in.post(reverse("accounts:set_theme"), {"theme": "neon"})
    user.refresh_from_db()
    assert user.theme == "system"


def test_language_switch_is_remembered(logged_in, user):
    logged_in.post(reverse("set_language"), {"language": "az", "next": "/"})
    user.refresh_from_db()
    assert user.language == "az"


def test_language_switch_works_signed_out(client):
    r = client.post(reverse("set_language"), {"language": "az", "next": "/login/"})
    assert r.status_code == 302


def test_settings_saves_preferences(logged_in, user):
    r = logged_in.post(reverse("accounts:settings"), {"language": "az", "theme": "light"})
    assert r.status_code == 302
    user.refresh_from_db()
    assert (user.language, user.theme) == ("az", "light")


def test_password_change_keeps_session(logged_in, user):
    r = logged_in.post(
        reverse("accounts:settings"),
        {"change_password": "1", "old_password": "pass12345!x", "new_password1": "Another-pass-9876", "new_password2": "Another-pass-9876"},
    )
    assert r.status_code == 302
    assert logged_in.get(reverse("dashboard")).status_code == 200
    user.refresh_from_db()
    assert user.check_password("Another-pass-9876")


def test_user_model_defaults(user):
    assert user.language == "en" and user.theme == "system" and not user.avatar
    assert user.initials == "TO"
