from __future__ import annotations

import argparse
from pathlib import Path

from build_12_reason_showcase import HTML_OUTPUT, INPUT, SAMPLE_OUTPUT, render_html, reason_counts
from common import read_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="Render the 12-reason showcase HTML from verified samples.")
    parser.add_argument("--classified-input", type=Path, default=INPUT)
    parser.add_argument("--samples-input", type=Path, default=SAMPLE_OUTPUT)
    parser.add_argument("--html-output", type=Path, default=HTML_OUTPUT)
    args = parser.parse_args()

    classified_rows = read_csv(args.classified_input)
    sample_rows = read_csv(args.samples_input)
    args.html_output.parent.mkdir(parents=True, exist_ok=True)
    args.html_output.write_text(
        render_html(sample_rows, reason_counts(classified_rows), total_rows=len(classified_rows)),
        encoding="utf-8",
    )
    print(f"Wrote showcase page: {args.html_output}")


if __name__ == "__main__":
    main()
