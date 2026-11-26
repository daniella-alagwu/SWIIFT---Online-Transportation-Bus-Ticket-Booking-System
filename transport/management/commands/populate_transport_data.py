from datetime import time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from ...models import Bus, Route, Schedule


class Command(BaseCommand):
    help = "Populate SWIIFT with 30 sample transport routes, 30 numbered buses, and 30 schedules"

    routes = [
        ("Lagos", "Abuja", "10 hours", "Intercity route connecting Lagos and Abuja."),
        ("Lagos", "Ibadan", "2 hours", "Route connecting Lagos and Ibadan."),
        ("Lagos", "Port Harcourt", "8 hours", "Route connecting Lagos and Port Harcourt."),
        ("Lagos", "Benin City", "5 hours", "Route connecting Lagos and Benin City."),
        ("Lagos", "Warri", "6 hours", "Route connecting Lagos and Warri."),
        ("Lagos", "Enugu", "8 hours", "Route connecting Lagos and Enugu."),
        ("Lagos", "Owerri", "7 hours", "Route connecting Lagos and Owerri."),
        ("Lagos", "Onitsha", "6 hours", "Route connecting Lagos and Onitsha."),
        ("Lagos", "Asaba", "6 hours", "Route connecting Lagos and Asaba."),
        ("Lagos", "Akure", "5 hours", "Route connecting Lagos and Akure."),
        ("Lagos", "Abeokuta", "2 hours", "Route connecting Lagos and Abeokuta."),
        ("Lagos", "Ilorin", "5 hours", "Route connecting Lagos and Ilorin."),
        ("Lagos", "Osogbo", "4 hours", "Route connecting Lagos and Osogbo."),
        ("Lagos", "Kaduna", "12 hours", "Route connecting Lagos and Kaduna."),
        ("Lagos", "Kano", "15 hours", "Route connecting Lagos and Kano."),
        ("Abuja", "Port Harcourt", "8 hours", "Route connecting Abuja and Port Harcourt."),
        ("Abuja", "Enugu", "6 hours", "Route connecting Abuja and Enugu."),
        ("Abuja", "Jos", "4 hours", "Route connecting Abuja and Jos."),
        ("Abuja", "Kaduna", "3 hours", "Route connecting Abuja and Kaduna."),
        ("Abuja", "Kano", "5 hours", "Route connecting Abuja and Kano."),
        ("Ibadan", "Benin City", "4 hours", "Route connecting Ibadan and Benin City."),
        ("Benin City", "Port Harcourt", "4 hours", "Route connecting Benin City and Port Harcourt."),
        ("Enugu", "Owerri", "2 hours", "Route connecting Enugu and Owerri."),
        ("Onitsha", "Asaba", "1 hour", "Route connecting Onitsha and Asaba."),
        ("Warri", "Benin City", "2 hours", "Route connecting Warri and Benin City."),
        ("Lagos", "Calabar", "11 hours", "Route connecting Lagos and Calabar."),
        ("Lagos", "Uyo", "9 hours", "Route connecting Lagos and Uyo."),
        ("Abuja", "Lokoja", "3 hours", "Route connecting Abuja and Lokoja."),
        ("Abuja", "Makurdi", "5 hours", "Route connecting Abuja and Makurdi."),
        ("Port Harcourt", "Uyo", "2 hours", "Route connecting Port Harcourt and Uyo."),
    ]

    buses = [
        ("Bus 1 (ABC-123AA)", Bus.BusType.STANDARD, 30),
        ("Bus 2 (KJA-456BC)", Bus.BusType.LUXURY, 40),
        ("Bus 3 (LND-789CD)", Bus.BusType.SLEEPER, 30),
        ("Bus 4 (MUS-234DE)", Bus.BusType.STANDARD, 35),
        ("Bus 5 (EKY-567EF)", Bus.BusType.LUXURY, 40),
        ("Bus 6 (GGE-890FG)", Bus.BusType.SLEEPER, 32),
        ("Bus 7 (FST-123GH)", Bus.BusType.STANDARD, 14),
        ("Bus 8 (APP-456JK)", Bus.BusType.LUXURY, 45),
        ("Bus 9 (RSH-789KL)", Bus.BusType.SLEEPER, 35),
        ("Bus 10 (JJJ-234LM)", Bus.BusType.STANDARD, 50),
        ("Bus 11 (ABJ-567MN)", Bus.BusType.LUXURY, 45),
        ("Bus 12 (KTU-890NP)", Bus.BusType.SLEEPER, 28),
        ("Bus 13 (LSR-321QR)", Bus.BusType.STANDARD, 18),
        ("Bus 14 (OYO-654ST)", Bus.BusType.LUXURY, 32),
        ("Bus 15 (ENU-987UV)", Bus.BusType.SLEEPER, 30),
        ("Bus 16 (KAN-432WX)", Bus.BusType.STANDARD, 30),
        ("Bus 17 (IMO-765YZ)", Bus.BusType.LUXURY, 32),
        ("Bus 18 (DEL-876AB)", Bus.BusType.SLEEPER, 28),
        ("Bus 19 (OGW-234CD)", Bus.BusType.STANDARD, 35),
        ("Bus 20 (OSU-567EF)", Bus.BusType.LUXURY, 40),
        ("Bus 21 (BEN-890GH)", Bus.BusType.SLEEPER, 35),
        ("Bus 22 (EKT-123JK)", Bus.BusType.STANDARD, 14),
        ("Bus 23 (KAD-456LM)", Bus.BusType.LUXURY, 45),
        ("Bus 24 (PLT-789NP)", Bus.BusType.SLEEPER, 30),
        ("Bus 25 (NGR-234QR)", Bus.BusType.STANDARD, 50),
        ("Bus 26 (LAG-567ST)", Bus.BusType.LUXURY, 36),
        ("Bus 27 (PHC-890UV)", Bus.BusType.SLEEPER, 32),
        ("Bus 28 (ABA-321WX)", Bus.BusType.STANDARD, 18),
        ("Bus 29 (ILR-654YZ)", Bus.BusType.LUXURY, 40),
        ("Bus 30 (MIN-987AB)", Bus.BusType.SLEEPER, 28),
    ]

    departure_slots = [
        time(7, 0),
        time(8, 30),
        time(10, 0),
        time(13, 30),
        time(19, 30),
    ]

    fare_by_type = {
        Bus.BusType.STANDARD: Decimal("14000.00"),
        Bus.BusType.LUXURY: Decimal("25000.00"),
        Bus.BusType.SLEEPER: Decimal("34000.00"),
    }

    @transaction.atomic
    def handle(self, *args, **options):
        routes_created = 0
        routes_existing = 0

        buses_created = 0
        buses_existing = 0

        schedules_created = 0
        schedules_existing = 0

        route_objects = []
        bus_objects = []

        for origin, destination, duration, description in self.routes:
            route, created = Route.objects.get_or_create(
                origin=origin,
                destination=destination,
                defaults={
                    "duration_estimate": duration,
                    "description": description,
                    "is_active": True,
                },
            )
            route_objects.append(route)

            if created:
                routes_created += 1
                self.stdout.write(
                    self.style.SUCCESS(f"Created route: {route}")
                )
            else:
                routes_existing += 1
                self.stdout.write(f"Route already exists: {route}")

        for name, bus_type, seats in self.buses:
            bus, created = Bus.objects.get_or_create(
                name_or_plate=name,
                defaults={
                    "bus_type": bus_type,
                    "total_seats": seats,
                    "is_active": True,
                },
            )
            bus_objects.append(bus)

            if created:
                buses_created += 1
                self.stdout.write(
                    self.style.SUCCESS(f"Created bus: {bus}")
                )
            else:
                buses_existing += 1
                self.stdout.write(f"Bus already exists: {bus}")

        base_date = timezone.localdate()

        for idx, bus in enumerate(bus_objects):
            route = route_objects[idx % len(route_objects)]
            days_ahead = (idx // 6) + 1
            dep_date = base_date + timedelta(days=days_ahead)
            dep_time = self.departure_slots[idx % len(self.departure_slots)]
            fare = self.fare_by_type[bus.bus_type]

            schedule, created = Schedule.objects.get_or_create(
                bus=bus,
                departure_date=dep_date,
                departure_time=dep_time,
                defaults={
                    "route": route,
                    "fare": fare,
                    "status": Schedule.Status.SCHEDULED,
                },
            )

            if created:
                schedules_created += 1
                self.stdout.write(
                    self.style.SUCCESS(f"Created schedule: {schedule}")
                )
            else:
                schedules_existing += 1
                self.stdout.write(f"Schedule already exists: {schedule}")

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Transport data population complete."))
        self.stdout.write(f"Routes created: {routes_created}")
        self.stdout.write(f"Routes already existing: {routes_existing}")
        self.stdout.write(f"Buses created: {buses_created}")
        self.stdout.write(f"Buses already existing: {buses_existing}")
        self.stdout.write(f"Schedules created: {schedules_created}")
        self.stdout.write(f"Schedules already existing: {schedules_existing}")
