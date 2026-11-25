import uuid

from django.conf import settings
from django.db import models

from transport.models import Schedule


def generate_booking_reference():
    return f"SWI-{uuid.uuid4().hex.upper()}"


class Booking(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "CONFIRMED", "Confirmed"

    booking_reference = models.CharField(
        max_length=36, unique=True, default=generate_booking_reference
    )
    schedule = models.ForeignKey(
        Schedule, on_delete=models.PROTECT, related_name="bookings"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
    )
    passenger_name = models.CharField(max_length=150)
    passenger_email = models.EmailField()
    seats_booked = models.PositiveIntegerField()
    fare_per_seat = models.DecimalField(max_digits=10, decimal_places=2)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.CONFIRMED
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def seat_numbers(self):
        return list(
            self.seats.order_by("seat_number").values_list("seat_number", flat=True)
        )

    def __str__(self):
        return self.booking_reference


class BookingSeat(models.Model):
    booking = models.ForeignKey(
        Booking, on_delete=models.CASCADE, related_name="seats"
    )
    schedule = models.ForeignKey(
        Schedule, on_delete=models.PROTECT, related_name="reserved_seats"
    )
    seat_number = models.PositiveIntegerField()

    class Meta:
        ordering = ["seat_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["schedule", "seat_number"],
                name="unique_schedule_reserved_seat",
            )
        ]

    def __str__(self):
        return f"{self.schedule_id} - seat {self.seat_number}"
