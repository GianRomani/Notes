#!/usr/bin/env python3
"""Validate internal Obsidian wikilinks and external HTTP(S) URLs in vault notes."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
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

SKIP_HOSTS = {
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "example.com",
    "example.org",
    "your-domain.com",
}

# Status codes that usually indicate bot-blocking or rate-limiting, not dead links.
WARNING_HTTP_CODES = {401, 403, 429, 502, 503, 504}

WIKILINK_RE = re.compile(r"(!?)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
BARE_URL_RE = re.compile(r"(?<![(\[<])(https?://[^\s<>)\]]+)")
FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class LinkIssue:
    file_path: str
    kind: str  # "wikilink" | "url"
    target: str
    severity: str  # "error" | "warning"
    detail: str


def build_vault_index(root: Path) -> tuple[set[str], set[str], set[str]]:
    """Return (note_stems, relative_note_paths, asset_filenames) across the vault."""
    note_stems: set[str] = set()
    rel_notes: set[str] = set()
    asset_names: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for filename in filenames:
            asset_names.add(filename)
            if filename.endswith(".md"):
                full = Path(dirpath) / filename
                rel = full.relative_to(root).with_suffix("").as_posix()
                note_stems.add(full.stem)
                rel_notes.add(rel)

    return note_stems, rel_notes, asset_names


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
        # Fallback for shallow clones or two-dot ranges (e.g. HEAD~1..HEAD).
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


def strip_code(text: str) -> str:
    """Remove fenced code blocks and inline code spans before link extraction."""
    without_fences = FENCED_CODE_RE.sub("", text)
    return INLINE_CODE_RE.sub("", without_fences)


def clean_url(url: str) -> str:
    """Strip common trailing punctuation from extracted URLs."""
    return url.rstrip(".,;:!?\"'")


def should_skip_url(url: str) -> bool:
    """Skip local/placeholder URLs that are not meant to resolve publicly."""
    lower = url.lower()
    return any(f"://{host}" in lower for host in SKIP_HOSTS)


def check_url(url: str, timeout: float) -> tuple[str, str]:
    """Return (severity, detail) where severity is 'ok', 'warning', or 'error'."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return ("error", f"Unsupported URL scheme: {parsed.scheme}")
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.8"}
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            # Scheme is strictly validated to http/https above (blocks file:// SSRF).
            # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = resp.getcode()
                if code and 200 <= code < 400:
                    return ("ok", f"HTTP {code}")
                if code in WARNING_HTTP_CODES:
                    return ("warning", f"HTTP {code}")
                return ("error", f"HTTP {code}")
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in {400, 403, 405, 501}:
                continue
            if exc.code in WARNING_HTTP_CODES:
                return ("warning", f"HTTP {exc.code}")
            return ("error", f"HTTP {exc.code}")
        except TimeoutError:
            return ("warning", f"Timeout after {timeout:.0f}s")
        except urllib.error.URLError as exc:
            reason = str(exc.reason)
            if "timed out" in reason.lower():
                return ("warning", f"Timeout after {timeout:.0f}s")
            return ("error", f"URL error: {reason}")
        except Exception as exc:  # noqa: BLE001
            return ("error", f"Request error: {exc}")
    return ("error", "Unable to fetch URL")


def inspect_files(
    root: Path,
    files: list[Path],
    skip_external: bool,
    timeout: float,
    max_workers: int,
) -> tuple[list[LinkIssue], int, int]:
    """Validate wikilinks and optionally external URLs across files."""
    note_stems, rel_notes, asset_names = build_vault_index(root)
    issues: list[LinkIssue] = []
    wikilink_count = 0
    url_sources: dict[str, list[str]] = {}

    for path in files:
        rel_str = path.relative_to(root).as_posix()
        text = strip_code(path.read_text(encoding="utf-8", errors="ignore"))

        for match in WIKILINK_RE.finditer(text):
            is_embed = bool(match.group(1))
            # Obsidian escapes the alias pipe inside Markdown tables as `[[Target\|Alias]]`.
            target = match.group(2).rstrip("\\").strip()
            if not target:
                continue
            wikilink_count += 1
            base = os.path.basename(target)
            if is_embed:
                exists = (
                    base in asset_names or target in rel_notes or base in note_stems
                )
            else:
                exists = base in note_stems or target in rel_notes
            if not exists:
                issues.append(
                    LinkIssue(
                        file_path=rel_str,
                        kind="wikilink",
                        target=f"[[{target}]]",
                        severity="error",
                        detail="Target note or asset not found in vault",
                    )
                )

        if not skip_external:
            found_urls: set[str] = set()
            for match in MARKDOWN_LINK_RE.finditer(text):
                found_urls.add(clean_url(match.group(1)))
            for match in BARE_URL_RE.finditer(text):
                found_urls.add(clean_url(match.group(1)))

            for url in found_urls:
                if should_skip_url(url):
                    continue
                url_sources.setdefault(url, []).append(rel_str)

    if not skip_external and url_sources:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(check_url, url, timeout): url for url in url_sources}
            for future in as_completed(futures):
                url = futures[future]
                severity, detail = future.result()
                if severity == "ok":
                    continue
                for rel_str in url_sources[url]:
                    issues.append(
                        LinkIssue(
                            file_path=rel_str,
                            kind="url",
                            target=url,
                            severity=severity,
                            detail=detail,
                        )
                    )

    issues.sort(key=lambda i: (i.severity != "error", i.file_path, i.kind, i.target))
    return issues, wikilink_count, len(url_sources)


def write_summary(
    files_checked: int,
    wikilinks_checked: int,
    urls_checked: int,
    issues: list[LinkIssue],
) -> None:
    """Write a readable Markdown report to stdout and GITHUB_STEP_SUMMARY if set."""
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]

    lines = [
        "## Note Link Check Summary",
        "",
        f"- **Files checked:** {files_checked}",
        f"- **Wikilinks checked:** {wikilinks_checked}",
        f"- **Unique external URLs checked:** {urls_checked}",
        f"- **Errors:** {len(errors)}",
        f"- **Warnings:** {len(warnings)}",
        "",
    ]

    if errors:
        lines.append("### Errors")
        for item in errors:
            lines.append(
                f"- `{item.file_path}` ({item.kind}): `{item.target}` -> {item.detail}"
            )
        lines.append("")

    if warnings:
        lines.append("### Warnings (non-blocking)")
        for item in warnings:
            lines.append(
                f"- `{item.file_path}` ({item.kind}): `{item.target}` -> {item.detail}"
            )
        lines.append("")

    report = "\n".join(lines)
    print(report)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report + "\n")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate Obsidian wikilinks and external URLs."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--all", action="store_true", help="Check all markdown notes in the vault."
    )
    mode.add_argument(
        "--changed-since",
        metavar="REF",
        help="Check only markdown notes added or modified since git REF.",
    )
    mode.add_argument(
        "--files", nargs="+", help="Explicit list of markdown files to check."
    )
    parser.add_argument(
        "--skip-external",
        action="store_true",
        help="Validate internal wikilinks only (skip HTTP requests).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Per-URL HTTP timeout in seconds (default: 10).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=12,
        help="Concurrent worker threads for external URL checks (default: 12).",
    )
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
        print("No markdown notes to check.")
        return 0

    issues, wikilink_count, url_count = inspect_files(
        root=root,
        files=files,
        skip_external=args.skip_external,
        timeout=args.timeout,
        max_workers=args.workers,
    )
    write_summary(len(files), wikilink_count, url_count, issues)
    return 1 if any(i.severity == "error" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
