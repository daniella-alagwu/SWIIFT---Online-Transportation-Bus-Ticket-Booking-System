from django.contrib import admin
from django.urls import include, path
from config import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("manage/", include("transport.urls")),
    path("", views.home, name="home"),
]