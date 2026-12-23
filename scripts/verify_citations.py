"""Verify source citations, frontmatter paths, Wiki links, orphan pages, line drift, and Mermaid blocks."""

from __future__ import annotations

import argparse
from collections import deque
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
from urllib.parse import unquote

from git_common import (
    add_repo_binding_args,
    commit_exists,
    git,
    load_repo_specs,
    normalize_rel_path,
    parse_frontmatter,
    resolve_commit,
    resolve_repos,
    run_git,
)

CITATION_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"([A-Za-z0-9_.-]+)@([0-9a-fA-F]{7,40}):([^\s`\"'<>|]+?):L?(\d+)(?:-L?(\d+))?"
    r"(?=$|[\s`\"'*~,.;:)\]}>|，。；、）])"
)
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
BACKTICK_SPAN_RE = re.compile(r"`([^`\n]+)`")
SYMBOL_TOKEN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]{2,})(?:\(\))?$")
HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")

MERMAID_HEADERS = {
    "flowchart",
    "graph",
    "sequenceDiagram",
    "stateDiagram",
    "stateDiagram-v2",
    "classDiagram",
    "erDiagram",
    "gantt",
    "pie",
    "gitGraph",
    "journey",
    "mindmap",
    "timeline",
    "quadrantChart",
    "xychart-beta",
    "sankey-beta",
    "block-beta",
    "packet-beta",
    "architecture-beta",
    "C4Context",
    "C4Container",
    "C4Component",
    "C4Deployment",
}
SEQ_BLOCK_OPEN_RE = re.compile(r"^(alt|opt|loop|par|critical|break|rect|box)\b")
FLOW_UNQUOTED_PAREN_RE = re.compile(r"\[[^\]\"]*[()][^\]\"]*\]")
EXTERNAL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
LINE_DRIFT_WINDOW = 5


def _extract_code_symbols_on_line(line: str, repo_aliases: set[str]) -> list[str]:
    """Extract unambiguous backticked code identifiers (snake_case, CamelCase, or fn()) on a line."""
    without_citations = CITATION_RE.sub("", line)
    symbols: list[str] = []
    seen: set[str] = set()
    for span in BACKTICK_SPAN_RE.findall(without_citations):
        token = span.strip()
        if not token or "/" in token or "\\" in token or ":" in token or " " in token:
            continue
        match = SYMBOL_TOKEN_RE.match(token)
        if not match:
            continue
        ident = match.group(1)
        if ident.casefold() in repo_aliases:
            continue
        has_call_parens = token.endswith("()")
        has_underscore = "_" in ident
        is_camel = any(c.islower() for c in ident) and any(c.isupper() for c in ident)
        if (has_call_parens or has_underscore or is_camel) and ident not in seen:
            seen.add(ident)
            symbols.append(ident)
    return symbols


def _lint_mermaid_block(
    block_lines: list[str],
    start_line: int,
    page_label: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    meaningful: list[tuple[int, str]] = []
    for offset, raw in enumerate(block_lines):
        stripped = raw.strip()
        if not stripped or stripped.startswith("%%"):
            continue
        meaningful.append((start_line + offset, stripped))

    if not meaningful:
        errors.append({"page": page_label, "line": start_line, "type": "mermaid", "message": "Empty mermaid block"})
        return errors, warnings

    header_line, header_text = meaningful[0]
    header_kw = header_text.split()[0]
    if header_kw not in MERMAID_HEADERS:
        errors.append(
            {
                "page": page_label,
                "line": header_line,
                "type": "mermaid",
                "message": f"Unrecognized Mermaid diagram type '{header_kw}'",
            }
        )
        return errors, warnings

    is_flowchart = header_kw in {"flowchart", "graph"}
    is_sequence = header_kw == "sequenceDiagram"
    block_depth = 0

    for line_no, text in meaningful[1:]:
        code_part = text.split("%%", 1)[0].strip()
        if not code_part:
            continue

        if code_part.count('"') % 2 != 0:
            errors.append(
                {
                    "page": page_label,
                    "line": line_no,
                    "type": "mermaid",
                    "message": "Unclosed double quote in Mermaid statement",
                }
            )

        if is_flowchart:
            if code_part.startswith("subgraph ") or code_part == "subgraph":
                block_depth += 1
            elif code_part == "end":
                block_depth -= 1
            if FLOW_UNQUOTED_PAREN_RE.search(code_part):
                warnings.append(
                    {
                        "page": page_label,
                        "line": line_no,
                        "type": "mermaid",
                        "message": "Node label brackets [...] contain unquoted parentheses; quote the label for safety",
                    }
                )
        elif is_sequence:
            if SEQ_BLOCK_OPEN_RE.match(code_part):
                block_depth += 1
            elif code_part == "end":
                block_depth -= 1

        if block_depth < 0:
            errors.append(
                {
                    "page": page_label,
                    "line": line_no,
                    "type": "mermaid",
                    "message": "Unexpected 'end' without matching block opener",
                }
            )
            block_depth = 0

    if block_depth > 0:
        errors.append(
            {
                "page": page_label,
                "line": start_line,
                "type": "mermaid",
                "message": f"Unclosed Mermaid block(s): missing {block_depth} 'end' statement(s)",
            }
        )

    return errors, warnings


class _RepoObjectCache:
    """Cache Git commit checks, file line contents, and path existence checks across citations."""

    def __init__(self, resolved_repos: dict[str, dict[str, Any]]) -> None:
        self.resolved_repos = resolved_repos
        self._commit_cache: dict[tuple[str, str], str | None] = {}
        self._file_lines_cache: dict[tuple[str, str, str], list[str] | None] = {}
        self._path_exists_cache: dict[tuple[str, str, str], bool] = {}

    def check_commit(self, alias: str, sha: str) -> tuple[Path | None, str | None, str | None]:
        key = alias.casefold()
        repo_info = self.resolved_repos.get(key)
        if repo_info is None:
            return None, None, f"Unknown repository alias '{alias}'"
        if "error" in repo_info:
            return None, None, f"Repository '{alias}' unavailable: {repo_info['error']}"

        root: Path = repo_info["resolved_root"]
        cache_key = (key, sha)
        if cache_key not in self._commit_cache:
            if not commit_exists(root, sha):
                self._commit_cache[cache_key] = None
            else:
                try:
                    self._commit_cache[cache_key] = resolve_commit(root, sha)
                except (ValueError, subprocess.TimeoutExpired):
                    self._commit_cache[cache_key] = None

        full_sha = self._commit_cache[cache_key]
        if full_sha is None:
            return root, None, f"Commit '{sha}' not found in repository '{alias}'"
        return root, full_sha, None

    def path_exists(self, alias: str, root: Path, full_sha: str, rel_path: str) -> bool:
        clean = normalize_rel_path(rel_path)
        cache_key = (alias.casefold(), full_sha, clean)
        if cache_key not in self._path_exists_cache:
            if clean == "":
                self._path_exists_cache[cache_key] = True
            else:
                res = run_git(
                    root,
                    "--literal-pathspecs",
                    "ls-tree",
                    "-r",
                    "-z",
                    "--name-only",
                    full_sha,
                    "--",
                    clean,
                )
                self._path_exists_cache[cache_key] = res.returncode == 0 and bool(res.stdout.strip(b"\0"))
        return self._path_exists_cache[cache_key]

    def file_lines(self, alias: str, root: Path, full_sha: str, rel_path: str) -> list[str] | None:
        clean = normalize_rel_path(rel_path)
        cache_key = (alias.casefold(), full_sha, clean)
        if cache_key not in self._file_lines_cache:
            res = run_git(root, "cat-file", "-t", f"{full_sha}:{clean}")
            if res.returncode != 0 or res.stdout.decode("utf-8", "replace").strip() != "blob":
                self._file_lines_cache[cache_key] = None
            else:
                content = git(root, "show", f"{full_sha}:{clean}")
                self._file_lines_cache[cache_key] = content.splitlines()
        return self._file_lines_cache[cache_key]


def _verify_frontmatter(
    page_label: str,
    meta: dict[str, Any],
    fm_error: str | None,
    require_frontmatter: bool,
    cache: _RepoObjectCache,
) -> tuple[dict[str, str], list[dict[str, Any]], list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    fm_shas: dict[str, str] = {}

    if fm_error:
        errors.append({"page": page_label, "line": 1, "type": "frontmatter", "message": fm_error})
        return fm_shas, errors, warnings
    if not meta:
        if require_frontmatter:
            errors.append({"page": page_label, "line": 1, "type": "frontmatter", "message": "Missing YAML frontmatter"})
        return fm_shas, errors, warnings

    raw_repos = meta.get("repos")
    if isinstance(raw_repos, dict):
        for alias, raw_sha in raw_repos.items():
            alias_str = str(alias).strip()
            sha_str = str(raw_sha).strip()
            if not HEX_SHA_RE.match(sha_str):
                errors.append(
                    {
                        "page": page_label,
                        "line": 1,
                        "type": "frontmatter",
                        "message": f"Frontmatter repo '{alias_str}' must pin a commit SHA, got '{sha_str}'",
                    }
                )
                continue
            root, full_sha, err = cache.check_commit(alias_str, sha_str)
            if err or root is None or full_sha is None:
                errors.append({"page": page_label, "line": 1, "type": "frontmatter", "message": err})
            else:
                fm_shas[alias_str.casefold()] = full_sha

    raw_watched = meta.get("watched_paths")
    if isinstance(raw_watched, list):
        for entry in raw_watched:
            item = str(entry).strip()
            if not item:
                continue
            if ":" in item:
                alias_part, rel_part = item.split(":", 1)
                alias_str = alias_part.strip()
            elif len(fm_shas) == 1:
                alias_str = next(iter(fm_shas.keys()))
                rel_part = item
            else:
                errors.append(
                    {
                        "page": page_label,
                        "line": 1,
                        "type": "watched_path",
                        "message": f"watched_path '{item}' requires 'alias:path' format",
                    }
                )
                continue

            pin_sha = fm_shas.get(alias_str.casefold())
            repo_info = cache.resolved_repos.get(alias_str.casefold())
            if not pin_sha or not repo_info or "resolved_root" not in repo_info:
                errors.append(
                    {
                        "page": page_label,
                        "line": 1,
                        "type": "watched_path",
                        "message": f"Cannot verify watched_path '{item}': missing valid pinned commit for '{alias_str}'",
                    }
                )
                continue
            if not cache.path_exists(alias_str, repo_info["resolved_root"], pin_sha, rel_part):
                errors.append(
                    {
                        "page": page_label,
                        "line": 1,
                        "type": "watched_path",
                        "message": f"watched_path '{item}' does not exist at {alias_str}@{pin_sha[:12]}",
                    }
                )

    return fm_shas, errors, warnings


def _check_relative_links(
    line: str,
    line_no: int,
    md_file: Path,
    base_dir: Path | None,
    page_label: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    linked_pages: list[str] = []
    errors: list[dict[str, Any]] = []
    base_norm = os.path.normcase(str(base_dir.resolve())) if base_dir else None

    for match in MD_LINK_RE.finditer(line):
        raw_target = match.group(1).strip().strip("<>")
        if not raw_target or raw_target.startswith("#") or EXTERNAL_SCHEME_RE.match(raw_target):
            continue
        path_part = unquote(raw_target.split("#", 1)[0].split("?", 1)[0])
        if not path_part or not path_part.lower().endswith(".md"):
            continue
        if "\\" in path_part:
            errors.append(
                {
                    "page": page_label,
                    "line": line_no,
                    "type": "wiki_link",
                    "link": raw_target,
                    "message": f"Use POSIX forward slashes '/' in Markdown link '{path_part}'",
                }
            )
            continue

        resolved = (md_file.parent / path_part).resolve()
        if not resolved.is_file():
            errors.append(
                {
                    "page": page_label,
                    "line": line_no,
                    "type": "wiki_link",
                    "link": raw_target,
                    "message": f"Broken relative Markdown link target '{path_part}'",
                }
            )
            continue

        if base_dir is not None and base_norm is not None:
            res_norm = os.path.normcase(str(resolved))
            if res_norm == base_norm or res_norm.startswith(base_norm + os.sep):
                linked_pages.append(resolved.relative_to(base_dir.resolve()).as_posix())
    return linked_pages, errors


def verify_markdown_file(
    md_file: Path,
    base_dir: Path | None,
    require_frontmatter: bool,
    cache: _RepoObjectCache,
) -> dict[str, Any]:
    """Verify frontmatter, source citations, line drift, internal links, and Mermaid blocks."""
    page_label = md_file.relative_to(base_dir).as_posix() if base_dir else str(md_file)
    raw_text = md_file.read_text(encoding="utf-8")
    meta, _, fm_error = parse_frontmatter(raw_text)

    fm_shas, errors, warnings = _verify_frontmatter(page_label, meta, fm_error, require_frontmatter, cache)
    repo_aliases = set(cache.resolved_repos.keys())

    lines = raw_text.splitlines()
    fm_end = 0
    if lines and lines[0].lstrip("\ufeff").strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                fm_end = idx + 1
                break

    fence_marker: str | None = None
    in_mermaid = False
    mermaid_start = 0
    mermaid_lines: list[str] = []
    citations_checked = 0
    mermaid_blocks = 0
    wiki_links_checked = 0
    linked_pages: set[str] = set()

    for idx in range(fm_end, len(lines)):
        line_no = idx + 1
        line = lines[idx]
        fence_match = FENCE_RE.match(line)

        if fence_marker is None:
            if fence_match:
                fence_marker = fence_match.group(1)
                fence_info = fence_match.group(2).strip().lower()
                if fence_info == "mermaid":
                    in_mermaid = True
                    mermaid_start = line_no + 1
                    mermaid_lines = []
                    mermaid_blocks += 1
                continue
        else:
            stripped = line.strip()
            if stripped.startswith(fence_marker[0] * len(fence_marker)) and len(stripped.rstrip(fence_marker[0])) == 0:
                if in_mermaid:
                    m_errs, m_warns = _lint_mermaid_block(mermaid_lines, mermaid_start, page_label)
                    errors.extend(m_errs)
                    warnings.extend(m_warns)
                fence_marker = None
                in_mermaid = False
                mermaid_lines = []
            elif in_mermaid:
                mermaid_lines.append(line)
            continue

        rel_links, link_errs = _check_relative_links(line, line_no, md_file, base_dir, page_label)
        wiki_links_checked += len(rel_links) + len(link_errs)
        linked_pages.update(rel_links)
        errors.extend(link_errs)

        citation_matches = list(CITATION_RE.finditer(line))
        if not citation_matches:
            continue

        is_table_row = line.lstrip().startswith("|")
        line_symbols = _extract_code_symbols_on_line(line, repo_aliases)
        for match in citation_matches:
            citations_checked += 1
            alias, sha, rel_path, start_s, end_s = match.groups()
            start_line = int(start_s)
            end_line = int(end_s) if end_s else start_line

            root, full_sha, err = cache.check_commit(alias, sha)
            if err or root is None or full_sha is None:
                errors.append(
                    {
                        "page": page_label,
                        "line": line_no,
                        "type": "citation",
                        "citation": match.group(0),
                        "message": err,
                    }
                )
                continue

            pinned_sha = fm_shas.get(alias.casefold())
            if pinned_sha and pinned_sha != full_sha:
                warnings.append(
                    {
                        "page": page_label,
                        "line": line_no,
                        "type": "citation",
                        "citation": match.group(0),
                        "message": f"Citation commit {full_sha[:12]} differs from page frontmatter {pinned_sha[:12]}",
                    }
                )

            blob_lines = cache.file_lines(alias, root, full_sha, rel_path)
            if blob_lines is None:
                errors.append(
                    {
                        "page": page_label,
                        "line": line_no,
                        "type": "citation",
                        "citation": match.group(0),
                        "message": f"File '{rel_path}' not found at {alias}@{full_sha[:12]}",
                    }
                )
                continue

            total_lines = len(blob_lines)
            if start_line < 1 or end_line < start_line or end_line > total_lines:
                errors.append(
                    {
                        "page": page_label,
                        "line": line_no,
                        "type": "citation",
                        "citation": match.group(0),
                        "message": f"Line range {start_line}-{end_line} out of bounds (file has {total_lines} lines)",
                    }
                )
                continue

            drift_symbols: list[str] = []
            if len(citation_matches) == 1:
                drift_symbols = line_symbols
            elif is_table_row:
                left_bar = line.rfind("|", 0, match.start())
                right_bar = line.find("|", match.end())
                cell = line[left_bar + 1 : right_bar if right_bar != -1 else len(line)]
                if len(list(CITATION_RE.finditer(cell))) == 1:
                    drift_symbols = _extract_code_symbols_on_line(cell, repo_aliases)

            if drift_symbols:
                win_start = max(0, start_line - 1 - LINE_DRIFT_WINDOW)
                win_end = min(total_lines, end_line + LINE_DRIFT_WINDOW)
                window_text = "\n".join(blob_lines[win_start:win_end])
                if not any(sym in window_text for sym in drift_symbols):
                    warnings.append(
                        {
                            "page": page_label,
                            "line": line_no,
                            "type": "line_drift",
                            "citation": match.group(0),
                            "symbols": drift_symbols,
                            "message": (
                                f"None of {drift_symbols} appear within +/-{LINE_DRIFT_WINDOW} lines "
                                f"of {rel_path}:{start_line}-{end_line}"
                            ),
                        }
                    )

    if fence_marker is not None and in_mermaid:
        errors.append(
            {
                "page": page_label,
                "line": mermaid_start - 1,
                "type": "mermaid",
                "message": "Unclosed Mermaid fenced code block",
            }
        )

    return {
        "page": page_label,
        "citations_checked": citations_checked,
        "mermaid_blocks": mermaid_blocks,
        "wiki_links_checked": wiki_links_checked,
        "linked_pages": sorted(linked_pages),
        "errors": errors,
        "warnings": warnings,
    }


def _find_orphan_pages(wiki_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    page_links = {res["page"]: res["linked_pages"] for res in wiki_results}
    if "00-index.md" not in page_links:
        return []

    visited: set[str] = {"00-index.md"}
    queue: deque[str] = deque(["00-index.md"])
    while queue:
        current = queue.popleft()
        for nxt in page_links.get(current, []):
            if nxt not in visited and nxt in page_links:
                visited.add(nxt)
                queue.append(nxt)

    orphans: list[dict[str, Any]] = []
    for page in sorted(page_links.keys()):
        if page not in visited:
            orphans.append(
                {
                    "page": page,
                    "line": 1,
                    "type": "orphan_page",
                    "message": f"Page '{page}' is not reachable from 00-index.md",
                }
            )
    return orphans


def main() -> int:
    """CLI entrypoint for verifying Wiki citations, links, orphans, line drift, and Mermaid syntax."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki-dir", help="Wiki root directory to scan recursively for *.md files")
    parser.add_argument("--file", action="append", help="Specific Markdown file(s) to verify")
    parser.add_argument(
        "--require-frontmatter",
        action="store_true",
        help="Treat missing YAML frontmatter on Markdown files as an error",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with exit code 1 on warnings (line drift, orphan pages, Mermaid warnings, SHA mismatch)",
    )
    add_repo_binding_args(parser)
    args = parser.parse_args()

    if not args.wiki_dir and not args.file:
        parser.error("Provide --wiki-dir and/or at least one --file to verify")

    search_dirs: list[Path] = []
    if args.wiki_dir:
        w_dir = Path(args.wiki_dir).resolve()
        search_dirs.extend([w_dir, w_dir.parent])
    for raw_file in args.file or []:
        f_parent = Path(raw_file).resolve().parent
        search_dirs.extend([f_parent, f_parent.parent])

    specs = load_repo_specs(parser, args.manifest, args.repo, auto_search_dirs=search_dirs)
    resolved_repos, repo_failed = resolve_repos(specs)
    cache = _RepoObjectCache(resolved_repos)

    targets: list[tuple[Path, Path | None]] = []
    seen_paths: set[Path] = set()
    wiki_dir_resolved: Path | None = None

    if args.wiki_dir:
        wiki_dir_resolved = Path(args.wiki_dir).resolve()
        if not wiki_dir_resolved.is_dir():
            parser.error(f"Wiki directory does not exist: {args.wiki_dir}")
        for md_file in sorted(
            wiki_dir_resolved.rglob("*.md"),
            key=lambda p: p.relative_to(wiki_dir_resolved).as_posix(),
        ):
            resolved = md_file.resolve()
            if resolved not in seen_paths:
                seen_paths.add(resolved)
                targets.append((resolved, wiki_dir_resolved))

    for raw_file in args.file or []:
        file_path = Path(raw_file).resolve()
        if not file_path.is_file():
            parser.error(f"Markdown file does not exist: {raw_file}")
        if file_path not in seen_paths:
            seen_paths.add(file_path)
            targets.append((file_path, None))

    results = [
        verify_markdown_file(md_path, base_dir, args.require_frontmatter, cache)
        for md_path, base_dir in targets
    ]
    all_errors = [err for res in results for err in res["errors"]]
    all_warnings = [warn for res in results for warn in res["warnings"]]

    if wiki_dir_resolved is not None:
        wiki_scoped = [res for res, (_, base_dir) in zip(results, targets) if base_dir == wiki_dir_resolved]
        all_warnings.extend(_find_orphan_pages(wiki_scoped))

    payload = {
        "summary": {
            "files_checked": len(results),
            "citations_checked": sum(r["citations_checked"] for r in results),
            "wiki_links_checked": sum(r["wiki_links_checked"] for r in results),
            "mermaid_blocks_checked": sum(r["mermaid_blocks"] for r in results),
            "error_count": len(all_errors),
            "warning_count": len(all_warnings),
        },
        "errors": all_errors,
        "warnings": all_warnings,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    if repo_failed or all_errors or (args.strict and all_warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
