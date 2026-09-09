"""Synchronize the Minsk OpenStreetMap car-wash catalog into CarWash.

The command is intentionally manual. It never runs as part of application startup.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select

import app.db.models  # noqa: F401
from app.core.database import SessionFactory
from app.modules.car_washes.models import CarWash, CatalogSyncRun

SOURCE = "openstreetmap"
DEFAULT_OVERPASS_ENDPOINT = "https://overpass-api.de/api/interpreter"
MIN_LATITUDE = 53.7
MAX_LATITUDE = 54.1
MIN_LONGITUDE = 27.2
MAX_LONGITUDE = 27.9
RELEVANT_TAGS = (
    "name",
    "addr:street",
    "addr:housenumber",
    "addr:city",
    "addr:postcode",
    "phone",
    "contact:phone",
    "website",
    "contact:website",
    "opening_hours",
    "operator",
    "brand",
    "self_service",
)


class SyncError(RuntimeError):
    """Raised when a snapshot cannot be safely synchronized."""


@dataclass(frozen=True)
class NormalizedWash:
    external_type: str
    external_id: str
    source_name: str | None
    name: str
    city: str
    address: str
    latitude: float
    longitude: float
    opening_hours: str | None
    phone: str | None
    website: str | None
    operator: str | None
    brand: str | None
    self_service: str | None
    source_metadata: dict[str, str]

    @property
    def identity(self) -> tuple[str, str, str]:
        return (SOURCE, self.external_type, self.external_id)


def overpass_query() -> str:
    return """[out:json][timeout:120];
area(3600059195)->.minsk;
(
  nwr["amenity"="car_wash"](area.minsk);
);
out center tags;"""


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _name_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w]+", " ", normalized, flags=re.UNICODE).strip()


def _distance_meters(first: NormalizedWash, second: CarWash) -> float:
    latitude = math.radians((first.latitude + second.latitude) / 2)
    latitude_delta = math.radians(first.latitude - second.latitude)
    longitude_delta = math.radians(first.longitude - second.longitude)
    return 6_371_000 * math.sqrt(
        latitude_delta * latitude_delta + math.cos(latitude) ** 2 * longitude_delta**2
    )


def _coordinates(element: dict[str, Any]) -> tuple[float, float] | None:
    if element.get("type") == "node":
        latitude, longitude = element.get("lat"), element.get("lon")
    else:
        center = element.get("center")
        latitude = center.get("lat") if isinstance(center, dict) else None
        longitude = center.get("lon") if isinstance(center, dict) else None
    try:
        latitude_value = float(latitude)
        longitude_value = float(longitude)
    except (TypeError, ValueError):
        return None
    if not MIN_LATITUDE <= latitude_value <= MAX_LATITUDE:
        return None
    if not MIN_LONGITUDE <= longitude_value <= MAX_LONGITUDE:
        return None
    return latitude_value, longitude_value


def _address(tags: dict[str, Any]) -> tuple[str, str]:
    street = _clean(tags.get("addr:street"))
    house_number = _clean(tags.get("addr:housenumber"))
    city = _clean(tags.get("addr:city")) or "Минск"
    postcode = _clean(tags.get("addr:postcode"))
    street_line = " ".join(part for part in (street, house_number) if part)
    address = ", ".join(part for part in (street_line, city, postcode) if part)
    return city, address or "Адрес не указан"


def parse_overpass(payload: dict[str, Any]) -> tuple[list[NormalizedWash], int, int]:
    elements = payload.get("elements")
    if not isinstance(elements, list):
        raise SyncError("Overpass response has no elements array")
    received = len(elements)
    invalid = 0
    records: list[NormalizedWash] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in elements:
        if not isinstance(raw, dict) or raw.get("type") not in {"node", "way", "relation"}:
            invalid += 1
            continue
        tags = raw.get("tags")
        if not isinstance(tags, dict) or tags.get("amenity") != "car_wash":
            invalid += 1
            continue
        coordinates = _coordinates(raw)
        external_id = _clean(raw.get("id"))
        if coordinates is None or external_id is None:
            invalid += 1
            continue
        source_name = _clean(tags.get("name"))
        city, address = _address(tags)
        external_type = str(raw["type"])
        identity = (SOURCE, external_type, external_id)
        if identity in seen:
            invalid += 1
            continue
        seen.add(identity)
        metadata = {
            key: value for key in RELEVANT_TAGS if (value := _clean(tags.get(key))) is not None
        }
        records.append(
            NormalizedWash(
                external_type=external_type,
                external_id=external_id,
                source_name=source_name,
                name=source_name or "Автомойка",
                city=city,
                address=address,
                latitude=coordinates[0],
                longitude=coordinates[1],
                opening_hours=_clean(tags.get("opening_hours")),
                phone=_clean(tags.get("contact:phone")) or _clean(tags.get("phone")),
                website=_clean(tags.get("contact:website")) or _clean(tags.get("website")),
                operator=_clean(tags.get("operator")),
                brand=_clean(tags.get("brand")),
                self_service=_clean(tags.get("self_service")),
                source_metadata=metadata,
            )
        )
    return records, received, invalid


def _record_values(record: NormalizedWash) -> dict[str, Any]:
    return {
        "name": record.name,
        "city": record.city,
        "address": record.address,
        "latitude": record.latitude,
        "longitude": record.longitude,
        "is_active": True,
        "external_source": SOURCE,
        "external_type": record.external_type,
        "external_id": record.external_id,
        "source_name": record.source_name,
        "opening_hours": record.opening_hours,
        "phone": record.phone,
        "website": record.website,
        "operator": record.operator,
        "brand": record.brand,
        "self_service": record.self_service,
        "source_metadata": record.source_metadata,
    }


def _changed(wash: CarWash, values: dict[str, Any]) -> bool:
    return any(getattr(wash, key) != value for key, value in values.items())


async def fetch_snapshot(endpoint: str = DEFAULT_OVERPASS_ENDPOINT) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(150.0, connect=20.0),
            headers={
                "Accept": "application/json",
                "User-Agent": "AllWashing-Minsk-Catalog/1.0 (local development)",
            },
        ) as client:
            response = await client.post(endpoint, data={"data": overpass_query()})
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SyncError(f"Overpass request failed: {exc}") from exc
    if not isinstance(payload, dict):
        raise SyncError("Overpass response is not an object")
    return payload


async def synchronize(
    records: list[NormalizedWash], *, received: int, invalid: int
) -> dict[str, int]:
    if not records:
        raise SyncError(
            "Overpass snapshot contains no valid car washes; preserving previous catalog"
        )
    started_at = datetime.now(UTC)
    summary = {
        "received": received,
        "valid": len(records),
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "invalid": invalid,
        "possible_duplicates": 0,
        "integrated_linked": 0,
        "catalog_only": 0,
    }
    async with SessionFactory() as session:
        async with session.begin():
            existing_external = {
                (item.external_source, item.external_type, item.external_id): item
                for item in (
                    await session.scalars(select(CarWash).where(CarWash.external_source == SOURCE))
                ).all()
            }
            integrated = (
                await session.scalars(
                    select(CarWash).where(
                        CarWash.is_integrated.is_(True), CarWash.is_active.is_(True)
                    )
                )
            ).all()
            seen_identities: set[tuple[str, str, str]] = set()
            for record in records:
                values = _record_values(record)
                key = record.identity
                wash = existing_external.get(key)
                if wash is None:
                    candidates = [
                        item
                        for item in integrated
                        if _name_key(item.name) == _name_key(record.name)
                        and _distance_meters(record, item) <= 100
                    ]
                    if len(candidates) == 1:
                        wash = candidates[0]
                        summary["integrated_linked"] += 1
                        existing_external[key] = wash
                    elif len(candidates) > 1:
                        summary["possible_duplicates"] += 1
                    elif any(_distance_meters(record, item) <= 150 for item in integrated):
                        summary["possible_duplicates"] += 1
                if wash is None:
                    wash = CarWash(
                        company_id=None,
                        is_integrated=False,
                        minimum_price_minor=None,
                        **values,
                    )
                    session.add(wash)
                    await session.flush()
                    wash.minimum_price_minor = None
                    existing_external[key] = wash
                    summary["created"] += 1
                    summary["catalog_only"] += 1
                elif _changed(wash, values):
                    for field, value in values.items():
                        setattr(wash, field, value)
                    summary["updated"] += 1
                    if not wash.is_integrated:
                        summary["catalog_only"] += 1
                else:
                    summary["unchanged"] += 1
                    if not wash.is_integrated:
                        summary["catalog_only"] += 1
                seen_identities.add(key)

            stale_catalog = (
                await session.scalars(
                    select(CarWash).where(
                        CarWash.external_source == SOURCE,
                        CarWash.is_integrated.is_(False),
                    )
                )
            ).all()
            for wash in stale_catalog:
                identity = (wash.external_source, wash.external_type, wash.external_id)
                if identity not in seen_identities:
                    wash.is_active = False
            session.add(
                CatalogSyncRun(
                    source=SOURCE,
                    status="SUCCESS",
                    started_at=started_at,
                    completed_at=datetime.now(UTC),
                    received_count=summary["received"],
                    valid_count=summary["valid"],
                    created_count=summary["created"],
                    updated_count=summary["updated"],
                    unchanged_count=summary["unchanged"],
                    invalid_count=summary["invalid"],
                    possible_duplicates=summary["possible_duplicates"],
                    integrated_linked=summary["integrated_linked"],
                    catalog_only_count=summary["catalog_only"],
                )
            )
    return summary


async def run(endpoint: str) -> dict[str, int]:
    payload = await fetch_snapshot(endpoint)
    records, received, invalid = parse_overpass(payload)
    return await synchronize(records, received=received, invalid=invalid)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--endpoint",
        default=os.getenv("OVERPASS_ENDPOINT", DEFAULT_OVERPASS_ENDPOINT),
        help="Overpass interpreter endpoint",
    )
    return parser


async def main() -> None:
    args = _parser().parse_args()
    summary = await run(args.endpoint)
    print("Minsk car-wash catalog imported from OpenStreetMap:")
    for key, value in summary.items():
        print(f"- {key}: {value}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except SyncError as exc:
        raise SystemExit(str(exc)) from exc
