"""Unit and CLI integration tests for repo-qa scripts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"


def _run_git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.com",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.com",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_repo(path: Path, files: dict[str, str], msg: str = "init") -> str:
    path.mkdir(parents=True, exist_ok=True)
    _run_git(path, "init", "-b", "main")
    for rel, content in files.items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _run_git(path, "add", ".")
    _run_git(path, "commit", "-m", msg)
    return _run_git(path, "rev-parse", "HEAD")


def _commit_files(repo: Path, files: dict[str, str], msg: str) -> str:
    for rel, content in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _run_git(repo, "add", ".")
    _run_git(repo, "commit", "-m", msg)
    return _run_git(repo, "rev-parse", "HEAD")


def _run_script(name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / name), *args],
        capture_output=True,
        text=True,
    )


class RepoQaScriptsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

        self.power_repo = self.root / "power"
        self.mqtt_repo = self.root / "mqtt"

        self.power_sha1 = _init_repo(
            self.power_repo,
            {
                "README.md": "# Power\n",
                "CMakeLists.txt": "project(power)\n",
                "include/pm_api.h": "void pm_sleep(void);\n",
                "src/pm/sleep_mgr.c": "\n".join(f"// line {i}" for i in range(1, 21)) + "\n",
                "src/other/helper.c": "int helper(void) { return 0; }\n",
            },
        )
        self.mqtt_sha1 = _init_repo(
            self.mqtt_repo,
            {
                "README.md": "# MQTT\n",
                "proto/pm_msg.proto": "syntax = \"proto3\";\nmessage SleepEvt {}\n",
                "src/client/reconnect.c": "\n".join(f"// mqtt line {i}" for i in range(1, 16)) + "\n",
            },
        )

        self.manifest = self.root / "repo-wiki.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "repositories": [
                        {"alias": "power", "root": "power", "ref": "main", "role": "Power state"},
                        {"alias": "mqtt", "root": "mqtt", "ref": "main", "role": "MQTT client"},
                    ]
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_project_snapshot_with_manifest_and_cli_override(self) -> None:
        proc = _run_script("project_snapshot.py", "--manifest", str(self.manifest))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        repos = {r["alias"]: r for r in data["repositories"]}
        self.assertEqual(repos["power"]["commit"], self.power_sha1)
        self.assertIn("CMakeLists.txt", repos["power"]["entry_files"])
        self.assertIn("include/pm_api.h", repos["power"]["interface_files"])
        self.assertIn("proto/pm_msg.proto", repos["mqtt"]["interface_files"])
        self.assertTrue(any(d["dir"] == "src/pm" for d in repos["power"]["directory_summary"]))
        self.assertTrue(any(lang["ext"] == ".c" for lang in repos["power"]["top_languages"]))

        # Backward-compatible --repo CLI mode without --manifest
        cli_proc = _run_script("project_snapshot.py", "--repo", "power", str(self.power_repo), "main")
        self.assertEqual(cli_proc.returncode, 0, cli_proc.stderr)
        cli_data = json.loads(cli_proc.stdout)
        self.assertEqual(cli_data["repositories"][0]["commit"], self.power_sha1)

    def test_wiki_staleness_detects_fresh_needs_bump_and_stale(self) -> None:
        wiki_dir = self.root / ".wiki"
        (wiki_dir / "flows").mkdir(parents=True)

        (wiki_dir / "00-index.md").write_text(
            f"""---
topic: index
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:CMakeLists.txt
  - mqtt:proto/pm_msg.proto
---
# Index
""",
            encoding="utf-8",
        )
        (wiki_dir / "flows" / "sleep.md").write_text(
            f"""---
topic: sleep-flow
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:src/pm/
  - mqtt:src/client/reconnect.c
---
# Sleep Flow
See `power@{self.power_sha1}:src/pm/sleep_mgr.c:1-5`.
""",
            encoding="utf-8",
        )
        (wiki_dir / "notes.md").write_text("# Untracked human note\n", encoding="utf-8")

        # Commit unrelated file in power (should keep sleep.md and 00-index.md fresh with needs_sha_bump=True)
        _commit_files(self.power_repo, {"src/other/helper.c": "int helper(void) { return 1; }\n"}, "edit helper")
        # Commit watched file in mqtt (should mark sleep.md stale, while 00-index.md stays fresh)
        _commit_files(self.mqtt_repo, {"src/client/reconnect.c": "// changed\n"}, "edit reconnect")

        proc = _run_script("wiki_staleness.py", "--wiki-dir", str(wiki_dir), "--manifest", str(self.manifest))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        pages = {p["page"]: p for p in report["pages"]}

        self.assertEqual(pages["00-index.md"]["status"], "fresh")
        self.assertTrue(pages["00-index.md"]["needs_sha_bump"])
        self.assertEqual(pages["flows/sleep.md"]["status"], "stale")
        self.assertEqual(pages["notes.md"]["status"], "untracked")

        mqtt_state = next(r for r in pages["flows/sleep.md"]["repositories"] if r["alias"] == "mqtt")
        self.assertEqual(mqtt_state["status"], "stale_watched_paths")
        self.assertEqual(mqtt_state["matched_files"], ["src/client/reconnect.c"])

        # With --fail-on-stale it should exit 1
        fail_proc = _run_script(
            "wiki_staleness.py",
            "--wiki-dir",
            str(wiki_dir),
            "--manifest",
            str(self.manifest),
            "--fail-on-stale",
        )
        self.assertEqual(fail_proc.returncode, 1)

    def test_verify_citations_passes_valid_and_catches_errors(self) -> None:
        wiki_dir = self.root / ".wiki"
        wiki_dir.mkdir(parents=True)

        valid_page = wiki_dir / "valid.md"
        valid_page.write_text(
            f"""---
topic: valid
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:src/pm/
  - mqtt:src/client/reconnect.c
---
# Valid Flow

- Trigger at `power@{self.power_sha1}:src/pm/sleep_mgr.c:1-20`
- Handler at **mqtt@{self.mqtt_sha1[:10]}:src/client/reconnect.c:L5-L10**

```mermaid
sequenceDiagram
    participant P as power
    participant M as mqtt
    alt sleep enabled
        P->>M: send SleepEvt
    end
```

```text
Example placeholder inside code fence should be ignored: fake@1234567:no/such/file.c:999
```
""",
            encoding="utf-8",
        )

        proc_ok = _run_script(
            "verify_citations.py",
            "--file",
            str(valid_page),
            "--manifest",
            str(self.manifest),
            "--require-frontmatter",
        )
        self.assertEqual(proc_ok.returncode, 0, proc_ok.stdout + proc_ok.stderr)
        ok_data = json.loads(proc_ok.stdout)
        self.assertEqual(ok_data["summary"]["citations_checked"], 2)
        self.assertEqual(ok_data["summary"]["mermaid_blocks_checked"], 1)
        self.assertEqual(ok_data["summary"]["error_count"], 0)

        bad_page = wiki_dir / "bad.md"
        bad_page.write_text(
            f"""---
topic: bad
repos:
  power: {self.power_sha1}
watched_paths:
  - power:src/missing/file.c
---
# Broken

- Out of bounds: `power@{self.power_sha1}:src/pm/sleep_mgr.c:1-99`
- Missing file: `power@{self.power_sha1}:src/nope.c:1`

```mermaid
flowchart TD
    A[Step (1)] --> B
    subgraph S1
        B --> C
```
""",
            encoding="utf-8",
        )

        proc_bad = _run_script(
            "verify_citations.py",
            "--file",
            str(bad_page),
            "--manifest",
            str(self.manifest),
            "--require-frontmatter",
        )
        self.assertEqual(proc_bad.returncode, 1)
        bad_data = json.loads(proc_bad.stdout)
        err_types = {e["type"] for e in bad_data["errors"]}
        self.assertIn("watched_path", err_types)
        self.assertIn("citation", err_types)
        self.assertIn("mermaid", err_types)
        self.assertGreaterEqual(bad_data["summary"]["warning_count"], 1)


if __name__ == "__main__":
    unittest.main()
