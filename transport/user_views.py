
from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Profile, email_is_verified, mark_email_verified
from bookings.models import Booking
from .models import PassengerNotification
from .permissions import admin_required


def _terminate_user_sessions(user):
    active_sessions = Session.objects.filter(
        expire_date__gte=timezone.now()
    )

    for session in active_sessions:
        data = session.get_decoded()

        if str(data.get("_auth_user_id")) == str(user.pk):
            session.delete()


@admin_required
def user_list(request):
    users = (
        User.objects.select_related("profile")
        .annotate(booking_count=Count("bookings"))
        .order_by("-date_joined")
    )

    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    role = request.GET.get("role", "")

    if query:
        users = users.filter(
            Q(email__icontains=query)
            | Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(profile__phone__icontains=query)
        )

    if status == "active":
        users = users.filter(is_active=True)
    elif status == "suspended":
        users = users.filter(is_active=False)

    if role == "admin":
        users = users.filter(
            Q(is_staff=True) | Q(is_superuser=True)
        )
    elif role == "passenger":
        users = users.filter(
            is_staff=False,
            is_superuser=False,
        )

    user_rows = []

    for u in users:
        profile = getattr(u, "profile", None)

        user_rows.append({
            "obj": u,
            "phone": profile.phone if profile and profile.phone else "-",
            "is_verified": email_is_verified(u),
            "is_admin": u.is_superuser or u.is_staff,
        })

    context = {
        "user_rows": user_rows,
        "query": query,
        "status": status,
        "role": role,
    }

    return render(request, "transport/user_list.html", context)


@admin_required
def user_detail(request, pk):
    target_user = get_object_or_404(
        User.objects.select_related("profile"),
        pk=pk,
    )

    profile, _ = Profile.objects.get_or_create(user=target_user)

    bookings = (
        Booking.objects.filter(user=target_user)
        .select_related("schedule__route", "schedule__bus")
        .order_by("-created_at")
    )

    context = {
        "target_user": target_user,
        "profile": profile,
        "is_verified": email_is_verified(target_user),
        "bookings": bookings,
    }

    return render(request, "transport/user_detail.html", context)


@admin_required
@require_POST
def user_toggle_active(request, pk):
    target_user = get_object_or_404(User, pk=pk)

    if target_user.pk == request.user.pk:
        messages.error(
            request,
            "You cannot suspend your own superadmin account.",
        )
        return redirect("transport:user_list")

    target_user.is_active = not target_user.is_active
    target_user.save(update_fields=["is_active"])

    if not target_user.is_active:
        _terminate_user_sessions(target_user)
        messages.success(
            request,
            f"{target_user.email or target_user.username} has been suspended.",
        )
    else:
        messages.success(
            request,
            f"{target_user.email or target_user.username} has been reactivated.",
        )

    next_page = request.POST.get("next")

    if next_page == "detail":
        return redirect("transport:user_detail", pk=target_user.pk)

    return redirect("transport:user_list")


@admin_required
@require_POST
def user_verify_email(request, pk):
    target_user = get_object_or_404(User, pk=pk)
    mark_email_verified(target_user)

    messages.success(
        request,
        f"Email verified for {target_user.email or target_user.username}.",
    )

    next_page = request.POST.get("next")

    if next_page == "detail":
        return redirect("transport:user_detail", pk=target_user.pk)

    return redirect("transport:user_list")


@admin_required
@require_POST
def user_toggle_role(request, pk):
    target_user = get_object_or_404(User, pk=pk)

    if target_user.pk == request.user.pk:
        messages.error(
            request,
            "You cannot change your own admin role.",
        )
        return redirect("transport:user_list")
    if not request.user.is_superuser:
        messages.error(request, "Only a superadmin can change admin roles.")

    if target_user.is_superuser and not request.user.is_superuser:
        messages.error(
            request,
            "Only a superadmin can modify another superadmin.",
        )
        return redirect("transport:user_list")

    target_user.is_staff = not target_user.is_staff
    target_user.save(update_fields=["is_staff"])

    label = "Admin" if target_user.is_staff else "Passenger"

    messages.success(
        request,
        f"{target_user.email or target_user.username} is now set as {label}.",
    )

    next_page = request.POST.get("next")

    if next_page == "detail":
        return redirect("transport:user_detail", pk=target_user.pk)

    return redirect("transport:user_list")


@admin_required
@require_POST
def user_delete(request, pk):
    target_user = get_object_or_404(User, pk=pk)

    if target_user.pk == request.user.pk:
        messages.error(
            request,
            "You cannot delete your own superadmin account.",
        )
        return redirect("transport:user_list")

    if target_user.bookings.exists():
        messages.error(
            request,
            "Users with existing bookings cannot be deleted. "
            "Suspend the account instead.",
        )
        return redirect("transport:user_detail", pk=target_user.pk)

    label = target_user.email or target_user.username
    target_user.delete()

    messages.success(
        request,
        f"User {label} has been permanently deleted.",
    )

    return redirect("transport:user_list")


# PASSENGER NOTIFICATIONS


def passenger_notifications(request):
    if not request.user.is_authenticated:
        return redirect("login")

    notifications = PassengerNotification.objects.filter(
        user=request.user
    )

    unread_count = notifications.filter(is_read=False).count()

    context = {
        "notifications": notifications,
        "unread_count": unread_count,
    }

    return render(
        request,
        "transport/passenger_notifications.html",
        context,
    )


@require_POST
def mark_notification_read(request, pk):
    if not request.user.is_authenticated:
        return redirect("login")

    notification = get_object_or_404(
        PassengerNotification,
        pk=pk,
        user=request.user,
    )

    notification.is_read = True
    notification.save(update_fields=["is_read"])

    return redirect("transport:passenger_notifications")


@require_POST
def mark_all_notifications_read(request):
    if not request.user.is_authenticated:
        return redirect("login")

    PassengerNotification.objects.filter(
        user=request.user,
        is_read=False,
    ).update(is_read=True)

    messages.success(request, "All notifications marked as read.")

    return redirect("transport:passenger_notifications")
