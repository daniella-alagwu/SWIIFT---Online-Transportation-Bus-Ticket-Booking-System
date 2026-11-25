from django.db.models import F, Q
from django.db.models.functions import Lower
from django.shortcuts import render
from django.utils import timezone

from bookings.forms import TripSearchForm
from transport.models import Route, Schedule, annotate_booked_seat_count
from transport.permissions import is_admin_user


def _upcoming_schedules():
    """Departures from today onwards, with route and bus loaded in one query."""
    return annotate_booked_seat_count(
        Schedule.objects.select_related("route", "bus").filter(
            departure_date__gte=timezone.localdate()
        )
    ).order_by("departure_date", "departure_time")


def home(request):
    popular_routes = Route.objects.filter(is_active=True).order_by(Lower("origin"), Lower("destination"))[:6]
    next_departures = [
        s for s in _upcoming_schedules().filter(status=Schedule.Status.SCHEDULED)[:20]
        if s.is_bookable
    ][:5]
    context = {"popular_routes": popular_routes, "next_departures": next_departures}
    return render(request, "home.html", context)


def routes(request):
    """Public route list. Staff also see inactive routes and a link to route management."""
    is_staff_view = is_admin_user(request.user)
    route_qs = Route.objects.order_by(Lower("origin"), Lower("destination"))
    if not is_staff_view:
        route_qs = route_qs.filter(is_active=True)
    context = {
        "routes": route_qs,
        "query": request.GET.get("q", "").strip(),
        "is_staff_view": is_staff_view,
    }
    return render(request, "pages/routes.html", context)


def schedules(request):
    """Upcoming departures. The landing page search form submits here."""
    search_form = TripSearchForm(request.GET)
    is_filtered = any(
        request.GET.get(field, "").strip()
        for field in ("origin", "destination", "date")
    )
    schedules = []
    if search_form.is_valid():
        cleaned = search_form.cleaned_data
        today = timezone.localdate()
        now = timezone.localtime()
        schedule_qs = (
            annotate_booked_seat_count(
                Schedule.objects.select_related("route", "bus")
            )
            .filter(
                route__is_active=True,
                bus__is_active=True,
                status=Schedule.Status.SCHEDULED,
            )
            .filter(
                Q(departure_date__gt=today)
                | Q(departure_date=today, departure_time__gt=now.time())
            )
            .filter(booked_seat_count__lt=F("bus__total_seats"))
        )
        if cleaned["origin"]:
            schedule_qs = schedule_qs.filter(
                route__origin__icontains=cleaned["origin"]
            )
        if cleaned["destination"]:
            schedule_qs = schedule_qs.filter(
                route__destination__icontains=cleaned["destination"]
            )
        if cleaned["date"]:
            schedule_qs = schedule_qs.filter(
                departure_date=cleaned["date"]
            )
        schedules = list(schedule_qs)
        for schedule in schedules:
            schedule.available_seats = schedule.seats_left

    context = {
        "schedules": schedules,
        "search_form": search_form,
        "origin": search_form["origin"].value() or "",
        "destination": search_form["destination"].value() or "",
        "date": search_form["date"].value() or "",
        "is_filtered": is_filtered,
    }
    return render(request, "pages/schedules.html", context)


def about(request):
    return render(request, "pages/about.html")

def contact(request):
    return render(request, "pages/contact.html")