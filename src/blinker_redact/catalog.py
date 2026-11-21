"""Entity catalog metadata for discovery commands and the future web UI."""

from __future__ import annotations

from dataclasses import dataclass

from .config import load_profile


@dataclass(frozen=True, slots=True)
class EntityInfo:
    name: str
    category: str
    detector: str
    default_enabled: bool
    description: str


CATEGORY: dict[str, str] = {
    "face": "Identity",
    "signature": "Identity",
    "person_name": "Identity",
    "usernames": "Identity",
    "username": "Identity",
    "address": "Contact",
    "email": "Contact",
    "phone": "Contact",
    "date_of_birth": "Identity",
    "ssn": "Government",
    "passport": "Government",
    "driver_license": "Government",
    "national_id": "Government",
    "credit_card": "Financial",
    "iban": "Financial",
    "bank_account": "Financial",
    "crypto_wallet": "Financial",
    "vin": "Vehicle",
    "license_plate": "Vehicle",
    "jwt": "Digital credentials",
    "api_key": "Digital credentials",
    "url_secret": "Digital credentials",
    "ip_address": "Digital footprint",
    "mac_address": "Digital footprint",
    "qr_code": "Machine-readable",
    "barcode": "Machine-readable",
    "employee_id": "Custom",
    "medical_record": "Medical",
}


def catalog() -> list[EntityInfo]:
    base = load_profile("base")
    items: list[EntityInfo] = []
    for name, cfg in sorted(base.entities.items()):
        items.append(
            EntityInfo(
                name=name,
                category=CATEGORY.get(name, "Custom"),
                detector=cfg.detector,
                default_enabled=cfg.enabled,
                description=cfg.description,
            )
        )
    return items
