"""verify stage: Gate 10 (tests) and Gate 11 (cold rebuild reproducibility), plan §13.1."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from .. import config
from ..io_utils import ProcessedIncomplete, content_hash, read_json, verify_processed, write_json
from ..log import get_logger

log = get_logger("verify")


def _progress(step: str, **kw):
    write_json(config.REPORTS / "verify_progress.json", {"step": step, "updated_at": time.strftime("%H:%M:%S"), **kw},
               fatal=False)


def gate10() -> dict:
    junit = config.REPORTS / "pytest.xml"
    t0 = time.monotonic()
    r = subprocess.run([sys.executable, "-m", "pytest", str(config.ROOT / "tests"), "-m", "not slow and not db",
                        "-c", str(config.ROOT / "pytest.ini"), f"--junitxml={junit}", "-o", "junit_family=xunit2",
                        "-q"], cwd=str(config.REPO), capture_output=True, text=True, timeout=1200)
    res = {"pytest_exit": r.returncode, "seconds": round(time.monotonic() - t0, 1)}
    try:
        root = ET.parse(junit).getroot()
        suites = [root] if root.tag == "testsuite" else list(root)
        tot = {k: sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
        skipped_e2e = []
        for tc in root.iter("testcase"):
            if tc.find("skipped") is not None and "e2e" in tc.get("classname", ""):
                skipped_e2e.append(tc.get("name"))
        res.update(tot, skipped_e2e=skipped_e2e)
    except Exception as e:  # noqa: BLE001
        res.update(error=f"junit parse failed: {e}", failures=-1)
    n = subprocess.run(["node", "--test", "medicine-data/tests/node/*.test.mjs"], cwd=str(config.REPO),
                       capture_output=True, text=True, timeout=120)
    res["node_test_exit"] = n.returncode
    res["node_test_tail"] = (n.stdout or "")[-600:]
    res["passed"] = (res.get("failures") == 0 and res.get("errors") == 0 and not res.get("skipped_e2e")
                     and r.returncode == 0 and n.returncode == 0)
    return res


def gate11(skip_ocr_spot_check: bool) -> dict:
    manifest = verify_processed(config.PROCESSED)
    vroot = config.PROCESSED / ".verify"
    if vroot.exists():
        shutil.rmtree(vroot)
    env = dict(os.environ, MEDICINE_INTERMEDIATE=str(vroot / "intermediate"), MEDICINE_CACHE=str(vroot / "cache"),
               MEDICINE_PROCESSED=str(vroot / "processed"), MEDICINE_REPORTS=str(vroot / "reports"))
    env.pop("MEDICINE_RUN_TS", None)
    env.pop("MEDICINE_TRACE", None)
    run_py = str(config.ROOT / "run.py")
    steps = []
    t0 = time.monotonic()
    for stage, extra in (("ingest", ["--force"]), ("normalize", []), ("build", [])):
        _progress(f"gate11:{stage}")
        r = subprocess.run([sys.executable, run_py, stage, *extra], cwd=str(config.REPO), env=env,
                           capture_output=True, text=True, timeout=1800)
        steps.append({"stage": stage, "exit": r.returncode, "tail": (r.stdout + r.stderr)[-400:]})
        if r.returncode != 0:
            return {"passed": False, "steps": steps, "reason": f"{stage} failed in cold rebuild"}
    mismatches = []
    for out in manifest["outputs"]:
        f = out["file"]
        rebuilt = vroot / "processed" / f
        if not rebuilt.exists():
            mismatches.append({"file": f, "reason": "missing in rebuild"})
            continue
        h = content_hash(rebuilt)
        if h != out["sha256_content"]:
            mismatches.append({"file": f, "reason": "sha256_content differs", "first_difference": _first_diff(
                config.PROCESSED / f, rebuilt)})
    res = {"steps": steps, "seconds": round(time.monotonic() - t0, 1), "files_compared": len(manifest["outputs"]),
           "mismatches": mismatches}
    if not skip_ocr_spot_check:
        _progress("gate11:ocr_spot_check")
        res["ocr_spot_check"] = ocr_spot_check([1, 31, 62])
    res["passed"] = not mismatches and res.get("ocr_spot_check", {}).get("passed", True)
    return res


def _first_diff(a, b) -> str:
    if str(a).endswith(".sql"):
        from ..io_utils import TS_LITERAL
        sa = TS_LITERAL.sub("<ts>", a.read_text(encoding="utf-8")).split(";\n")
        sb = TS_LITERAL.sub("<ts>", b.read_text(encoding="utf-8")).split(";\n")
        for i, (x, y) in enumerate(zip(sa, sb)):
            if x != y:
                return f"statement {i}"
        return "length differs"
    la = a.read_text(encoding="utf-8").splitlines()
    lb = b.read_text(encoding="utf-8").splitlines()
    for i, (x, y) in enumerate(zip(la, lb)):
        if x != y:
            return f"line {i + 1}"
    return "length differs"


def ocr_spot_check(pages: list[int]) -> dict:
    import pymupdf
    from ..extract.ocr import page_image, run_ocr
    doc = pymupdf.open(config.source_path("pharma_sahi_daam"))
    bad = []
    t0 = time.monotonic()
    for k in pages:
        cached = json.loads((config.OCR_CACHE / f"p{k:02d}.json").read_text(encoding="utf-8"))
        boxes = run_ocr(page_image(doc, k - 1))
        if boxes != cached["boxes"]:
            bad.append(k)
    doc.close()
    return {"pages": pages, "mismatched_pages": bad, "passed": not bad, "seconds": round(time.monotonic() - t0, 1)}


def run(skip_ocr_spot_check: bool = False) -> int:
    try:
        verify_processed(config.PROCESSED)
    except ProcessedIncomplete as e:
        log.error("%s", e)
        return 1
    _progress("gate10")
    g10 = gate10()
    log.info("Gate 10: %s (tests=%s failures=%s errors=%s skipped=%s node=%s)", "PASS" if g10["passed"] else "FAIL",
             g10.get("tests"), g10.get("failures"), g10.get("errors"), g10.get("skipped"), g10.get("node_test_exit"))
    _progress("gate11")
    g11 = gate11(skip_ocr_spot_check)
    log.info("Gate 11: %s (%s)", "PASS" if g11["passed"] else "FAIL", g11.get("mismatches") or g11.get("reason") or "all hashes equal")
    qg_p = config.REPORTS / "quality_gates.json"
    qg = read_json(qg_p) if qg_p.exists() else {"gates": {}}
    qg["gates"]["10"] = {"name": "Validation tests pass", "status": "pass" if g10["passed"] else "fail", "evidence": g10}
    qg["gates"]["11"] = {"name": "Pipeline reproducible from raw files", "status": "pass" if g11["passed"] else "fail",
                         "evidence": g11}
    write_json(qg_p, qg)
    write_json(config.REPORTS / "verify_report.json", {"gate10": g10, "gate11": g11, "generated_at": config.RUN_TS})
    _progress("done", gate10=g10["passed"], gate11=g11["passed"])
    return 0 if g10["passed"] and g11["passed"] else 1
