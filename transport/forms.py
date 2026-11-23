from django import forms

from .models import Bus, Route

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


class BusForm(forms.ModelForm):
    class Meta:
        model = Bus
        fields = ["name_or_plate", "bus_type", "total_seats", "is_active"]
        labels = {
            "name_or_plate": "Name or plate number",
            "bus_type": "Bus type",
            "total_seats": "Total seats",
            "is_active": "Active",
        }
        widgets = {
            "name_or_plate": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. LAG-123-XY"}),
            "bus_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "total_seats": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "placeholder": "e.g. 40"}),
            "is_active": forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded border border-dark-cocoa"}),
        }

    def clean_name_or_plate(self):
        value = self.cleaned_data["name_or_plate"].strip()
        duplicate = Bus.objects.filter(name_or_plate__iexact=value).exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise forms.ValidationError("A bus with this name or plate number already exists.")
        return value