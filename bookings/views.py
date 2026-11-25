from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from transport.models import Schedule

from .forms import BookingForm, BookingLookupForm
from .models import Booking, BookingSeat

BOOKING_ACCESS_SESSION_KEY = "booking_access_references"


class BookingConflict(Exception):
    pass


def _booking_form_context(request, schedule, form):
    booked_seats = list(
        BookingSeat.objects.filter(
            schedule=schedule, booking__status=Booking.Status.CONFIRMED
        ).values_list("seat_number", flat=True)
    )
    return {
        "schedule": schedule,
        "form": form,
        "seat_numbers": range(1, schedule.bus.total_seats + 1),
        "booked_seats": booked_seats,
        "selected_seats": form["seats"].value() or [],
    }


@require_http_methods(["GET", "POST"])
def select_seats(request, schedule_id):
    schedule = get_object_or_404(
        Schedule.objects.select_related("route", "bus"), pk=schedule_id
    )
    if request.method == "GET" and not schedule.is_bookable:
        messages.error(request, "This departure is no longer available for booking.")
        return redirect("schedules")

    form = BookingForm(
        request.POST if request.method == "POST" else None,
        schedule=schedule,
        user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        selected_seats = [int(seat) for seat in form.cleaned_data["seats"]]
        try:
            with transaction.atomic():
                locked_schedule = (
                    Schedule.objects.select_for_update()
                    .select_related("route", "bus")
                    .get(pk=schedule.pk)
                )
                if not locked_schedule.is_bookable:
                    raise BookingConflict(
                        "This departure is no longer available for booking."
                    )

                occupied_seats = set(
                    BookingSeat.objects.filter(
                        schedule=locked_schedule,
                        booking__status=Booking.Status.CONFIRMED,
                    ).values_list("seat_number", flat=True)
                )
                if any(
                    seat < 1 or seat > locked_schedule.bus.total_seats
                    for seat in selected_seats
                ):
                    raise BookingConflict(
                        "The bus seat layout has changed. Please select your seats again."
                    )
                if len(selected_seats) > locked_schedule.seats_left:
                    raise BookingConflict(
                        "There are no longer enough seats available for this booking."
                    )
                if occupied_seats.intersection(selected_seats):
                    raise BookingConflict(
                        "One or more selected seats have just been booked. Please choose again."
                    )

                booking = Booking.objects.create(
                    schedule=locked_schedule,
                    user=request.user if request.user.is_authenticated else None,
                    passenger_name=form.cleaned_data["passenger_name"],
                    passenger_email=form.cleaned_data["passenger_email"],
                    seats_booked=len(selected_seats),
                    fare_per_seat=locked_schedule.fare,
                    total_amount=locked_schedule.fare * len(selected_seats),
                )
                BookingSeat.objects.bulk_create(
                    [
                        BookingSeat(
                            booking=booking,
                            schedule=locked_schedule,
                            seat_number=seat,
                        )
                        for seat in selected_seats
                    ]
                )
        except BookingConflict as error:
            form.add_error("seats", str(error))
        except IntegrityError:
            form.add_error(
                "seats",
                "The booking could not be completed because reservation data changed. Please try again.",
            )
        else:
            access_references = request.session.get(
                BOOKING_ACCESS_SESSION_KEY, []
            )
            request.session[BOOKING_ACCESS_SESSION_KEY] = (
                access_references + [booking.booking_reference]
            )[-20:]
            return redirect(
                "bookings:confirmation",
                booking_reference=booking.booking_reference,
            )

    return render(
        request,
        "bookings/seat_selection.html",
        _booking_form_context(request, schedule, form),
    )


def _booking_ticket(request, booking_reference):
    booking = get_object_or_404(
        Booking.objects.select_related(
            "schedule__route", "schedule__bus", "user"
        ),
        booking_reference__iexact=booking_reference,
    )
    is_owner = (
        request.user.is_authenticated and booking.user_id == request.user.pk
    )
    has_session_access = booking.booking_reference in request.session.get(
        BOOKING_ACCESS_SESSION_KEY, []
    )
    if not (is_owner or has_session_access):
        raise Http404
    return booking


def booking_confirmation(request, booking_reference):
    booking = _booking_ticket(request, booking_reference)
    return render(
        request,
        "bookings/confirmation.html",
        {"booking": booking, "seat_numbers": booking.seat_numbers},
    )


def booking_ticket(request, booking_reference):
    booking = _booking_ticket(request, booking_reference)
    return render(
        request,
        "bookings/confirmation.html",
        {"booking": booking, "seat_numbers": booking.seat_numbers},
    )


@require_http_methods(["GET", "POST"])
def manage_booking(request):
    form = BookingLookupForm(
        request.POST if request.method == "POST" else None
    )
    if request.method == "POST" and form.is_valid():
        booking = (
            Booking.objects.filter(
                booking_reference__iexact=form.cleaned_data["booking_reference"],
                passenger_email__iexact=form.cleaned_data["passenger_email"],
            )
            .only("booking_reference")
            .first()
        )
        if booking is None:
            form.add_error(
                None,
                "We could not find a booking with that reference and email address.",
            )
        else:
            access_references = request.session.get(
                BOOKING_ACCESS_SESSION_KEY, []
            )
            request.session[BOOKING_ACCESS_SESSION_KEY] = (
                access_references + [booking.booking_reference]
            )[-20:]
            return redirect(
                "bookings:ticket", booking_reference=booking.booking_reference
            )

    user_bookings = []
    if request.user.is_authenticated:
        user_bookings = Booking.objects.filter(user=request.user).select_related(
            "schedule__route", "schedule__bus"
        )
    return render(
        request,
        "pages/manage_booking.html",
        {"form": form, "user_bookings": user_bookings},
    )
