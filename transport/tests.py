from datetime import time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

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