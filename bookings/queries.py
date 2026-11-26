"""Read-only helpers for showing a passenger's bookings (dashboard and Manage Booking)."""

from decimal import Decimal

from django.utils import timezone

from transport.models import Schedule

from .models import Booking


def _label(booking, now):
    """Attach a display status to a booking: upcoming, completed or cancelled."""
    if booking.status == Booking.Status.CANCELLED:
        return "cancelled", "Cancelled"
    if booking.schedule.status == Schedule.Status.CANCELLED:
        return "cancelled", "Trip cancelled"
    if booking.schedule.departure_datetime <= now:
        return "completed", "Completed"
    return "upcoming", "Upcoming"


def with_status(booking):
    """Set status_key and status_label on a single booking (used by the ticket page)."""
    booking.status_key, booking.status_label = _label(booking, timezone.now())
    return booking


def bookings_for(user):
    """Return (upcoming, past) lists of the user's bookings, each with status_key and status_label set."""
    now = timezone.now()
    qs = Booking.objects.filter(user=user).select_related("schedule__route", "schedule__bus")

    upcoming, past = [], []
    for booking in qs:
        booking.status_key, booking.status_label = _label(booking, now)
        (upcoming if booking.status_key == "upcoming" else past).append(booking)

    upcoming.sort(key=lambda b: b.schedule.departure_datetime)
    past.sort(key=lambda b: b.schedule.departure_datetime, reverse=True)
    return upcoming, past


def booking_summary(user):
    """Numbers for the dashboard, all taken from the user's real bookings."""
    upcoming, past = bookings_for(user)
    completed = [b for b in past if b.status_key == "completed"]
    paid = upcoming + completed
    return {
        "upcoming": upcoming,
        "past": past,
        "recent": sorted(upcoming + past, key=lambda b: b.created_at, reverse=True)[:5],
        "next_trip": upcoming[0] if upcoming else None,
        "upcoming_count": len(upcoming),
        "completed_count": len(completed),
        "total_count": len(upcoming) + len(past),
        "total_spent": sum((b.total_amount for b in paid), Decimal("0")),
    }