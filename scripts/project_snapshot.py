"""Collect a read-only inventory for the local repositories of one project."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

BUILD_FILES = {"Android.bp", "Android.mk", "CMakeLists.txt", "Makefile", "common.mk",
               "Cargo.toml", "go.mod", "package.json", "pyproject.toml", "build.gradle",
               "build.gradle.kts", "pom.xml", "BUILD", "WORKSPACE"}


def git(repo, *args):
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none",
             "GIT_OPTIONAL_LOCKS": "0"},
        capture_output=True, timeout=45,
    )
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip() or "Git query failed")
    return result.stdout.decode("utf-8", "replace")


def inspect(repo, ref):
    repo = Path(repo).resolve(strict=True)
    root = Path(git(repo, "rev-parse", "--show-toplevel").strip()).resolve()
    if root != repo:
        raise ValueError("Expected the root of a Git checkout")
    sha = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    files = git(repo, "ls-tree", "-r", "-z", "--name-only", sha).split("\0")[:-1]
    hints = [path for path in files if path.split("/")[-1] in BUILD_FILES
             or path.lower().endswith(("readme.md", "architecture.md"))]
    roots = sorted({path.split("/", 1)[0] for path in files if "/" in path})
    return {"commit": sha, "file_count": len(files), "directories": roots[:100],
            "entry_files": hints[:100], "hints_truncated": max(len(hints), len(roots)) > 100}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", nargs=3, action="append", required=True,
                        metavar=("ALIAS", "ROOT", "REF"), help="Repeat once per local checkout")
    args = parser.parse_args()
    repositories = {}
    failed = False
    for alias, root, ref in args.repo:
        if not alias.strip() or alias.casefold() in repositories:
            parser.error("Each repository needs a unique nonempty alias")
        item = {"alias": alias, "ref": ref}
        repositories[alias.casefold()] = item
        try:
            item.update(inspect(root, ref))
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            item["error"] = str(exc)
            failed = True
    print(json.dumps({"repositories": list(repositories.values())}, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
