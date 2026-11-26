from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from transport.models import Schedule
from transport.permissions import is_admin_user

from .barcode import code128_bars
from .models import BookedSeat, Booking
from .queries import with_status


def _build_bus_rows(total_seats, booked_set):
    if total_seats <= 0:
        return []

    def seat_obj(num):
        return {
            "number": num,
            "is_booked": num in booked_set,
        }

    rows = []

    if total_seats == 1:
        rows.append({"type": "front", "right": seat_obj(1)})
        return rows

    rows.append({"type": "front", "right": seat_obj(1)})
    current = 2

    back_row_start = total_seats - 3 if total_seats >= 10 else total_seats + 1

    while current < back_row_start:
        left_seats = []
        if current < back_row_start:
            left_seats.append(seat_obj(current))
            current += 1
        if current < back_row_start:
            left_seats.append(seat_obj(current))
            current += 1

        right_seat = None
        if current < back_row_start:
            right_seat = seat_obj(current)
            current += 1

        rows.append({
            "type": "middle",
            "left": left_seats,
            "right": right_seat,
        })

    if current <= total_seats:
        back_seats = [seat_obj(n) for n in range(current, total_seats + 1)]
        rows.append({"type": "back", "seats": back_seats})

    return rows


def _build_brt_rows(total_seats, booked_set):
    """Lay seats out like a BRT bus seen from above: 2 + aisle + 2, a middle door
    on the right, and a 5-seat bench at the back. Seat numbers run front to back,
    left to right, so they match the numbers stored on bookings."""
    if total_seats <= 0:
        return {"rows": [], "back": []}

    def seat_obj(num):
        return {"number": num, "is_booked": num in booked_set}

    back_count = 5 if total_seats >= 13 else 0
    body_count = total_seats - back_count
    estimated_rows = -(-body_count // 4)
    door_row = estimated_rows // 2 if estimated_rows >= 4 else None

    rows, number, index = [], 1, 0
    while number <= body_count:
        is_door = index == door_row
        left = []
        for _ in range(2):
            if number <= body_count:
                left.append(seat_obj(number))
                number += 1
        right = []
        if not is_door:
            for _ in range(2):
                if number <= body_count:
                    right.append(seat_obj(number))
                    number += 1
        rows.append({"left": left, "right": right, "door": is_door})
        index += 1

    back = [seat_obj(n) for n in range(body_count + 1, total_seats + 1)]
    return {"rows": rows, "back": back}


@login_required
def select_seats(request, schedule_id):
    schedule = get_object_or_404(Schedule.objects.select_related("route", "bus"), pk=schedule_id)

    if not schedule.is_bookable:
        messages.error(request, "This schedule is no longer available for booking.")
        return redirect("schedules")

    booked_numbers = set(
        BookedSeat.objects.filter(
            schedule=schedule,
            booking__status=Booking.Status.CONFIRMED,
        ).values_list("seat_number", flat=True)
    )

    if request.method == "POST":
        try:
            seat_count = int(request.POST.get("seat_count", 1))
        except ValueError:
            seat_count = 1

        if seat_count < 1 or seat_count > schedule.seats_left:
            messages.error(request, f"Please choose between 1 and {schedule.seats_left} seats.")
            return redirect("bookings:select_seats", schedule_id=schedule.pk)

        raw_seats = request.POST.get("selected_seats", "").strip()
        try:
            chosen = sorted({int(s) for s in raw_seats.split(",") if s.strip()})
        except ValueError:
            chosen = []

        if len(chosen) != seat_count:
            messages.error(request, f"Please select exactly {seat_count} seat(s).")
            return redirect("bookings:select_seats", schedule_id=schedule.pk)

        if any(s < 1 or s > schedule.bus.total_seats for s in chosen):
            messages.error(request, "One or more selected seats are invalid.")
            return redirect("bookings:select_seats", schedule_id=schedule.pk)

        if any(s in booked_numbers for s in chosen):
            messages.error(request, "One of the seats you picked was just booked. Please choose another.")
            return redirect("bookings:select_seats", schedule_id=schedule.pk)

        total_amount = schedule.fare * Decimal(len(chosen))
        seat_label = ", ".join(str(s) for s in chosen)

        try:
            with transaction.atomic():
                booking = Booking.objects.create(
                    user=request.user,
                    schedule=schedule,
                    seats_booked=len(chosen),
                    seat_numbers=seat_label,
                    total_amount=total_amount,
                    status=Booking.Status.CONFIRMED,
                )
                BookedSeat.objects.bulk_create(
                    [
                        BookedSeat(booking=booking, schedule=schedule, seat_number=num)
                        for num in chosen
                    ]
                )
        except IntegrityError:
            messages.error(request, "That seat was just taken by another passenger. Please try again.")
            return redirect("bookings:select_seats", schedule_id=schedule.pk)

        messages.success(
            request,
            f"Booking confirmed ({booking.reference})! Seat(s): {seat_label}.",
        )
        return redirect("bookings:ticket", reference=booking.reference)

    bus_layout = _build_brt_rows(schedule.bus.total_seats, booked_numbers)
    seat_choices = range(1, schedule.seats_left + 1)
    context = {
        "schedule": schedule,
        "bus_layout": bus_layout,
        "seat_choices": seat_choices,
        "booked_count": len(booked_numbers),
        "available_count": schedule.seats_left,
    }
    return render(request, "bookings/select_seats.html", context)


@login_required
def ticket(request, reference):
    """Printable, downloadable ticket. Only the passenger who booked it (or staff) can open it."""
    booking = get_object_or_404(
        Booking.objects.select_related("user", "schedule__route", "schedule__bus"),
        reference=reference,
    )
    if booking.user_id != request.user.id and not is_admin_user(request.user):
        raise Http404("Ticket not found")

    with_status(booking)
    bars, width = code128_bars(booking.reference)
    # Bars as percentages so they scale cleanly on screen, in print and in the PNG download
    barcode = [(round(x * 100 / width, 4), round(w * 100 / width, 4)) for x, w in bars]
    context = {
        "booking": booking,
        "passenger_name": booking.user.get_full_name() or booking.user.get_username(),
        "barcode_bars": barcode,
    }
    return render(request, "bookings/ticket.html", context)
