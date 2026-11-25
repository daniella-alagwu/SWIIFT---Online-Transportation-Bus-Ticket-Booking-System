from django import forms
from django.utils import timezone

INPUT_CLASS = (
    "w-full rounded-lg border border-dark-cocoa/40 bg-white px-3 py-2 text-sm "
    "focus:border-dark-cocoa focus:outline-none focus:ring-2 focus:ring-solar-yellow"
)


class TripSearchForm(forms.Form):
    origin = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(
            attrs={"class": INPUT_CLASS, "placeholder": "Departure city"}
        ),
    )
    destination = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(
            attrs={"class": INPUT_CLASS, "placeholder": "Destination city"}
        ),
    )
    date = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": INPUT_CLASS,
                "type": "date",
            },
            format="%Y-%m-%d",
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date"].widget.attrs["min"] = timezone.localdate().isoformat()

    def clean(self):
        cleaned = super().clean()
        origin = cleaned.get("origin", "").strip()
        destination = cleaned.get("destination", "").strip()
        travel_date = cleaned.get("date")

        if origin and destination and origin.casefold() == destination.casefold():
            raise forms.ValidationError(
                "Departure and destination must be different locations."
            )
        if travel_date and travel_date < timezone.localdate():
            self.add_error("date", "Travel date cannot be in the past.")

        cleaned["origin"] = origin
        cleaned["destination"] = destination
        return cleaned


class BookingForm(forms.Form):
    passenger_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={"class": INPUT_CLASS, "autocomplete": "name"}
        ),
    )
    passenger_email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={"class": INPUT_CLASS, "autocomplete": "email"}
        ),
    )
    seats = forms.MultipleChoiceField(
        required=True,
        choices=(),
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Select at least one available seat."},
    )

    def __init__(self, *args, schedule, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["seats"].choices = [
            (str(seat_number), f"Seat {seat_number}")
            for seat_number in range(1, schedule.bus.total_seats + 1)
        ]
        if user and user.is_authenticated:
            if not self.is_bound:
                self.initial.setdefault("passenger_name", user.get_full_name() or user.get_username())
                self.initial.setdefault("passenger_email", user.email)

    def clean_seats(self):
        seats = self.cleaned_data["seats"]
        if len(seats) != len(set(seats)):
            raise forms.ValidationError("Each seat can only be selected once.")
        return seats


class BookingLookupForm(forms.Form):
    booking_reference = forms.CharField(
        max_length=36,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "autocomplete": "off",
                "placeholder": "e.g. SWI-...",
            }
        ),
    )
    passenger_email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={"class": INPUT_CLASS, "autocomplete": "email"}
        ),
    )

    def clean_booking_reference(self):
        return self.cleaned_data["booking_reference"].strip().upper()
