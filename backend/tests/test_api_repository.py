"""HTTP contract (auth, validation, rate limit, CORS) and the PostgREST request shapes."""
import json
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository import AuthError, SupabaseRepository, UpstreamError
from app.security import RequestContext, SlidingWindowLimiter, authenticate

SETTINGS = Settings(
    supabase_url="https://example.supabase.co",
    supabase_publishable_key="sb_publishable_test",
    groq_api_key=None,
    gemini_api_key=None,
    groq_model="m",
    gemini_model="m",
    llm_enabled=False,
    llm_timeout_s=5,
    cors_origins=("http://localhost:3000",),
    rate_limit_per_minute=3,
    max_query_chars=300,
    vocabulary_ttl_s=3600,
)

FAKE_JWT = "aaaaaaaa.bbbbbbbb.cccccccc"


@pytest.fixture
def app(repo):
    application = create_app(SETTINGS)
    application.dependency_overrides[authenticate] = lambda: RequestContext(repo=repo, user_id="u1")
    return application


def test_recommend_returns_the_documented_shape(app):
    with TestClient(app) as client:
        r = client.post("/api/medicine/recommend", json={"query": "Paracetamol 650 mg tablet"})
    assert r.status_code == 200
    body = r.json()
    item = body["results"][0]
    assert item["status"] == "exact"
    assert item["matched_medicine"]["ingredients"][0] == {
        "name": "paracetamol",
        "strength": "650 mg",
        "strength_value": 650.0,
        "strength_unit": "mg",
    }
    assert item["jan_aushadhi"][0]["price"] == 15.47
    assert item["comparison"]["status"] == "saving"
    assert body["disclaimer"] and body["data_notes"]
    assert r.headers["cache-control"] == "no-store"


def test_request_validation(app):
    with TestClient(app) as client:
        assert client.post("/api/medicine/recommend", json={"query": ""}).status_code == 422
        assert client.post("/api/medicine/recommend", json={"query": "a" * 301}).status_code == 422
        assert client.post("/api/medicine/recommend", json={}).status_code == 422
        assert client.post("/api/medicine/recommend", json={"query": "x", "medicine_id": "not-a-uuid"}).status_code == 422


def test_selected_option_endpoint(app):
    with TestClient(app) as client:
        r = client.post(
            "/api/medicine/recommend",
            json={"query": "Pantoprazole 40 mg", "medicine_id": "00000000-0000-0000-0000-000000000000"},
        )
    assert r.status_code == 200 and r.json()["results"][0]["status"] == "no_match"


def test_unauthenticated_requests_are_rejected_before_any_work():
    application = create_app(SETTINGS)  # real authenticate dependency
    with TestClient(application) as client:
        for headers in [{}, {"Authorization": "Bearer"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer not-a-jwt"}]:
            r = client.post("/api/medicine/recommend", json={"query": "paracetamol 650 mg tablet"}, headers=headers)
            assert r.status_code == 401, headers
        assert client.get("/api/health").json() == {"status": "ok"}


def test_rejected_token_from_supabase_is_a_401(monkeypatch):
    async def reject(self):
        raise AuthError("bad")

    monkeypatch.setattr(SupabaseRepository, "validate_session", reject)
    with TestClient(create_app(SETTINGS)) as client:
        r = client.post(
            "/api/medicine/recommend",
            json={"query": "paracetamol 650 mg tablet"},
            headers={"Authorization": f"Bearer {FAKE_JWT}"},
        )
    assert r.status_code == 401 and "sign in" in r.json()["detail"].lower()


def test_database_outage_is_a_502_without_detail(monkeypatch):
    async def down(self):
        raise UpstreamError("secret internal detail")

    monkeypatch.setattr(SupabaseRepository, "validate_session", down)
    with TestClient(create_app(SETTINGS)) as client:
        r = client.post(
            "/api/medicine/recommend",
            json={"query": "paracetamol 650 mg tablet"},
            headers={"Authorization": f"Bearer {FAKE_JWT}"},
        )
    assert r.status_code == 502 and "secret" not in r.text


def test_unexpected_errors_do_not_leak(app, repo, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("database password is hunter2")

    monkeypatch.setattr(type(repo), "medicines_with_ingredient", boom)
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.post("/api/medicine/recommend", json={"query": "paracetamol 650 mg tablet"})
    assert r.status_code == 500 and "hunter2" not in r.text


def test_rate_limiter():
    limiter = SlidingWindowLimiter(2, 60)
    limiter.check("u")
    limiter.check("u")
    with pytest.raises(Exception) as err:
        limiter.check("u")
    assert err.value.status_code == 429 and "Retry-After" in err.value.headers
    limiter.check("someone-else")  # limits are per user


def test_cors_only_allows_the_configured_origin(app):
    with TestClient(app) as client:
        ok = client.options(
            "/api/medicine/recommend",
            headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"},
        )
        bad = client.options(
            "/api/medicine/recommend",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers


# ----------------------------------------------------------------------------- PostgREST request shapes


def make_repo(handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SupabaseRepository(client, "https://example.supabase.co", "sb_publishable_test", FAKE_JWT)


@pytest.mark.anyio
async def test_requests_carry_the_users_token_and_never_a_service_key():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(200, json=[{"id": "user-1"}])

    repo = make_repo(handler)
    assert await repo.validate_session() == "user-1"
    assert seen[0].headers["authorization"] == f"Bearer {FAKE_JWT}"
    assert seen[0].headers["apikey"] == "sb_publishable_test"
    assert seen[0].url.path == "/rest/v1/profiles"


@pytest.mark.anyio
async def test_auth_and_upstream_errors():
    assert await _status(401) == "auth"
    assert await _status(403) == "auth"
    assert await _status(500) == "upstream"

    def boom(request):
        raise httpx.ConnectError("no route")

    with pytest.raises(UpstreamError):
        await make_repo(boom).validate_session()


async def _status(code):
    repo = make_repo(lambda r: httpx.Response(code, json={"message": "x"}))
    try:
        await repo.validate_session()
    except AuthError:
        return "auth"
    except UpstreamError:
        return "upstream"


@pytest.mark.anyio
async def test_no_profile_row_means_no_session():
    repo = make_repo(lambda r: httpx.Response(200, json=[]))
    with pytest.raises(AuthError):
        await repo.validate_session()


@pytest.mark.anyio
async def test_brand_search_only_sends_safe_tokens():
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return httpx.Response(200, json=[])

    repo = make_repo(handler)
    assert await repo.find_brand_products(["glycomet", "500"]) == []
    assert "search_brand=ilike.%2Aglycomet%2A" in urls[0] and "search_brand=ilike.%2A500%2A" in urls[0]
    before = len(urls)
    for hostile in (["a*,b"], ["x)or(y"], ["a b"], [""], ["a" * 50], []):
        assert await repo.find_brand_products(hostile) == []
    assert len(urls) == before  # rejected before any request is made


@pytest.mark.anyio
async def test_numbers_are_parsed_as_decimals_not_floats():
    body = [
        {
            "id": "p1", "medicine_id": "m1", "product_id": None, "price": 15.47, "price_type": "jan_aushadhi_mrp",
            "price_basis": "per_pack", "price_unit": "pack", "normalized_unit_price": 1.031333,
            "normalized_unit": "tablet", "tax_status": "not_stated", "price_status": "listed",
            "history_status": "single", "nlem_version": None, "source_order_number": None, "source_date": None,
            "source_page": None, "source_serial": "1", "needs_review": False, "review_reasons": [],
            "data_sources": {"source_code": "jan_aushadhi", "source_name": "JA", "source_file": "x.csv"},
            "medicine_products": None,
        }
    ]
    repo = make_repo(lambda r: httpx.Response(200, content=json.dumps(body).encode()))
    prices = await repo.prices_for(["m1"])
    assert prices["m1"][0].price == Decimal("15.47")
    assert prices["m1"][0].normalized_unit_price == Decimal("1.031333")


@pytest.mark.anyio
async def test_count_reads_the_content_range_header():
    repo = make_repo(lambda r: httpx.Response(206, json=[], headers={"content-range": "0-0/101"}))
    assert await repo.count_with_ingredient("paracetamol") == 101


@pytest.mark.anyio
async def test_pagination_collects_every_page():
    pages = {0: [{"id": str(i), "base_ingredient_name": f"x{i % 7}"} for i in range(1000)], 1000: [{"id": "z", "base_ingredient_name": "last"}]}

    def handler(request):
        offset = int(request.url.params["offset"])
        return httpx.Response(200, json=pages[offset])

    assert "last" in await make_repo(handler).ingredient_bases()
