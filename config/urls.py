from django.contrib import admin
from django.urls import include, path

from config import views
from bookings import views as booking_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("manage/", include("transport.urls")),
    path("booking/", include("bookings.urls")),
    path("routes/", views.routes, name="routes"),
    path("schedules/", views.schedules, name="schedules"),
    path("manage-booking/", booking_views.manage_booking, name="manage_booking"),
    path("about/", views.about, name="about"),
    path("contact/", views.contact, name="contact"),
    path("", views.home, name="home"),
]