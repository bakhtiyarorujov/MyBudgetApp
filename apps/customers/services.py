from django.db import transaction

from .models import Customer


@transaction.atomic
def archive_customer(customer: Customer, archived: bool = True) -> Customer:
    customer.is_archived = archived
    customer.save(update_fields=["is_archived", "updated_at"])
    return customer
