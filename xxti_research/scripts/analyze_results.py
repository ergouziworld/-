from __future__ import annotations

from collections import Counter, defaultdict

from common import CLASSIFIED_COMMENTS_CSV, EXPORTS_DIR, LABELS, read_csv, write_csv


def pct(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "0.0000"
    return f"{numerator / denominator:.4f}"


def summarize_by_label(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    total = len(rows)
    counter = Counter()
    for row in rows:
        for label in LABELS:
            if str(row.get(f"label_{label}", "0")) == "1":
                counter[label] += 1
    return [
        {
            "label": label,
            "count": counter[label],
            "share_of_comments": pct(counter[label], total),
        }
        for label in LABELS
    ]


def summarize_group(rows: list[dict[str, str]], group_field: str) -> list[dict[str, object]]:
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[row.get(group_field, "") or "unknown"].append(row)

    output = []
    for group, group_rows in sorted(groups.items()):
        total = len(group_rows)
        counts = Counter()
        for row in group_rows:
            for label in LABELS:
                if str(row.get(f"label_{label}", "0")) == "1":
                    counts[label] += 1
        base = {group_field: group, "comments": total}
        for label in LABELS:
            base[f"{label}_count"] = counts[label]
            base[f"{label}_share"] = pct(counts[label], total)
        output.append(base)
    return output


def main() -> None:
    if not CLASSIFIED_COMMENTS_CSV.exists():
        raise SystemExit(f"Missing classified file: {CLASSIFIED_COMMENTS_CSV}")

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    rows = read_csv(CLASSIFIED_COMMENTS_CSV)
    write_csv(
        EXPORTS_DIR / "summary_by_label.csv",
        summarize_by_label(rows),
        ["label", "count", "share_of_comments"],
    )

    group_fields = ["platform", "country_group"]
    for group_field in group_fields:
        group_rows = summarize_group(rows, group_field)
        fields = [group_field, "comments"]
        for label in LABELS:
            fields.extend([f"{label}_count", f"{label}_share"])
        write_csv(EXPORTS_DIR / f"summary_by_{group_field}.csv", group_rows, fields)

    print(f"Wrote summaries to: {EXPORTS_DIR}")


if __name__ == "__main__":
    main()
