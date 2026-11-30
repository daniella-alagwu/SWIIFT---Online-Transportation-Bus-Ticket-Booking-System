
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Profile
from bookings.queries import booking_summary, bookings_for
from transport.models import PassengerNotification


@login_required
def dashboard_home(request):
    profile = Profile.objects.filter(user=request.user).first()
    context = booking_summary(request.user)
    context["phone"] = profile.phone if profile else ""
    return render(request, "dashboard/home.html", context)


@login_required
def dashboard_bookings(request):
    upcoming, past = bookings_for(request.user)
    return render(
        request,
        "dashboard/bookings.html",
        {"upcoming": upcoming, "past": past},
    )


@login_required
def dashboard_notifications(request):
    notifications = PassengerNotification.objects.filter(
        user=request.user
    ).select_related("schedule")

    context = {
        "notifications": notifications,
        "unread_count": notifications.filter(is_read=False).count(),
    }

    return render(
        request,
        "transport/passenger_notifications.html",
        context,
    )


@login_required
@require_POST
def notification_mark_read(request, pk):
    notification = get_object_or_404(
        PassengerNotification,
        pk=pk,
        user=request.user,
    )

    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=["is_read"])

    return redirect("dashboard:notifications")
