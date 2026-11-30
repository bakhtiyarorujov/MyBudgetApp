from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _


class Customer(models.Model):
    first_name = models.CharField(_("First name"), max_length=100)
    last_name = models.CharField(_("Last name"), max_length=100)
    fin = models.CharField(_("FIN"), max_length=7, blank=True, help_text=_("Azerbaijani ID (FIN), optional"))
    phone = models.CharField(_("Phone"), max_length=20, blank=True)
    city = models.CharField(_("City"), max_length=100, blank=True)
    notes = models.TextField(_("Internal borrower notes"), blank=True)
    is_archived = models.BooleanField(_("Archived"), default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["fin"], condition=~Q(fin=""), name="customer_fin_unique_when_set",
                violation_error_message=_("A customer with this FIN already exists."),
            )
        ]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def get_absolute_url(self):
        return reverse("customers:detail", args=[self.pk])
