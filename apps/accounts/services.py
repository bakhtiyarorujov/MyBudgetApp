from django.utils import translation

from .models import User


def save_preferences(user: User, *, language: str | None = None, theme: str | None = None) -> None:
    fields = []
    if language in dict(User._meta.get_field("language").choices):
        user.language = language
        fields.append("language")
    if theme in User.Theme.values:
        user.theme = theme
        fields.append("theme")
    if fields:
        user.save(update_fields=fields)


def activate_user_language(user: User) -> str:
    translation.activate(user.language)
    return user.language
