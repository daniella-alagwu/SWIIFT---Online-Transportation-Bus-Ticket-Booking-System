from django.urls import path
from . import views

app_name = "bookings"

urlpatterns = [
    path("schedule/<int:schedule_id>/seats/", views.select_seats, name="select_seats"),
    path("ticket/<str:reference>/", views.ticket, name="ticket"),
]
