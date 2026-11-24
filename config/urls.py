from django.contrib import admin
from django.urls import include, path
from config import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("manage/", include("transport.urls")),
    path("routes/", views.routes, name="routes"),
    path("schedules/", views.schedules, name="schedules"),
    path("manage-booking/", views.manage_booking, name="manage_booking"),
    path("about/", views.about, name="about"),
    path("contact/", views.contact, name="contact"),
    path("", views.home, name="home"),
]