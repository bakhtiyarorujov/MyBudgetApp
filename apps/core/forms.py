class A11yFormMixin:
    """After validation, mark invalid widgets with aria-invalid and point them at their error message
    (the id matches templates/components/form_field.html)."""

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            if name in self.fields:
                w = self.fields[name].widget
                w.attrs["aria-invalid"] = "true"
                w.attrs["aria-describedby"] = f"{self[name].id_for_label}-error"
