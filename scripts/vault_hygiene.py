#!/usr/bin/env python3
"""Weekly vault garbage-collection audit: orphans, stale Inbox items, thin notes."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

EXCLUDED_DIRS = {
    ".git",
    ".github",
    ".mypy_cache",
    ".notes",
    ".obsidian",
    ".ruff_cache",
    ".skills",
    ".agents",
    "__site",
    "__obsidian",
    "custom-site-assets",
    "design-mockup",
    "node_modules",
    "PDFs",
    "Templates",
    "scripts",
}

# Folders where standalone log/index notes are expected to have zero backlinks.
ORPHAN_EXEMPT_FOLDERS = {"Coffee", "Training", "Inbox"}

WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
CREATED_DATE_RE = re.compile(r"^Created:\s+(\d{4}-\d{2}-\d{2})")


def collect_notes(root: Path) -> list[Path]:
    """Return all vault markdown notes excluding infrastructure directories."""
    notes: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for filename in filenames:
            if filename.endswith(".md"):
                path = Path(dirpath) / filename
                if path.parent == root and filename in {"README.md", "CLAUDE.md"}:
                    continue
                notes.append(path)
    return sorted(notes)


def run_audit(
    root: Path, thin_word_limit: int, stale_inbox_days: int
) -> dict[str, object]:
    """Compute orphan notes, thin #note entries, and stale Inbox captures."""
    notes = collect_notes(root)
    incoming_counts: dict[str, int] = {p.stem: 0 for p in notes}
    thin_notes: list[tuple[str, int]] = []
    stale_inbox: list[tuple[str, int]] = []
    now = datetime.now(tz=timezone.utc)

    for path in notes:
        rel_str = path.relative_to(root).as_posix()
        raw = path.read_text(encoding="utf-8", errors="ignore")
        body_no_code = FENCED_CODE_RE.sub("", raw)

        # Count incoming wikilinks from other notes
        seen_targets: set[str] = set()
        for match in WIKILINK_RE.finditer(body_no_code):
            target = os.path.basename(match.group(1).strip())
            if target and target != path.stem and target not in seen_targets:
                seen_targets.add(target)
                if target in incoming_counts:
                    incoming_counts[target] += 1

        # Detect thin #note entries (excluding Coffee/Training logs)
        lines = raw.splitlines()
        top_folder = path.relative_to(root).parts[0]
        if len(lines) >= 2 and "#note" in lines[1].split():
            if top_folder not in ORPHAN_EXEMPT_FOLDERS:
                words = len(body_no_code.split())
                if words < thin_word_limit:
                    thin_notes.append((rel_str, words))

        # Detect stale Inbox items
        if top_folder == "Inbox":
            age_days = 0
            if lines:
                m = CREATED_DATE_RE.match(lines[0])
                if m:
                    created = datetime.strptime(m.group(1), "%Y-%m-%d").replace(
                        tzinfo=timezone.utc
                    )
                    age_days = (now - created).days
                else:
                    mtime = datetime.fromtimestamp(
                        path.stat().st_mtime, tz=timezone.utc
                    )
                    age_days = (now - mtime).days
            if age_days >= stale_inbox_days:
                stale_inbox.append((rel_str, age_days))

    orphans = [
        p.relative_to(root).as_posix()
        for p in notes
        if incoming_counts.get(p.stem, 0) == 0
        and p.relative_to(root).parts[0] not in ORPHAN_EXEMPT_FOLDERS
    ]

    return {
        "total_notes": len(notes),
        "orphan_count": len(orphans),
        "orphans": orphans,
        "thin_note_count": len(thin_notes),
        "thin_notes": sorted(thin_notes, key=lambda item: item[1]),
        "stale_inbox_count": len(stale_inbox),
        "stale_inbox": sorted(stale_inbox, key=lambda item: -item[1]),
    }


def format_markdown(report: dict[str, object], max_items: int) -> str:
    """Format audit metrics into a concise Markdown summary."""
    orphans = report["orphans"]
    thin_notes = report["thin_notes"]
    stale_inbox = report["stale_inbox"]
    assert isinstance(orphans, list)
    assert isinstance(thin_notes, list)
    assert isinstance(stale_inbox, list)

    lines = [
        "## Weekly Vault Hygiene Audit",
        "",
        f"- **Total notes scanned:** {report['total_notes']}",
        f"- **Orphan notes (0 incoming links):** {report['orphan_count']}",
        f"- **Thin `#note` files (<150 words):** {report['thin_note_count']}",
        f"- **Stale `Inbox/` captures (>=14 days):** {report['stale_inbox_count']}",
        "",
    ]

    if stale_inbox:
        lines.append("### Stale Inbox Items (Ready for Triage)")
        for path_str, age in stale_inbox[:max_items]:
            lines.append(f"- `{path_str}` ({age} days old)")
        lines.append("")

    if orphans:
        lines.append(f"### Sample Orphan Notes (showing up to {max_items})")
        for path_str in orphans[:max_items]:
            lines.append(f"- `{path_str}`")
        lines.append("")

    if thin_notes:
        lines.append(f"### Sample Thin Notes (showing up to {max_items})")
        for path_str, words in thin_notes[:max_items]:
            lines.append(f"- `{path_str}` ({words} words)")
        lines.append("")

    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Obsidian vault hygiene audit.")
    parser.add_argument(
        "--thin-words",
        type=int,
        default=150,
        help="Word threshold below which a #note is flagged as thin (default: 150).",
    )
    parser.add_argument(
        "--stale-inbox-days",
        type=int,
        default=14,
        help="Days before an Inbox/ note is flagged as stale (default: 14).",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=20,
        help="Max sample items printed per section (default: 20).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of Markdown.",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    report = run_audit(Path.cwd(), args.thin_words, args.stale_inbox_days)

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    markdown = format_markdown(report, args.max_items)
    print(markdown)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
