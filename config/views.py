from django.db.models import Count, Q
from django.db.models.functions import Lower
from django.shortcuts import render
from django.utils import timezone

from bookings.queries import bookings_for
from transport.models import Route, Schedule
from transport.permissions import is_admin_user


def _upcoming_schedules():
    """Departures from today onwards, with route and bus loaded in one query."""
    return (
        Schedule.objects.select_related("route", "bus")
        .filter(departure_date__gte=timezone.localdate())
        .order_by("departure_date", "departure_time")
    )


def home(request):
    popular_routes = Route.objects.filter(is_active=True).order_by(Lower("origin"), Lower("destination"))[:6]
    next_departures = [
        s for s in _upcoming_schedules().filter(status=Schedule.Status.SCHEDULED)[:20]
        if s.is_bookable
    ][:5]
    context = {
        "popular_routes": popular_routes,
        "next_departures": next_departures,
        "search_routes": _search_routes(),
    }
    return render(request, "home.html", context)


def _search_routes():
    """Active routes with their number of upcoming departures, for the landing page
    search suggestions. Shape: [[origin, destination, departures], ...]."""
    upcoming = dict(
        _upcoming_schedules()
        .filter(status=Schedule.Status.SCHEDULED, route__is_active=True)
        .order_by()  # clear the date ordering so the count groups by route only
        .values_list("route_id")
        .annotate(n=Count("id"))
        .values_list("route_id", "n")
    )
    return [
        [r.origin, r.destination, upcoming.get(r.id, 0)]
        for r in Route.objects.filter(is_active=True).order_by(Lower("origin"), Lower("destination"))
    ]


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
    origin = request.GET.get("origin", "").strip()
    destination = request.GET.get("destination", "").strip()
    date = request.GET.get("date", "").strip()

    schedule_qs = _upcoming_schedules().filter(route__is_active=True)
    if origin:
        schedule_qs = schedule_qs.filter(route__origin__icontains=origin)
    if destination:
        schedule_qs = schedule_qs.filter(route__destination__icontains=destination)
    if date:
        schedule_qs = schedule_qs.filter(departure_date=date)

    now = timezone.now()
    schedule_list = [s for s in schedule_qs if s.departure_datetime > now]

    context = {
        "schedules": schedule_list,
        "origin": origin,
        "destination": destination,
        "date": date,
        "is_filtered": bool(origin or destination or date),
    }
    return render(request, "pages/schedules.html", context)


def manage_booking(request):
    """Signed-in passengers see their own bookings. Visitors are asked to sign in."""
    context = {}
    if request.user.is_authenticated:
        upcoming, past = bookings_for(request.user)
        context = {"upcoming": upcoming, "past": past}
    return render(request, "pages/manage_booking.html", context)


def about(request):
    return render(request, "pages/about.html")

# Contact details shown on the Contact page. Fill in the real values.
# Anything left empty is hidden, so the page never shows made-up details.
CONTACT_DETAILS = {
    "support_email": "",    # e.g. support@yourdomain.com
    "bookings_email": "",   # e.g. bookings@yourdomain.com
    "phone": "",            # e.g. +234 800 000 0000
    "whatsapp": "",         # digits only with country code, e.g. 2348000000000
    "address": "",          # terminal or office address
    "hours": "",            # e.g. Mon to Sat, 7am to 7pm
}


def contact(request):
    details = CONTACT_DETAILS
    context = {
        "contact": details,
        "has_contact_details": any(details.values()),
    }
    return render(request, "pages/contact.html", context)
