
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from bookings.models import Booking
from .forms import BusForm, RouteForm, ScheduleForm
from .models import Bus, PassengerNotification, Route, Schedule
from .permissions import admin_required


@admin_required
def route_list(request):
    routes = Route.objects.annotate(schedule_count=Count("schedules")).order_by(
        Lower("origin"), Lower("destination")
    )
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if query:
        routes = routes.filter(Q(origin__icontains=query) | Q(destination__icontains=query))
    if status == "active":
        routes = routes.filter(is_active=True)
    elif status == "inactive":
        routes = routes.filter(is_active=False)
    context = {"routes": routes, "query": query, "status": status}
    return render(request, "transport/route_list.html", context)


@admin_required
def route_create(request):
    if request.method == "POST":
        form = RouteForm(request.POST)
        if form.is_valid():
            route = form.save()
            messages.success(request, f"Route {route} was added.")
            return redirect("transport:route_list")
    else:
        form = RouteForm()
    return render(request, "transport/route_form.html", {"form": form, "title": "Add route"})


@admin_required
def route_edit(request, pk):
    route = get_object_or_404(Route, pk=pk)
    if request.method == "POST":
        form = RouteForm(request.POST, instance=route)
        if form.is_valid():
            route = form.save()
            messages.success(request, f"Route {route} was updated.")
            return redirect("transport:route_list")
    else:
        form = RouteForm(instance=route)
    return render(request, "transport/route_form.html", {"form": form, "title": "Edit route"})


@admin_required
@require_POST
def route_toggle(request, pk):
    route = get_object_or_404(Route, pk=pk)
    route.is_active = not route.is_active
    route.save(update_fields=["is_active"])
    state = "activated" if route.is_active else "deactivated"
    messages.success(request, f"Route {route} was {state}.")
    return redirect("transport:route_list")


@admin_required
def bus_list(request):
    buses = Bus.objects.annotate(schedule_count=Count("schedules")).order_by(
        Lower("name_or_plate")
    )
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    bus_type = request.GET.get("type", "")
    if query:
        buses = buses.filter(name_or_plate__icontains=query)
    if status == "active":
        buses = buses.filter(is_active=True)
    elif status == "inactive":
        buses = buses.filter(is_active=False)
    if bus_type in Bus.BusType.values:
        buses = buses.filter(bus_type=bus_type)
    context = {
        "buses": buses,
        "query": query,
        "status": status,
        "bus_type": bus_type,
        "bus_types": Bus.BusType.choices,
    }
    return render(request, "transport/bus_list.html", context)


@admin_required
def bus_create(request):
    if request.method == "POST":
        form = BusForm(request.POST)
        if form.is_valid():
            bus = form.save()
            messages.success(request, f"Bus {bus.name_or_plate} was added.")
            return redirect("transport:bus_list")
    else:
        form = BusForm()
    return render(request, "transport/bus_form.html", {"form": form, "title": "Add bus"})


@admin_required
def bus_edit(request, pk):
    bus = get_object_or_404(Bus, pk=pk)
    if request.method == "POST":
        form = BusForm(request.POST, instance=bus)
        if form.is_valid():
            bus = form.save()
            messages.success(request, f"Bus {bus.name_or_plate} was updated.")
            return redirect("transport:bus_list")
    else:
        form = BusForm(instance=bus)
    return render(request, "transport/bus_form.html", {"form": form, "title": "Edit bus"})


@admin_required
@require_POST
def bus_toggle(request, pk):
    bus = get_object_or_404(Bus, pk=pk)
    bus.is_active = not bus.is_active
    bus.save(update_fields=["is_active"])
    state = "activated" if bus.is_active else "deactivated"
    messages.success(request, f"Bus {bus.name_or_plate} was {state}.")
    return redirect("transport:bus_list")


@admin_required
def schedule_list(request):
    schedules = Schedule.objects.select_related("route", "bus").order_by(
        "departure_date", "departure_time"
    )
    routes = Route.objects.order_by(Lower("origin"), Lower("destination"))
    return render(request, "transport/schedule_list.html", {"schedules": schedules, "routes": routes})


@admin_required
def schedule_create(request):
    if request.method == "POST":
        form = ScheduleForm(request.POST)
        if form.is_valid():
            schedule = form.save()
            messages.success(request, f"Schedule {schedule} was added.")
            return redirect("transport:schedule_list")
    else:
        form = ScheduleForm()
    setup_missing = not (
        Route.objects.filter(is_active=True).exists() and Bus.objects.filter(is_active=True).exists()
    )
    context = {"form": form, "title": "Add schedule", "setup_missing": setup_missing}
    return render(request, "transport/schedule_form.html", context)


@admin_required
def schedule_edit(request, pk):
    schedule = get_object_or_404(Schedule.objects.select_related("route", "bus"), pk=pk)
    if schedule.status == Schedule.Status.CANCELLED:
        messages.error(request, "This schedule was cancelled and can no longer be edited.")
        return redirect("transport:schedule_list")
    if schedule.has_departed:
        messages.error(request, "This schedule has already departed and can no longer be edited.")
        return redirect("transport:schedule_list")
    if request.method == "POST":
        form = ScheduleForm(request.POST, instance=schedule)
        if form.is_valid():
            schedule = form.save()
            messages.success(request, f"Schedule {schedule} was updated.")
            return redirect("transport:schedule_list")
    else:
        form = ScheduleForm(instance=schedule)
    context = {"form": form, "title": "Edit schedule", "setup_missing": False}
    return render(request, "transport/schedule_form.html", context)


@admin_required
@require_POST
def schedule_cancel(request, pk):
    with transaction.atomic():
        schedule = get_object_or_404(
            Schedule.objects.select_for_update().select_related("route", "bus"),
            pk=pk,
        )

        if schedule.status == Schedule.Status.CANCELLED:
            messages.error(request, "This schedule is already cancelled.")
            return redirect("transport:schedule_list")

        if schedule.has_departed:
            messages.error(
                request,
                "This schedule has already departed and cannot be cancelled.",
            )
            return redirect("transport:schedule_list")

        confirmed_bookings = Booking.objects.filter(
            schedule=schedule,
            status=Booking.Status.CONFIRMED,
        )

        passenger_ids = list(
            confirmed_bookings.values_list("user_id", flat=True).distinct()
        )

        now = timezone.now()

        # Create refund requests only for bookings without an existing request.
        confirmed_bookings.filter(
            refund_status=Booking.RefundStatus.NOT_REQUESTED
        ).update(
            refund_status=Booking.RefundStatus.REQUESTED,
            refund_reason="Trip cancelled by operator.",
            refund_requested_at=now,
        )

        # Preserve bookings and booked seats.
        schedule.status = Schedule.Status.CANCELLED
        schedule.save(update_fields=["status"])

        notification_message = (
            f"Your trip from {schedule.route.origin} to "
            f"{schedule.route.destination} on "
            f"{schedule.departure_date} at {schedule.departure_time} "
            "has been cancelled by the operator. "
            "Please check your booking for refund information."
        )

        PassengerNotification.objects.bulk_create([
            PassengerNotification(
                user_id=user_id,
                schedule=schedule,
                title="Trip Cancelled",
                message=notification_message,
            )
            for user_id in passenger_ids
        ])

    messages.success(
        request,
        f"Trip cancelled successfully. {len(passenger_ids)} passenger(s) "
        "have been notified. Eligible bookings have been added to the refund queue.",
    )

    return redirect("transport:schedule_list")
