#!/usr/bin/env python3
"""Generate an annual Coffee Wrapped summary directly from Coffee/Logs/*.md."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

FIELD_RE = re.compile(r"^\s*-\s+\*\*([^:*]+):\*\*\s*(.+?)\s*$")
CREATED_DATE_RE = re.compile(r"^Created:\s+(\d{4}-\d{2}-\d{2})")
ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
RATING_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[–-]\s*(\d+(?:\.\d+)?))?\s*/\s*10")
SCORE_5_RE = re.compile(r"(\d+(?:\.\d+)?)\s*/\s*5")
WEIGHT_G_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g)\b", re.IGNORECASE)
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")

FLAVOR_BUCKETS: dict[str, tuple[str, ...]] = {
    "Tropical": ("mango", "passion fruit", "pineapple", "papaya", "guava", "tropical"),
    "Berries": (
        "blackberry",
        "strawberry",
        "raspberry",
        "blueberry",
        "cranberry",
        "blackcurrant",
        "berry",
        "red fruit",
        "red berries",
    ),
    "Citrus": (
        "orange",
        "lemon",
        "lime",
        "grapefruit",
        "mandarin",
        "bergamot",
        "citrus",
    ),
    "Stone Fruit": ("apricot", "peach", "plum", "cherry", "stone fruit"),
    "Floral & Tea": (
        "jasmine",
        "rose",
        "violet",
        "elderflower",
        "floral",
        "flower",
        "tea",
    ),
    "Sweet & Cocoa": (
        "chocolate",
        "cacao",
        "caramel",
        "honey",
        "brown sugar",
        "maple",
        "dulce de leche",
        "almond",
        "hazelnut",
        "buttercream",
    ),
}


@dataclass(frozen=True)
class CoffeeEntry:
    file_name: str
    title: str
    date: str
    roaster: str
    origin_country: str
    varietal: str
    process: str
    process_bucket: str
    weight_grams: float | None
    rating: float | None
    would_rebuy: str | None
    funk: float | None
    note_accuracy: float | None
    winning_method: str | None
    bag_notes: str
    one_line_verdict: str | None


def strip_markdown(text: str) -> str:
    """Remove markdown links, emphasis, and parenthetical notes."""
    cleaned = MD_LINK_RE.sub(r"\1", text)
    cleaned = cleaned.replace("**", "").replace("*", "").replace("`", "")
    return cleaned.strip()


def normalize_roaster(raw: str) -> str:
    """Extract clean roaster name without trailing city parenthetical."""
    cleaned = strip_markdown(raw)
    cleaned = re.split(r"\s*\(", cleaned, maxsplit=1)[0]
    cleaned = re.split(r"\s*/\s*", cleaned, maxsplit=1)[0]
    return cleaned.strip()


def normalize_country(raw: str) -> str:
    """Extract primary origin country from 'Country — Region' or similar."""
    cleaned = strip_markdown(raw)
    if not cleaned:
        return "Unknown"
    if "multi-origin" in cleaned.lower():
        return "Multi-Origin"
    country = re.split(r"\s*[—–\-,(/]", cleaned, maxsplit=1)[0].strip()
    return country or "Unknown"


def classify_process(raw: str) -> str:
    """Group processing methods into Experimental, Natural/Honey, Washed, or Other."""
    lower = raw.lower()
    if any(
        kw in lower
        for kw in (
            "anaerobic",
            "coferm",
            "co-ferm",
            "infused",
            "extended ferm",
            "culturing",
            "yeast",
            "hydro",
            "barrel",
        )
    ):
        return "Experimental / Anaerobic"
    if "natural" in lower or "honey" in lower:
        return "Natural & Honey"
    if "washed" in lower:
        return "Washed"
    return "Other / Unspecified"


def parse_rating(raw: str) -> float | None:
    """Parse '8 / 10' or range '7.5–8 / 10' into a float."""
    match = RATING_RE.search(raw)
    if not match:
        return None
    low = float(match.group(1))
    if match.group(2):
        return (low + float(match.group(2))) / 2.0
    return low


def parse_score_5(raw: str) -> float | None:
    """Parse a 1-5 score like '4 / 5'."""
    match = SCORE_5_RE.search(raw)
    return float(match.group(1)) if match else None


def parse_weight_grams(raw: str) -> float | None:
    """Parse bag weight such as '250g' or '0.25kg' into grams."""
    match = WEIGHT_G_RE.search(raw)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2).lower()
    return value * 1000.0 if unit == "kg" else value


def parse_log(path: Path) -> CoffeeEntry | None:
    """Parse one Coffee/Logs markdown note into a CoffeeEntry."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    if not lines:
        return None

    created_match = CREATED_DATE_RE.match(lines[0])
    created_date = created_match.group(1) if created_match else ""

    fields: dict[str, str] = {}
    for line in lines:
        match = FIELD_RE.match(line)
        if match:
            key = match.group(1).strip().lower()
            val = match.group(2).strip()
            fields.setdefault(key, val)

    tasted_raw = fields.get("tasted date", "")
    tasted_match = ISO_DATE_RE.search(tasted_raw)
    date_str = tasted_match.group(1) if tasted_match else created_date
    if not date_str:
        return None

    roaster_raw = (
        fields.get("roaster")
        or fields.get("roaster & venue")
        or fields.get("café")
        or "Unknown"
    )
    origin_raw = fields.get("origin & region") or fields.get("origin") or ""
    varietal_raw = fields.get("varietal") or fields.get("varietals") or ""
    process_raw = fields.get("process") or fields.get("processes") or ""
    rating_raw = (
        fields.get("overall rating")
        or fields.get("overall ratings")
        or fields.get("ratings")
        or ""
    )
    weight_raw = fields.get("weight") or fields.get("coffee name") or ""
    notes_raw = (
        fields.get("bag notes")
        or fields.get("bag notes (echoes)")
        or fields.get("official aroma & taste notes")
        or ""
    )

    rebuy_raw = fields.get("would rebuy")
    rebuy = strip_markdown(rebuy_raw) if rebuy_raw else None

    method_raw = fields.get("winning method")
    winning_method = strip_markdown(method_raw) if method_raw else None

    verdict_raw = fields.get("one-line verdict")
    verdict = strip_markdown(verdict_raw) if verdict_raw else None

    return CoffeeEntry(
        file_name=path.name,
        title=path.stem,
        date=date_str,
        roaster=normalize_roaster(roaster_raw),
        origin_country=normalize_country(origin_raw),
        varietal=strip_markdown(varietal_raw) or "Unspecified",
        process=strip_markdown(process_raw) or "Unspecified",
        process_bucket=classify_process(process_raw),
        weight_grams=parse_weight_grams(weight_raw),
        rating=parse_rating(rating_raw),
        would_rebuy=rebuy,
        funk=parse_score_5(fields.get("funk / ferment intensity", "")),
        note_accuracy=parse_score_5(fields.get("note accuracy", "")),
        winning_method=winning_method,
        bag_notes=strip_markdown(notes_raw),
        one_line_verdict=verdict,
    )


def summarize(entries: list[CoffeeEntry], year: int) -> dict[str, Any]:
    """Aggregate annual stats from parsed CoffeeEntry items."""
    rated = [e for e in entries if e.rating is not None]
    weights = [e.weight_grams for e in entries if e.weight_grams is not None]
    funks = [e.funk for e in entries if e.funk is not None]
    accuracies = [e.note_accuracy for e in entries if e.note_accuracy is not None]

    roasters = Counter(e.roaster for e in entries if e.roaster != "Unknown")
    origins = Counter(
        e.origin_country
        for e in entries
        if e.origin_country not in {"Unknown", "Multi-Origin"}
    )
    months = Counter(e.date[:7] for e in entries)
    rebuy = Counter(e.would_rebuy for e in entries if e.would_rebuy)
    methods = Counter(e.winning_method for e in entries if e.winning_method)

    process_ratings: dict[str, list[float]] = {}
    for entry in entries:
        if entry.rating is not None:
            process_ratings.setdefault(entry.process_bucket, []).append(entry.rating)

    process_summary = {
        bucket: {
            "count": len(scores),
            "avg_rating": round(sum(scores) / len(scores), 2),
        }
        for bucket, scores in sorted(
            process_ratings.items(), key=lambda kv: -len(kv[1])
        )
    }

    flavor_counts: Counter[str] = Counter()
    for entry in entries:
        lower_notes = entry.bag_notes.lower()
        for bucket, keywords in FLAVOR_BUCKETS.items():
            if any(kw in lower_notes for kw in keywords):
                flavor_counts[bucket] += 1

    hall_of_fame = sorted(rated, key=lambda e: -(e.rating or 0.0))[:8]

    return {
        "year": year,
        "total_logs": len(entries),
        "unique_roasters": len(roasters),
        "unique_origins": len(origins),
        "total_weight_kg": round(sum(weights) / 1000.0, 2) if weights else None,
        "weight_logged_count": len(weights),
        "avg_rating": (
            round(sum(e.rating or 0.0 for e in rated) / len(rated), 2)
            if rated
            else None
        ),
        "avg_funk": round(sum(funks) / len(funks), 2) if funks else None,
        "avg_note_accuracy": (
            round(sum(accuracies) / len(accuracies), 2) if accuracies else None
        ),
        "top_roasters": roasters.most_common(5),
        "top_origins": origins.most_common(8),
        "monthly_cadence": sorted(months.items()),
        "process_summary": process_summary,
        "flavor_clusters": flavor_counts.most_common(),
        "would_rebuy": dict(rebuy),
        "winning_methods": methods.most_common(5),
        "hall_of_fame": [
            {
                "title": e.title,
                "roaster": e.roaster,
                "origin": e.origin_country,
                "rating": e.rating,
                "verdict": e.one_line_verdict,
            }
            for e in hall_of_fame
        ],
        "entries": [asdict(e) for e in entries],
    }


def format_markdown(data: dict[str, Any]) -> str:
    """Render summary dictionary as concise Markdown."""
    lines = [
        f"## {data['year']} Coffee Wrapped (Vault Summary)",
        "",
        f"- **Logs:** {data['total_logs']}",
        f"- **Unique Roasters:** {data['unique_roasters']}",
        f"- **Origin Countries:** {data['unique_origins']}",
        f"- **Average Rating:** {data['avg_rating']} / 10",
    ]
    if data["total_weight_kg"] is not None:
        lines.append(
            f"- **Logged Weight:** {data['total_weight_kg']} kg "
            f"({data['weight_logged_count']}/{data['total_logs']} logs)"
        )
    if data["avg_funk"] is not None:
        lines.append(f"- **Avg Funk Intensity:** {data['avg_funk']} / 5")
    if data["avg_note_accuracy"] is not None:
        lines.append(f"- **Avg Note Accuracy:** {data['avg_note_accuracy']} / 5")

    lines.extend(["", "### Top Roasters"])
    for name, count in data["top_roasters"]:
        lines.append(f"- **{name}:** {count}")

    lines.extend(["", "### Top Origins"])
    for name, count in data["top_origins"]:
        lines.append(f"- **{name}:** {count}")

    lines.extend(["", "### Process Ratings"])
    for bucket, stats in data["process_summary"].items():
        lines.append(
            f"- **{bucket}:** {stats['avg_rating']} / 10 ({stats['count']} rated)"
        )

    lines.extend(["", "### Hall of Fame"])
    for item in data["hall_of_fame"]:
        extra = f" — {item['verdict']}" if item["verdict"] else ""
        lines.append(
            f"- **{item['rating']} / 10:** [[Coffee/Logs/{item['title']}|{item['title']}]] "
            f"({item['origin']}){extra}"
        )

    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Summarize a year of Coffee/Logs notes for Coffee Wrapped."
    )
    parser.add_argument(
        "--year", type=int, required=True, help="Target year (e.g. 2026 or 2027)."
    )
    parser.add_argument(
        "--logs-dir",
        type=Path,
        default=Path("Coffee/Logs"),
        help="Path to Coffee/Logs directory.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if not args.logs_dir.is_dir():
        print(f"Logs directory not found: {args.logs_dir}", file=sys.stderr)
        return 1

    entries: list[CoffeeEntry] = []
    for path in sorted(args.logs_dir.glob("*.md")):
        entry = parse_log(path)
        if entry and entry.date.startswith(f"{args.year}-"):
            entries.append(entry)

    data = summarize(entries, args.year)
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(format_markdown(data))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
