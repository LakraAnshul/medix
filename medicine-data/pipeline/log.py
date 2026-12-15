"""Logging setup: INFO to stderr, no per-record flooding (spec §44)."""
from __future__ import annotations

import logging
import sys

_CONFIGURED = False


def get_logger(name: str = "medicine") -> logging.Logger:
    global _CONFIGURED
    if not _CONFIGURED:
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        root = logging.getLogger("medicine")
        root.addHandler(h)
        root.setLevel(logging.INFO)
        root.propagate = False
        _CONFIGURED = True
    return logging.getLogger(name if name.startswith("medicine") else f"medicine.{name}")
