from django.contrib import messages
from django.db.models import Count, Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import BusForm, RouteForm, ScheduleForm
from .models import Bus, Route, Schedule, annotate_booked_seat_count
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
    schedules = annotate_booked_seat_count(
        Schedule.objects.select_related("route", "bus")
    ).order_by(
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
    schedule = get_object_or_404(Schedule.objects.select_related("route", "bus"), pk=pk)
    if schedule.status == Schedule.Status.CANCELLED:
        messages.error(request, "This schedule is already cancelled.")
    elif schedule.has_departed:
        messages.error(request, "This schedule has already departed and cannot be cancelled.")
    elif schedule.booked_seats > 0:
        messages.error(
            request,
            f"This schedule has {schedule.booked_seats} booked seat(s), so it cannot be cancelled yet.",
        )
    else:
        schedule.status = Schedule.Status.CANCELLED
        schedule.save(update_fields=["status"])
        messages.success(request, f"Schedule {schedule} was cancelled.")
    return redirect("transport:schedule_list")