from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class Route(models.Model):
    """A trip path from one place to another, e.g. Lagos to Abuja."""

    origin = models.CharField(max_length=100)
    destination = models.CharField(max_length=100)
    duration_estimate = models.CharField(
        max_length=50, blank=True, help_text="e.g. 8 hours or 750 km"
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["origin", "destination"]
        constraints = [
            models.UniqueConstraint(
                fields=["origin", "destination"],
                name="unique_route_origin_destination",
            )
        ]

    def clean(self):
        """Friendly checks that run in forms and in the admin."""
        if not (self.origin and self.destination):
            return
        origin = self.origin.strip()
        destination = self.destination.strip()
        if origin.lower() == destination.lower():
            raise ValidationError("Origin and destination cannot be the same.")
        duplicate = (
            Route.objects.filter(origin__iexact=origin, destination__iexact=destination)
            .exclude(pk=self.pk)
            .exists()
        )
        if duplicate:
            raise ValidationError("This route already exists.")

    def save(self, *args, **kwargs):
        self.origin = self.origin.strip()
        self.destination = self.destination.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.origin} to {self.destination}"


class Bus(models.Model):
    """A vehicle. Its total_seats decides how many seats a schedule can sell."""

    class BusType(models.TextChoices):
        STANDARD = "STANDARD", "Standard"
        LUXURY = "LUXURY", "Luxury"
        SLEEPER = "SLEEPER", "Sleeper"

    name_or_plate = models.CharField(max_length=100, unique=True)
    bus_type = models.CharField(
        max_length=20, choices=BusType.choices, default=BusType.STANDARD
    )
    total_seats = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name_or_plate"]
        verbose_name_plural = "buses"

    def __str__(self):
        return f"{self.name_or_plate} ({self.get_bus_type_display()}, {self.total_seats} seats)"


class Schedule(models.Model):
    """One bus on one route, on a given date and time, for a given fare."""

    class Status(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled"
        CANCELLED = "CANCELLED", "Cancelled"

    route = models.ForeignKey(Route, on_delete=models.PROTECT, related_name="schedules")
    bus = models.ForeignKey(Bus, on_delete=models.PROTECT, related_name="schedules")
    departure_date = models.DateField()
    departure_time = models.TimeField()
    fare = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.SCHEDULED
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["departure_date", "departure_time"]
        constraints = [
            # One bus cannot be on two trips at the same date and time
            models.UniqueConstraint(
                fields=["bus", "departure_date", "departure_time"],
                name="unique_bus_departure",
            )
        ]

    @property
    def departure_datetime(self):
        """Date and time joined together as one timezone-aware value."""
        return timezone.make_aware(
            datetime.combine(self.departure_date, self.departure_time)
        )

    @property
    def booked_seats(self):
        """Seats taken by CONFIRMED bookings.

        The Booking model (Member 3) is not written yet, so 'bookings' does
        not exist yet. getattr() keeps this safe until it is added.
        """
        bookings = getattr(self, "bookings", None)
        if bookings is None:
            return 0
        total = bookings.filter(status="CONFIRMED").aggregate(
            total=Sum("seats_booked")
        )["total"]
        return total or 0

    @property
    def seats_left(self):
        return max(self.bus.total_seats - self.booked_seats, 0)

    @property
    def has_departed(self):
        return self.departure_datetime <= timezone.now()

    @property
    def is_bookable(self):
        """True only when passengers are allowed to book this schedule."""
        return (
            self.status == self.Status.SCHEDULED
            and self.route.is_active
            and self.bus.is_active
            and not self.has_departed
            and self.seats_left > 0
        )

    def clean(self):
        """Extra checks used by forms and the admin (only for new schedules)."""
        if not self._state.adding:
            return
        if self.departure_date and self.departure_time:
            if self.departure_datetime <= timezone.now():
                raise ValidationError("The departure time must be in the future.")
        if self.route_id and not self.route.is_active:
            raise ValidationError("You cannot schedule an inactive route.")
        if self.bus_id and not self.bus.is_active:
            raise ValidationError("You cannot schedule an inactive bus.")

    def __str__(self):
        return f"{self.route} on {self.departure_date} at {self.departure_time:%H:%M}"