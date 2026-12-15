"""resolve: ceiling unit completion, duplicates L1/L2, product identity, history (plan §4.4, §5.5a, §8, §9)."""
from __future__ import annotations

from decimal import Decimal

from .. import ids
from ..normalize.canonical import build_product_identity_key
from ..normalize.strength import fmt_dec


def D(v) -> Decimal | None:
    if v is None or v == "":
        return None
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _pos(r: dict):
    return (r.get("source_page") or 0, r["source_row"])


def complete_ceiling_units(ceiling: list[dict], pairs: list[dict]) -> int:
    """PSD corroboration (method 2) for truncated ceiling units, P1/P2 pairs only."""
    n = 0
    for p in pairs:
        if p["pass"] not in ("P1", "P2"):
            continue
        c, s = p["ceiling"], p["psd"]
        if not c.get("price_unit_truncated"):
            continue
        if c.get("price_unit_completed") and p["pass"] == "P1":
            c["price_unit_completion_source"] = "prefix_vocab+pharma_sahi_daam"
            continue
        if p["pass"] == "P2" and (s.get("price_unit") or s.get("price_basis") == "per_pack"):
            for k in ("price_basis", "price_unit", "price_unit_quantity", "pack_content_quantity", "pack_content_unit"):
                c[k] = s.get(k)
            c["price_unit_completed"] = True
            c["price_unit_completion_source"] = "pharma_sahi_daam"
            c["reasons"] = sorted((set(c["reasons"]) - {"price_unit_truncated_unresolved"}) | {"price_unit_completed"})
            n += 1
    return n


def exact_duplicates(records: list[dict]) -> list[tuple[dict, dict]]:
    """Level 1: same source + record_hash -> later record duplicates the first (lowest page/row)."""
    first: dict[str, dict] = {}
    out = []
    for r in sorted(records, key=_pos):
        h = r["record_hash"]
        if h in first:
            r["duplicate_status"] = "exact_duplicate"
            r["duplicate_of"] = first[h]["source_record_id"]
            out.append((r, first[h]))
        else:
            first[h] = r
    return out


def identity_key(r: dict) -> str:
    if r["source_code"] == "nppa_retail":
        return build_product_identity_key("nppa_retail", r["canonical_key"], manufacturer_key=r.get("manufacturer_key"),
                                          marketing_company_key=r.get("marketing_company_key"),
                                          brand_name=r.get("brand_name"), price_unit=r.get("price_unit"),
                                          price_unit_quantity=D(r.get("price_unit_quantity")),
                                          raw_units=r.get("raw_price_unit_text"))
    return build_product_identity_key("jan_aushadhi", r["canonical_key"], product_name=r.get("product_name"),
                                      pack_quantity=D(r.get("pack_quantity")), pack_unit=r.get("pack_unit"),
                                      raw_pack_description=r.get("raw_pack_description"))


def ceiling_group_key(r: dict) -> str | None:
    if not r.get("price_unit") and r.get("price_basis") != "per_pack":
        return None
    pq = D(r.get("pack_content_quantity"))
    return "|".join([r["canonical_key"], r.get("price_basis") or "", r.get("price_unit") or "",
                     fmt_dec(pq) if pq is not None else "", r.get("pack_content_unit") or ""])


def assign_history(prices: list[dict]) -> dict:
    """Set history_group_key/history_status on price dicts (plan §9). Returns stats + links."""
    stats = {"history_ungroupable_unit_unresolved": {}, "links": []}
    groups: dict[tuple, list[dict]] = {}
    for p in prices:
        pt = p["price_type"]
        if pt == "nppa_retail_price":
            gk = None if not p.get("price_unit") else p["_identity_key"]
        elif pt == "nppa_ceiling_price":
            gk = ceiling_group_key(p["_rec"])
        else:
            gk = p["_identity_key"]
        p["history_group_key"] = gk
        if gk is None:
            p["history_status"] = "single"
            src = p["_rec"]["source_code"]
            stats["history_ungroupable_unit_unresolved"][src] = stats["history_ungroupable_unit_unresolved"].get(src, 0) + 1
            p["_reasons"].add("history_ungroupable_unit_unresolved")
            continue
        groups.setdefault((pt, gk), []).append(p)
    for (pt, gk), rows in groups.items():
        rows.sort(key=lambda p: (p["_rec"]["source_code"], _pos(p["_rec"])))
        if len(rows) == 1:
            rows[0]["history_status"] = "single"
            continue
        if pt == "jan_aushadhi_mrp":
            prices_set = {p["price"] for p in rows}
            if len(prices_set) > 1:
                for p in rows:
                    p["history_status"] = "conflicting"
                    p["_reasons"].add("within_source_conflict")
                for p in rows[1:]:
                    stats["links"].append((p, rows[0], "conflicting_price"))
            else:
                rows[0]["history_status"] = "single"
                for p in rows[1:]:
                    p["history_status"] = "probable_duplicate"
                    p["_reasons"].add("probable_duplicate")
                    stats["links"].append((p, rows[0], "probable_duplicate"))
            continue
        # Level 2 probable duplicates: same price + SO + date inside the group
        seen: dict[tuple, dict] = {}
        live = []
        for p in rows:
            sig = (p["price"], p.get("source_order_number"), p.get("source_date"))
            if sig in seen:
                p["history_status"] = "probable_duplicate"
                p["_reasons"].add("probable_duplicate")
                stats["links"].append((p, seen[sig], "probable_duplicate"))
            else:
                seen[sig] = p
                live.append(p)
        if len(live) == 1:
            live[0]["history_status"] = "single"
            continue
        dates = sorted({p.get("source_date") or "" for p in live})
        newest = dates[-1]
        newest_rows = [p for p in live if (p.get("source_date") or "") == newest]
        conflicting = len({p["price"] for p in newest_rows}) > 1
        for p in live:
            if (p.get("source_date") or "") == newest:
                p["history_status"] = "conflicting" if conflicting else "latest"
                if conflicting:
                    p["_reasons"].add("conflicting_price")
            else:
                p["history_status"] = "historical"
        if len(dates) > 1 and newest_rows:
            anchor = newest_rows[0]
            for p in live:
                if p is anchor or (p.get("source_date") or "") == newest:
                    continue
                later, earlier = (p, anchor) if _pos(p["_rec"]) > _pos(anchor["_rec"]) else (anchor, p)
                stats["links"].append((later, earlier, "historical_version"))
    return stats


def link_row(a_rec_id: str, b_rec_id: str, link_type: str, differing=None, details=None) -> dict:
    return {"id": ids.link_id(a_rec_id, b_rec_id, link_type), "source_record_id": a_rec_id,
            "linked_source_record_id": b_rec_id, "link_type": link_type, "differing_fields": differing or [],
            "details": details or {}}
