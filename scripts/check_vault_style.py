#!/usr/bin/env python3
"""Deterministic style linter for Obsidian vault notes (per obsidian-notes skill)."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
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

CREATED_RE = re.compile(r"^Created:\s+\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?\s*$")
NOTE_TYPE_TAGS = {"#note", "#quicknote", "#paper"}
H1_RE = re.compile(r"^#\s+.+")
H3_RE = re.compile(r"^###\s+.+")
CALLOUT_RE = re.compile(r"^>\s*\[![A-Z]+\]")
FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
TAG_TOKEN_RE = re.compile(r"^#[a-z0-9_/-]+$")
WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
BOLD_TERM_RE = re.compile(r"\*\*([^*]{4,60}?)\*\*")

MAX_ATOMIC_LINES = 100
MAX_ATOMIC_H3 = 5

# Common LLM-essay filler phrases flagged as non-blocking warnings.
AI_SLOP_PATTERNS = (
    re.compile(r"\bdelve into\b", re.IGNORECASE),
    re.compile(r"\bfundamental inflection\b", re.IGNORECASE),
    re.compile(r"\bin today'?s rapidly evolving\b", re.IGNORECASE),
    re.compile(r"\btapestry of\b", re.IGNORECASE),
    re.compile(r"\bparadigm shift\b", re.IGNORECASE),
    re.compile(r"\bgame[- ]changer\b", re.IGNORECASE),
)

MAX_EM_DASHES_PER_100_LINES = 8


@dataclass(frozen=True)
class StyleIssue:
    file_path: str
    severity: str  # "error" | "warning"
    rule: str
    detail: str


def collect_all_markdown_files(root: Path) -> list[Path]:
    """Collect all vault markdown notes excluding infrastructure directories."""
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for filename in filenames:
            if filename.endswith(".md"):
                path = Path(dirpath) / filename
                if path.parent == root and filename in {"README.md", "CLAUDE.md"}:
                    continue
                files.append(path)
    return sorted(files)


def collect_changed_markdown_files(root: Path, base_ref: str) -> list[Path]:
    """Collect added/modified markdown notes since base_ref using git diff."""
    cmd = ["git", "diff", "--name-only", "--diff-filter=ACM", f"{base_ref}...HEAD"]
    result = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        fallback = [
            "git",
            "diff",
            "--name-only",
            "--diff-filter=ACM",
            f"{base_ref}..HEAD",
        ]
        result = subprocess.run(
            fallback, cwd=root, capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            raise RuntimeError(f"git diff failed: {result.stderr.strip()}")

    files: list[Path] = []
    for line in result.stdout.splitlines():
        rel = Path(line.strip())
        if rel.suffix != ".md":
            continue
        if any(part in EXCLUDED_DIRS for part in rel.parts):
            continue
        if len(rel.parts) == 1 and rel.name in {"README.md", "CLAUDE.md"}:
            continue
        full = root / rel
        if full.is_file():
            files.append(full)
    return sorted(files)


def lint_note(
    root: Path, path: Path, known_stems: dict[str, str] | None = None
) -> list[StyleIssue]:
    """Run deterministic structural checks and soft style warnings on one note."""
    rel_str = path.relative_to(root).as_posix()
    raw = path.read_text(encoding="utf-8", errors="ignore")
    lines = raw.splitlines()
    issues: list[StyleIssue] = []

    if len(lines) < 2:
        issues.append(
            StyleIssue(rel_str, "error", "frontmatter", "Note has fewer than 2 lines")
        )
        return issues

    # 1. No YAML frontmatter fences
    if lines[0].strip() == "---":
        issues.append(
            StyleIssue(
                rel_str,
                "error",
                "no-yaml-frontmatter",
                "YAML '---' frontmatter is forbidden; use 'Created:' on line 1",
            )
        )

    # 2. Line 1: Created timestamp
    if not CREATED_RE.match(lines[0]):
        issues.append(
            StyleIssue(
                rel_str,
                "error",
                "created-header",
                f"Line 1 must match 'Created: YYYY-MM-DD HH:MM' (got: {lines[0]!r})",
            )
        )

    # 3. Line 2: Note type tag (#note, #quicknote, #paper)
    line2_tokens = set(lines[1].strip().split())
    note_types = line2_tokens & NOTE_TYPE_TAGS
    if not note_types:
        issues.append(
            StyleIssue(
                rel_str,
                "error",
                "note-type-tag",
                f"Line 2 must include #note, #quicknote, or #paper (got: {lines[1]!r})",
            )
        )

    # Strip fenced code blocks before body checks
    body_no_code = FENCED_CODE_RE.sub("", raw)
    body_lines = body_no_code.splitlines()

    # 4. No H1 headings in body
    for idx, line in enumerate(body_lines, start=1):
        if H1_RE.match(line):
            issues.append(
                StyleIssue(
                    rel_str,
                    "error",
                    "no-h1",
                    f"H1 heading found in body (line ~{idx}): {line[:60]}",
                )
            )
            break

    # 5. Tags section at bottom
    tags_header_idx = next(
        (i for i, ln in enumerate(lines) if ln.strip() == "#### Tags"), None
    )
    if tags_header_idx is None:
        issues.append(
            StyleIssue(rel_str, "error", "missing-tags", "Missing '#### Tags' section")
        )
    else:
        tag_lines = [ln.strip() for ln in lines[tags_header_idx + 1 :] if ln.strip()]
        if not tag_lines:
            issues.append(
                StyleIssue(
                    rel_str, "error", "empty-tags", "'#### Tags' section has no tags"
                )
            )
        else:
            bad_tags = [
                tok for tok in tag_lines[0].split() if not TAG_TOKEN_RE.match(tok)
            ]
            if bad_tags:
                issues.append(
                    StyleIssue(
                        rel_str,
                        "error",
                        "tag-format",
                        f"Tags must be lowercase underscore-separated: {bad_tags}",
                    )
                )

    # 6. References section for full #note files (skip Coffee/Training logs)
    top_folder = path.relative_to(root).parts[0]
    if "#note" in note_types and top_folder not in {"Coffee", "Training"}:
        has_refs = any(
            ln.strip() in {"## References", "## Resources"} for ln in body_lines
        )
        if not has_refs:
            issues.append(
                StyleIssue(
                    rel_str,
                    "warning",
                    "missing-references",
                    "#note should include a '## References' section",
                )
            )

    # 7. Soft warning: Obsidian callouts
    if any(CALLOUT_RE.match(ln) for ln in body_lines):
        issues.append(
            StyleIssue(
                rel_str,
                "warning",
                "obsidian-callout",
                "Obsidian callout (> [!TYPE]) found; prefer bold '**Note:**' prefix",
            )
        )

    # 8. Soft warning: excessive em-dashes
    em_dash_count = body_no_code.count("—")
    threshold = max(6, int((len(body_lines) / 100.0) * MAX_EM_DASHES_PER_100_LINES))
    if em_dash_count > threshold:
        issues.append(
            StyleIssue(
                rel_str,
                "warning",
                "em-dash-density",
                f"High em-dash count ({em_dash_count} in {len(body_lines)} lines); "
                "check for AI-style prose",
            )
        )

    # 9. Soft warning: AI-slop phrases
    for pattern in AI_SLOP_PATTERNS:
        match = pattern.search(body_no_code)
        if match:
            issues.append(
                StyleIssue(
                    rel_str,
                    "warning",
                    "ai-phrasing",
                    f"Flagged phrase {match.group(0)!r}; prefer direct wording",
                )
            )

    # 10. Soft warning: hub-and-spoke connectivity (no internal wikilinks)
    wikilinks = {m.group(1).strip().lower() for m in WIKILINK_RE.finditer(body_no_code)}
    rel_parts = path.relative_to(root).parts
    is_log_or_inbox = top_folder == "Inbox" or "Logs" in rel_parts
    if not is_log_or_inbox and not wikilinks:
        issues.append(
            StyleIssue(
                rel_str,
                "warning",
                "no-wikilinks",
                "Note has no internal [[wikilinks]]; link up to a parent hub or related concepts",
            )
        )

    # 11. Soft warning: bold term matches an existing vault note but is not wikilinked
    if known_stems:
        self_stem = path.stem.lower()
        flagged_terms: set[str] = set()
        for match in BOLD_TERM_RE.finditer(body_no_code):
            raw_term = match.group(1).strip().rstrip(":").strip()
            term_key = raw_term.lower()
            if (
                term_key in known_stems
                and term_key != self_stem
                and term_key not in wikilinks
                and term_key not in flagged_terms
                and "[[" not in raw_term
            ):
                flagged_terms.add(term_key)
                target = known_stems[term_key]
                issues.append(
                    StyleIssue(
                        rel_str,
                        "warning",
                        "unlinked-existing-concept",
                        f"Bold term '**{raw_term}**' matches existing note [[{target}]] but is not wikilinked",
                    )
                )

    # 12. Soft warning: oversized multi-section note (atomic split candidate)
    h3_count = sum(1 for ln in body_lines if H3_RE.match(ln))
    is_exempt_length = "#paper" in note_types or "Dashboard" in path.stem
    if (
        not is_exempt_length
        and len(body_lines) > MAX_ATOMIC_LINES
        and h3_count >= MAX_ATOMIC_H3
    ):
        issues.append(
            StyleIssue(
                rel_str,
                "warning",
                "atomic-split-candidate",
                f"Long multi-section note ({len(body_lines)} lines, {h3_count} H3 headings); "
                "consider splitting into atomic spoke notes",
            )
        )

    return issues


def write_summary(files_checked: int, issues: list[StyleIssue]) -> None:
    """Print Markdown summary and append to GITHUB_STEP_SUMMARY when available."""
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]

    lines = [
        "## Vault Style Lint Summary",
        "",
        f"- **Files checked:** {files_checked}",
        f"- **Errors:** {len(errors)}",
        f"- **Warnings:** {len(warnings)}",
        "",
    ]

    if errors:
        lines.append("### Errors")
        for item in errors:
            lines.append(f"- `{item.file_path}` [{item.rule}]: {item.detail}")
        lines.append("")

    if warnings:
        lines.append("### Warnings (non-blocking)")
        for item in warnings:
            lines.append(f"- `{item.file_path}` [{item.rule}]: {item.detail}")
        lines.append("")

    report = "\n".join(lines)
    print(report)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report + "\n")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Lint Obsidian vault note conventions."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true", help="Lint all vault notes.")
    mode.add_argument(
        "--changed-since",
        metavar="REF",
        help="Lint only notes added or modified since git REF.",
    )
    mode.add_argument("--files", nargs="+", help="Explicit list of note files to lint.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    root = Path.cwd()

    if args.all:
        files = collect_all_markdown_files(root)
    elif args.changed_since:
        files = collect_changed_markdown_files(root, args.changed_since)
    else:
        files = [Path(f).resolve() for f in args.files if Path(f).is_file()]

    if not files:
        print("No markdown notes to lint.")
        return 0

    known_stems = {p.stem.lower(): p.stem for p in collect_all_markdown_files(root)}

    all_issues: list[StyleIssue] = []
    for path in files:
        all_issues.extend(lint_note(root, path, known_stems))

    write_summary(len(files), all_issues)
    return 1 if any(i.severity == "error" for i in all_issues) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
