"""Zero-dependency read-only MCP server (JSON-RPC 2.0 over stdio) for repo-qa Wikis and repos."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback
from typing import Any

from git_common import (
    add_repo_binding_args,
    git,
    load_repo_specs,
    normalize_rel_path,
    resolve_commit,
    resolve_repos,
    run_git,
)
from repo_map import build_ranked_map, index_repositories, query_symbols, render_text_map
from wiki_staleness import _evaluate_page, evaluate_wiki_staleness

SERVER_INFO = {"name": "repo-qa", "version": "0.6.0"}
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "wiki_overview",
        "description": "Read 00-index.md and live freshness status for all Agent Wiki pages.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "wiki_read_page",
        "description": "Read a Wiki markdown page by relative path (e.g. 'flows/sleep.md') with live staleness status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "page": {"type": "string", "description": "Wiki-relative path to a .md file"},
            },
            "required": ["page"],
            "additionalProperties": False,
        },
    },
    {
        "name": "wiki_search",
        "description": "Search Agent Wiki pages by keyword and return matching lines with each page's freshness status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Case-insensitive search substring"},
                "max_hits": {"type": "integer", "description": "Max matching lines to return (default: 30)"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "repo_map",
        "description": "Generate a PageRank-ranked code skeleton across bound repositories at fixed commits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "focus": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional file substrings or symbol names to boost via Personalized PageRank",
                },
                "path_prefix": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional directory prefixes ('dir' or 'alias:dir') to scope indexing",
                },
                "max_files": {"type": "integer", "description": "Max files in skeleton (default: 25)"},
                "max_lines": {"type": "integer", "description": "Max definition lines (default: 180)"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "repo_symbol",
        "description": "Find exact definitions and cross-repo references for a code symbol at fixed commits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Exact symbol name to query"},
                "max_refs": {"type": "integer", "description": "Max references to return (default: 40)"},
            },
            "required": ["symbol"],
            "additionalProperties": False,
        },
    },
    {
        "name": "repo_read_file",
        "description": "Read numbered source lines from a pinned Git commit without touching working trees.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "alias": {"type": "string", "description": "Repository alias"},
                "path": {"type": "string", "description": "Repository-relative POSIX file path"},
                "ref": {"type": "string", "description": "Optional commit SHA or ref (defaults to configured ref)"},
                "start_line": {"type": "integer", "description": "1-based start line (default: 1)"},
                "end_line": {"type": "integer", "description": "1-based inclusive end line (capped at +200 lines)"},
            },
            "required": ["alias", "path"],
            "additionalProperties": False,
        },
    },
]


class RepoQaMcpServer:
    """Read-only MCP tool dispatcher backed by repo-qa scripts."""

    def __init__(
        self,
        specs: list[dict[str, str]],
        wiki_dir: Path | None,
        cache_dir: Path | None,
    ) -> None:
        self.specs = specs
        self.wiki_dir = wiki_dir
        self.cache_dir = cache_dir

    def _resolve_current(self) -> dict[str, dict[str, Any]]:
        resolved, _ = resolve_repos(self.specs)
        return resolved

    def _safe_wiki_path(self, rel_page: str) -> Path:
        if self.wiki_dir is None or not self.wiki_dir.is_dir():
            raise ValueError("Wiki directory does not exist or is not configured")
        clean = normalize_rel_path(rel_page)
        if not clean.lower().endswith(".md"):
            raise ValueError("Wiki page path must point to a .md file")
        wiki_root = self.wiki_dir.resolve()
        target = (wiki_root / clean).resolve()
        root_norm = os.path.normcase(str(wiki_root))
        target_norm = os.path.normcase(str(target))
        if not target_norm.startswith(root_norm + os.sep) or not target.is_file():
            raise ValueError(f"Wiki page not found: {rel_page}")
        return target

    @staticmethod
    def _opt_int(arguments: dict[str, Any], key: str, default: int) -> int:
        raw = arguments.get(key)
        if raw is None or isinstance(raw, bool):
            return default
        return int(raw)

    @staticmethod
    def _opt_str_list(arguments: dict[str, Any], key: str) -> list[str]:
        raw = arguments.get(key)
        if raw is None:
            return []
        if isinstance(raw, str):
            return [raw] if raw.strip() else []
        if isinstance(raw, list):
            return [str(x) for x in raw if x is not None and str(x).strip()]
        raise ValueError(f"Parameter '{key}' must be a list of strings")

    def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        if not isinstance(arguments, dict):
            return f"Error in {name}: tool arguments must be a JSON object", True
        try:
            if name == "wiki_overview":
                return self._tool_wiki_overview(), False
            if name == "wiki_read_page":
                if not arguments.get("page"):
                    raise ValueError("Missing required parameter 'page'")
                return self._tool_wiki_read_page(str(arguments["page"])), False
            if name == "wiki_search":
                if not arguments.get("query"):
                    raise ValueError("Missing required parameter 'query'")
                return self._tool_wiki_search(
                    str(arguments["query"]),
                    self._opt_int(arguments, "max_hits", 30),
                ), False
            if name == "repo_map":
                return self._tool_repo_map(
                    focus=self._opt_str_list(arguments, "focus"),
                    path_prefix=self._opt_str_list(arguments, "path_prefix"),
                    max_files=self._opt_int(arguments, "max_files", 25),
                    max_lines=self._opt_int(arguments, "max_lines", 180),
                ), False
            if name == "repo_symbol":
                if not arguments.get("symbol"):
                    raise ValueError("Missing required parameter 'symbol'")
                return self._tool_repo_symbol(
                    str(arguments["symbol"]),
                    max_refs=self._opt_int(arguments, "max_refs", 40),
                ), False
            if name == "repo_read_file":
                if not arguments.get("alias") or not arguments.get("path"):
                    raise ValueError("Missing required parameter 'alias' or 'path'")
                end_raw = arguments.get("end_line")
                end_line = None if end_raw is None or isinstance(end_raw, bool) else int(end_raw)
                return self._tool_repo_read_file(
                    alias=str(arguments["alias"]),
                    path=str(arguments["path"]),
                    ref=str(arguments["ref"]) if arguments.get("ref") else None,
                    start_line=self._opt_int(arguments, "start_line", 1),
                    end_line=end_line,
                ), False
            return f"Unknown tool: {name}", True
        except (KeyError, ValueError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
            return f"Error in {name}: {exc}", True

    def _tool_wiki_overview(self) -> str:
        if self.wiki_dir is None or not self.wiki_dir.is_dir():
            return json.dumps({"status": "no_wiki_dir", "message": "No Wiki directory configured or found"}, indent=2)
        resolved = self._resolve_current()
        staleness = evaluate_wiki_staleness(self.wiki_dir, resolved)
        index_path = self.wiki_dir / "00-index.md"
        index_text = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""
        return json.dumps(
            {
                "wiki_dir": str(self.wiki_dir),
                "staleness_summary": staleness["summary"],
                "pages": [
                    {
                        "page": p["page"],
                        "topic": p.get("topic", ""),
                        "status": p["status"],
                        "needs_sha_bump": p.get("needs_sha_bump", False),
                    }
                    for p in staleness["pages"]
                ],
                "index_markdown": index_text,
            },
            indent=2,
            ensure_ascii=False,
        )

    def _tool_wiki_read_page(self, page: str) -> str:
        target = self._safe_wiki_path(page)
        assert self.wiki_dir is not None
        resolved = self._resolve_current()
        status = _evaluate_page(self.wiki_dir, target, resolved)
        content = target.read_text(encoding="utf-8")
        return json.dumps(
            {"freshness": status, "content": content},
            indent=2,
            ensure_ascii=False,
        )

    def _tool_wiki_search(self, query: str, max_hits: int) -> str:
        if self.wiki_dir is None or not self.wiki_dir.is_dir():
            raise ValueError("Wiki directory does not exist or is not configured")
        needle = query.strip().casefold()
        if not needle:
            raise ValueError("Search query must be nonempty")
        resolved = self._resolve_current()
        staleness = evaluate_wiki_staleness(self.wiki_dir, resolved)
        status_by_page = {p["page"]: p["status"] for p in staleness["pages"]}

        hits: list[dict[str, Any]] = []
        md_files = sorted(self.wiki_dir.rglob("*.md"), key=lambda p: p.relative_to(self.wiki_dir).as_posix())
        for md_file in md_files:
            rel = md_file.relative_to(self.wiki_dir).as_posix()
            for idx, line in enumerate(md_file.read_text(encoding="utf-8").splitlines(), start=1):
                if needle in line.casefold():
                    hits.append(
                        {
                            "page": rel,
                            "status": status_by_page.get(rel, "unknown"),
                            "line": idx,
                            "snippet": line.strip()[:180],
                        }
                    )
                    if len(hits) >= max(1, min(max_hits, 100)):
                        break
            if len(hits) >= max(1, min(max_hits, 100)):
                break
        return json.dumps({"query": query, "hit_count": len(hits), "hits": hits}, indent=2, ensure_ascii=False)

    def _tool_repo_map(
        self,
        *,
        focus: list[str],
        path_prefix: list[str],
        max_files: int,
        max_lines: int,
    ) -> str:
        resolved = self._resolve_current()
        files, _, _ = index_repositories(
            resolved,
            path_prefixes=path_prefix,
            cache_dir=self.cache_dir,
        )
        entries = build_ranked_map(
            files,
            focus=focus,
            max_files=max(1, min(max_files, 100)),
            max_lines=max(10, min(max_lines, 600)),
        )
        return render_text_map(entries) or "(no indexed source files)"

    def _tool_repo_symbol(self, symbol: str, *, max_refs: int) -> str:
        resolved = self._resolve_current()
        files, summaries, _ = index_repositories(resolved, cache_dir=self.cache_dir)
        payload = {
            "repositories": summaries,
            **query_symbols(files, [symbol], max_refs=max(1, min(max_refs, 100))),
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def _tool_repo_read_file(
        self,
        *,
        alias: str,
        path: str,
        ref: str | None,
        start_line: int,
        end_line: int | None,
    ) -> str:
        resolved = self._resolve_current()
        info = resolved.get(alias.casefold())
        if info is None or "resolved_root" not in info:
            raise ValueError(f"Unknown or unavailable repository alias '{alias}'")
        root: Path = info["resolved_root"]
        sha = resolve_commit(root, ref) if ref else info["commit"]
        clean_path = normalize_rel_path(path)
        type_res = run_git(root, "cat-file", "-t", f"{sha}:{clean_path}")
        if type_res.returncode != 0 or type_res.stdout.decode("utf-8", "replace").strip() != "blob":
            raise ValueError(f"File '{clean_path}' not found at {alias}@{sha[:12]}")
        lines = git(root, "show", f"{sha}:{clean_path}").splitlines()
        total = len(lines)
        start = max(1, start_line)
        cap_end = start + 199
        end = min(total, cap_end if end_line is None else min(end_line, cap_end))
        numbered = [f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1)]
        header = f"# {alias}@{sha}:{clean_path} (lines {start}-{end} of {total})"
        return "\n".join([header, *numbered])

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        msg_id = msg.get("id")
        is_notification = "id" not in msg

        try:
            if method == "notifications/initialized":
                return None
            if method == "initialize":
                raw_params = msg.get("params")
                params = raw_params if isinstance(raw_params, dict) else {}
                client_proto = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "protocolVersion": client_proto,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                }
            if method == "ping":
                return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
            if method == "tools/list":
                return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS_SPEC}}
            if method == "tools/call":
                raw_params = msg.get("params")
                if not isinstance(raw_params, dict):
                    return {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "error": {"code": -32602, "message": "Invalid params: expected JSON object"},
                    }
                tool_name = str(raw_params.get("name", ""))
                tool_args = raw_params.get("arguments")
                if tool_args is None:
                    tool_args = {}
                text, is_error = self.call_tool(tool_name, tool_args)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": text}],
                        "isError": is_error,
                    },
                }

            if is_notification:
                return None
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        except Exception as exc:  # pragma: no cover - defensive stdio server boundary
            traceback.print_exc(file=sys.stderr)
            if is_notification:
                return None
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32603, "message": f"Internal error: {exc}"},
            }


def _resolve_default_wiki_dir(
    explicit_wiki_dir: str | None,
    manifest_path: str | None,
    specs: list[dict[str, str]],
) -> Path | None:
    if explicit_wiki_dir:
        return Path(explicit_wiki_dir).resolve()
    if manifest_path:
        m_file = Path(manifest_path).resolve()
        try:
            data = json.loads(m_file.read_text(encoding="utf-8"))
            raw_wiki = data.get("wiki_dir") if isinstance(data, dict) else None
            if raw_wiki:
                w_path = Path(str(raw_wiki))
                return w_path if w_path.is_absolute() else (m_file.parent / w_path).resolve()
        except (OSError, json.JSONDecodeError):
            pass
    for candidate in (Path.cwd() / ".wiki", Path(specs[0]["root"]).resolve() / ".wiki"):
        if candidate.is_dir():
            return candidate.resolve()
    return None


def main() -> int:
    """Run the read-only repo-qa MCP server over newline-delimited JSON-RPC stdio."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki-dir", help="Optional Agent Wiki root directory (defaults to manifest wiki_dir or .wiki)")
    parser.add_argument("--cache-dir", help="Optional directory for SQLite blob-parse cache")
    add_repo_binding_args(parser)
    args = parser.parse_args()

    search_dirs: list[Path] = []
    if args.wiki_dir:
        w = Path(args.wiki_dir).resolve()
        search_dirs.extend([w, w.parent])
    specs = load_repo_specs(parser, args.manifest, args.repo, auto_search_dirs=search_dirs)
    wiki_dir = _resolve_default_wiki_dir(args.wiki_dir, args.manifest, specs)
    cache_dir = Path(args.cache_dir).resolve() if args.cache_dir else None

    server = RepoQaMcpServer(specs=specs, wiki_dir=wiki_dir, cache_dir=cache_dir)
    stdin_buf = sys.stdin.buffer
    stdout_buf = sys.stdout.buffer

    for raw_line in stdin_buf:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            stdout_buf.write((json.dumps(err_resp, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout_buf.flush()
            continue

        if not isinstance(msg, dict):
            continue
        response = server.handle_message(msg)
        if response is not None:
            stdout_buf.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout_buf.flush()

    return 0


if __name__ == "__main__":
    sys.exit(main())
