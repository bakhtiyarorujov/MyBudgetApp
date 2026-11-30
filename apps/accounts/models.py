from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    class Theme(models.TextChoices):
        LIGHT = "light", _("Light")
        DARK = "dark", _("Dark")
        SYSTEM = "system", _("System")

    language = models.CharField(max_length=2, choices=[("en", "English"), ("az", "Azərbaycan")], default="en")
    theme = models.CharField(max_length=6, choices=Theme.choices, default=Theme.SYSTEM)
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    default_term = models.PositiveSmallIntegerField(
        _("Default loan term (months)"), default=12, validators=[MinValueValidator(1), MaxValueValidator(60)])

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def initials(self):
        from apps.core.templatetags.money import initials

        return initials(self.display_name)
