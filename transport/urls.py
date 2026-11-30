
from django.urls import path

from . import (
    admin_dashboard_views,
    refund_views,
    replacement_views,
    user_views,
    views,
)
from . import (
    admin_dashboard_views,
    email_views,
    refund_views,
    replacement_views,
    user_views,
    views,
)

app_name = "transport"

urlpatterns = [
    path("", admin_dashboard_views.admin_overview, name="index"),
    path("support-admins/add/", admin_dashboard_views.support_admin_create, name="support_admin_create"),

    # Routes
    path("routes/", views.route_list, name="route_list"),
    path("routes/add/", views.route_create, name="route_create"),
    path("routes/<int:pk>/edit/", views.route_edit, name="route_edit"),
    path("routes/<int:pk>/toggle/", views.route_toggle, name="route_toggle"),

    # Buses
    path("buses/", views.bus_list, name="bus_list"),
    path("buses/add/", views.bus_create, name="bus_create"),
    path("buses/<int:pk>/edit/", views.bus_edit, name="bus_edit"),
    path("buses/<int:pk>/toggle/", views.bus_toggle, name="bus_toggle"),

    # Schedules
    path("schedules/", views.schedule_list, name="schedule_list"),
    path("schedules/add/", views.schedule_create, name="schedule_create"),
    path("schedules/<int:pk>/edit/", views.schedule_edit, name="schedule_edit"),
    path("schedules/<int:pk>/cancel/", views.schedule_cancel, name="schedule_cancel"),
    path(
        "schedules/<int:pk>/manifest/",
        admin_dashboard_views.schedule_manifest,
        name="schedule_manifest",
    ),
    path(
        "schedules/<int:pk>/manifest/seat/<int:seat_number>/checkin/",
        admin_dashboard_views.schedule_checkin_toggle,
        name="schedule_checkin_toggle",
    ),
    path(
        "schedules/<int:pk>/replace-bus/",
        replacement_views.replace_bus,
        name="replace_bus",
    ),

    # Bookings
    path("bookings/", admin_dashboard_views.booking_list, name="booking_list"),
    path(
        "bookings/<int:pk>/cancel/",
        admin_dashboard_views.booking_cancel_admin,
        name="booking_cancel",
    ),
    path(
        "bookings/<int:pk>/refund/",
        refund_views.process_refund,
        name="process_refund",
    ),
    path(
        "bookings/<int:pk>/reschedule/",
        admin_dashboard_views.reschedule_booking,
        name="reschedule_booking",
    ),

    # User management
    path("users/", user_views.user_list, name="user_list"),
    path("users/<int:pk>/", user_views.user_detail, name="user_detail"),
    path(
        "users/<int:pk>/toggle-active/",
        user_views.user_toggle_active,
        name="user_toggle_active",
    ),
    path(
        "users/<int:pk>/verify-email/",
        user_views.user_verify_email,
        name="user_verify_email",
    ),
    path(
        "users/<int:pk>/toggle-role/",
        user_views.user_toggle_role,
        name="user_toggle_role",
    ),
    path(
        "users/<int:pk>/delete/",
        user_views.user_delete,
        name="user_delete",
    ),

    # Passenger notifications
    path(
        "my-notifications/",
        user_views.passenger_notifications,
        name="passenger_notifications",
    ),
    path(
        "my-notifications/<int:pk>/read/",
        user_views.mark_notification_read,
        name="mark_notification_read",
    ),
    path(
        "my-notifications/read-all/",
        user_views.mark_all_notifications_read,
        name="mark_all_notifications_read",
    ),
    path(
    "emails/",
    email_views.email_passengers,
    name="email_passengers",
),
]
