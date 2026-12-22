"""Check which Agent Wiki markdown pages are stale relative to target repository commits."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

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


def _match_watched_path(changed_file: str, watched_rel: str) -> bool:
    if watched_rel == "":
        return True
    if watched_rel.endswith("/"):
        return changed_file.startswith(watched_rel)
    return changed_file == watched_rel or changed_file.startswith(f"{watched_rel}/")


def _group_watched_paths(
    raw_watched: Any,
    recorded_repos: dict[str, str],
) -> tuple[dict[str, list[str]], list[str]]:
    grouped: dict[str, list[str]] = {}
    warnings: list[str] = []
    if raw_watched is None:
        return grouped, warnings
    if not isinstance(raw_watched, list):
        return grouped, ["Frontmatter 'watched_paths' must be a list"]

    repo_keys = list(recorded_repos.keys())
    for entry in raw_watched:
        item = str(entry).strip()
        if not item:
            continue
        if ":" in item:
            alias, raw_path = item.split(":", 1)
            alias_key = alias.strip().casefold()
            if alias_key not in {k.casefold() for k in repo_keys}:
                warnings.append(f"watched_paths references repo '{alias.strip()}' not listed in frontmatter repos")
            grouped.setdefault(alias_key, []).append(normalize_rel_path(raw_path))
        elif len(repo_keys) == 1:
            grouped.setdefault(repo_keys[0].casefold(), []).append(normalize_rel_path(item))
        else:
            warnings.append(f"watched_paths entry '{item}' must use 'alias:path' format in multi-repo pages")
    return grouped, warnings


def _check_repo_staleness(
    alias: str,
    recorded_sha: str,
    repo_info: dict[str, Any] | None,
    watched_for_repo: list[str],
) -> dict[str, Any]:
    if repo_info is None:
        return {"alias": alias, "recorded_commit": recorded_sha, "status": "unconfigured_repo"}
    if "error" in repo_info:
        return {
            "alias": alias,
            "recorded_commit": recorded_sha,
            "status": "repo_error",
            "error": repo_info["error"],
        }

    root: Path = repo_info["resolved_root"]
    target_sha: str = repo_info["commit"]

    if not commit_exists(root, recorded_sha):
        return {
            "alias": alias,
            "recorded_commit": recorded_sha,
            "target_commit": target_sha,
            "status": "unknown_base_commit",
        }

    resolved_recorded = resolve_commit(root, recorded_sha)
    if resolved_recorded == target_sha:
        return {
            "alias": alias,
            "recorded_commit": resolved_recorded,
            "target_commit": target_sha,
            "status": "fresh",
        }

    ancestor_rc = run_git(root, "merge-base", "--is-ancestor", resolved_recorded, target_sha).returncode
    raw_diff = git(root, "diff", "--name-only", "-z", resolved_recorded, target_sha, "--").split("\0")
    changed_files = [path for path in raw_diff if path]

    if not watched_for_repo:
        return {
            "alias": alias,
            "recorded_commit": resolved_recorded,
            "target_commit": target_sha,
            "is_ancestor": ancestor_rc == 0,
            "status": "commit_changed_unscoped",
            "total_changed_files": len(changed_files),
            "sample_changed_files": changed_files[:20],
        }

    matched = [
        changed
        for changed in changed_files
        if any(_match_watched_path(changed, watched) for watched in watched_for_repo)
    ]
    if matched:
        return {
            "alias": alias,
            "recorded_commit": resolved_recorded,
            "target_commit": target_sha,
            "is_ancestor": ancestor_rc == 0,
            "status": "stale_watched_paths",
            "matched_files": matched,
            "total_changed_files": len(changed_files),
        }

    return {
        "alias": alias,
        "recorded_commit": resolved_recorded,
        "target_commit": target_sha,
        "is_ancestor": ancestor_rc == 0,
        "status": "fresh_for_watched_paths",
        "total_changed_files": len(changed_files),
    }


def _evaluate_page(
    wiki_dir: Path,
    md_file: Path,
    resolved_repos: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    rel_page = md_file.relative_to(wiki_dir).as_posix()
    text = md_file.read_text(encoding="utf-8")
    meta, _, fm_error = parse_frontmatter(text)
    if fm_error:
        return {"page": rel_page, "status": "invalid_frontmatter", "error": fm_error}
    if not meta:
        return {"page": rel_page, "status": "untracked"}

    raw_repos = meta.get("repos")
    if not isinstance(raw_repos, dict) or not raw_repos:
        return {"page": rel_page, "topic": meta.get("topic", ""), "status": "missing_repos_metadata"}

    recorded_repos = {str(k).strip(): str(v).strip() for k, v in raw_repos.items()}
    watched_map, warnings = _group_watched_paths(meta.get("watched_paths"), recorded_repos)

    repo_results: list[dict[str, Any]] = []
    for alias, rec_sha in recorded_repos.items():
        try:
            res = _check_repo_staleness(
                alias,
                rec_sha,
                resolved_repos.get(alias.casefold()),
                watched_map.get(alias.casefold(), []),
            )
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            res = {"alias": alias, "recorded_commit": rec_sha, "status": "repo_error", "error": str(exc)}
        repo_results.append(res)

    statuses = {r["status"] for r in repo_results}
    if "repo_error" in statuses or "unconfigured_repo" in statuses:
        overall = "error"
    elif "stale_watched_paths" in statuses or "commit_changed_unscoped" in statuses:
        overall = "stale"
    elif "unknown_base_commit" in statuses:
        overall = "unknown_base_commit"
    else:
        overall = "fresh"

    page_report: dict[str, Any] = {
        "page": rel_page,
        "topic": meta.get("topic", ""),
        "status": overall,
        "needs_sha_bump": "fresh_for_watched_paths" in statuses,
        "repositories": repo_results,
    }
    if warnings:
        page_report["warnings"] = warnings
    return page_report


def evaluate_wiki_staleness(
    wiki_dir: Path,
    resolved_repos: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate freshness for all Markdown files under wiki_dir against resolved repos."""
    md_files = sorted(wiki_dir.rglob("*.md"), key=lambda p: p.relative_to(wiki_dir).as_posix())
    pages = [_evaluate_page(wiki_dir, md_file, resolved_repos) for md_file in md_files]
    counts = {
        "total_pages": len(pages),
        "fresh": sum(1 for p in pages if p["status"] == "fresh"),
        "stale": sum(1 for p in pages if p["status"] == "stale"),
        "unknown_base_commit": sum(1 for p in pages if p["status"] == "unknown_base_commit"),
        "untracked": sum(1 for p in pages if p["status"] == "untracked"),
        "errors": sum(
            1
            for p in pages
            if p["status"] in {"error", "invalid_frontmatter", "missing_repos_metadata"}
        ),
    }
    return {
        "wiki_dir": str(wiki_dir),
        "repositories": [
            {k: v for k, v in info.items() if k != "resolved_root"}
            for info in resolved_repos.values()
        ],
        "summary": counts,
        "pages": pages,
    }


def main() -> int:
    """CLI entrypoint for checking Wiki page freshness against local Git commits."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki-dir", required=True, help="Root directory containing Wiki markdown files")
    parser.add_argument(
        "--fail-on-stale",
        action="store_true",
        help="Return exit code 1 if any page is stale, invalid, or missing metadata",
    )
    add_repo_binding_args(parser)
    args = parser.parse_args()

    wiki_dir = Path(args.wiki_dir).resolve()
    if not wiki_dir.is_dir():
        parser.error(f"Wiki directory does not exist: {args.wiki_dir}")

    specs = load_repo_specs(
        parser, args.manifest, args.repo, auto_search_dirs=[wiki_dir, wiki_dir.parent]
    )
    resolved_repos, repo_failed = resolve_repos(specs)

    payload = evaluate_wiki_staleness(wiki_dir, resolved_repos)
    counts = payload["summary"]
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    if repo_failed:
        return 1
    if args.fail_on_stale and (counts["stale"] > 0 or counts["errors"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
