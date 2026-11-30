
from django.urls import path
from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.dashboard_home, name="home"),
    path("bookings/", views.dashboard_bookings, name="bookings"),
    path(
        "notifications/",
        views.dashboard_notifications,
        name="notifications",
    ),
    path(
        "notifications/<int:pk>/read/",
        views.notification_mark_read,
        name="notification_mark_read",
    ),
]
