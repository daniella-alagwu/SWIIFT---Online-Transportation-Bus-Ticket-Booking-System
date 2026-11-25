from django.urls import path

from . import views

app_name = "bookings"

urlpatterns = [
    path(
        "trips/<int:schedule_id>/seats/",
        views.select_seats,
        name="select_seats",
    ),
    path(
        "<str:booking_reference>/confirmation/",
        views.booking_confirmation,
        name="confirmation",
    ),
    path(
        "<str:booking_reference>/ticket/",
        views.booking_ticket,
        name="ticket",
    ),
]
