from django.urls import path

from . import views

app_name = "transport"

urlpatterns = [
    path("routes/", views.route_list, name="route_list"),
    path("routes/add/", views.route_create, name="route_create"),
    path("routes/<int:pk>/edit/", views.route_edit, name="route_edit"),
    path("routes/<int:pk>/toggle/", views.route_toggle, name="route_toggle"),
]