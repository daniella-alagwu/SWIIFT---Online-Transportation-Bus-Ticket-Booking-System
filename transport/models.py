from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import IntegerField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone


MAX_BUS_SEATS = 100


class Route(models.Model):
    origin = models.CharField(max_length=100)
    destination = models.CharField(max_length=100)
    duration_estimate = models.CharField(
        max_length=50,
        blank=True,
        help_text="e.g. 8 hours or 750 km",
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
        if not (self.origin and self.destination):
            return
        origin = self.origin.strip()
        destination = self.destination.strip()
        if origin.lower() == destination.lower():
            raise ValidationError("Origin and destination cannot be the same.")
        duplicate = (
            Route.objects.filter(
                origin__iexact=origin,
                destination__iexact=destination,
            )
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
    class BusType(models.TextChoices):
        STANDARD = "STANDARD", "Standard"
        LUXURY = "LUXURY", "Luxury"
        SLEEPER = "SLEEPER", "Sleeper"

    name_or_plate = models.CharField(max_length=100, unique=True)
    bus_type = models.CharField(
        max_length=20,
        choices=BusType.choices,
        default=BusType.STANDARD,
    )
    total_seats = models.PositiveIntegerField(
        validators=[
            MinValueValidator(1),
            MaxValueValidator(
                MAX_BUS_SEATS,
                message=f"A bus cannot have more than {MAX_BUS_SEATS} seats.",
            ),
        ]
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name_or_plate"]
        verbose_name_plural = "buses"

    def __str__(self):
        return (
            f"{self.name_or_plate} ({self.get_bus_type_display()}, "
            f"{self.total_seats} seats)"
        )


class Schedule(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled"
        CANCELLED = "CANCELLED", "Cancelled"

    route = models.ForeignKey(
        "transport.Route",
        on_delete=models.PROTECT,
        related_name="schedules",
    )
    bus = models.ForeignKey(
        "transport.Bus",
        on_delete=models.PROTECT,
        related_name="schedules",
    )
    departure_date = models.DateField()
    departure_time = models.TimeField()
    fare = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SCHEDULED,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["departure_date", "departure_time"]
        constraints = [
            models.UniqueConstraint(
                fields=["bus", "departure_date", "departure_time"],
                name="unique_bus_departure",
            )
        ]

    @property
    def departure_datetime(self):
        return timezone.make_aware(
            datetime.combine(self.departure_date, self.departure_time)
        )

    @property
    def booked_seats(self):
        if "booked_seat_count" in self.__dict__:
            return self.booked_seat_count or 0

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
        return (
            self.status == self.Status.SCHEDULED
            and self.route.is_active
            and self.bus.is_active
            and not self.has_departed
            and self.seats_left > 0
        )

    def clean(self):
        slot_is_filled = (
            self.bus_id and self.departure_date and self.departure_time
        )

        if slot_is_filled and self.status != self.Status.CANCELLED:
            clash = (
                Schedule.objects.filter(
                    bus_id=self.bus_id,
                    departure_date=self.departure_date,
                    departure_time=self.departure_time,
                )
                .exclude(status=self.Status.CANCELLED)
                .exclude(pk=self.pk)
            )

            if clash.exists():
                raise ValidationError(
                    "This bus already has a schedule at that date and time."
                )

        if not self._state.adding:
            return

        if self.departure_date and self.departure_time:
            if self.departure_datetime <= timezone.now():
                raise ValidationError(
                    "The departure time must be in the future."
                )

        if self.route_id and not self.route.is_active:
            raise ValidationError("You cannot schedule an inactive route.")

        if self.bus_id and not self.bus.is_active:
            raise ValidationError("You cannot schedule an inactive bus.")

    def __str__(self):
        return (
            f"{self.route} on {self.departure_date} "
            f"at {self.departure_time:%H:%M}"
        )


def annotate_booked_seat_count(schedules):
    return schedules.annotate(
        booked_seat_count=Coalesce(
            Sum("bookings__seats_booked", filter=Q(bookings__status="CONFIRMED")),
            Value(0),
            output_field=IntegerField(),
        )
    )
