from django.contrib import admin

from .models import Bus, Route, Schedule, annotate_booked_seat_count


@admin.register(Route)
class RouteAdmin(admin.ModelAdmin):
    list_display = ("origin", "destination", "duration_estimate", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("origin", "destination")


@admin.register(Bus)
class BusAdmin(admin.ModelAdmin):
    list_display = ("name_or_plate", "bus_type", "total_seats", "is_active")
    list_filter = ("bus_type", "is_active")
    search_fields = ("name_or_plate",)


@admin.register(Schedule)
class ScheduleAdmin(admin.ModelAdmin):
    list_display = ("route", "bus", "departure_date", "departure_time", "fare", "status", "seats_left")
    list_filter = ("status", "departure_date", "route")
    list_select_related = ("route", "bus")  # loads route and bus in one query (faster)

    def get_queryset(self, request):
        return annotate_booked_seat_count(super().get_queryset(request))