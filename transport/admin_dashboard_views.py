
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import EmailOTP
from accounts.otp import issue_otp
from bookings.models import BookedSeat, Booking
from bookings.views import _build_bus_rows
from .forms import SupportAdminForm
from .models import Bus, Route, Schedule
from .models import Bus, PassengerNotification, Route, Schedule
from .permissions import admin_required


@admin_required
def support_admin_create(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden()

    form = SupportAdminForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        issue_otp(user, EmailOTP.Purpose.VERIFY)
        messages.success(
            request,
            f"Support admin created. A verification code was sent to {user.email}.",
        )
        return redirect("transport:user_list")

    return render(request, "transport/support_admin_form.html", {"form": form})


@admin_required
def admin_overview(request):
    today = timezone.localdate()
    confirmed_bookings = Booking.objects.filter(
        status=Booking.Status.CONFIRMED
    )

    total_revenue = (
        confirmed_bookings.aggregate(total=Sum("total_amount"))["total"]
        or Decimal("0.00")
    )
    today_revenue = (
        confirmed_bookings.filter(created_at__date=today).aggregate(
            total=Sum("total_amount")
        )["total"]
        or Decimal("0.00")
    )
    total_tickets = (
        confirmed_bookings.aggregate(total=Sum("seats_booked"))["total"] or 0
    )
    today_tickets = (
        confirmed_bookings.filter(created_at__date=today).aggregate(
            total=Sum("seats_booked")
        )["total"]
        or 0
    )

    upcoming = (
        Schedule.objects.select_related("route", "bus")
        .filter(
            departure_date__gte=today,
            status=Schedule.Status.SCHEDULED,
        )
        .order_by("departure_date", "departure_time")[:8]
    )

    upcoming_rows = []

    for schedule in upcoming:
        capacity = schedule.bus.total_seats or 1
        booked = schedule.booked_seats
        fill_percent = min(int((booked / capacity) * 100), 100)

        upcoming_rows.append({
            "schedule": schedule,
            "booked": booked,
            "capacity": schedule.bus.total_seats,
            "fill_percent": fill_percent,
            "nearly_full": fill_percent >= 80,
        })

    recent_bookings = (
        Booking.objects.select_related(
            "user", "schedule__route", "schedule__bus"
        )
        .order_by("-created_at")[:6]
    )

    context = {
        "total_revenue": total_revenue,
        "today_revenue": today_revenue,
        "total_tickets": total_tickets,
        "today_tickets": today_tickets,
        "active_routes": Route.objects.filter(is_active=True).count(),
        "active_buses": Bus.objects.filter(is_active=True).count(),
        "total_passengers": User.objects.filter(
            is_staff=False,
            is_superuser=False,
        ).count(),
        "upcoming_rows": upcoming_rows,
        "recent_bookings": recent_bookings,
    }

    return render(request, "transport/admin_overview.html", context)


@admin_required
def booking_list(request):
    bookings = Booking.objects.select_related(
        "user",
        "user__profile",
        "schedule__route",
        "schedule__bus",
    ).order_by("-created_at")

    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    date = request.GET.get("date", "").strip()

    if query:
        bookings = bookings.filter(
            Q(reference__icontains=query)
            | Q(user__email__icontains=query)
            | Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(schedule__route__origin__icontains=query)
            | Q(schedule__route__destination__icontains=query)
        )

    if status in Booking.Status.values:
        bookings = bookings.filter(status=status)

    if date:
        bookings = bookings.filter(schedule__departure_date=date)

    today = timezone.localdate()

    for booking in bookings:
        booking.reschedule_options = []

        if (
            booking.status == Booking.Status.CONFIRMED
            and booking.schedule.status == Schedule.Status.SCHEDULED
            and not booking.schedule.has_departed
        ):
            possible_schedules = (
                Schedule.objects.select_related("route", "bus")
                .filter(
                    route_id=booking.schedule.route_id,
                    status=Schedule.Status.SCHEDULED,
                    departure_date__gte=today,
                )
                .exclude(pk=booking.schedule_id)
                .order_by("departure_date", "departure_time")
            )

            booking.reschedule_options = [
                schedule
                for schedule in possible_schedules
                if (
                    not schedule.has_departed
                    and schedule.seats_left >= booking.seats_booked
                )
            ]

    context = {
        "bookings": bookings,
        "query": query,
        "status": status,
        "date": date,
    }

    return render(request, "transport/booking_list.html", context)


@admin_required
@require_POST
def booking_cancel_admin(request, pk):
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update().select_related(
                "user", "schedule"
            ),
            pk=pk,
        )

        if booking.status == Booking.Status.CANCELLED:
            messages.error(
                request,
                f"Booking {booking.reference} is already cancelled.",
            )
            return redirect("transport:booking_list")

        booking.status = Booking.Status.CANCELLED
        booking.save(update_fields=["status"])

        BookedSeat.objects.filter(booking=booking).delete()

        PassengerNotification.objects.create(
            user=booking.user,
            schedule=booking.schedule,
            title="Booking Cancelled",
            message=(
                f"Your booking {booking.reference} has been cancelled "
                "by the transport operator. Please contact the operator "
                "for further information."
            ),
        )

    messages.success(
        request,
        f"Booking {booking.reference} cancelled and seats released.",
    )

    return redirect("transport:booking_list")


@admin_required
def schedule_manifest(request, pk):
    schedule = get_object_or_404(
        Schedule.objects.select_related("route", "bus"),
        pk=pk,
    )

    seat_items = (
        BookedSeat.objects.filter(
            schedule=schedule,
            booking__status=Booking.Status.CONFIRMED,
        )
        .select_related("booking__user", "booking__user__profile")
        .order_by("seat_number")
    )

    seat_lookup = {}
    checked_in_count = 0

    for item in seat_items:
        user = item.booking.user
        profile = getattr(user, "profile", None)

        if item.checked_in:
            checked_in_count += 1

        seat_lookup[item.seat_number] = {
            "seat_number": item.seat_number,
            "passenger_name": user.get_full_name() or user.username,
            "email": user.email or "-",
            "phone": (
                profile.phone if profile and profile.phone else "-"
            ),
            "reference": item.booking.reference,
            "checked_in": item.checked_in,
        }

    total_seats = schedule.bus.total_seats or 0
    manifest_rows = []

    for number in range(1, total_seats + 1):
        if number in seat_lookup:
            manifest_rows.append({
                "occupied": True,
                **seat_lookup[number],
            })
        else:
            manifest_rows.append({
                "occupied": False,
                "seat_number": number,
                "passenger_name": "Available",
                "email": "-",
                "phone": "-",
                "reference": "-",
                "checked_in": False,
            })

    booked_set = set(seat_lookup.keys())
    bus_rows = _build_bus_rows(total_seats, booked_set)

    context = {
        "schedule": schedule,
        "manifest_rows": manifest_rows,
        "bus_rows": bus_rows,
        "seat_lookup": seat_lookup,
        "booked_count": len(booked_set),
        "checked_in_count": checked_in_count,
    }

    return render(
        request,
        "transport/schedule_manifest.html",
        context,
    )


@admin_required
@require_POST
def schedule_checkin_toggle(request, pk, seat_number):
    schedule = get_object_or_404(Schedule, pk=pk)

    with transaction.atomic():
        seat_item = get_object_or_404(
            BookedSeat.objects.select_for_update(),
            schedule=schedule,
            seat_number=seat_number,
            booking__status=Booking.Status.CONFIRMED,
        )

        checked_in = not seat_item.checked_in
        seat_item.checked_in = checked_in
        seat_item.checked_in_at = (
            timezone.now() if checked_in else None
        )

        seat_item.save(update_fields=[
            "checked_in",
            "checked_in_at",
        ])

    checked_in_count = BookedSeat.objects.filter(
        schedule=schedule,
        booking__status=Booking.Status.CONFIRMED,
        checked_in=True,
    ).count()

    return JsonResponse({
        "seat_number": seat_item.seat_number,
        "checked_in": seat_item.checked_in,
        "checked_in_count": checked_in_count,
    })


@admin_required
@require_POST
def reschedule_booking(request, pk):
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update().select_related(
                "user",
                "schedule__route",
            ),
            pk=pk,
        )

        new_schedule_id = request.POST.get("new_schedule")

        if not new_schedule_id:
            messages.error(request, "Please select a new trip.")
            return redirect("transport:booking_list")

        new_schedule = get_object_or_404(
            Schedule.objects.select_for_update().select_related(
                "route",
                "bus",
            ),
            pk=new_schedule_id,
        )

        old_schedule = booking.schedule

        if booking.status != Booking.Status.CONFIRMED:
            messages.error(
                request,
                "Only confirmed bookings can be rescheduled.",
            )
            return redirect("transport:booking_list")

        if old_schedule.has_departed:
            messages.error(
                request,
                "This trip has already departed.",
            )
            return redirect("transport:booking_list")

        if new_schedule.status != Schedule.Status.SCHEDULED:
            messages.error(
                request,
                "The selected trip is not available.",
            )
            return redirect("transport:booking_list")

        if new_schedule.has_departed:
            messages.error(
                request,
                "You cannot move a booking to a departed trip.",
            )
            return redirect("transport:booking_list")

        if new_schedule.route_id != old_schedule.route_id:
            messages.error(
                request,
                "Select a trip on the same route.",
            )
            return redirect("transport:booking_list")

        if new_schedule.pk == old_schedule.pk:
            messages.error(
                request,
                "Select a different trip.",
            )
            return redirect("transport:booking_list")

        existing_seats = list(
            BookedSeat.objects.filter(
                booking=booking,
                schedule=old_schedule,
            ).order_by("seat_number")
        )

        if len(existing_seats) != booking.seats_booked:
            messages.error(
                request,
                "The existing seat records are incomplete. "
                "Rescheduling cannot continue.",
            )
            return redirect("transport:booking_list")

        if new_schedule.seats_left < booking.seats_booked:
            messages.error(
                request,
                "The selected trip does not have enough seats.",
            )
            return redirect("transport:booking_list")

        occupied_seats = set(
            BookedSeat.objects.filter(
                schedule=new_schedule,
            ).values_list("seat_number", flat=True)
        )

        available_seats = [
            seat
            for seat in range(
                1,
                new_schedule.bus.total_seats + 1,
            )
            if seat not in occupied_seats
        ]

        if len(available_seats) < booking.seats_booked:
            messages.error(
                request,
                "There are not enough available seats.",
            )
            return redirect("transport:booking_list")

        assigned_seats = available_seats[:booking.seats_booked]

        old_schedule_details = (
            f"{old_schedule.departure_date} at "
            f"{old_schedule.departure_time}"
        )

        BookedSeat.objects.filter(booking=booking).delete()

        booking.schedule = new_schedule
        booking.seat_numbers = ", ".join(
            str(seat) for seat in assigned_seats
        )

        # Keep the original amount paid/recorded.
        # Any fare difference must be handled manually.
        booking.save(update_fields=[
            "schedule",
            "seat_numbers",
        ])

        BookedSeat.objects.bulk_create([
            BookedSeat(
                booking=booking,
                schedule=new_schedule,
                seat_number=seat,
            )
            for seat in assigned_seats
        ])

        PassengerNotification.objects.create(
            user=booking.user,
            schedule=new_schedule,
            title="Booking Rescheduled",
            message=(
                f"Your booking {booking.reference} has been rescheduled. "
                f"Your previous departure was {old_schedule_details}. "
                f"Your new departure is {new_schedule.departure_date} "
                f"at {new_schedule.departure_time}. "
                f"Your new seat number(s): {booking.seat_numbers}. "
                "Your original booking amount has been retained. "
                "Contact the operator about any fare difference."
            ),
        )

    messages.success(
        request,
        f"Booking {booking.reference} was successfully rescheduled.",
    )

    return redirect("transport:booking_list")
