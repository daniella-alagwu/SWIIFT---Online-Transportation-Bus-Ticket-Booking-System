from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from accounts.models import Profile
from bookings.queries import booking_summary, bookings_for


@login_required
def dashboard_home(request):
    profile = Profile.objects.filter(user=request.user).first()
    context = booking_summary(request.user)
    context["phone"] = profile.phone if profile else ""
    return render(request, "dashboard/home.html", context)


@login_required
def dashboard_bookings(request):
    upcoming, past = bookings_for(request.user)
    return render(request, "dashboard/bookings.html", {"upcoming": upcoming, "past": past})
