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
    confirmed_bookings = Booking.objects.filter(status=Booking.Status.CONFIRMED)

    total_revenue = confirmed_bookings.aggregate(total=Sum("total_amount"))["total"] or Decimal("0.00")
    today_revenue = (
        confirmed_bookings.filter(created_at__date=today).aggregate(total=Sum("total_amount"))["total"]
        or Decimal("0.00")
    )
    total_tickets = confirmed_bookings.aggregate(total=Sum("seats_booked"))["total"] or 0
    today_tickets = (
        confirmed_bookings.filter(created_at__date=today).aggregate(total=Sum("seats_booked"))["total"]
        or 0
    )

    upcoming = (
        Schedule.objects.select_related("route", "bus")
        .filter(departure_date__gte=today, status=Schedule.Status.SCHEDULED)
        .order_by("departure_date", "departure_time")[:8]
    )

    upcoming_rows = []
    for s in upcoming:
        capacity = s.bus.total_seats or 1
        booked = s.booked_seats
        fill_percent = min(int((booked / capacity) * 100), 100)
        upcoming_rows.append(
            {
                "schedule": s,
                "booked": booked,
                "capacity": s.bus.total_seats,
                "fill_percent": fill_percent,
                "nearly_full": fill_percent >= 80,
            }
        )

    recent_bookings = (
        Booking.objects.select_related("user", "schedule__route", "schedule__bus")
        .order_by("-created_at")[:6]
    )

    context = {
        "total_revenue": total_revenue,
        "today_revenue": today_revenue,
        "total_tickets": total_tickets,
        "today_tickets": today_tickets,
        "active_routes": Route.objects.filter(is_active=True).count(),
        "active_buses": Bus.objects.filter(is_active=True).count(),
        "total_passengers": User.objects.filter(is_staff=False, is_superuser=False).count(),
        "upcoming_rows": upcoming_rows,
        "recent_bookings": recent_bookings,
    }
    return render(request, "transport/admin_overview.html", context)


@admin_required
def booking_list(request):
    bookings = Booking.objects.select_related(
        "user", "user__profile", "schedule__route", "schedule__bus"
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
    booking = get_object_or_404(Booking, pk=pk)
    if booking.status == Booking.Status.CANCELLED:
        messages.error(request, f"Booking {booking.reference} is already cancelled.")
        return redirect("transport:booking_list")

    booking.status = Booking.Status.CANCELLED
    booking.save(update_fields=["status"])
    BookedSeat.objects.filter(booking=booking).delete()
    messages.success(request, f"Booking {booking.reference} cancelled and seats released.")
    return redirect("transport:booking_list")


@admin_required
def schedule_manifest(request, pk):
    schedule = get_object_or_404(Schedule.objects.select_related("route", "bus"), pk=pk)
    seat_items = (
        BookedSeat.objects.filter(schedule=schedule, booking__status=Booking.Status.CONFIRMED)
        .select_related("booking__user", "booking__user__profile")
        .order_by("seat_number")
    )

    seat_lookup = {}
    checked_in_count = 0
    for item in seat_items:
        u = item.booking.user
        profile = getattr(u, "profile", None)
        if item.checked_in:
            checked_in_count += 1
        seat_lookup[item.seat_number] = {
            "seat_number": item.seat_number,
            "passenger_name": u.get_full_name() or u.username,
            "email": u.email or "-",
            "phone": profile.phone if profile and profile.phone else "-",
            "reference": item.booking.reference,
            "checked_in": item.checked_in,
        }

    total_seats = schedule.bus.total_seats or 0
    manifest_rows = []
    for num in range(1, total_seats + 1):
        if num in seat_lookup:
            manifest_rows.append({"occupied": True, **seat_lookup[num]})
        else:
            manifest_rows.append(
                {
                    "occupied": False,
                    "seat_number": num,
                    "passenger_name": "Available",
                    "email": "-",
                    "phone": "-",
                    "reference": "-",
                    "checked_in": False,
                }
            )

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
    return render(request, "transport/schedule_manifest.html", context)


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
        seat_item.checked_in_at = timezone.now() if checked_in else None
        seat_item.save(update_fields=["checked_in", "checked_in_at"])

    checked_in_count = BookedSeat.objects.filter(
        schedule=schedule,
        booking__status=Booking.Status.CONFIRMED,
        checked_in=True,
    ).count()

    return JsonResponse(
        {
            "seat_number": seat_item.seat_number,
            "checked_in": seat_item.checked_in,
            "checked_in_count": checked_in_count,
        }
    )