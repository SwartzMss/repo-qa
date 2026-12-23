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


def _run_script(name: str, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / name), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
    )


class RepoQaScriptsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

        self.power_repo = self.root / "power"
        self.mqtt_repo = self.root / "mqtt"

        sleep_lines = [f"// filler line {i}" for i in range(1, 16)] + [
            '#include "pm_api.h"',
            "void pm_enter_sleep(SleepEvt *evt) {",
            "    // enter deep sleep",
            "}",
        ]
        reconnect_lines = [f"// mqtt filler {i}" for i in range(1, 10)] + [
            "void handle_sleep_evt(SleepEvt *evt) {",
            "    cancel_reconnect_timer();",
            "}",
            "void cancel_reconnect_timer(void) {}",
        ]

        self.power_sha1 = _init_repo(
            self.power_repo,
            {
                "README.md": "# Power\n",
                "CMakeLists.txt": "project(power)\n",
                "include/pm_api.h": "void pm_enter_sleep(SleepEvt *evt);\n",
                "src/pm/sleep_mgr.c": "\n".join(sleep_lines) + "\n",
                "src/other/helper.c": "int isolated_helper(void) { return 0; }\n",
            },
        )
        self.mqtt_sha1 = _init_repo(
            self.mqtt_repo,
            {
                "README.md": "# MQTT\n",
                "proto/pm_msg.proto": 'syntax = "proto3";\nmessage SleepEvt {\n  int32 reason = 1;\n}\n',
                "src/client/reconnect.c": "\n".join(reconnect_lines) + "\n",
                "tools/cli.py": "def inspect_events(evt):\n    return SleepEvt\n",
            },
        )

        self.manifest = self.root / "repo-wiki.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "wiki_dir": ".wiki",
                    "repositories": [
                        {"alias": "power", "root": "power", "ref": "main", "role": "Power state"},
                        {"alias": "mqtt", "root": "mqtt", "ref": "main", "role": "MQTT client"},
                    ],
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

    def test_auto_discovery_single_repo_and_manifest(self) -> None:
        # Inside single repo without repo-wiki.json -> discovers that single Git root
        single_proc = _run_script("project_snapshot.py", cwd=self.power_repo)
        self.assertEqual(single_proc.returncode, 0, single_proc.stderr)
        single_data = json.loads(single_proc.stdout)
        self.assertEqual(len(single_data["repositories"]), 1)
        self.assertEqual(single_data["repositories"][0]["alias"], "power")
        self.assertEqual(single_data["repositories"][0]["commit"], self.power_sha1)

        # Inside workspace root containing repo-wiki.json -> discovers both repos
        manifest_proc = _run_script("project_snapshot.py", cwd=self.root)
        self.assertEqual(manifest_proc.returncode, 0, manifest_proc.stderr)
        manifest_data = json.loads(manifest_proc.stdout)
        aliases = {r["alias"] for r in manifest_data["repositories"]}
        self.assertEqual(aliases, {"power", "mqtt"})

    def test_repo_map_pagerank_focus_and_cross_repo_symbol_query(self) -> None:
        # Global map should rank SleepEvt's proto file high because both repos reference it
        map_proc = _run_script("repo_map.py", "--manifest", str(self.manifest))
        self.assertEqual(map_proc.returncode, 0, map_proc.stderr)
        map_data = json.loads(map_proc.stdout)
        self.assertEqual(map_data["summary"]["total_indexed_files"], 6)
        proto_entry = next(f for f in map_data["files"] if f["path"] == "proto/pm_msg.proto")
        self.assertGreaterEqual(proto_entry["in_degree"], 2)
        self.assertEqual(map_data["files"][0]["path"], "proto/pm_msg.proto")

        # Personalized PageRank with --focus should boost isolated_helper to top
        focus_proc = _run_script("repo_map.py", "--manifest", str(self.manifest), "--focus", "isolated_helper")
        self.assertEqual(focus_proc.returncode, 0, focus_proc.stderr)
        focus_data = json.loads(focus_proc.stdout)
        self.assertEqual(focus_data["files"][0]["path"], "src/other/helper.c")

        # Text format renders compact skeletons
        text_proc = _run_script("repo_map.py", "--manifest", str(self.manifest), "--format", "text")
        self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
        self.assertIn("proto/pm_msg.proto", text_proc.stdout)
        self.assertIn("pm_enter_sleep", text_proc.stdout)

        # Cross-repo --symbol query locates definition in mqtt proto and references across power & mqtt
        sym_proc = _run_script("repo_map.py", "--manifest", str(self.manifest), "--symbol", "SleepEvt")
        self.assertEqual(sym_proc.returncode, 0, sym_proc.stderr)
        sym_data = json.loads(sym_proc.stdout)
        query = sym_data["queries"][0]
        self.assertEqual(query["definition_count"], 1)
        self.assertEqual(query["definitions"][0]["path"], "proto/pm_msg.proto")
        self.assertEqual(query["definitions"][0]["line"], 2)
        ref_aliases = {r["alias"] for r in query["references"]}
        self.assertEqual(ref_aliases, {"power", "mqtt"})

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
See `power@{self.power_sha1}:src/pm/sleep_mgr.c:17-19`.
""",
            encoding="utf-8",
        )
        (wiki_dir / "notes.md").write_text("# Untracked human note\n", encoding="utf-8")

        _commit_files(self.power_repo, {"src/other/helper.c": "int isolated_helper(void) { return 1; }\n"}, "edit helper")
        _commit_files(self.mqtt_repo, {"src/client/reconnect.c": "// changed\n"}, "edit reconnect")

        # Auto-discovers self.root/repo-wiki.json from --wiki-dir parent without passing --manifest
        proc = _run_script("wiki_staleness.py", "--wiki-dir", str(wiki_dir))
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

        fail_proc = _run_script("wiki_staleness.py", "--wiki-dir", str(wiki_dir), "--fail-on-stale")
        self.assertEqual(fail_proc.returncode, 1)

    def test_verify_citations_links_orphans_line_drift_and_strict(self) -> None:
        wiki_dir = self.root / ".wiki"
        (wiki_dir / "flows").mkdir(parents=True)

        index_page = wiki_dir / "00-index.md"
        sleep_page = wiki_dir / "flows" / "sleep.md"
        orphan_page = wiki_dir / "flows" / "orphan.md"

        index_page.write_text(
            f"""---
topic: index
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:README.md
---
# Index

- [Sleep Flow](flows/sleep.md)
- [Broken Link](flows/does-not-exist.md)
""",
            encoding="utf-8",
        )
        # Mentions pm_enter_sleep() on line 1-3, but pm_enter_sleep is actually on line 17 -> line_drift warning!
        sleep_page.write_text(
            f"""---
topic: sleep
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:src/pm/
  - mqtt:src/client/reconnect.c
---
# Sleep

- Calls `pm_enter_sleep()` at `power@{self.power_sha1}:src/pm/sleep_mgr.c:1-3`
- Calls `handle_sleep_evt()` at **mqtt@{self.mqtt_sha1[:10]}:src/client/reconnect.c:L10-L12**

```mermaid
sequenceDiagram
    participant P as power
    participant M as mqtt
    alt sleep enabled
        P->>M: send SleepEvt
    end
```
""",
            encoding="utf-8",
        )
        orphan_page.write_text(
            f"""---
topic: orphan
repos:
  power: {self.power_sha1}
watched_paths:
  - power:src/other/helper.c
---
# Orphan Page
""",
            encoding="utf-8",
        )

        proc1 = _run_script("verify_citations.py", "--wiki-dir", str(wiki_dir), "--require-frontmatter")
        self.assertEqual(proc1.returncode, 1)
        data1 = json.loads(proc1.stdout)
        self.assertEqual([e["type"] for e in data1["errors"]], ["wiki_link"])
        warn_types = {w["type"] for w in data1["warnings"]}
        self.assertIn("line_drift", warn_types)
        self.assertIn("orphan_page", warn_types)

        # Remove broken link: non-strict exits 0 (warnings only), --strict exits 1
        index_page.write_text(
            index_page.read_text(encoding="utf-8").replace("- [Broken Link](flows/does-not-exist.md)\n", ""),
            encoding="utf-8",
        )
        proc_non_strict = _run_script("verify_citations.py", "--wiki-dir", str(wiki_dir), "--require-frontmatter")
        self.assertEqual(proc_non_strict.returncode, 0, proc_non_strict.stdout)
        proc_strict_fail = _run_script(
            "verify_citations.py", "--wiki-dir", str(wiki_dir), "--require-frontmatter", "--strict"
        )
        self.assertEqual(proc_strict_fail.returncode, 1)

        # Fix line drift (line 17-19) and link orphan page from 00-index.md -> --strict passes cleanly!
        sleep_page.write_text(
            sleep_page.read_text(encoding="utf-8").replace("sleep_mgr.c:1-3", "sleep_mgr.c:17-19"),
            encoding="utf-8",
        )
        index_page.write_text(
            index_page.read_text(encoding="utf-8") + "- [Orphan Fixed](flows/orphan.md)\n",
            encoding="utf-8",
        )
        proc_strict_ok = _run_script(
            "verify_citations.py", "--wiki-dir", str(wiki_dir), "--require-frontmatter", "--strict"
        )
        self.assertEqual(proc_strict_ok.returncode, 0, proc_strict_ok.stdout + proc_strict_ok.stderr)
        ok_data = json.loads(proc_strict_ok.stdout)
        self.assertEqual(ok_data["summary"]["error_count"], 0)
        self.assertEqual(ok_data["summary"]["warning_count"], 0)

    def test_verify_citations_catches_invalid_frontmatter_and_mermaid(self) -> None:
        wiki_dir = self.root / ".wiki"
        wiki_dir.mkdir(parents=True)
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

    def test_repo_map_sqlite_oid_cache_hits_and_lazy_symbol_hydration(self) -> None:
        cache_dir = self.root / ".wiki" / ".cache"

        # First run populates SQLite blob cache (all misses)
        proc1 = _run_script("repo_map.py", "--manifest", str(self.manifest), "--cache-dir", str(cache_dir))
        self.assertEqual(proc1.returncode, 0, proc1.stderr)
        data1 = json.loads(proc1.stdout)
        self.assertTrue((cache_dir / "repo_map_cache.sqlite3").is_file())
        for repo in data1["repositories"]:
            self.assertEqual(repo["cache_hits"], 0)
            self.assertGreater(repo["cache_misses"], 0)

        # Second run hits cache 100%
        proc2 = _run_script("repo_map.py", "--manifest", str(self.manifest), "--cache-dir", str(cache_dir))
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        data2 = json.loads(proc2.stdout)
        for repo in data2["repositories"]:
            self.assertEqual(repo["cache_misses"], 0)
            self.assertEqual(repo["cache_hits"], repo["indexed_files"])

        # Symbol query on warm cache lazily hydrates line snippets accurately
        sym_proc = _run_script(
            "repo_map.py",
            "--manifest",
            str(self.manifest),
            "--cache-dir",
            str(cache_dir),
            "--symbol",
            "SleepEvt",
        )
        self.assertEqual(sym_proc.returncode, 0, sym_proc.stderr)
        sym_data = json.loads(sym_proc.stdout)
        self.assertEqual(sym_data["queries"][0]["definition_count"], 1)
        self.assertGreaterEqual(sym_data["queries"][0]["reference_count"], 3)

        # Editing 1 file in power causes exactly 1 miss in power and 0 misses in mqtt
        _commit_files(self.power_repo, {"src/other/helper.c": "int isolated_helper(void) { return 42; }\n"}, "bump")
        proc3 = _run_script("repo_map.py", "--manifest", str(self.manifest), "--cache-dir", str(cache_dir))
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        repos3 = {r["alias"]: r for r in json.loads(proc3.stdout)["repositories"]}
        self.assertEqual(repos3["power"]["cache_misses"], 1)
        self.assertEqual(repos3["power"]["cache_hits"], 2)
        self.assertEqual(repos3["mqtt"]["cache_misses"], 0)

    def test_mcp_server_stdio_jsonrpc_and_tools(self) -> None:
        wiki_dir = self.root / ".wiki"
        (wiki_dir / "flows").mkdir(parents=True)
        (wiki_dir / "00-index.md").write_text(
            f"""---
topic: index
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:README.md
---
# Project Index
- [Sleep](flows/sleep.md)
""",
            encoding="utf-8",
        )
        (wiki_dir / "flows" / "sleep.md").write_text(
            f"""---
topic: sleep
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:src/pm/sleep_mgr.c
---
# Sleep Flow
Calls `pm_enter_sleep()` at `power@{self.power_sha1}:src/pm/sleep_mgr.c:17-19`.
""",
            encoding="utf-8",
        )

        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "wiki_overview", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "wiki_read_page", "arguments": {"page": "flows/sleep.md"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "wiki_search", "arguments": {"query": "pm_enter_sleep"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "repo_map", "arguments": {"focus": ["isolated_helper"], "max_files": 5}},
            },
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "repo_symbol", "arguments": {"symbol": "SleepEvt"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "repo_read_file",
                    "arguments": {"alias": "power", "path": "src/pm/sleep_mgr.c", "start_line": 16, "end_line": 19},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "wiki_read_page", "arguments": {"page": "../repo-wiki.json"}},
            },
        ]
        stdin_payload = "\n".join(json.dumps(req) for req in requests) + "\n"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS_DIR / "mcp_server.py"),
                "--manifest",
                str(self.manifest),
                "--wiki-dir",
                str(wiki_dir),
                "--cache-dir",
                str(wiki_dir / ".cache"),
            ],
            input=stdin_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        responses = {resp["id"]: resp for resp in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())}
        self.assertEqual(responses[1]["result"]["serverInfo"]["name"], "repo-qa")
        self.assertEqual(responses[2]["result"], {})
        tool_names = {t["name"] for t in responses[3]["result"]["tools"]}
        self.assertEqual(
            tool_names,
            {"wiki_overview", "wiki_read_page", "wiki_search", "repo_map", "repo_symbol", "repo_read_file"},
        )

        overview = json.loads(responses[4]["result"]["content"][0]["text"])
        self.assertEqual(overview["staleness_summary"]["fresh"], 2)
        self.assertIn("# Project Index", overview["index_markdown"])

        page_data = json.loads(responses[5]["result"]["content"][0]["text"])
        self.assertEqual(page_data["freshness"]["status"], "fresh")
        self.assertIn("pm_enter_sleep", page_data["content"])

        search_data = json.loads(responses[6]["result"]["content"][0]["text"])
        self.assertEqual(search_data["hit_count"], 1)

        map_text = responses[7]["result"]["content"][0]["text"]
        self.assertTrue(map_text.startswith("power@"))
        self.assertIn("src/other/helper.c", map_text.splitlines()[0])

        sym_data = json.loads(responses[8]["result"]["content"][0]["text"])
        self.assertEqual(sym_data["queries"][0]["definition_count"], 1)

        file_text = responses[9]["result"]["content"][0]["text"]
        self.assertIn("17: void pm_enter_sleep(SleepEvt *evt) {", file_text)

        # Path traversal attempt must fail with isError=True
        self.assertTrue(responses[10]["result"]["isError"])

    def test_c_pointer_return_allman_brace_and_skeleton_priority(self) -> None:
        c_repo = self.root / "c_lib"
        many_macros = "\n".join(f"#define CONST_FLAG_{i} {i}" for i in range(1, 30))
        c_header = (
            f"{many_macros}\n"
            "typedef struct ApiCtx {\n"
            "    int fd;\n"
            "} ApiCtx;\n"
            "ApiCtx *api_connect(const char *host, int port);\n"
        )
        c_impl = (
            '#include "api.h"\n'
            "ApiCtx *api_connect(const char *host, int port)\n"
            "{\n"
            "    return 0;\n"
            "}\n"
        )
        _init_repo(c_repo, {"api.h": c_header, "api.c": c_impl})

        snap = json.loads(_run_script("project_snapshot.py", "--repo", "clib", str(c_repo), "HEAD").stdout)
        self.assertIn("api.h", snap["repositories"][0]["interface_files"])

        sym = json.loads(
            _run_script("repo_map.py", "--repo", "clib", str(c_repo), "HEAD", "--symbol", "api_connect").stdout
        )
        self.assertEqual(sym["queries"][0]["definition_count"], 2)

        rmap = json.loads(
            _run_script("repo_map.py", "--repo", "clib", str(c_repo), "HEAD", "--max-lines", "25").stdout
        )
        hdr = next(f for f in rmap["files"] if f["path"] == "api.h")
        hdr_names = [d["name"] for d in hdr["definitions"]]
        self.assertIn("ApiCtx", hdr_names)
        self.assertIn("api_connect", hdr_names)

    def test_verify_citations_table_cell_drift_and_backslash_link(self) -> None:
        wiki_dir = self.root / ".wiki_edge"
        wiki_dir.mkdir(parents=True)
        page = wiki_dir / "table.md"
        page.write_text(
            f"""---
topic: table
repos:
  power: {self.power_sha1}
  mqtt: {self.mqtt_sha1}
watched_paths:
  - power:src/pm/sleep_mgr.c
---
# Table Drift Test

- Bad Windows slash: [Sleep](flows\\sleep.md)

| Item | Producer | Consumer |
| --- | --- | --- |
| Sleep | `pm_enter_sleep()` `power@{self.power_sha1}:src/pm/sleep_mgr.c:1-3` | `handle_sleep_evt()` `mqtt@{self.mqtt_sha1}:src/client/reconnect.c:10-12` |
""",
            encoding="utf-8",
        )
        proc = _run_script("verify_citations.py", "--file", str(page), "--manifest", str(self.manifest))
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertTrue(any(e["type"] == "wiki_link" and "forward slashes" in e["message"] for e in data["errors"]))
        self.assertTrue(
            any(w["type"] == "line_drift" and "pm_enter_sleep" in w["symbols"] for w in data["warnings"])
        )

    def test_mcp_server_handles_null_and_malformed_arguments_without_crashing(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": None},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "repo_map", "arguments": {"focus": None, "max_files": None, "max_lines": "10"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "repo_map", "arguments": {"focus": "isolated_helper"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "repo_symbol", "arguments": {"symbol": None}},
            },
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": "not-an-object"},
            {"jsonrpc": "2.0", "id": 6, "method": "ping"},
        ]
        stdin_payload = "\n".join(json.dumps(req) for req in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS_DIR / "mcp_server.py"), "--manifest", str(self.manifest)],
            input=stdin_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        responses = {r["id"]: r for r in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())}
        self.assertFalse(responses[2]["result"]["isError"])
        self.assertFalse(responses[3]["result"]["isError"])
        self.assertTrue(responses[4]["result"]["isError"])
        self.assertEqual(responses[5]["error"]["code"], -32602)
        self.assertEqual(responses[6]["result"], {})


if __name__ == "__main__":
    unittest.main()
