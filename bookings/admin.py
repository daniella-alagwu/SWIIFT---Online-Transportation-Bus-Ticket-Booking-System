from django.contrib import admin

from .models import Booking, BookingSeat


class BookingSeatInline(admin.TabularInline):
    model = BookingSeat
    extra = 0
    can_delete = False


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = (
        "booking_reference",
        "passenger_name",
        "passenger_email",
        "schedule",
        "seats_booked",
        "total_amount",
        "status",
        "created_at",
    )
    list_filter = ("status", "schedule__departure_date")
    search_fields = ("booking_reference", "passenger_name", "passenger_email")
    list_select_related = ("schedule", "user")
    inlines = [BookingSeatInline]
