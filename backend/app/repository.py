"""Read-only access to the Phase 1 medicine tables through Supabase PostgREST.

Every request carries the signed-in user's own access token, so the database's Row Level Security is
the access boundary (the medicine tables are SELECT-only for `authenticated`, nothing for `anon`).
This service never holds a service-role key and never writes.

Values interpolated into filters are either UUIDs read from the database or tokens whitelisted to
[a-z0-9] by the caller; httpx URL-encodes everything else.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from decimal import Decimal
from typing import Any, Protocol

import httpx

from .domain import DbIngredient, DbMedicine, DbPrice, DbProduct
from .vocabulary import Vocabulary

PAGE = 1000
IN_CHUNK = 60  # uuids per `in.(...)` filter keeps the URL well under proxy limits

_MEDICINE_COLS = (
    "id,canonical_key,canonical_name,dosage_form,release_type,product_category,ingredient_count,"
    "is_combination,needs_review,review_reasons,is_active_in_dataset"
)
_INGREDIENT_COLS = (
    "medicine_id,component_order,ingredient_name,base_ingredient_name,is_active,strength_value,"
    "strength_unit,strength_basis,concentration_value,concentration_unit,release_type,raw_strength"
)
_PRODUCT_COLS = (
    "id,medicine_id,drug_code,brand_name,product_name,raw_product_name,manufacturer,marketing_company,"
    "pack_quantity,pack_unit,raw_pack_description"
)
_PRICE_COLS = (
    "id,medicine_id,product_id,price,price_type,price_basis,price_unit,normalized_unit_price,"
    "normalized_unit,tax_status,price_status,history_status,nlem_version,source_order_number,"
    "source_date,source_page,source_serial,needs_review,review_reasons,"
    f"data_sources(source_code,source_name,source_file),medicine_products({_PRODUCT_COLS})"
)

_TOKEN = re.compile(r"^[a-z0-9]{1,40}$")


class AuthError(Exception):
    """The caller's token was rejected (401/403) or no profile row is visible to it."""


class UpstreamError(Exception):
    """Supabase was unreachable or returned an unexpected status."""


class MedicineRepository(Protocol):
    async def validate_session(self) -> str: ...
    async def dataset_version(self) -> str | None: ...
    async def ingredient_bases(self) -> list[str]: ...
    async def ingredient_aliases(self) -> dict[str, str]: ...
    async def count_with_ingredient(self, base_name: str) -> int: ...
    async def medicines_with_ingredient(self, base_name: str) -> list[DbMedicine]: ...
    async def prices_for(self, medicine_ids: list[str]) -> dict[str, list[DbPrice]]: ...
    async def find_brand_products(self, tokens: list[str]) -> list[DbProduct]: ...
    async def medicines_by_ids(self, ids: list[str]) -> list[DbMedicine]: ...


def _dec(v: Any) -> Decimal | None:
    return None if v is None else Decimal(str(v))


def _chunks(items: list[str], n: int):
    for i in range(0, len(items), n):
        yield items[i : i + n]


def _product(row: dict | None, source_code: str | None = None) -> DbProduct | None:
    if not row:
        return None
    return DbProduct(
        id=row["id"],
        medicine_id=row["medicine_id"],
        drug_code=row.get("drug_code"),
        brand_name=row.get("brand_name"),
        product_name=row.get("product_name") or "",
        raw_product_name=row.get("raw_product_name") or "",
        manufacturer=row.get("manufacturer"),
        marketing_company=row.get("marketing_company"),
        pack_quantity=_dec(row.get("pack_quantity")),
        pack_unit=row.get("pack_unit"),
        raw_pack_description=row.get("raw_pack_description"),
        source_code=source_code,
    )


class SupabaseRepository:
    def __init__(self, client: httpx.AsyncClient, base_url: str, api_key: str, access_token: str):
        self._client = client
        self._base = f"{base_url}/rest/v1"
        self._headers = {"apikey": api_key, "Authorization": f"Bearer {access_token}"}
        self._sem = asyncio.Semaphore(6)

    # ------------------------------------------------------------------ transport

    async def _get(
        self, table: str, params: list[tuple[str, str]], *, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        try:
            async with self._sem:
                resp = await self._client.get(
                    f"{self._base}/{table}",
                    params=params,
                    headers={**self._headers, **(headers or {})},
                    timeout=15.0,
                )
        except httpx.HTTPError as exc:
            raise UpstreamError(f"database unreachable: {type(exc).__name__}") from exc
        if resp.status_code in (401, 403):
            raise AuthError("token rejected")
        if resp.status_code >= 400:
            raise UpstreamError(f"database returned HTTP {resp.status_code}")
        return resp

    @staticmethod
    def _rows(resp: httpx.Response) -> list[dict]:
        data = json.loads(resp.content, parse_float=Decimal)
        return data if isinstance(data, list) else []

    async def _all(self, table: str, params: list[tuple[str, str]]) -> list[dict]:
        out: list[dict] = []
        offset = 0
        while True:
            resp = await self._get(table, [*params, ("limit", str(PAGE)), ("offset", str(offset))])
            rows = self._rows(resp)
            out.extend(rows)
            if len(rows) < PAGE:
                return out
            offset += PAGE

    # ------------------------------------------------------------------ session

    async def validate_session(self) -> str:
        """Returns the caller's profile id. PostgREST itself verifies the JWT signature and expiry."""
        resp = await self._get("profiles", [("select", "id"), ("limit", "1")])
        rows = self._rows(resp)
        if not rows:
            raise AuthError("no profile for this session")
        return str(rows[0]["id"])

    async def dashboard_demo_days(self) -> list[dict]:
        return self._rows(await self._get("patient_dashboard_demo_days", [
            ("select", "systolic,diastolic,fasting_glucose,pre_meal_glucose,post_meal_glucose,medication_entries"),
            ("order", "demo_date.desc"), ("limit", "30"),
        ]))

    async def journal_presentation_days(self) -> list[dict]:
        return self._rows(await self._get("patient_dashboard_demo_days", [
            ("select", "demo_date,systolic,diastolic,fasting_glucose,pre_meal_glucose,post_meal_glucose,random_glucose,symptom_entries,medication_entries"),
            ("order", "demo_date.desc"), ("limit", "90"),
        ]))

    async def journal_report_records(self, start: str, end: str) -> tuple[list[dict], list[dict]]:
        async def read(table: str, clock: str, fields: str) -> list[dict]:
            rows: list[dict] = []
            limit = 500
            for offset in range(0, 5001, limit):
                page = self._rows(await self._get(table, [
                    ("select", fields), (clock, f"gte.{start}"), (clock, f"lte.{end}"),
                    ("order", f"{clock}.asc,id.asc"), ("limit", str(limit)), ("offset", str(offset)),
                ]))
                rows.extend(page)
                if len(rows) > 5000:
                    raise UpstreamError("journal report row limit exceeded")
                if len(page) < limit:
                    return rows
            return rows

        readings, events = await asyncio.gather(
            read("current_health_observations", "measured_at", "measured_at,metric_code,value,unit,diastolic,glucose_mg_dl,measurement_context,minutes_after_meal"),
            read("health_journal_events", "occurred_at", "kind,adherence_status,occurred_at"),
        )
        return readings, events

    async def dataset_version(self) -> str | None:
        rows = self._rows(await self._get("data_sources", [("select", "dataset_version"), ("limit", "1")]))
        return rows[0]["dataset_version"] if rows else None

    # ------------------------------------------------------------------ vocabulary

    async def ingredient_bases(self) -> list[str]:
        rows = await self._all(
            "medicine_ingredients",
            [("select", "id,base_ingredient_name"), ("is_active", "eq.true"), ("order", "id")],
        )
        return sorted({r["base_ingredient_name"] for r in rows if r.get("base_ingredient_name")})

    async def ingredient_aliases(self) -> dict[str, str]:
        rows = self._rows(
            await self._get("ingredient_aliases", [("select", "alias,normalized_ingredient_name")])
        )
        return {r["alias"]: r["normalized_ingredient_name"] for r in rows}

    # ------------------------------------------------------------------ medicines

    async def count_with_ingredient(self, base_name: str) -> int:
        resp = await self._get(
            "medicine_ingredients",
            [("select", "medicine_id"), ("base_ingredient_name", f"eq.{base_name}"), ("is_active", "eq.true")],
            headers={"Prefer": "count=exact", "Range-Unit": "items", "Range": "0-0"},
        )
        total = resp.headers.get("content-range", "").split("/")[-1]
        return int(total) if total.isdigit() else 0

    async def medicines_with_ingredient(self, base_name: str) -> list[DbMedicine]:
        rows = await self._all(
            "medicine_ingredients",
            [
                ("select", "id,medicine_id"),
                ("base_ingredient_name", f"eq.{base_name}"),
                ("is_active", "eq.true"),
                ("order", "id"),
            ],
        )
        ids = sorted({r["medicine_id"] for r in rows})
        return await self.medicines_by_ids(ids)

    async def medicines_by_ids(self, ids: list[str]) -> list[DbMedicine]:
        if not ids:
            return []

        async def med_chunk(chunk: list[str]) -> list[dict]:
            return self._rows(
                await self._get(
                    "medicines",
                    [
                        ("select", _MEDICINE_COLS),
                        ("id", f"in.({','.join(chunk)})"),
                        ("product_category", "eq.medicine"),
                        ("is_active_in_dataset", "eq.true"),
                    ],
                )
            )

        async def ing_chunk(chunk: list[str]) -> list[dict]:
            return self._rows(
                await self._get(
                    "medicine_ingredients",
                    [
                        ("select", _INGREDIENT_COLS),
                        ("medicine_id", f"in.({','.join(chunk)})"),
                        ("limit", "1000"),
                    ],
                )
            )

        chunks = list(_chunks(ids, IN_CHUNK))
        med_rows, ing_rows = await asyncio.gather(
            asyncio.gather(*(med_chunk(c) for c in chunks)),
            asyncio.gather(*(ing_chunk(c) for c in chunks)),
        )
        by_med: dict[str, list[DbIngredient]] = {}
        for group in ing_rows:
            for r in group:
                by_med.setdefault(r["medicine_id"], []).append(
                    DbIngredient(
                        component_order=int(r["component_order"]),
                        ingredient_name=r["ingredient_name"],
                        base_name=r["base_ingredient_name"],
                        is_active=bool(r["is_active"]),
                        strength_value=_dec(r.get("strength_value")),
                        strength_unit=r.get("strength_unit"),
                        strength_basis=r.get("strength_basis"),
                        concentration_value=_dec(r.get("concentration_value")),
                        concentration_unit=r.get("concentration_unit"),
                        release_type=r.get("release_type"),
                        raw_strength=r.get("raw_strength"),
                    )
                )
        out: list[DbMedicine] = []
        for group in med_rows:
            for r in group:
                out.append(
                    DbMedicine(
                        id=r["id"],
                        canonical_key=r["canonical_key"],
                        canonical_name=r["canonical_name"],
                        dosage_form=r["dosage_form"],
                        release_type=r["release_type"],
                        product_category=r["product_category"],
                        ingredient_count=int(r["ingredient_count"]),
                        is_combination=bool(r["is_combination"]),
                        needs_review=bool(r["needs_review"]),
                        review_reasons=list(r.get("review_reasons") or []),
                        ingredients=by_med.get(r["id"], []),
                    )
                )
        return out

    # ------------------------------------------------------------------ prices

    async def prices_for(self, medicine_ids: list[str]) -> dict[str, list[DbPrice]]:
        result: dict[str, list[DbPrice]] = {mid: [] for mid in medicine_ids}
        if not medicine_ids:
            return result

        async def chunk(ids: list[str]) -> list[dict]:
            return await self._all(
                "medicine_prices",
                [
                    ("select", _PRICE_COLS),
                    ("medicine_id", f"in.({','.join(ids)})"),
                    ("price_status", "eq.listed"),
                    ("order", "id"),
                ],
            )

        for rows in await asyncio.gather(*(chunk(c) for c in _chunks(medicine_ids, IN_CHUNK))):
            for r in rows:
                src = r.get("data_sources") or {}
                product = _product(r.get("medicine_products"), src.get("source_code"))
                result.setdefault(r["medicine_id"], []).append(
                    DbPrice(
                        id=r["id"],
                        medicine_id=r["medicine_id"],
                        product_id=r.get("product_id"),
                        price=_dec(r["price"]),
                        price_type=r["price_type"],
                        price_basis=r["price_basis"],
                        price_unit=r.get("price_unit"),
                        normalized_unit_price=_dec(r.get("normalized_unit_price")),
                        normalized_unit=r.get("normalized_unit"),
                        tax_status=r["tax_status"],
                        price_status=r["price_status"],
                        history_status=r["history_status"],
                        nlem_version=r.get("nlem_version"),
                        source_order_number=r.get("source_order_number"),
                        source_date=r.get("source_date"),
                        source_page=r.get("source_page"),
                        source_serial=r.get("source_serial"),
                        source_code=src.get("source_code", ""),
                        source_name=src.get("source_name", ""),
                        source_file=src.get("source_file", ""),
                        needs_review=bool(r.get("needs_review")),
                        review_reasons=list(r.get("review_reasons") or []),
                        product=product,
                    )
                )
        return result

    # ------------------------------------------------------------------ brands

    async def find_brand_products(self, tokens: list[str]) -> list[DbProduct]:
        """Products whose brand contains EVERY token. Tokens must already be [a-z0-9]."""
        if not tokens or any(not _TOKEN.match(t) for t in tokens):
            return []
        params: list[tuple[str, str]] = [
            ("select", f"{_PRODUCT_COLS},data_sources(source_code)"),
            ("limit", "60"),
            ("order", "brand_name"),
        ]
        params += [("search_brand", f"ilike.*{t}*") for t in tokens]
        rows = self._rows(await self._get("medicine_products", params))
        return [_product(r, (r.get("data_sources") or {}).get("source_code")) for r in rows if r]  # type: ignore[misc]


class VocabularyCache:
    """Process-wide cache of the ingredient vocabulary and dataset version (not user-specific data:
    every authenticated user may read the same names)."""

    def __init__(self, ttl_s: int):
        self._ttl = ttl_s
        self._lock = asyncio.Lock()
        self._loaded_at = 0.0
        self._vocab: Vocabulary | None = None
        self._dataset: str | None = None

    async def get(self, repo: MedicineRepository) -> tuple[Vocabulary, str | None]:
        async with self._lock:
            if self._vocab is None or time.monotonic() - self._loaded_at > self._ttl:
                bases, aliases, dataset = await asyncio.gather(
                    repo.ingredient_bases(), repo.ingredient_aliases(), repo.dataset_version()
                )
                self._vocab, self._dataset = Vocabulary(set(bases), aliases), dataset
                self._loaded_at = time.monotonic()
            return self._vocab, self._dataset

    def clear(self) -> None:
        self._vocab, self._loaded_at = None, 0.0
