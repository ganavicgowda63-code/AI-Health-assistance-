"""Request shapes of the live map search (pharmacies, clinics and other places near a position or a typed place)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

REGIONS = {"ANY", "IN", "US", "CA", "GB", "EU", "AU"}
Kind = Literal["hospital", "clinic", "pharmacy", "dentist", "laboratory", "blood_bank"]


class Location(BaseModel):
    """The device position, as the browser's Geolocation API reports it. Used for this one request: never stored or logged."""
    model_config = ConfigDict(extra="forbid")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def not_null_island(self):
        if self.lat == 0 and self.lon == 0:                   # what failed location lookups usually return
            raise ValueError("coordinates 0,0 are not a real position")
        return self


class NearbyRequest(BaseModel):
    """Either a position (from the browser) or a place name / PIN code typed by the user."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    location: Location | None = None
    place: str | None = Field(default=None, min_length=2, max_length=120)
    kind: Kind = "hospital"
    limit: int = Field(default=5, ge=1, le=10)
    emergency: bool = False                                   # rank hospitals with an emergency department first
    region: str = "ANY"

    @field_validator("region")
    @classmethod
    def known_region(cls, v: str) -> str:
        v = (v or "ANY").upper()
        if v not in REGIONS:
            raise ValueError(f"region must be one of {sorted(REGIONS)}")
        return v

    @model_validator(mode="after")
    def one_way_to_locate(self):
        if (self.location is None) == (self.place is None):
            raise ValueError("send either 'location' or 'place'")
        return self
