from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
import time

from common import ROOT


DEFAULT_TARGETS = ROOT / "data" / "raw" / "targets_batch3.csv"
DEFAULT_OUTPUT = ROOT / "data" / "raw" / "raw_comments_bilibili_public_auto.csv"
LOG_PATH = ROOT / "data" / "exports" / "auto_collect_bilibili.log"


def log(message: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat()
    line = f"[{stamp}] {message}"
    print(line, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as file:
        file.write(line + "\n")


def run_command(command: list[str]) -> tuple[int, str]:
    completed = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return completed.returncode, completed.stdout


def is_limited(output: str) -> bool:
    markers = [
        "HTTP Error 412",
        "Precondition Failed",
        "sub replies stopped: -352",
        "-> failed:",
    ]
    return any(marker in output for marker in markers)


def probe(targets: Path, probe_targets: int) -> bool:
    probe_output = ROOT / "data" / "raw" / "probe_bilibili.csv"
    command = [
        sys.executable,
        "scripts/collect_public_bilibili.py",
        "--targets",
        str(targets),
        "--output",
        str(probe_output),
        "--limit-targets",
        str(probe_targets),
        "--workers",
        "1",
        "--delay",
        "10",
        "--no-sub-replies",
    ]
    code, output = run_command(command)
    log("Probe output:\n" + output.strip())
    return code == 0 and not is_limited(output) and "Wrote 0 raw comments" not in output


def collect(targets: Path, output: Path, delay: int) -> int:
    command = [
        sys.executable,
        "scripts/collect_public_bilibili.py",
        "--targets",
        str(targets),
        "--output",
        str(output),
        "--append",
        "--workers",
        "1",
        "--delay",
        str(delay),
        "--no-sub-replies",
    ]
    code, output_text = run_command(command)
    log("Collect output:\n" + output_text.strip())
    return code


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--targets", type=Path, default=DEFAULT_TARGETS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--check-every-minutes", type=int, default=60)
    parser.add_argument("--max-hours", type=float, default=24)
    parser.add_argument("--collect-delay", type=int, default=10)
    parser.add_argument(
        "--probe-targets",
        type=int,
        default=1,
        help="Number of targets to probe each check. Values above 5 are capped.",
    )
    args = parser.parse_args()

    if args.check_every_minutes < 30:
        raise SystemExit("--check-every-minutes must be at least 30")
    if not args.targets.exists():
        raise SystemExit(f"Missing targets file: {args.targets}")

    probe_targets = max(1, min(args.probe_targets, 5))
    deadline = datetime.now(timezone.utc) + timedelta(hours=args.max_hours)
    log(
        "Auto collector started. "
        f"targets={args.targets}, output={args.output}, "
        f"check_every={args.check_every_minutes}m, max_hours={args.max_hours}, "
        f"probe_targets={probe_targets}"
    )

    while datetime.now(timezone.utc) < deadline:
        if probe(args.targets, probe_targets):
            log("Probe succeeded. Starting full collection.")
            code = collect(args.targets, args.output, args.collect_delay)
            if code == 0:
                log("Collection finished.")
                return
            log(f"Collection command exited with code {code}. Will wait and retry.")
        else:
            log("Probe still limited or empty. Waiting.")

        time.sleep(args.check_every_minutes * 60)

    log("Auto collector stopped: reached max-hours without successful collection.")


if __name__ == "__main__":
    main()
