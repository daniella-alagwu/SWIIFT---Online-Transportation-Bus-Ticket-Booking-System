
from django.core.management.base import BaseCommand
from django.db import transaction

from ...models import Route, Bus


class Command(BaseCommand):
    help = "Populate SWIIFT with sample transport routes and buses"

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
    ]

    buses = [
        ("SWIIFT-DEMO-001", Bus.BusType.STANDARD, 30),
        ("SWIIFT-DEMO-002", Bus.BusType.STANDARD, 30),
        ("SWIIFT-DEMO-003", Bus.BusType.STANDARD, 35),
        ("SWIIFT-DEMO-004", Bus.BusType.STANDARD, 35),
        ("SWIIFT-DEMO-005", Bus.BusType.LUXURY, 40),
        ("SWIIFT-DEMO-006", Bus.BusType.LUXURY, 40),
        ("SWIIFT-DEMO-007", Bus.BusType.LUXURY, 45),
        ("SWIIFT-DEMO-008", Bus.BusType.SLEEPER, 30),
        ("SWIIFT-DEMO-009", Bus.BusType.SLEEPER, 35),
        ("SWIIFT-DEMO-010", Bus.BusType.STANDARD, 50),
        ("SWIIFT-DEMO-011", Bus.BusType.STANDARD, 50),
        ("SWIIFT-DEMO-012", Bus.BusType.LUXURY, 45),
    ]

    @transaction.atomic
    def handle(self, *args, **options):
        routes_created = 0
        routes_existing = 0

        buses_created = 0
        buses_existing = 0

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

            if created:
                buses_created += 1
                self.stdout.write(
                    self.style.SUCCESS(f"Created bus: {bus}")
                )
            else:
                buses_existing += 1
                self.stdout.write(f"Bus already exists: {bus}")

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Transport data population complete."))
        self.stdout.write(f"Routes created: {routes_created}")
        self.stdout.write(f"Routes already existing: {routes_existing}")
        self.stdout.write(f"Buses created: {buses_created}")
        self.stdout.write(f"Buses already existing: {buses_existing}")
