"""Shared read-only Git helpers, repository binding loader, and Wiki frontmatter parser."""

from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
from typing import Any

SAFE_GIT_ENV = {
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_ALLOW_PROTOCOL": "none",
    "GIT_OPTIONAL_LOCKS": "0",
}


def run_git(
    repo: Path | str,
    *args: str,
    timeout: int = 45,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Execute a read-only Git command with lazy fetching and network protocols disabled."""
    return subprocess.run(
        ["git", "-c", "core.quotepath=false", "--no-replace-objects", "-C", str(repo), *args],
        env={**os.environ, **SAFE_GIT_ENV},
        input=input_bytes,
        capture_output=True,
        timeout=timeout,
    )


def git(repo: Path | str, *args: str, timeout: int = 45) -> str:
    """Execute a read-only Git command and return UTF-8 stdout, raising ValueError on failure."""
    result = run_git(repo, *args, timeout=timeout)
    if result.returncode:
        msg = result.stderr.decode("utf-8", "replace").strip() or "Git query failed"
        raise ValueError(msg)
    return result.stdout.decode("utf-8", "replace")


def resolve_repo_root(repo_path: Path | str) -> Path:
    """Verify that repo_path is the root of a Git checkout and return its resolved Path."""
    repo = Path(repo_path).resolve(strict=True)
    root = Path(git(repo, "rev-parse", "--show-toplevel").strip()).resolve()
    if os.path.normcase(str(root)) != os.path.normcase(str(repo)):
        raise ValueError("Expected the root of a Git checkout")
    return repo


def resolve_commit(repo: Path | str, ref: str) -> str:
    """Resolve a Git ref or commit SHA to a full 40-character commit SHA."""
    return git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()


def commit_exists(repo: Path | str, sha: str) -> bool:
    """Return True if the specified commit object exists in the local repository."""
    return run_git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def list_tree_blobs(repo: Path | str, sha: str) -> list[tuple[str, int, str]]:
    """Return (oid, size_bytes, rel_path) tuples for all blobs in a commit tree."""
    raw = git(repo, "ls-tree", "-r", "-l", "-z", sha)
    blobs: list[tuple[str, int, str]] = []
    for entry in raw.split("\0"):
        if not entry or "\t" not in entry:
            continue
        meta_part, rel_path = entry.split("\t", 1)
        fields = meta_part.split()
        if len(fields) < 4 or fields[1] != "blob":
            continue
        try:
            size = int(fields[3])
        except ValueError:
            continue
        blobs.append((fields[2], size, rel_path))
    return blobs


def read_blobs_by_oids(
    repo: Path | str,
    oids: list[str],
    timeout: int = 60,
) -> dict[str, bytes]:
    """Read multiple Git blob objects in a single cat-file --batch call."""
    unique_oids = list(dict.fromkeys(oids))
    if not unique_oids:
        return {}
    payload = ("\n".join(unique_oids) + "\n").encode("utf-8")
    result = run_git(repo, "cat-file", "--batch", timeout=timeout, input_bytes=payload)
    if result.returncode:
        msg = result.stderr.decode("utf-8", "replace").strip() or "git cat-file --batch failed"
        raise ValueError(msg)

    stream = io.BytesIO(result.stdout)
    blobs: dict[str, bytes] = {}
    for oid in unique_oids:
        header = stream.readline()
        if not header:
            break
        parts = header.rstrip(b"\r\n").split(b" ")
        if len(parts) < 3 or parts[1] == b"missing":
            continue
        obj_type = parts[1]
        size = int(parts[2])
        content = stream.read(size)
        stream.read(1)  # trailing LF emitted by git cat-file --batch
        if obj_type == b"blob":
            blobs[oid] = content
    return blobs


def normalize_rel_path(path: str) -> str:
    """Normalize a repository-relative POSIX path."""
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def add_repo_binding_args(parser: argparse.ArgumentParser) -> None:
    """Attach standard --manifest and --repo options to an ArgumentParser."""
    parser.add_argument(
        "--manifest",
        help="Optional JSON manifest file containing repositories (alias, root, ref)",
    )
    parser.add_argument(
        "--repo",
        nargs=3,
        action="append",
        metavar=("ALIAS", "ROOT", "REF"),
        help="Repeat once per local Git checkout; overrides matching alias in --manifest",
    )


def _auto_discover_manifest(search_dirs: list[Path]) -> Path | None:
    seen: set[str] = set()
    for base in search_dirs:
        if not base.exists():
            continue
        resolved = base.resolve()
        norm = os.path.normcase(str(resolved))
        if norm in seen:
            continue
        seen.add(norm)
        manifest = resolved / "repo-wiki.json"
        if manifest.is_file():
            return manifest.resolve()
    return None


def _auto_discover_single_repo(search_dirs: list[Path]) -> dict[str, str] | None:
    for base in search_dirs:
        if not base.exists():
            continue
        res = run_git(base, "rev-parse", "--show-toplevel")
        if res.returncode == 0:
            root = Path(res.stdout.decode("utf-8", "replace").strip()).resolve()
            if root.is_dir():
                return {"alias": root.name, "root": str(root), "ref": "HEAD"}
    return None


def load_repo_specs(
    parser: argparse.ArgumentParser,
    manifest_path: str | None,
    repo_args: list[list[str]] | None,
    auto_search_dirs: list[Path] | None = None,
) -> list[dict[str, str]]:
    """Merge --manifest and --repo bindings, falling back to local manifest or single Git repo."""
    specs: dict[str, dict[str, str]] = {}

    effective_manifest = manifest_path
    if not effective_manifest and not repo_args:
        candidates = [*(auto_search_dirs or []), Path.cwd()]
        single = _auto_discover_single_repo(candidates)
        manifest_dirs = list(candidates)
        if single is not None:
            manifest_dirs.append(Path(single["root"]))
        found_manifest = _auto_discover_manifest(manifest_dirs)
        if found_manifest is not None:
            effective_manifest = str(found_manifest)
        elif single is not None:
            return [single]

    if effective_manifest:
        manifest_file = Path(effective_manifest).resolve()
        try:
            payload = json.loads(manifest_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parser.error(f"Failed to read manifest {effective_manifest}: {exc}")
        items = payload.get("repositories") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            parser.error("Manifest JSON must contain a 'repositories' list")
        base_dir = manifest_file.parent
        for item in items:
            if not isinstance(item, dict):
                parser.error("Each manifest repository entry must be a JSON object")
            alias = str(item.get("alias", "")).strip()
            raw_root = str(item.get("root", "")).strip()
            ref = str(item.get("ref", "HEAD")).strip() or "HEAD"
            if not alias or not raw_root:
                parser.error("Each manifest repository needs nonempty 'alias' and 'root'")
            key = alias.casefold()
            if key in specs:
                parser.error(f"Duplicate repository alias in manifest: {alias}")
            root_path = Path(raw_root)
            if not root_path.is_absolute():
                root_path = (base_dir / root_path).resolve()
            entry = {"alias": alias, "root": str(root_path), "ref": ref}
            if "role" in item and item["role"]:
                entry["role"] = str(item["role"])
            specs[key] = entry

    cli_seen: set[str] = set()
    for alias, root, ref in repo_args or []:
        clean_alias = alias.strip()
        if not clean_alias:
            parser.error("Each repository needs a unique nonempty alias")
        key = clean_alias.casefold()
        if key in cli_seen:
            parser.error(f"Duplicate --repo alias: {clean_alias}")
        cli_seen.add(key)
        existing = specs.get(key, {})
        specs[key] = {**existing, "alias": clean_alias, "root": root, "ref": ref}

    if not specs:
        parser.error(
            "Provide at least one repository via --repo or --manifest "
            "(or run inside a Git repository / directory containing repo-wiki.json)"
        )
    return list(specs.values())


def resolve_repos(specs: list[dict[str, str]]) -> tuple[dict[str, dict[str, Any]], bool]:
    """Inspect and resolve commit SHAs for all configured repository specs."""
    resolved: dict[str, dict[str, Any]] = {}
    failed = False
    for spec in specs:
        alias = spec["alias"]
        item: dict[str, Any] = {"alias": alias, "root": spec["root"], "ref": spec["ref"]}
        if "role" in spec:
            item["role"] = spec["role"]
        try:
            root = resolve_repo_root(spec["root"])
            sha = resolve_commit(root, spec["ref"])
            item["resolved_root"] = root
            item["commit"] = sha
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            item["error"] = str(exc)
            failed = True
        resolved[alias.casefold()] = item
    return resolved, failed


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _strip_inline_comment(value: str) -> str:
    in_quote: str | None = None
    for idx, ch in enumerate(value):
        if ch in ("'", '"'):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
        elif ch == "#" and in_quote is None and (idx == 0 or value[idx - 1].isspace()):
            return value[:idx].rstrip()
    return value.strip()


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str, str | None]:
    """Parse minimal YAML frontmatter from a Wiki markdown document.

    Returns (metadata, body, error_message). If no frontmatter header is present,
    returns ({}, text, None).
    """
    cleaned = text.lstrip("\ufeff")
    lines = cleaned.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text, None

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text, "Unclosed YAML frontmatter delimiter '---'"

    fm_lines = [line.rstrip("\r\n") for line in lines[1:end_idx]]
    body = "".join(lines[end_idx + 1 :])
    data: dict[str, Any] = {}
    current_key: str | None = None

    for raw in fm_lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        is_indented = len(raw) > len(raw.lstrip(" \t"))
        if not is_indented:
            if ":" not in stripped:
                return {}, body, f"Invalid frontmatter line: {stripped}"
            key, val = stripped.split(":", 1)
            key = key.strip()
            val = _strip_inline_comment(val)
            if not key:
                return {}, body, f"Empty frontmatter key in line: {stripped}"
            if val == "":
                current_key = key
                data[key] = None
            elif val == "{}":
                current_key = None
                data[key] = {}
            elif val == "[]":
                current_key = None
                data[key] = []
            else:
                current_key = None
                data[key] = _strip_quotes(val)
            continue

        if current_key is None:
            return {}, body, f"Unexpected indented line in frontmatter: {stripped}"
        if stripped.startswith("- "):
            container = data[current_key]
            if container is None:
                container = []
                data[current_key] = container
            if not isinstance(container, list):
                return {}, body, f"Mixed list and mapping under key '{current_key}'"
            item_val = _strip_quotes(_strip_inline_comment(stripped[2:]))
            container.append(item_val)
        elif ":" in stripped:
            container = data[current_key]
            if container is None:
                container = {}
                data[current_key] = container
            if not isinstance(container, dict):
                return {}, body, f"Mixed list and mapping under key '{current_key}'"
            subkey, subval = stripped.split(":", 1)
            subkey = subkey.strip()
            subval = _strip_quotes(_strip_inline_comment(subval))
            container[subkey] = subval
        else:
            return {}, body, f"Invalid nested frontmatter line: {stripped}"

    for key, val in list(data.items()):
        if val is None:
            data[key] = {} if key == "repos" else []

    return data, body, None
