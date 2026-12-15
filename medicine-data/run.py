"""CLI entry: python medicine-data/run.py <stage> [options]  (plan §2.3).

Exit codes: 0 ok, 1 validation/write/import/promote failure, 2 source/engine/usage/stale-intermediate
failure, 3 partial ingest (resume with the same command).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pipeline import config  # noqa: E402
from pipeline.log import get_logger  # noqa: E402

log = get_logger("run")


def _pages(spec: str | None) -> list[int] | None:
    if not spec:
        return None
    a, _, b = spec.partition("-")
    return list(range(int(a), int(b or a) + 1))


def main(argv: list[str]) -> int:
    import os
    if os.environ.get("MEDICINE_TRACE"):
        import faulthandler
        faulthandler.dump_traceback_later(float(os.environ["MEDICINE_TRACE"]), repeat=True)
    ap = argparse.ArgumentParser(prog="run.py")
    ap.add_argument("stage", choices=["ingest", "normalize", "build", "validate", "export-sql", "report", "verify",
                                      "pipeline", "test"])
    ap.add_argument("--sources", default=None)
    ap.add_argument("--pages", default=None)
    ap.add_argument("--max-seconds", type=float, default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-ocr-spot-check", action="store_true")
    args, rest = ap.parse_known_args(argv)

    sources = args.sources.split(",") if args.sources else list(config.SOURCE_ORDER)
    bad = [s for s in sources if s not in config.SOURCES]
    if bad:
        log.error("unknown source(s): %s", ",".join(bad))
        return 2
    if args.pages and (args.stage != "ingest" or len(sources) != 1):
        log.error("use --pages with a single --sources value" if args.stage == "ingest"
                  else "--pages is only accepted by ingest")
        return 2

    if args.stage == "ingest":
        from pipeline.stages import ingest
        return ingest.run(sources, _pages(args.pages), args.max_seconds, args.force)
    if args.stage == "normalize":
        from pipeline.stages import normalize_stage
        return normalize_stage.run()
    if args.stage == "build":
        from pipeline.stages import build
        return build.run()
    if args.stage == "export-sql":
        from pipeline.stages import build
        return build.run_export_only()
    if args.stage == "validate":
        from pipeline.stages import validate
        return validate.run_standalone()
    if args.stage == "report":
        from pipeline.stages import report
        return report.run()
    if args.stage == "verify":
        from pipeline.stages import verify
        return verify.run(skip_ocr_spot_check=args.skip_ocr_spot_check)
    if args.stage == "test":
        import subprocess
        r = subprocess.run([sys.executable, "-m", "pytest", str(config.ROOT / "tests"), "-q", *rest],
                           cwd=str(config.ROOT), timeout=1800)
        return r.returncode
    if args.stage == "pipeline":
        from pipeline.stages import build, ingest, normalize_stage, report, verify
        code = ingest.run(sources, None, args.max_seconds, args.force)
        if code != 0:
            log.error("ingest incomplete (exit %d); resume with the same command", code)
            return code
        for name, fn in (("normalize", normalize_stage.run), ("build", build.run), ("report", report.run),
                         ("verify", lambda: verify.run(skip_ocr_spot_check=args.skip_ocr_spot_check))):
            code = fn()
            if code != 0:
                log.error("%s failed (exit %d); pipeline stopped", name, code)
                return code
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
