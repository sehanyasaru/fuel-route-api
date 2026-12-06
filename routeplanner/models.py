from django.db import models


class FuelStation(models.Model):
    """One truck stop from the provided price list, located at its city's coordinates.

    The source file has no coordinates, so `load_stations` places each station at
    the centre of its city (offline gazetteer). Duplicate price rows for the same
    OPIS ID are averaged into one station.
    """

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(null=True, blank=True)
    retail_price = models.DecimalField(max_digits=6, decimal_places=3)
    latitude = models.FloatField()
    longitude = models.FloatField()
    price_records = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["opis_id"]
        indexes = [models.Index(fields=["latitude", "longitude"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.city}, {self.state}) ${self.retail_price}"
