from unittest.mock import PropertyMock, patch
from datetime import time, timedelta
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import EmailOTP, Profile

from .models import Bus, Route, Schedule

User = get_user_model()


def build_schedule(**overrides):
    route = overrides.pop("route", None) or Route.objects.get_or_create(
        origin="Lagos", destination="Abuja"
    )[0]
    bus = overrides.pop("bus", None) or Bus.objects.get_or_create(
        name_or_plate="LAG-123-XY", defaults={"total_seats": 40}
    )[0]
    data = {
        "route": route,
        "bus": bus,
        "departure_date": timezone.localdate() + timedelta(days=5),
        "departure_time": time(8, 0),
        "fare": Decimal("25000.00"),
    }
    data.update(overrides)
    return Schedule(**data)


class RouteModelTests(TestCase):
    def test_string_shows_origin_and_destination(self):
        route = Route(origin="Lagos", destination="Abuja")
        self.assertEqual(str(route), "Lagos to Abuja")

    def test_save_removes_extra_spaces(self):
        route = Route.objects.create(origin="  Lagos ", destination=" Abuja  ")
        self.assertEqual(route.origin, "Lagos")
        self.assertEqual(route.destination, "Abuja")

    def test_same_origin_and_destination_is_rejected(self):
        with self.assertRaises(ValidationError):
            Route(origin="Lagos", destination="lagos").full_clean()

    def test_duplicate_route_is_rejected_ignoring_case(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        with self.assertRaises(ValidationError):
            Route(origin="lagos", destination="ABUJA").full_clean()

    def test_reverse_route_is_allowed(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        Route(origin="Abuja", destination="Lagos").full_clean()

    def test_database_blocks_exact_duplicate(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Route.objects.create(origin="Lagos", destination="Abuja")


class BusModelTests(TestCase):
    def test_zero_seats_is_rejected(self):
        with self.assertRaises(ValidationError):
            Bus(name_or_plate="BUS-1", total_seats=0).full_clean()

    def test_duplicate_plate_is_rejected(self):
        Bus.objects.create(name_or_plate="BUS-1", total_seats=30)
        with self.assertRaises(ValidationError):
            Bus(name_or_plate="BUS-1", total_seats=30).full_clean()


class ScheduleModelTests(TestCase):
    def test_seats_left_equals_bus_capacity_without_bookings(self):
        schedule = build_schedule()
        schedule.full_clean()
        schedule.save()
        self.assertEqual(schedule.seats_left, 40)

    def test_past_departure_is_rejected(self):
        schedule = build_schedule(departure_date=timezone.localdate() - timedelta(days=1))
        with self.assertRaises(ValidationError):
            schedule.full_clean()

    def test_same_bus_at_same_time_is_rejected(self):
        build_schedule().save()
        with self.assertRaises(ValidationError):
            build_schedule().full_clean()

    def test_inactive_route_is_rejected(self):
        route = Route.objects.create(origin="Kano", destination="Jos", is_active=False)
        with self.assertRaises(ValidationError):
            build_schedule(route=route).full_clean()

    def test_inactive_bus_is_rejected(self):
        bus = Bus.objects.create(name_or_plate="OLD-1", total_seats=20, is_active=False)
        with self.assertRaises(ValidationError):
            build_schedule(bus=bus).full_clean()

    def test_zero_fare_is_rejected(self):
        with self.assertRaises(ValidationError):
            build_schedule(fare=Decimal("0")).full_clean()

    def test_future_active_schedule_is_bookable(self):
        schedule = build_schedule()
        schedule.save()
        self.assertTrue(schedule.is_bookable)

    def test_cancelled_schedule_is_not_bookable(self):
        schedule = build_schedule()
        schedule.save()
        schedule.status = Schedule.Status.CANCELLED
        self.assertFalse(schedule.is_bookable)

    def test_route_with_schedule_cannot_be_deleted(self):
        schedule = build_schedule()
        schedule.save()
        with self.assertRaises(ProtectedError):
            schedule.route.delete()


class RouteViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin1", password="StrongPass123", is_staff=True)
        self.normal = User.objects.create_user("passenger1", password="StrongPass123")
        self.client.force_login(self.admin)
        self.list_url = reverse("transport:route_list")
        self.create_url = reverse("transport:route_create")

    def valid_data(self, **overrides):
        data = {
            "origin": "Lagos",
            "destination": "Abuja",
            "duration_estimate": "8 hours",
            "description": "",
            "is_active": "on",
        }
        data.update(overrides)
        return data

    def test_anonymous_user_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_non_admin_gets_403(self):
        self.client.force_login(self.normal)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 403)

    def test_admin_can_open_list(self):
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "transport/route_list.html")

    def test_list_is_sorted_alphabetically(self):
        Route.objects.create(origin="Port Harcourt", destination="Enugu")
        Route.objects.create(origin="abuja", destination="Lagos")
        Route.objects.create(origin="Kano", destination="Jos")
        Route.objects.create(origin="Kano", destination="Abuja")
        response = self.client.get(self.list_url)
        pairs = [(r.origin, r.destination) for r in response.context["routes"]]
        self.assertEqual(
            pairs,
            [("abuja", "Lagos"), ("Kano", "Abuja"), ("Kano", "Jos"), ("Port Harcourt", "Enugu")],
        )

    def test_empty_list_shows_message(self):
        response = self.client.get(self.list_url)
        self.assertContains(response, "No routes found.")

    def test_list_shows_schedule_count(self):
        build_schedule().save()
        response = self.client.get(self.list_url)
        self.assertEqual(response.context["routes"][0].schedule_count, 1)

    def test_search_filters_by_origin_or_destination(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        Route.objects.create(origin="Lagos", destination="Ibadan")
        response = self.client.get(self.list_url, {"q": "ibadan"})
        self.assertContains(response, "Ibadan")
        self.assertNotContains(response, "Abuja")

    def test_status_filter_shows_only_inactive_routes(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        Route.objects.create(origin="Kano", destination="Jos", is_active=False)
        response = self.client.get(self.list_url, {"status": "inactive"})
        self.assertContains(response, "Kano")
        self.assertNotContains(response, "Lagos")

    def test_search_with_sql_text_is_safe(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        response = self.client.get(self.list_url, {"q": "' OR 1=1 --"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Abuja")

    def test_html_in_route_name_is_escaped(self):
        Route.objects.create(origin="<b>Lagos</b>", destination="Abuja")
        response = self.client.get(self.list_url)
        self.assertContains(response, "&lt;b&gt;Lagos&lt;/b&gt;")

    def test_admin_can_create_route(self):
        response = self.client.post(self.create_url, self.valid_data())
        self.assertRedirects(response, self.list_url)
        self.assertTrue(Route.objects.filter(origin="Lagos", destination="Abuja").exists())

    def test_create_shows_success_message(self):
        response = self.client.post(self.create_url, self.valid_data(), follow=True)
        self.assertContains(response, "was added")

    def test_create_duplicate_is_blocked(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        response = self.client.post(self.create_url, self.valid_data(origin="lagos"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Route.objects.count(), 1)
        self.assertContains(response, "already exists")

    def test_create_same_origin_and_destination_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(destination="Lagos"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Route.objects.count(), 0)
        self.assertContains(response, "cannot be the same")

    def test_create_requires_origin(self):
        response = self.client.post(self.create_url, self.valid_data(origin=""))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Route.objects.count(), 0)

    def test_admin_can_edit_route(self):
        route = Route.objects.create(origin="Lagos", destination="Abuja")
        url = reverse("transport:route_edit", args=[route.pk])
        response = self.client.post(url, self.valid_data(destination="Ibadan"))
        self.assertRedirects(response, self.list_url)
        route.refresh_from_db()
        self.assertEqual(route.destination, "Ibadan")

    def test_edit_to_existing_route_is_blocked(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        second = Route.objects.create(origin="Lagos", destination="Ibadan")
        url = reverse("transport:route_edit", args=[second.pk])
        response = self.client.post(url, self.valid_data(destination="Abuja"))
        self.assertEqual(response.status_code, 200)
        second.refresh_from_db()
        self.assertEqual(second.destination, "Ibadan")

    def test_edit_unknown_route_returns_404(self):
        response = self.client.get(reverse("transport:route_edit", args=[9999]))
        self.assertEqual(response.status_code, 404)

    def test_toggle_switches_status_both_ways(self):
        route = Route.objects.create(origin="Lagos", destination="Abuja")
        url = reverse("transport:route_toggle", args=[route.pk])
        response = self.client.post(url)
        self.assertRedirects(response, self.list_url)
        route.refresh_from_db()
        self.assertFalse(route.is_active)
        self.client.post(url)
        route.refresh_from_db()
        self.assertTrue(route.is_active)

    def test_toggle_rejects_get_requests(self):
        route = Route.objects.create(origin="Lagos", destination="Abuja")
        response = self.client.get(reverse("transport:route_toggle", args=[route.pk]))
        self.assertEqual(response.status_code, 405)

    def test_toggle_requires_login(self):
        route = Route.objects.create(origin="Lagos", destination="Abuja")
        self.client.logout()
        response = self.client.post(reverse("transport:route_toggle", args=[route.pk]))
        self.assertEqual(response.status_code, 302)
        route.refresh_from_db()
        self.assertTrue(route.is_active)

    def test_toggle_blocked_for_non_admin(self):
        route = Route.objects.create(origin="Lagos", destination="Abuja")
        self.client.force_login(self.normal)
        response = self.client.post(reverse("transport:route_toggle", args=[route.pk]))
        self.assertEqual(response.status_code, 403)
        route.refresh_from_db()
        self.assertTrue(route.is_active)

    def test_forms_need_csrf_token(self):
        strict_client = Client(enforce_csrf_checks=True)
        strict_client.force_login(self.admin)
        response = strict_client.post(self.create_url, self.valid_data())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Route.objects.count(), 0)

class BusViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("busadmin", password="StrongPass123", is_staff=True)
        self.normal = User.objects.create_user("buspassenger", password="StrongPass123")
        self.client.force_login(self.admin)
        self.list_url = reverse("transport:bus_list")
        self.create_url = reverse("transport:bus_create")

    def valid_data(self, **overrides):
        data = {
            "name_or_plate": "LAG-123-XY",
            "bus_type": "LUXURY",
            "total_seats": "40",
            "is_active": "on",
        }
        data.update(overrides)
        return data

    def test_anonymous_user_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_non_admin_gets_403(self):
        self.client.force_login(self.normal)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 403)

    def test_admin_can_open_list(self):
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "transport/bus_list.html")

    def test_empty_list_shows_message(self):
        response = self.client.get(self.list_url)
        self.assertContains(response, "No buses found.")

    def test_list_is_sorted_alphabetically(self):
        Bus.objects.create(name_or_plate="zeta", total_seats=10)
        Bus.objects.create(name_or_plate="Alpha", total_seats=10)
        Bus.objects.create(name_or_plate="beta", total_seats=10)
        response = self.client.get(self.list_url)
        names = [bus.name_or_plate for bus in response.context["buses"]]
        self.assertEqual(names, ["Alpha", "beta", "zeta"])

    def test_list_shows_schedule_count(self):
        build_schedule().save()
        response = self.client.get(self.list_url)
        self.assertEqual(response.context["buses"][0].schedule_count, 1)

    def test_search_filters_by_plate(self):
        Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        Bus.objects.create(name_or_plate="KAN-999-ZZ", total_seats=40)
        response = self.client.get(self.list_url, {"q": "kan"})
        self.assertContains(response, "KAN-999-ZZ")
        self.assertNotContains(response, "LAG-123-XY")

    def test_status_filter_shows_only_inactive_buses(self):
        Bus.objects.create(name_or_plate="AAA-111", total_seats=40)
        Bus.objects.create(name_or_plate="BBB-222", total_seats=40, is_active=False)
        response = self.client.get(self.list_url, {"status": "inactive"})
        self.assertContains(response, "BBB-222")
        self.assertNotContains(response, "AAA-111")

    def test_type_filter_shows_only_matching_type(self):
        Bus.objects.create(name_or_plate="LUX-1", bus_type="LUXURY", total_seats=30)
        Bus.objects.create(name_or_plate="STD-1", bus_type="STANDARD", total_seats=50)
        response = self.client.get(self.list_url, {"type": "LUXURY"})
        self.assertContains(response, "LUX-1")
        self.assertNotContains(response, "STD-1")

    def test_admin_can_create_bus(self):
        response = self.client.post(self.create_url, self.valid_data())
        self.assertRedirects(response, self.list_url)
        bus = Bus.objects.get(name_or_plate="LAG-123-XY")
        self.assertEqual(bus.total_seats, 40)
        self.assertEqual(bus.bus_type, "LUXURY")

    def test_create_shows_success_message(self):
        response = self.client.post(self.create_url, self.valid_data(), follow=True)
        self.assertContains(response, "was added")

    def test_create_trims_extra_spaces(self):
        self.client.post(self.create_url, self.valid_data(name_or_plate="  LAG-9  "))
        self.assertTrue(Bus.objects.filter(name_or_plate="LAG-9").exists())

    def test_create_duplicate_plate_is_blocked_ignoring_case(self):
        Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        response = self.client.post(self.create_url, self.valid_data(name_or_plate="lag-123-xy"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 1)
        self.assertContains(response, "already exists")

    def test_create_with_zero_seats_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(total_seats="0"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_create_with_negative_seats_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(total_seats="-5"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_create_with_non_number_seats_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(total_seats="abc"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_create_requires_plate(self):
        response = self.client.post(self.create_url, self.valid_data(name_or_plate=""))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_create_with_invalid_type_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(bus_type="TRAIN"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_admin_can_edit_bus(self):
        bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        url = reverse("transport:bus_edit", args=[bus.pk])
        response = self.client.post(url, self.valid_data(total_seats="50", bus_type="SLEEPER"))
        self.assertRedirects(response, self.list_url)
        bus.refresh_from_db()
        self.assertEqual(bus.total_seats, 50)
        self.assertEqual(bus.bus_type, "SLEEPER")

    def test_edit_without_changing_plate_is_allowed(self):
        bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        url = reverse("transport:bus_edit", args=[bus.pk])
        response = self.client.post(url, self.valid_data())
        self.assertRedirects(response, self.list_url)

    def test_edit_to_existing_plate_is_blocked(self):
        Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        second = Bus.objects.create(name_or_plate="KAN-999-ZZ", total_seats=30)
        url = reverse("transport:bus_edit", args=[second.pk])
        response = self.client.post(url, self.valid_data(name_or_plate="LAG-123-XY"))
        self.assertEqual(response.status_code, 200)
        second.refresh_from_db()
        self.assertEqual(second.name_or_plate, "KAN-999-ZZ")

    def test_edit_unknown_bus_returns_404(self):
        response = self.client.get(reverse("transport:bus_edit", args=[9999]))
        self.assertEqual(response.status_code, 404)

    def test_toggle_switches_status_both_ways(self):
        bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        url = reverse("transport:bus_toggle", args=[bus.pk])
        response = self.client.post(url, follow=True)
        self.assertContains(response, "was deactivated")
        bus.refresh_from_db()
        self.assertFalse(bus.is_active)
        response = self.client.post(url, follow=True)
        self.assertContains(response, "was activated")
        bus.refresh_from_db()
        self.assertTrue(bus.is_active)

    def test_toggle_rejects_get_requests(self):
        bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        response = self.client.get(reverse("transport:bus_toggle", args=[bus.pk]))
        self.assertEqual(response.status_code, 405)

    def test_toggle_requires_login(self):
        bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        self.client.logout()
        response = self.client.post(reverse("transport:bus_toggle", args=[bus.pk]))
        self.assertEqual(response.status_code, 302)
        bus.refresh_from_db()
        self.assertTrue(bus.is_active)

    def test_toggle_blocked_for_non_admin(self):
        bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        self.client.force_login(self.normal)
        response = self.client.post(reverse("transport:bus_toggle", args=[bus.pk]))
        self.assertEqual(response.status_code, 403)
        bus.refresh_from_db()
        self.assertTrue(bus.is_active)

    def test_forms_need_csrf_token(self):
        strict_client = Client(enforce_csrf_checks=True)
        strict_client.force_login(self.admin)
        response = strict_client.post(self.create_url, self.valid_data())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Bus.objects.count(), 0)

class ScheduleViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("scheduleadmin", password="StrongPass123", is_staff=True)
        self.normal = User.objects.create_user("schedulepassenger", password="StrongPass123")
        self.client.force_login(self.admin)
        self.route = Route.objects.create(origin="Lagos", destination="Abuja")
        self.bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        self.list_url = reverse("transport:schedule_list")
        self.create_url = reverse("transport:schedule_create")

    def future_date(self, days=5):
        return timezone.localdate() + timedelta(days=days)

    def valid_data(self, **overrides):
        data = {
            "route": self.route.pk,
            "bus": self.bus.pk,
            "departure_date": self.future_date().isoformat(),
            "departure_time": "08:00",
            "fare": "25000",
        }
        data.update(overrides)
        return data

    def make_schedule(self, **overrides):
        data = {
            "route": self.route,
            "bus": self.bus,
            "departure_date": self.future_date(),
            "departure_time": time(8, 0),
            "fare": Decimal("25000.00"),
        }
        data.update(overrides)
        return Schedule.objects.create(**data)

    def booked(self, seats):
        return patch.object(Schedule, "booked_seats", new_callable=PropertyMock, return_value=seats)

    def test_anonymous_user_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_non_admin_gets_403(self):
        self.client.force_login(self.normal)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 403)

    def test_admin_can_open_list(self):
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "transport/schedule_list.html")

    def test_empty_list_shows_message(self):
        response = self.client.get(self.list_url)
        self.assertContains(response, "No schedules found.")

    def test_list_is_sorted_by_date_then_time(self):
        self.make_schedule(departure_date=self.future_date(7), departure_time=time(9, 0))
        self.make_schedule(departure_date=self.future_date(6), departure_time=time(10, 0))
        self.make_schedule(departure_date=self.future_date(6), departure_time=time(8, 0))
        response = self.client.get(self.list_url)
        order = [(s.departure_date, s.departure_time) for s in response.context["schedules"]]
        self.assertEqual(
            order,
            [
                (self.future_date(6), time(8, 0)),
                (self.future_date(6), time(10, 0)),
                (self.future_date(7), time(9, 0)),
            ],
        )

    def test_list_shows_seats_left(self):
        self.make_schedule()
        response = self.client.get(self.list_url)
        self.assertContains(response, "40 / 40")

    def test_list_shows_full_when_no_seats_left(self):
        self.make_schedule()
        with self.booked(40):
            response = self.client.get(self.list_url)
        self.assertContains(response, "0 / 40")
        self.assertContains(response, "Full")

    def test_list_marks_status_for_filtering(self):
        self.make_schedule()
        self.make_schedule(departure_time=time(9, 0), status=Schedule.Status.CANCELLED)
        self.make_schedule(departure_date=timezone.localdate() - timedelta(days=2))
        response = self.client.get(self.list_url)
        self.assertContains(response, 'data-status="scheduled"')
        self.assertContains(response, 'data-status="cancelled"')
        self.assertContains(response, 'data-status="departed"')

    def test_create_page_lists_only_active_routes_and_buses(self):
        inactive_route = Route.objects.create(origin="Kano", destination="Jos", is_active=False)
        inactive_bus = Bus.objects.create(name_or_plate="OLD-1", total_seats=20, is_active=False)
        response = self.client.get(self.create_url)
        form = response.context["form"]
        self.assertIn(self.route, form.fields["route"].queryset)
        self.assertNotIn(inactive_route, form.fields["route"].queryset)
        self.assertIn(self.bus, form.fields["bus"].queryset)
        self.assertNotIn(inactive_bus, form.fields["bus"].queryset)

    def test_create_page_warns_when_nothing_is_set_up(self):
        Route.objects.all().delete()
        Bus.objects.all().delete()
        response = self.client.get(self.create_url)
        self.assertContains(response, "at least one active route")

    def test_admin_can_create_schedule(self):
        response = self.client.post(self.create_url, self.valid_data())
        self.assertRedirects(response, self.list_url)
        schedule = Schedule.objects.get()
        self.assertEqual(schedule.fare, Decimal("25000.00"))
        self.assertEqual(schedule.status, Schedule.Status.SCHEDULED)

    def test_create_shows_success_message(self):
        response = self.client.post(self.create_url, self.valid_data(), follow=True)
        self.assertContains(response, "was added")

    def test_create_in_the_past_is_blocked(self):
        past = (timezone.localdate() - timedelta(days=1)).isoformat()
        response = self.client.post(self.create_url, self.valid_data(departure_date=past))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)
        self.assertContains(response, "must be in the future")

    def test_create_same_bus_at_same_time_is_blocked(self):
        self.make_schedule()
        response = self.client.post(self.create_url, self.valid_data())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 1)

    def test_create_with_inactive_route_is_blocked(self):
        self.route.is_active = False
        self.route.save()
        response = self.client.post(self.create_url, self.valid_data())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)

    def test_create_with_inactive_bus_is_blocked(self):
        self.bus.is_active = False
        self.bus.save()
        response = self.client.post(self.create_url, self.valid_data())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)

    def test_create_with_zero_fare_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(fare="0"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)

    def test_create_with_negative_fare_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(fare="-100"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)

    def test_create_with_non_number_fare_is_blocked(self):
        response = self.client.post(self.create_url, self.valid_data(fare="abc"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)

    def test_create_requires_route(self):
        response = self.client.post(self.create_url, self.valid_data(route=""))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)

    def test_admin_can_edit_schedule(self):
        schedule = self.make_schedule()
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        response = self.client.post(url, self.valid_data(fare="30000", departure_time="09:30"))
        self.assertRedirects(response, self.list_url)
        schedule.refresh_from_db()
        self.assertEqual(schedule.fare, Decimal("30000.00"))
        self.assertEqual(schedule.departure_time, time(9, 30))

    def test_edit_without_changes_is_allowed(self):
        schedule = self.make_schedule()
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        response = self.client.post(url, self.valid_data())
        self.assertRedirects(response, self.list_url)

    def test_edit_to_the_past_is_blocked(self):
        schedule = self.make_schedule()
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        past = (timezone.localdate() - timedelta(days=1)).isoformat()
        response = self.client.post(url, self.valid_data(departure_date=past))
        self.assertEqual(response.status_code, 200)
        schedule.refresh_from_db()
        self.assertEqual(schedule.departure_date, self.future_date())

    def test_edit_to_a_clashing_time_is_blocked(self):
        self.make_schedule()
        second = self.make_schedule(departure_time=time(10, 0))
        url = reverse("transport:schedule_edit", args=[second.pk])
        response = self.client.post(url, self.valid_data(departure_time="08:00"))
        self.assertEqual(response.status_code, 200)
        second.refresh_from_db()
        self.assertEqual(second.departure_time, time(10, 0))

    def test_edit_cancelled_schedule_is_blocked(self):
        schedule = self.make_schedule(status=Schedule.Status.CANCELLED)
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        response = self.client.get(url, follow=True)
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "can no longer be edited")

    def test_edit_departed_schedule_is_blocked(self):
        schedule = self.make_schedule(departure_date=timezone.localdate() - timedelta(days=2))
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        response = self.client.get(url, follow=True)
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "can no longer be edited")

    def test_edit_unknown_schedule_returns_404(self):
        response = self.client.get(reverse("transport:schedule_edit", args=[9999]))
        self.assertEqual(response.status_code, 404)

    def test_edit_keeps_an_inactive_bus_in_the_form(self):
        schedule = self.make_schedule()
        self.bus.is_active = False
        self.bus.save()
        response = self.client.get(reverse("transport:schedule_edit", args=[schedule.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.bus, response.context["form"].fields["bus"].queryset)

    def test_edit_with_bookings_shows_lock_notice(self):
        schedule = self.make_schedule()
        with self.booked(5):
            response = self.client.get(reverse("transport:schedule_edit", args=[schedule.pk]))
        self.assertContains(response, "already has bookings")

    def test_edit_with_bookings_changes_only_the_fare(self):
        other_route = Route.objects.create(origin="Kano", destination="Jos")
        schedule = self.make_schedule()
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        data = self.valid_data(
            route=other_route.pk,
            departure_date=self.future_date(9).isoformat(),
            departure_time="11:00",
            fare="30000",
        )
        with self.booked(5):
            response = self.client.post(url, data)
        self.assertRedirects(response, self.list_url)
        schedule.refresh_from_db()
        self.assertEqual(schedule.route, self.route)
        self.assertEqual(schedule.departure_date, self.future_date())
        self.assertEqual(schedule.departure_time, time(8, 0))
        self.assertEqual(schedule.fare, Decimal("30000.00"))

    def test_cancel_schedule(self):
        schedule = self.make_schedule()
        url = reverse("transport:schedule_cancel", args=[schedule.pk])
        response = self.client.post(url, follow=True)
        self.assertContains(response, "was cancelled")
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, Schedule.Status.CANCELLED)

    def test_cancel_rejects_get_requests(self):
        schedule = self.make_schedule()
        response = self.client.get(reverse("transport:schedule_cancel", args=[schedule.pk]))
        self.assertEqual(response.status_code, 405)

    def test_cancel_twice_shows_error(self):
        schedule = self.make_schedule()
        url = reverse("transport:schedule_cancel", args=[schedule.pk])
        self.client.post(url)
        response = self.client.post(url, follow=True)
        self.assertContains(response, "already cancelled")

    def test_cancel_departed_schedule_is_blocked(self):
        schedule = self.make_schedule(departure_date=timezone.localdate() - timedelta(days=2))
        url = reverse("transport:schedule_cancel", args=[schedule.pk])
        response = self.client.post(url, follow=True)
        self.assertContains(response, "already departed")
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, Schedule.Status.SCHEDULED)

    def test_cancel_is_blocked_when_seats_are_booked(self):
        schedule = self.make_schedule()
        url = reverse("transport:schedule_cancel", args=[schedule.pk])
        with self.booked(5):
            response = self.client.post(url, follow=True)
        self.assertContains(response, "5 booked seat")
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, Schedule.Status.SCHEDULED)

    def test_cancel_requires_login(self):
        schedule = self.make_schedule()
        self.client.logout()
        response = self.client.post(reverse("transport:schedule_cancel", args=[schedule.pk]))
        self.assertEqual(response.status_code, 302)
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, Schedule.Status.SCHEDULED)

    def test_cancel_blocked_for_non_admin(self):
        schedule = self.make_schedule()
        self.client.force_login(self.normal)
        response = self.client.post(reverse("transport:schedule_cancel", args=[schedule.pk]))
        self.assertEqual(response.status_code, 403)
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, Schedule.Status.SCHEDULED)

    def test_forms_need_csrf_token(self):
        strict_client = Client(enforce_csrf_checks=True)
        strict_client.force_login(self.admin)
        response = strict_client.post(self.create_url, self.valid_data())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Schedule.objects.count(), 0)

class AccessControlTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("accessadmin", password="StrongPass123", is_staff=True)
        self.normal = User.objects.create_user("accesspassenger", password="StrongPass123")
        self.route = Route.objects.create(origin="Lagos", destination="Abuja")
        self.bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        self.schedule = build_schedule(route=self.route, bus=self.bus)
        self.schedule.save()
        self.urls = [
            reverse("transport:route_list"),
            reverse("transport:route_create"),
            reverse("transport:route_edit", args=[self.route.pk]),
            reverse("transport:route_toggle", args=[self.route.pk]),
            reverse("transport:bus_list"),
            reverse("transport:bus_create"),
            reverse("transport:bus_edit", args=[self.bus.pk]),
            reverse("transport:bus_toggle", args=[self.bus.pk]),
            reverse("transport:schedule_list"),
            reverse("transport:schedule_create"),
            reverse("transport:schedule_edit", args=[self.schedule.pk]),
            reverse("transport:schedule_cancel", args=[self.schedule.pk]),
        ]

    def assert_nothing_changed(self):
        self.route.refresh_from_db()
        self.bus.refresh_from_db()
        self.schedule.refresh_from_db()
        self.assertTrue(self.route.is_active)
        self.assertTrue(self.bus.is_active)
        self.assertEqual(self.schedule.status, Schedule.Status.SCHEDULED)
        self.assertEqual(Route.objects.count(), 1)
        self.assertEqual(Bus.objects.count(), 1)
        self.assertEqual(Schedule.objects.count(), 1)

    def test_anonymous_user_is_redirected_from_every_page(self):
        for url in self.urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/admin/login/", response["Location"])

    def test_anonymous_post_changes_nothing(self):
        for url in self.urls:
            with self.subTest(url=url):
                response = self.client.post(url)
                self.assertEqual(response.status_code, 302)
        self.assert_nothing_changed()

    def test_non_admin_is_denied_on_every_page(self):
        self.client.force_login(self.normal)
        for url in self.urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url).status_code, 403)
        self.assert_nothing_changed()

    def test_superuser_is_allowed(self):
        boss = User.objects.create_user("boss", password="StrongPass123", is_superuser=True)
        self.client.force_login(boss)
        response = self.client.get(reverse("transport:route_list"))
        self.assertEqual(response.status_code, 200)

    def test_inactive_admin_is_treated_as_logged_out(self):
        gone = User.objects.create_user("gone", password="StrongPass123", is_staff=True, is_active=False)
        self.client.force_login(gone)
        response = self.client.get(reverse("transport:route_list"))
        self.assertEqual(response.status_code, 302)

    def test_admin_get_on_action_urls_is_rejected(self):
        self.client.force_login(self.admin)
        actions = [
            ("route_toggle", self.route.pk),
            ("bus_toggle", self.bus.pk),
            ("schedule_cancel", self.schedule.pk),
        ]
        for name, pk in actions:
            with self.subTest(name=name):
                response = self.client.get(reverse(f"transport:{name}", args=[pk]))
                self.assertEqual(response.status_code, 405)
        self.assert_nothing_changed()

    def test_action_urls_return_404_for_unknown_records(self):
        self.client.force_login(self.admin)
        for name in ["route_toggle", "bus_toggle", "schedule_cancel"]:
            with self.subTest(name=name):
                response = self.client.post(reverse(f"transport:{name}", args=[9999]))
                self.assertEqual(response.status_code, 404)


class SupportAdminTests(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_user(
            "superadmin", email="superadmin@example.com", password="StrongPass123", is_superuser=True
        )
        self.support_admin = User.objects.create_user(
            "existing-admin", email="existing@example.com", password="StrongPass123", is_staff=True
        )
        self.create_url = reverse("transport:support_admin_create")
        self.client.force_login(self.superadmin)

    def support_admin_data(self, **overrides):
        data = {
            "full_name": "Mercy Support",
            "email": "mercy.support@example.com",
            "phone": "+2348012345678",
            "password1": "A-strong-support-password-98",
            "password2": "A-strong-support-password-98",
        }
        data.update(overrides)
        return data

    def test_superadmin_creates_unverified_staff_and_sends_verification_code(self):
        with patch("accounts.otp._send_code_email") as send_code:
            response = self.client.post(self.create_url, self.support_admin_data())

        self.assertRedirects(
            response, reverse("transport:user_list"), fetch_redirect_response=False
        )
        user = User.objects.get(email="mercy.support@example.com")
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.profile.is_email_verified)
        self.assertTrue(
            EmailOTP.objects.filter(user=user, purpose=EmailOTP.Purpose.VERIFY).exists()
        )
        send_code.assert_called_once()

    def test_unverified_support_admin_cannot_sign_in_or_access_dashboard(self):
        with patch("accounts.otp._send_code_email"):
            self.client.post(self.create_url, self.support_admin_data())
        self.client.logout()

        response = self.client.post(
            reverse("accounts:login"),
            {"email": "mercy.support@example.com", "password": "A-strong-support-password-98"},
        )
        self.assertRedirects(
            response, reverse("accounts:verify_email"), fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", self.client.session)

        user = User.objects.get(email="mercy.support@example.com")
        self.client.force_login(user)
        response = self.client.get(reverse("transport:index"))
        self.assertRedirects(
            response, reverse("accounts:verify_email"), fetch_redirect_response=False
        )
        self.assertEqual(self.client.session["verify_email"], user.email)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_support_admin_cannot_create_or_promote_an_admin(self):
        self.client.force_login(self.support_admin)
        response = self.client.get(self.create_url)
        self.assertEqual(response.status_code, 403)

        passenger = User.objects.create_user("passenger", password="StrongPass123")
        response = self.client.post(reverse("transport:user_toggle_role", args=[passenger.pk]))
        self.assertRedirects(
            response, reverse("transport:user_list"), fetch_redirect_response=False
        )
        passenger.refresh_from_db()
        self.assertFalse(passenger.is_staff)


class InputAbuseTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("abuseadmin", password="StrongPass123", is_staff=True)
        self.client.force_login(self.admin)
        self.route_url = reverse("transport:route_create")
        self.bus_url = reverse("transport:bus_create")

    def route_data(self, **overrides):
        data = {
            "origin": "Lagos",
            "destination": "Abuja",
            "duration_estimate": "",
            "description": "",
            "is_active": "on",
        }
        data.update(overrides)
        return data

    def bus_data(self, **overrides):
        data = {
            "name_or_plate": "LAG-123-XY",
            "bus_type": "STANDARD",
            "total_seats": "40",
            "is_active": "on",
        }
        data.update(overrides)
        return data

    def test_route_name_over_100_characters_is_blocked(self):
        response = self.client.post(self.route_url, self.route_data(origin="A" * 101))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Route.objects.count(), 0)

    def test_route_name_of_exactly_100_characters_is_allowed(self):
        response = self.client.post(self.route_url, self.route_data(origin="A" * 100))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Route.objects.count(), 1)

    def test_route_name_of_only_spaces_is_blocked(self):
        response = self.client.post(self.route_url, self.route_data(origin="     "))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Route.objects.count(), 0)

    def test_route_with_accented_name_is_saved_and_shown(self):
        response = self.client.post(self.route_url, self.route_data(origin="Ìbàdàn"), follow=True)
        self.assertEqual(Route.objects.count(), 1)
        self.assertContains(response, "Ìbàdàn")

    def test_script_tag_in_route_name_is_escaped(self):
        Route.objects.create(origin="<script>alert(1)</script>", destination="Abuja")
        response = self.client.get(reverse("transport:route_list"))
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_quote_in_bus_name_cannot_break_out_of_html(self):
        Bus.objects.create(name_or_plate='x" onmouseover="alert(1)', total_seats=10)
        response = self.client.get(reverse("transport:bus_list"))
        self.assertNotContains(response, 'onmouseover="alert(1)"')
        self.assertContains(response, "x&quot; onmouseover=&quot;alert(1)")
        raw_quote = chr(34)
        self.assertNotContains(response, "x" + raw_quote + " onmouseover")

    def test_special_characters_in_search_are_treated_as_plain_text(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        for text in ["%", "%%%", "_", "\\", "'", '"', "<>"]:
            with self.subTest(text=text):
                response = self.client.get(reverse("transport:route_list"), {"q": text})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.context["routes"]), 0)

    def test_very_long_search_text_does_not_crash(self):
        response = self.client.get(reverse("transport:route_list"), {"q": "a" * 2000})
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("transport:bus_list"), {"q": "a" * 2000})
        self.assertEqual(response.status_code, 200)

    def test_unknown_route_status_filter_is_ignored(self):
        Route.objects.create(origin="Lagos", destination="Abuja")
        Route.objects.create(origin="Kano", destination="Jos", is_active=False)
        response = self.client.get(reverse("transport:route_list"), {"status": "hacker"})
        self.assertEqual(len(response.context["routes"]), 2)

    def test_unknown_bus_type_filter_is_ignored(self):
        Bus.objects.create(name_or_plate="AAA-1", total_seats=10)
        Bus.objects.create(name_or_plate="BBB-2", total_seats=10, bus_type="LUXURY")
        response = self.client.get(reverse("transport:bus_list"), {"type": "TRAIN"})
        self.assertEqual(len(response.context["buses"]), 2)

    def test_bus_with_decimal_seats_is_blocked(self):
        response = self.client.post(self.bus_url, self.bus_data(total_seats="40.5"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_bus_with_huge_seat_number_is_blocked(self):
        response = self.client.post(self.bus_url, self.bus_data(total_seats="99999999999"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_bus_with_one_seat_is_allowed(self):
        response = self.client.post(self.bus_url, self.bus_data(total_seats="1"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Bus.objects.get().total_seats, 1)

    def test_bus_name_of_only_spaces_is_blocked(self):
        response = self.client.post(self.bus_url, self.bus_data(name_or_plate="     "))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 0)

    def test_double_submit_creates_only_one_route(self):
        self.client.post(self.route_url, self.route_data())
        response = self.client.post(self.route_url, self.route_data())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Route.objects.count(), 1)

    def test_double_submit_creates_only_one_bus(self):
        self.client.post(self.bus_url, self.bus_data())
        response = self.client.post(self.bus_url, self.bus_data())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bus.objects.count(), 1)


class ScheduleEdgeCaseTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("edgeadmin", password="StrongPass123", is_staff=True)
        self.client.force_login(self.admin)
        self.route = Route.objects.create(origin="Lagos", destination="Abuja")
        self.bus = Bus.objects.create(name_or_plate="LAG-123-XY", total_seats=40)
        self.create_url = reverse("transport:schedule_create")
        self.list_url = reverse("transport:schedule_list")

    def day(self, days=5):
        return timezone.localdate() + timedelta(days=days)

    def valid_data(self, **overrides):
        data = {
            "route": self.route.pk,
            "bus": self.bus.pk,
            "departure_date": self.day().isoformat(),
            "departure_time": "08:00",
            "fare": "25000",
        }
        data.update(overrides)
        return data

    def make_schedule(self, **overrides):
        data = {
            "route": self.route,
            "bus": self.bus,
            "departure_date": self.day(),
            "departure_time": time(8, 0),
            "fare": Decimal("25000.00"),
        }
        data.update(overrides)
        return Schedule.objects.create(**data)

    def assert_blocked(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 0)

    def test_fare_of_one_cent_is_allowed(self):
        response = self.client.post(self.create_url, self.valid_data(fare="0.01"))
        self.assertRedirects(response, self.list_url)

    def test_largest_allowed_fare_is_saved(self):
        self.client.post(self.create_url, self.valid_data(fare="99999999.99"))
        self.assertEqual(Schedule.objects.get().fare, Decimal("99999999.99"))

    def test_fare_with_too_many_digits_is_blocked(self):
        self.assert_blocked(self.client.post(self.create_url, self.valid_data(fare="123456789012")))

    def test_fare_with_three_decimals_is_blocked(self):
        self.assert_blocked(self.client.post(self.create_url, self.valid_data(fare="100.555")))

    def test_missing_fare_is_blocked(self):
        self.assert_blocked(self.client.post(self.create_url, self.valid_data(fare="")))

    def test_impossible_date_is_blocked(self):
        self.assert_blocked(self.client.post(self.create_url, self.valid_data(departure_date="2026-13-45")))

    def test_missing_date_is_blocked(self):
        self.assert_blocked(self.client.post(self.create_url, self.valid_data(departure_date="")))

    def test_impossible_time_is_blocked(self):
        self.assert_blocked(self.client.post(self.create_url, self.valid_data(departure_time="25:99")))

    def test_missing_time_is_blocked(self):
        self.assert_blocked(self.client.post(self.create_url, self.valid_data(departure_time="")))

    def test_date_far_in_the_future_is_allowed(self):
        far = (timezone.localdate() + timedelta(days=365 * 70)).isoformat()
        response = self.client.post(self.create_url, self.valid_data(departure_date=far))
        self.assertRedirects(response, self.list_url)

    def test_departure_one_minute_ago_is_blocked(self):
        moment = timezone.localtime() - timedelta(minutes=1)
        data = self.valid_data(
            departure_date=moment.date().isoformat(),
            departure_time=moment.strftime("%H:%M"),
        )
        self.assert_blocked(self.client.post(self.create_url, data))

    def test_departure_one_hour_ahead_is_allowed(self):
        moment = timezone.localtime() + timedelta(hours=1)
        data = self.valid_data(
            departure_date=moment.date().isoformat(),
            departure_time=moment.strftime("%H:%M"),
        )
        response = self.client.post(self.create_url, data)
        self.assertRedirects(response, self.list_url)

    def test_two_buses_can_leave_at_the_same_time(self):
        self.make_schedule()
        other = Bus.objects.create(name_or_plate="KAN-999-ZZ", total_seats=30)
        response = self.client.post(self.create_url, self.valid_data(bus=other.pk))
        self.assertRedirects(response, self.list_url)
        self.assertEqual(Schedule.objects.count(), 2)

    def test_same_bus_can_run_on_two_different_days(self):
        self.make_schedule()
        response = self.client.post(
            self.create_url, self.valid_data(departure_date=self.day(6).isoformat())
        )
        self.assertRedirects(response, self.list_url)
        self.assertEqual(Schedule.objects.count(), 2)

    def test_double_submit_creates_only_one_schedule(self):
        self.client.post(self.create_url, self.valid_data())
        response = self.client.post(self.create_url, self.valid_data())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Schedule.objects.count(), 1)

    def test_deactivated_route_still_allows_a_fare_edit(self):
        schedule = self.make_schedule()
        self.route.is_active = False
        self.route.save()
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        response = self.client.post(url, self.valid_data(fare="31000"))
        self.assertRedirects(response, self.list_url)
        schedule.refresh_from_db()
        self.assertEqual(schedule.fare, Decimal("31000.00"))

    def test_posting_an_edit_to_a_cancelled_schedule_changes_nothing(self):
        schedule = self.make_schedule(status=Schedule.Status.CANCELLED)
        url = reverse("transport:schedule_edit", args=[schedule.pk])
        response = self.client.post(url, self.valid_data(fare="99999"))
        self.assertEqual(response.status_code, 302)
        schedule.refresh_from_db()
        self.assertEqual(schedule.fare, Decimal("25000.00"))

    def test_deactivating_a_route_keeps_its_schedules_but_stops_booking(self):
        schedule = self.make_schedule()
        self.assertTrue(Schedule.objects.get(pk=schedule.pk).is_bookable)
        self.client.post(reverse("transport:route_toggle", args=[self.route.pk]))
        schedule = Schedule.objects.get(pk=schedule.pk)
        self.assertFalse(schedule.is_bookable)
        self.assertEqual(Schedule.objects.count(), 1)

    def test_deactivating_a_bus_keeps_its_schedules_but_stops_booking(self):
        schedule = self.make_schedule()
        self.client.post(reverse("transport:bus_toggle", args=[self.bus.pk]))
        schedule = Schedule.objects.get(pk=schedule.pk)
        self.assertFalse(schedule.is_bookable)
        self.assertEqual(Schedule.objects.count(), 1)

    def test_html_in_route_name_is_escaped_on_the_schedule_pages(self):
        evil = Route.objects.create(origin="<script>alert(1)</script>", destination="Abuja")
        self.make_schedule(route=evil)
        response = self.client.get(self.list_url)
        self.assertNotContains(response, "<script>alert(1)</script>")
        response = self.client.get(self.create_url)
        self.assertNotContains(response, "<script>alert(1)</script>")


class SeatsEdgeCaseTests(TestCase):
    def test_seats_left_never_goes_below_zero(self):
        schedule = build_schedule()
        schedule.save()
        with patch.object(Schedule, "booked_seats", new_callable=PropertyMock, return_value=50):
            self.assertEqual(schedule.seats_left, 0)
            self.assertFalse(schedule.is_bookable)

    def test_one_seat_bus_has_one_seat_left(self):
        bus = Bus.objects.create(name_or_plate="ONE-1", total_seats=1)
        schedule = build_schedule(bus=bus)
        schedule.save()
        self.assertEqual(schedule.seats_left, 1)
        self.assertTrue(schedule.is_bookable)

    def test_one_seat_bus_is_full_after_one_booking(self):
        bus = Bus.objects.create(name_or_plate="ONE-1", total_seats=1)
        schedule = build_schedule(bus=bus)
        schedule.save()
        with patch.object(Schedule, "booked_seats", new_callable=PropertyMock, return_value=1):
            self.assertEqual(schedule.seats_left, 0)
            self.assertFalse(schedule.is_bookable)

    def test_schedule_that_has_departed_is_not_bookable(self):
        schedule = build_schedule(departure_date=timezone.localdate() - timedelta(days=1))
        schedule.save()
        self.assertTrue(schedule.has_departed)
        self.assertFalse(schedule.is_bookable)


class QueryCountTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("queryadmin", password="StrongPass123", is_staff=True)
        self.client.force_login(self.admin)

    def count_queries(self, url):
        with CaptureQueriesContext(connection) as context:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return len(context)

    def make_schedules(self, route, start, stop):
        for number in range(start, stop):
            bus = Bus.objects.create(name_or_plate=f"BUS-{number}", total_seats=40)
            Schedule.objects.create(
                route=route,
                bus=bus,
                departure_date=timezone.localdate() + timedelta(days=5),
                departure_time=time(8, 0),
                fare=Decimal("1000.00"),
            )

    def test_route_list_query_count_does_not_grow(self):
        for number in range(3):
            Route.objects.create(origin=f"City {number}", destination="Hub")
        url = reverse("transport:route_list")
        few = self.count_queries(url)
        for number in range(3, 30):
            Route.objects.create(origin=f"City {number}", destination="Hub")
        self.assertEqual(few, self.count_queries(url))

    def test_bus_list_query_count_does_not_grow(self):
        for number in range(3):
            Bus.objects.create(name_or_plate=f"BUS-{number}", total_seats=40)
        url = reverse("transport:bus_list")
        few = self.count_queries(url)
        for number in range(3, 30):
            Bus.objects.create(name_or_plate=f"BUS-{number}", total_seats=40)
        self.assertEqual(few, self.count_queries(url))

    def test_schedule_list_query_count_does_not_grow(self):
        route = Route.objects.create(origin="Lagos", destination="Abuja")
        self.make_schedules(route, 0, 3)
        url = reverse("transport:schedule_list")
        few = self.count_queries(url)
        self.make_schedules(route, 3, 30)
        self.assertEqual(few, self.count_queries(url))