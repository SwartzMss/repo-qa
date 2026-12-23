"""Collect a read-only structural inventory for the local repositories of one project."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

from git_common import (
    add_repo_binding_args,
    git,
    load_repo_specs,
    resolve_commit,
    resolve_repo_root,
)

BUILD_FILES = {
    "Android.bp",
    "Android.mk",
    "CMakeLists.txt",
    "Makefile",
    "common.mk",
    "Cargo.toml",
    "go.mod",
    "package.json",
    "pyproject.toml",
    "build.gradle",
    "build.gradle.kts",
    "pom.xml",
    "BUILD",
    "WORKSPACE",
    "meson.build",
    "Kconfig",
}

INTERFACE_EXTS = {".proto", ".aidl", ".thrift", ".fbs", ".capnp", ".graphql", ".gql", ".avsc"}
INTERFACE_FILENAMES = {
    "openapi.yaml",
    "openapi.yml",
    "openapi.json",
    "swagger.yaml",
    "swagger.yml",
    "swagger.json",
}
HEADER_EXTS = {".h", ".hpp", ".hh"}
API_DIR_NAMES = {"include", "api", "interface", "interfaces", "protocol", "protocols", "idl"}


def _is_interface_file(path: str) -> bool:
    lower = path.lower()
    parts = lower.split("/")
    filename = parts[-1]
    suffix = Path(filename).suffix
    if suffix in INTERFACE_EXTS or filename in INTERFACE_FILENAMES:
        return True
    if suffix in HEADER_EXTS and (len(parts) == 1 or any(seg in API_DIR_NAMES for seg in parts[:-1])):
        return True
    return False


def _language_bucket(path: str) -> str:
    filename = path.split("/")[-1]
    suffix = Path(filename).suffix.lower()
    if suffix:
        return suffix
    return filename if filename in BUILD_FILES or filename == "Dockerfile" else "<no_ext>"


def inspect(repo_path: str | Path, ref: str) -> dict[str, object]:
    """Inspect a repository at a fixed ref and return structural hints for Wiki planning."""
    repo = resolve_repo_root(repo_path)
    sha = resolve_commit(repo, ref)
    raw_files = git(repo, "ls-tree", "-r", "-z", "--name-only", sha).split("\0")
    files = [path for path in raw_files if path]

    hints = [
        path
        for path in files
        if path.split("/")[-1] in BUILD_FILES
        or path.lower().endswith(("readme.md", "architecture.md"))
    ]
    interfaces = [path for path in files if _is_interface_file(path)]
    roots = sorted({path.split("/", 1)[0] for path in files if "/" in path})

    ext_counts = Counter(_language_bucket(path) for path in files)
    top_languages = [{"ext": ext, "count": count} for ext, count in ext_counts.most_common(15)]

    dir_counts: Counter[str] = Counter()
    for path in files:
        parts = path.split("/")
        if len(parts) == 1:
            dir_counts["<root>"] += 1
        elif len(parts) == 2:
            dir_counts[parts[0]] += 1
        else:
            dir_counts[f"{parts[0]}/{parts[1]}"] += 1
    dir_summary = [
        {"dir": dirname, "files": count}
        for dirname, count in sorted(dir_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:100]
    ]

    return {
        "commit": sha,
        "file_count": len(files),
        "directories": roots[:100],
        "entry_files": hints[:100],
        "hints_truncated": max(len(hints), len(roots)) > 100,
        "top_languages": top_languages,
        "interface_files": interfaces[:100],
        "interface_files_truncated": len(interfaces) > 100,
        "directory_summary": dir_summary,
        "directory_summary_truncated": len(dir_counts) > 100,
    }


def main() -> int:
    """CLI entrypoint for collecting repository inventory."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_repo_binding_args(parser)
    args = parser.parse_args()
    specs = load_repo_specs(parser, args.manifest, args.repo)

    repositories: list[dict[str, object]] = []
    failed = False
    for spec in specs:
        item: dict[str, object] = {"alias": spec["alias"], "ref": spec["ref"]}
        if "role" in spec:
            item["role"] = spec["role"]
        try:
            item.update(inspect(spec["root"], spec["ref"]))
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            item["error"] = str(exc)
            failed = True
        repositories.append(item)

    print(json.dumps({"repositories": repositories}, indent=2, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
