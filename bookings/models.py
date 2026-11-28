import uuid
from django.conf import settings
from django.db import models
from transport.models import Schedule


class Booking(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "CONFIRMED", "Confirmed"
        CANCELLED = "CANCELLED", "Cancelled"

    reference = models.CharField(max_length=12, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bookings",
    )
    schedule = models.ForeignKey(
        Schedule,
        on_delete=models.PROTECT,
        related_name="bookings",
    )
    seats_booked = models.PositiveIntegerField(default=1)
    seat_numbers = models.CharField(max_length=255, help_text="Comma-separated seat numbers, e.g. 4, 7")
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"SWF-{uuid.uuid4().hex[:6].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.reference} ({self.user.get_username()} — Seats {self.seat_numbers})"


class BookedSeat(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="seat_items")
    schedule = models.ForeignKey(Schedule, on_delete=models.CASCADE, related_name="booked_seat_items")
    seat_number = models.PositiveIntegerField()
    checked_in = models.BooleanField(default=False)
    checked_in_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["schedule", "seat_number"],
                name="unique_seat_per_schedule",
            )
        ]

    def __str__(self):
        status = "Checked in" if self.checked_in else "Booked"
        return f"Seat {self.seat_number} on {self.schedule} ({status})"