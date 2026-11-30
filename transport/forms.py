from datetime import datetime

from django import forms
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from accounts.forms import RegisterForm

from .models import Bus, Route, Schedule

INPUT_CLASS = (
    "w-full rounded-lg border border-dark-cocoa/40 bg-white px-3 py-2 text-sm "
    "focus:border-dark-cocoa focus:outline-none focus:ring-2 focus:ring-solar-yellow "
    "disabled:cursor-not-allowed disabled:opacity-60"
)

NIGERIAN_STATES = [
    ("Abia", "Abia"),
    ("Adamawa", "Adamawa"),
    ("Akwa Ibom", "Akwa Ibom"),
    ("Anambra", "Anambra"),
    ("Bauchi", "Bauchi"),
    ("Bayelsa", "Bayelsa"),
    ("Benue", "Benue"),
    ("Borno", "Borno"),
    ("Cross River", "Cross River"),
    ("Delta", "Delta"),
    ("Ebonyi", "Ebonyi"),
    ("Edo", "Edo"),
    ("Ekiti", "Ekiti"),
    ("Enugu", "Enugu"),
    ("Gombe", "Gombe"),
    ("Imo", "Imo"),
    ("Jigawa", "Jigawa"),
    ("Kaduna", "Kaduna"),
    ("Kano", "Kano"),
    ("Katsina", "Katsina"),
    ("Kebbi", "Kebbi"),
    ("Kogi", "Kogi"),
    ("Kwara", "Kwara"),
    ("Lagos", "Lagos"),
    ("Nasarawa", "Nasarawa"),
    ("Niger", "Niger"),
    ("Ogun", "Ogun"),
    ("Ondo", "Ondo"),
    ("Osun", "Osun"),
    ("Oyo", "Oyo"),
    ("Plateau", "Plateau"),
    ("Rivers", "Rivers"),
    ("Sokoto", "Sokoto"),
    ("Taraba", "Taraba"),
    ("Yobe", "Yobe"),
    ("Zamfara", "Zamfara"),
    ("FCT", "Federal Capital Territory"),
]


class SupportAdminForm(RegisterForm):
    def save(self):
        user = super().save()
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        return user


class RouteForm(forms.ModelForm):
    origin = forms.ChoiceField(
        choices=[("", "Select departure state")] + NIGERIAN_STATES,
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )
    destination = forms.ChoiceField(
        choices=[("", "Select destination state")] + NIGERIAN_STATES,
        widget=forms.Select(attrs={"class": INPUT_CLASS}),
    )

    class Meta:
        model = Route
        fields = [
            "origin",
            "destination",
            "duration_estimate",
            "description",
            "is_active",
        ]
        widgets = {
            "duration_estimate": forms.TextInput(
                attrs={
                    "class": INPUT_CLASS,
                    "placeholder": "e.g. 8 hours or 750 km",
                }
            ),
            "description": forms.Textarea(
                attrs={"class": INPUT_CLASS, "rows": 3}
            ),
            "is_active": forms.CheckboxInput(
                attrs={
                    "class": "h-4 w-4 rounded border border-dark-cocoa"
                }
            ),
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
            "name_or_plate": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. LSR-392JK"}),
            "bus_type": forms.Select(attrs={"class": INPUT_CLASS}),
            "total_seats": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1, "max": 100, "placeholder": "e.g. 40 (maximum 100)"}),
            "is_active": forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded border border-dark-cocoa"}),
        }

    def clean_name_or_plate(self):
        value = self.cleaned_data["name_or_plate"].strip()
        duplicate = Bus.objects.filter(name_or_plate__iexact=value).exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise forms.ValidationError("A bus with this name or plate number already exists.")
        return value


class ScheduleForm(forms.ModelForm):
    LOCKED_FIELDS = ("route", "bus", "departure_date", "departure_time")

    class Meta:
        model = Schedule
        fields = ["route", "bus", "departure_date", "departure_time", "fare"]
        labels = {
            "departure_date": "Departure date",
            "departure_time": "Departure time",
            "fare": "Fare (base price)",
        }
        widgets = {
            "route": forms.Select(attrs={"class": INPUT_CLASS}),
            "bus": forms.Select(attrs={"class": INPUT_CLASS}),
            "departure_date": forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date"}, format="%Y-%m-%d"),
            "departure_time": forms.TimeInput(attrs={"class": INPUT_CLASS, "type": "time"}, format="%H:%M"),
            "fare": forms.NumberInput(attrs={"class": INPUT_CLASS, "min": "0.01", "step": "0.01", "placeholder": "e.g. 25000"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        editing = self.instance.pk is not None
        route_filter = Q(is_active=True)
        bus_filter = Q(is_active=True)
        if editing:
            route_filter |= Q(pk=self.instance.route_id)
            bus_filter |= Q(pk=self.instance.bus_id)
        self.fields["route"].queryset = Route.objects.filter(route_filter).order_by(
            Lower("origin"), Lower("destination")
        )
        self.fields["bus"].queryset = Bus.objects.filter(bus_filter).order_by(Lower("name_or_plate"))
        self.fields["route"].empty_label = "Select a route"
        self.fields["bus"].empty_label = "Select a bus"
        if not editing:
            self.fields["departure_date"].widget.attrs["min"] = timezone.localdate().isoformat()
        self.locked = editing and self.instance.booked_seats > 0
        if self.locked:
            for name in self.LOCKED_FIELDS:
                self.fields[name].disabled = True

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk and not self.locked:
            date = cleaned.get("departure_date")
            time_value = cleaned.get("departure_time")
            if date and time_value:
                moment = timezone.make_aware(datetime.combine(date, time_value))
                if moment <= timezone.now():
                    raise forms.ValidationError("The departure time must be in the future.")
        return cleaned