
from django.contrib import messages
from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from bookings.models import BookedSeat, Booking
from .models import Bus, PassengerNotification, Schedule
from .permissions import admin_required


@admin_required
@require_http_methods(["GET", "POST"])
def replace_bus(request, pk):
    schedule = get_object_or_404(
        Schedule.objects.select_related("route", "bus"),
        pk=pk,
    )

    if request.method == "POST":
        replacement_bus_id = request.POST.get("replacement_bus")

        with transaction.atomic():
            schedule = get_object_or_404(
                Schedule.objects.select_for_update().select_related(
                    "route", "bus"
                ),
                pk=pk,
            )

            replacement_bus = get_object_or_404(
                Bus.objects.select_for_update(),
                pk=replacement_bus_id,
                is_active=True,
            )

            if schedule.status != Schedule.Status.SCHEDULED:
                messages.error(request, "Only scheduled trips can have their bus replaced.")
                return redirect("transport:schedule_list")

            if schedule.has_departed:
                messages.error(request, "A departed trip cannot have its bus replaced.")
                return redirect("transport:schedule_list")

            if replacement_bus.pk == schedule.bus_id:
                messages.error(request, "This is already the assigned bus.")
                return redirect("transport:schedule_list")

            confirmed_bookings = Booking.objects.filter(
                schedule=schedule,
                status=Booking.Status.CONFIRMED,
            )

            passenger_count = sum(
                booking.seats_booked for booking in confirmed_bookings
            )

            highest_booked_seat = (
                BookedSeat.objects.filter(
                    schedule=schedule,
                    booking__status=Booking.Status.CONFIRMED,
                ).aggregate(max_seat=Max("seat_number"))["max_seat"] or 0
            )

            if replacement_bus.total_seats < passenger_count:
                messages.error(
                    request,
                    "The replacement bus does not have enough seats for all passengers.",
                )
                return redirect("transport:schedule_list")

            if replacement_bus.total_seats < highest_booked_seat:
                messages.error(
                    request,
                    "The replacement bus cannot accommodate the existing seat numbers.",
                )
                return redirect("transport:schedule_list")

            old_bus_name = schedule.bus.name_or_plate
            new_bus_name = replacement_bus.name_or_plate

            schedule.bus = replacement_bus

            try:
                schedule.full_clean()
            except Exception as error:
                messages.error(
                    request,
                    f"The replacement bus cannot be assigned: {error}",
                )
                return redirect("transport:schedule_list")

            schedule.save(update_fields=["bus"])

            message = (
                f"The bus for your {schedule.route.origin} to "
                f"{schedule.route.destination} trip on "
                f"{schedule.departure_date} at {schedule.departure_time} "
                f"has been changed from {old_bus_name} to {new_bus_name}. "
                "Your booking remains valid."
            )

            passenger_ids = confirmed_bookings.values_list(
                "user_id", flat=True
            ).distinct()

            PassengerNotification.objects.bulk_create([
                PassengerNotification(
                    user_id=user_id,
                    schedule=schedule,
                    title="Your trip's bus has been changed",
                    message=message,
                )
                for user_id in passenger_ids
            ])

        messages.success(
            request,
            f"Bus successfully changed from {old_bus_name} to {new_bus_name}. "
            "Affected passengers have been notified in the system.",
        )
        return redirect("transport:schedule_list")

    buses = Bus.objects.filter(is_active=True).exclude(pk=schedule.bus_id)

    return render(
        request,
        "transport/replace_bus.html",
        {
            "schedule": schedule,
            "buses": buses,
        },
    )
