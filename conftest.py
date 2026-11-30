import pytest

from apps.accounts.tests.factories import UserFactory


@pytest.fixture
def user(db):
    return UserFactory()


@pytest.fixture
def logged_in(client, user):
    client.force_login(user)
    return client


@pytest.fixture(scope="session", autouse=True)
def compiled_messages():
    """Compile the .po files (needs GNU gettext); Azerbaijani rendering tests skip when it is unavailable."""
    from django.core.management import call_command
    from django.core.management.base import CommandError

    try:
        call_command("compilemessages", locale=["az"], verbosity=0, ignore_patterns=[".venv"])
        return True
    except CommandError:
        return False


@pytest.fixture
def az(client, compiled_messages):
    if not compiled_messages:
        pytest.skip("GNU gettext (msgfmt) not installed")
    client.cookies["django_language"] = "az"
    return client
