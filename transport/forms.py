from django import forms

from .models import Route

INPUT_CLASS = (
    "w-full rounded-lg border border-dark-cocoa/40 bg-white px-3 py-2 text-sm "
    "focus:border-dark-cocoa focus:outline-none focus:ring-2 focus:ring-solar-yellow"
)


class RouteForm(forms.ModelForm):
    class Meta:
        model = Route
        fields = ["origin", "destination", "duration_estimate", "description", "is_active"]
        widgets = {
            "origin": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "Departure city"}),
            "destination": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "Destination city"}),
            "duration_estimate": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. 8 hours or 750 km"}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3}),
            "is_active": forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded border border-dark-cocoa"}),
        }