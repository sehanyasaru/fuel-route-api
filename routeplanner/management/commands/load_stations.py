"""Load the provided fuel price CSV into the database, with coordinates.

    python manage.py load_stations [--csv data/fuel_prices.csv]

* keeps US stations only (the file also lists Canadian ones)
* merges duplicate rows for the same OPIS Truckstop ID (averaging their prices)
* places each station at its city's coordinates using the offline gazetteer
  (data/us_cities.csv), so no geocoding API is needed, ever
Idempotent: re-running replaces the table.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from routeplanner.models import FuelStation
from routeplanner.services.geocoding import US_STATES, lookup_city
from routeplanner.services.stations import reset_index


class Command(BaseCommand):
    help = "Load fuel stations (with offline-geocoded coordinates) from the price CSV."

    def add_arguments(self, parser):
        parser.add_argument("--csv", default=str(Path(settings.BASE_DIR) / "data" / "fuel_prices.csv"))

    def handle(self, *args, **opts):
        path = Path(opts["csv"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")

        groups: dict[int, list[dict]] = defaultdict(list)
        skipped_non_us = 0
        with open(path, newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                state = row["State"].strip().upper()
                if state not in US_STATES:
                    skipped_non_us += 1
                    continue
                groups[int(row["OPIS Truckstop ID"])].append(row)

        stations, unlocated = [], []
        for opis_id, rows in groups.items():
            first = rows[0]
            city, state = first["City"].strip(), first["State"].strip().upper()
            hit = lookup_city(city, state)
            if not hit:
                unlocated.append(f"{city}, {state}")
                continue
            prices = [float(r["Retail Price"]) for r in rows]
            stations.append(FuelStation(
                opis_id=opis_id,
                name=first["Truckstop Name"].strip(),
                address=first["Address"].strip(),
                city=city,
                state=state,
                rack_id=int(first["Rack ID"]) if first["Rack ID"].strip() else None,
                retail_price=round(sum(prices) / len(prices), 3),
                latitude=hit[0],
                longitude=hit[1],
                price_records=len(rows),
            ))

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)
        reset_index()

        self.stdout.write(self.style.SUCCESS(
            f"Loaded {len(stations):,} US stations "
            f"({sum(len(v) for v in groups.values()):,} US price rows merged by OPIS ID; "
            f"{skipped_non_us} non-US rows skipped; {len(unlocated)} stations without coordinates)."))
        if unlocated:
            self.stdout.write(f"Unlocated: {', '.join(sorted(set(unlocated))[:20])}")
