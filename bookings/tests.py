from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from .models import Booking, BookingSeat
from transport.models import Bus, Route, Schedule

User = get_user_model()


def build_schedule(*, route=None, bus=None, seats=3, **overrides):
    route = route or Route.objects.create(origin="Lagos", destination="Abuja")
    bus = bus or Bus.objects.create(
        name_or_plate=f"BUS-{Bus.objects.count() + 1}",
        total_seats=seats,
    )
    schedule_data = {
        "route": route,
        "bus": bus,
        "departure_date": timezone.localdate() + timedelta(days=3),
        "departure_time": time(9, 30),
        "fare": Decimal("1250.50"),
    }
    schedule_data.update(overrides)
    return Schedule.objects.create(**schedule_data)


class TripSearchTests(TestCase):
    def setUp(self):
        self.schedule = build_schedule()

    def test_search_shows_matching_active_departure_details(self):
        response = self.client.get(
            reverse("schedules"),
            {
                "origin": "Lagos",
                "destination": "Abuja",
                "date": self.schedule.departure_date.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["schedules"]), 1)
        self.assertContains(response, "Lagos")
        self.assertContains(response, "Abuja")
        self.assertContains(response, "BUS-1")
        self.assertContains(response, "1250.50")
        self.assertEqual(response.context["schedules"][0].available_seats, 3)

    def test_search_hides_inactive_routes_and_buses(self):
        inactive_route = Route.objects.create(
            origin="Kano", destination="Jos", is_active=False
        )
        inactive_bus = Bus.objects.create(
            name_or_plate="BUS-INACTIVE", total_seats=4, is_active=False
        )
        build_schedule(route=inactive_route)
        active_route = Route.objects.create(origin="Ibadan", destination="Oyo")
        build_schedule(route=active_route, bus=inactive_bus)

        response = self.client.get(reverse("schedules"))

        self.assertEqual(len(response.context["schedules"]), 1)
        self.assertEqual(response.context["schedules"][0].pk, self.schedule.pk)
        self.assertNotContains(response, "BUS-INACTIVE")

    def test_search_rejects_past_travel_date(self):
        response = self.client.get(
            reverse("schedules"),
            {"date": (timezone.localdate() - timedelta(days=1)).isoformat()},
        )

        self.assertEqual(response.context["schedules"], [])
        self.assertContains(response, "Travel date cannot be in the past.")

    def test_search_rejects_same_origin_and_destination(self):
        response = self.client.get(
            reverse("schedules"),
            {"origin": "Lagos", "destination": "lagos"},
        )

        self.assertEqual(response.context["schedules"], [])
        self.assertContains(
            response, "Departure and destination must be different locations."
        )

    def test_full_departures_are_not_listed(self):
        self.schedule.bus.total_seats = 1
        self.schedule.bus.save(update_fields=["total_seats"])
        booking = Booking.objects.create(
            schedule=self.schedule,
            passenger_name="Passenger One",
            passenger_email="one@example.com",
            seats_booked=1,
            fare_per_seat=self.schedule.fare,
            total_amount=self.schedule.fare,
        )
        BookingSeat.objects.create(
            booking=booking, schedule=self.schedule, seat_number=1
        )

        response = self.client.get(reverse("schedules"))

        self.assertEqual(response.context["schedules"], [])


class BookingFlowTests(TestCase):
    def setUp(self):
        self.schedule = build_schedule(seats=3)
        self.url = reverse(
            "bookings:select_seats", args=[self.schedule.pk]
        )
        self.booking_data = {
            "passenger_name": "A Passenger",
            "passenger_email": "passenger@example.com",
            "seats": ["1", "2"],
        }

    def test_seat_page_shows_booking_summary_and_seat_choices(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Seat map")
        self.assertContains(response, "Booking summary")
        self.assertContains(response, "1250.50")
        self.assertContains(response, 'value="1"')
        self.assertContains(response, 'value="3"')

    def test_booking_persists_passenger_seats_and_correct_total(self):
        response = self.client.post(self.url, self.booking_data)

        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get()
        self.assertEqual(booking.passenger_name, "A Passenger")
        self.assertEqual(booking.passenger_email, "passenger@example.com")
        self.assertIsNone(booking.user)
        self.assertEqual(booking.seats_booked, 2)
        self.assertEqual(booking.fare_per_seat, Decimal("1250.50"))
        self.assertEqual(booking.total_amount, Decimal("2501.00"))
        self.assertEqual(booking.seat_numbers, [1, 2])
        self.assertEqual(booking.schedule_id, self.schedule.pk)
        self.assertIn("SWI-", booking.booking_reference)

        confirmation = self.client.get(response["Location"])
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, booking.booking_reference)
        self.assertContains(confirmation, "A Passenger")
        self.assertContains(confirmation, "2501.00")
        self.assertContains(confirmation, "Confirmed")

    def test_booked_seat_cannot_be_reserved_again(self):
        self.client.post(self.url, {**self.booking_data, "seats": ["1"]})

        response = self.client.post(
            self.url,
            {
                "passenger_name": "Another Passenger",
                "passenger_email": "another@example.com",
                "seats": ["1"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "have just been booked")
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(self.schedule.seats_left, 2)

    def test_booking_more_seats_than_remaining_is_rejected(self):
        self.schedule.bus.total_seats = 2
        self.schedule.bus.save(update_fields=["total_seats"])
        self.client.post(self.url, {**self.booking_data, "seats": ["1"]})

        response = self.client.post(self.url, self.booking_data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no longer enough seats")
        self.assertEqual(Booking.objects.count(), 1)

    def test_booking_records_authenticated_passenger(self):
        user = User.objects.create_user(
            username="passenger", email="member@example.com", password="StrongPass123"
        )
        self.client.force_login(user)

        self.client.post(
            self.url,
            {
                "passenger_name": "Member Passenger",
                "passenger_email": "member@example.com",
                "seats": ["1"],
            },
        )

        self.assertEqual(Booking.objects.get().user, user)

    def test_failed_seat_insert_rolls_back_booking(self):
        with patch(
            "bookings.views.BookingSeat.objects.bulk_create",
            side_effect=IntegrityError("simulated seat conflict"),
        ):
            response = self.client.post(
                self.url, {**self.booking_data, "seats": ["1"]}
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "booking could not be completed")
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(BookingSeat.objects.count(), 0)
        self.assertEqual(self.schedule.seats_left, 3)

    def test_ticket_lookup_requires_reference_and_passenger_email(self):
        booking = Booking.objects.create(
            schedule=self.schedule,
            passenger_name="Ticket Passenger",
            passenger_email="ticket@example.com",
            seats_booked=1,
            fare_per_seat=self.schedule.fare,
            total_amount=self.schedule.fare,
        )
        ticket_url = reverse(
            "bookings:ticket", args=[booking.booking_reference]
        )
        self.assertEqual(self.client.get(ticket_url).status_code, 404)

        response = self.client.post(
            reverse("manage_booking"),
            {
                "booking_reference": booking.booking_reference.lower(),
                "passenger_email": "ticket@example.com",
            },
        )

        self.assertEqual(response.status_code, 302)
        ticket = self.client.get(response["Location"])
        self.assertEqual(ticket.status_code, 200)
        self.assertContains(ticket, "Ticket Passenger")

    def test_invalid_seat_submission_does_not_create_booking(self):
        response = self.client.post(
            self.url,
            {
                "passenger_name": "A Passenger",
                "passenger_email": "passenger@example.com",
                "seats": ["99"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Booking.objects.count(), 0)

    def test_database_constraint_prevents_duplicate_schedule_seat(self):
        first_booking = Booking.objects.create(
            schedule=self.schedule,
            passenger_name="First Passenger",
            passenger_email="first@example.com",
            seats_booked=1,
            fare_per_seat=self.schedule.fare,
            total_amount=self.schedule.fare,
        )
        BookingSeat.objects.create(
            booking=first_booking, schedule=self.schedule, seat_number=1
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                second_booking = Booking.objects.create(
                    schedule=self.schedule,
                    passenger_name="Second Passenger",
                    passenger_email="second@example.com",
                    seats_booked=1,
                    fare_per_seat=self.schedule.fare,
                    total_amount=self.schedule.fare,
                )
                BookingSeat.objects.create(
                    booking=second_booking, schedule=self.schedule, seat_number=1
                )

        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(BookingSeat.objects.count(), 1)


@skipUnlessDBFeature("has_select_for_update")
class ConcurrentBookingTests(TransactionTestCase):
    reset_sequences = True

    def test_simultaneous_requests_cannot_book_the_last_seat_twice(self):
        schedule = build_schedule(seats=1)
        url = reverse("bookings:select_seats", args=[schedule.pk])
        barrier = Barrier(2)

        def reserve(passenger_number):
            close_old_connections()
            client = Client()
            barrier.wait(timeout=10)
            response = client.post(
                url,
                {
                    "passenger_name": f"Passenger {passenger_number}",
                    "passenger_email": f"passenger{passenger_number}@example.com",
                    "seats": ["1"],
                },
            )
            close_old_connections()
            return response.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(reserve, (1, 2)))

        self.assertCountEqual(results, [200, 302])
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(BookingSeat.objects.filter(schedule=schedule).count(), 1)
