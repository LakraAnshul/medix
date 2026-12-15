from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import build_catalogue  # noqa: E402

from app.repository import VocabularyCache  # noqa: E402


def pytest_addoption(parser):
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="also run tests that call the real Supabase project (and the LLM providers)",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls the real Supabase project / LLM providers")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="live test: run with --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def repo():
    return build_catalogue()


@pytest.fixture
def cache():
    return VocabularyCache(3600)
