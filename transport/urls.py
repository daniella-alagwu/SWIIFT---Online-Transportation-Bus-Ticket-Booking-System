from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "transport"

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="transport:route_list"), name="index"),
    path("routes/", views.route_list, name="route_list"),
    path("routes/add/", views.route_create, name="route_create"),
    path("routes/<int:pk>/edit/", views.route_edit, name="route_edit"),
    path("routes/<int:pk>/toggle/", views.route_toggle, name="route_toggle"),
    path("buses/", views.bus_list, name="bus_list"),
    path("buses/add/", views.bus_create, name="bus_create"),
    path("buses/<int:pk>/edit/", views.bus_edit, name="bus_edit"),
    path("buses/<int:pk>/toggle/", views.bus_toggle, name="bus_toggle"),
    path("schedules/", views.schedule_list, name="schedule_list"),
    path("schedules/add/", views.schedule_create, name="schedule_create"),
    path("schedules/<int:pk>/edit/", views.schedule_edit, name="schedule_edit"),
    path("schedules/<int:pk>/cancel/", views.schedule_cancel, name="schedule_cancel"),
]