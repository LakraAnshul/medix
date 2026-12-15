"""Deterministic uuid5 ids (plan §5). Nothing in the pipeline uses random ids."""
from __future__ import annotations

import uuid

from .config import NAMESPACE


def _u(key: str) -> str:
    return str(uuid.uuid5(NAMESPACE, key))


def data_source_id(source_code: str, file_sha256: str) -> str:
    return _u(f"data_source|{source_code}|{file_sha256}")


def source_record_id(file_sha256: str, page: int | None, row: int) -> str:
    return _u(f"source_record|{file_sha256}|{page or 0}|{row}")


def medicine_id(canonical_key: str) -> str:
    return _u(f"medicine|{canonical_key}")


def ingredient_id(canonical_key: str, component_order: int) -> str:
    return _u(f"ingredient|{canonical_key}|{component_order}")


def product_id(source_record_id_: str) -> str:
    return _u(f"product|{source_record_id_}")


def price_id(source_record_id_: str, price_type: str) -> str:
    return _u(f"price|{source_record_id_}|{price_type}")


def link_id(source_record_id_: str, linked_source_record_id: str, link_type: str) -> str:
    return _u(f"link|{source_record_id_}|{linked_source_record_id}|{link_type}")
