"""Build an Aider-inspired symbol graph, Personalized PageRank repo map, and symbol query CLI.

Reads tracked source blobs directly from pinned Git commits via batched `git cat-file --batch`
and optionally persists content-addressed (Git blob OID) parse results in SQLite via --cache-dir.
"""

from __future__ import annotations

import argparse
import ast
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from typing import Any

from git_common import (
    add_repo_binding_args,
    list_tree_blobs,
    load_repo_specs,
    normalize_rel_path,
    read_blobs_by_oids,
    resolve_repos,
)

PARSER_VERSION = 2

SOURCE_EXTS: dict[str, str] = {
    ".py": "python",
    ".c": "c_cpp",
    ".h": "c_cpp",
    ".cc": "c_cpp",
    ".cpp": "c_cpp",
    ".cxx": "c_cpp",
    ".hh": "c_cpp",
    ".hpp": "c_cpp",
    ".hxx": "c_cpp",
    ".ts": "js_ts",
    ".tsx": "js_ts",
    ".js": "js_ts",
    ".jsx": "js_ts",
    ".mjs": "js_ts",
    ".cjs": "js_ts",
    ".go": "go",
    ".rs": "rust",
    ".java": "java_kt",
    ".kt": "java_kt",
    ".proto": "idl",
    ".aidl": "idl",
    ".thrift": "idl",
}

IGNORED_DIRS = {
    ".git",
    ".wiki",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "target",
    "out",
    "vendor",
    "third_party",
    ".next",
    ".nuxt",
}

GENERIC_SYMBOLS = {
    "main",
    "init",
    "new",
    "get",
    "set",
    "run",
    "add",
    "del",
    "put",
    "pop",
    "len",
    "str",
    "int",
    "bool",
    "list",
    "dict",
    "self",
    "this",
    "cls",
    "args",
    "kwargs",
    "true",
    "false",
    "none",
    "null",
    "void",
    "return",
    "error",
    "value",
    "data",
    "item",
    "name",
    "path",
    "file",
    "line",
    "type",
    "kind",
    "size",
    "count",
    "index",
    "result",
    "status",
    "config",
    "setup",
    "teardown",
    "test",
    "close",
    "open",
    "read",
    "write",
    "start",
    "stop",
    "update",
    "parse",
    "format",
}

IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]{2,})\b")
BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
LINE_COMMENT_RE = re.compile(r"//[^\n]*")
STRING_LIT_RE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'')

C_TYPE_DEF_RE = re.compile(
    r"^\s*(?:typedef\s+)?(struct|enum|union|class|namespace)\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:\{|final\b|:|$)"
)
C_MACRO_DEF_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]{2,})(?:\([^)]*\))?")
C_FUNC_HEAD_RE = re.compile(
    r"^(?:(?:static|inline|extern|virtual|constexpr|const|unsigned|signed|volatile|struct|enum|union)\s+)*"
    r"[A-Za-z_][A-Za-z0-9_:*&<>]*[\s*&]+([A-Za-z_][A-Za-z0-9_~]*)\s*\("
)
C_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]')
C_KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "catch", "else", "do", "goto", "case", "typeof"}
GENERIC_STEMS = {
    "index",
    "__init__",
    "mod",
    "lib",
    "main",
    "types",
    "utils",
    "util",
    "common",
    "config",
    "constants",
    "helpers",
    "test",
    "tests",
}

JS_DEF_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(class|interface|type|enum|function)\s+([A-Za-z_$][A-Za-z0-9_$]*)"
)
JS_ARROW_DEF_RE = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][A-Za-z0-9_$]*)\s*=>"
)
JS_IMPORT_RE = re.compile(r"""(?:import\s+.*?\s+from\s+|require\s*\(\s*)['"]([^'"]+)['"]""")

GO_TYPE_RE = re.compile(r"^\s*type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(struct|interface|[A-Za-z_])")
GO_FUNC_RE = re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(")

RS_DEF_RE = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?"
    r"(fn|struct|enum|trait|mod|type)\s+([A-Za-z_][A-Za-z0-9_]*)"
)

JAVA_TYPE_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|abstract|final|static|sealed|data|open)\s+)*"
    r"(class|interface|enum|record|object)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
JAVA_METHOD_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|static|final|abstract|synchronized|override|suspend)\s+)+"
    r"(?:<[^>]+>\s+)?(?:fun\s+|[A-Za-z_][A-Za-z0-9_<>\[\], ?]*\s+)([A-Za-z_][A-Za-z0-9_]*)\s*\("
)

IDL_DEF_RE = re.compile(r"^\s*(message|service|rpc|enum|interface|struct|exception)\s+([A-Za-z_][A-Za-z0-9_]*)")


@dataclass(frozen=True)
class SymbolDef:
    name: str
    kind: str
    line: int
    signature: str


@dataclass
class IndexedFile:
    alias: str
    root: Path
    commit: str
    oid: str
    path: str
    language: str
    lines: list[str] | None
    definitions: list[SymbolDef]
    references: set[str]
    import_stems: set[str]

    @property
    def node_id(self) -> tuple[str, str]:
        return (self.alias, self.path)


class _BlobParseCache:
    """Content-addressed SQLite cache keyed by immutable Git blob OID + language + parser version."""

    def __init__(self, cache_dir: Path) -> None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = cache_dir / "repo_map_cache.sqlite3"
        self._conn = sqlite3.connect(str(self.db_path), timeout=15)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS blob_parse (
                oid TEXT NOT NULL,
                language TEXT NOT NULL,
                parser_version INTEGER NOT NULL,
                defs_json TEXT NOT NULL,
                refs_json TEXT NOT NULL,
                imports_json TEXT NOT NULL,
                PRIMARY KEY (oid, language, parser_version)
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def get_many(
        self,
        keys: list[tuple[str, str]],
    ) -> dict[tuple[str, str], tuple[list[SymbolDef], set[str], set[str]]]:
        if not keys:
            return {}
        found: dict[tuple[str, str], tuple[list[SymbolDef], set[str], set[str]]] = {}
        unique_oids = list(dict.fromkeys(oid for oid, _ in keys))
        wanted = set(keys)
        chunk_size = 400
        for start in range(0, len(unique_oids), chunk_size):
            batch = unique_oids[start : start + chunk_size]
            placeholders = ",".join("?" for _ in batch)
            rows = self._conn.execute(
                f"SELECT oid, language, defs_json, refs_json, imports_json "
                f"FROM blob_parse WHERE parser_version = ? AND oid IN ({placeholders})",
                [PARSER_VERSION, *batch],
            ).fetchall()
            for oid, lang, defs_json, refs_json, imports_json in rows:
                if (oid, lang) not in wanted:
                    continue
                defs = [SymbolDef(**item) for item in json.loads(defs_json)]
                refs = set(json.loads(refs_json))
                imports = set(json.loads(imports_json))
                found[(oid, lang)] = (defs, refs, imports)
        return found

    def put_many(
        self,
        entries: list[tuple[str, str, list[SymbolDef], set[str], set[str]]],
    ) -> None:
        if not entries:
            return
        rows = [
            (
                oid,
                lang,
                PARSER_VERSION,
                json.dumps(
                    [{"name": d.name, "kind": d.kind, "line": d.line, "signature": d.signature} for d in defs]
                ),
                json.dumps(sorted(refs)),
                json.dumps(sorted(imports)),
            )
            for oid, lang, defs, refs, imports in entries
        ]
        self._conn.executemany(
            """
            INSERT OR REPLACE INTO blob_parse
                (oid, language, parser_version, defs_json, refs_json, imports_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self._conn.commit()


def _strip_c_comments_and_strings(text: str) -> str:
    no_block = BLOCK_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    no_line = LINE_COMMENT_RE.sub("", no_block)
    return STRING_LIT_RE.sub('""', no_line)


def _extract_python(text: str) -> tuple[list[SymbolDef], set[str], set[str]]:
    lines = text.splitlines()
    defs: list[SymbolDef] = []
    refs: set[str] = set()
    imports: set[str] = set()

    try:
        tree = ast.parse(text)
    except SyntaxError:
        for match in IDENT_RE.finditer(text):
            refs.add(match.group(1))
        return defs, refs, imports

    def _visit_body(stmts: list[ast.stmt], prefix: str = "") -> None:
        for node in stmts:
            if isinstance(node, ast.ClassDef):
                sig = lines[node.lineno - 1].strip() if 0 < node.lineno <= len(lines) else f"class {node.name}"
                defs.append(SymbolDef(name=node.name, kind="class", line=node.lineno, signature=sig[:120]))
                _visit_body(node.body, prefix=f"{node.name}.")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = "method" if prefix else "function"
                sig = lines[node.lineno - 1].strip() if 0 < node.lineno <= len(lines) else f"def {node.name}"
                defs.append(SymbolDef(name=node.name, kind=kind, line=node.lineno, signature=sig[:120]))

    _visit_body(tree.body)

    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            refs.add(node.id)
        elif isinstance(node, ast.Attribute):
            refs.add(node.attr)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                mod = alias.name.split(".")[-1]
                refs.add(mod)
                imports.add(mod.casefold())
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mod = node.module.split(".")[-1]
                refs.add(mod)
                imports.add(mod.casefold())
            for alias in node.names:
                if alias.name != "*":
                    refs.add(alias.name)

    return defs, refs, imports


def _extract_non_python(language: str, text: str) -> tuple[list[SymbolDef], set[str], set[str]]:
    raw_lines = text.splitlines()
    imports: set[str] = set()
    if language == "c_cpp":
        for line in raw_lines:
            inc = C_INCLUDE_RE.match(line)
            if inc:
                imports.add(Path(inc.group(1)).stem.casefold())
    elif language == "js_ts":
        for line in raw_lines:
            imp = JS_IMPORT_RE.search(line)
            if imp:
                imports.add(Path(imp.group(1)).stem.casefold())

    cleaned = _strip_c_comments_and_strings(text)
    cleaned_lines = cleaned.splitlines()
    defs: list[SymbolDef] = []
    seen_def_keys: set[tuple[str, int]] = set()

    def _add_def(name: str, kind: str, idx: int) -> None:
        if (name, idx + 1) in seen_def_keys:
            return
        seen_def_keys.add((name, idx + 1))
        sig = raw_lines[idx].strip()[:120] if idx < len(raw_lines) else name
        defs.append(SymbolDef(name=name, kind=kind, line=idx + 1, signature=sig))

    for idx, line in enumerate(cleaned_lines):
        if language == "c_cpp":
            m_type = C_TYPE_DEF_RE.match(line)
            if m_type:
                _add_def(m_type.group(2), m_type.group(1), idx)
                continue
            m_macro = C_MACRO_DEF_RE.match(line)
            if m_macro and not m_macro.group(1).endswith(("_H", "_H_", "_HPP", "_HPP_")):
                _add_def(m_macro.group(1), "macro", idx)
                continue
            # Match top-level C/C++ function definitions & prototypes (including `type *fn(` and Allman `{` on next line).
            stripped_l = line.lstrip()
            indent = len(line) - len(stripped_l)
            if indent <= 4 and "(" in stripped_l and not stripped_l.startswith("#"):
                m_fn = C_FUNC_HEAD_RE.match(stripped_l)
                if m_fn and m_fn.group(1) not in C_KEYWORDS and "=" not in stripped_l.split("(", 1)[0]:
                    # Confirm closing paren leads to `{` or `;` on this line or within next 4 lines.
                    lookahead = " ".join(cleaned_lines[idx : min(len(cleaned_lines), idx + 5)])
                    after_open = lookahead[lookahead.find("(") + 1 :]
                    depth = 1
                    close_pos = -1
                    for pos, ch in enumerate(after_open):
                        if ch == "(":
                            depth += 1
                        elif ch == ")":
                            depth -= 1
                            if depth == 0:
                                close_pos = pos
                                break
                    if close_pos != -1:
                        tail = after_open[close_pos + 1 :].lstrip()
                        for kw in ("const", "noexcept", "override", "final"):
                            if tail.startswith(kw):
                                tail = tail[len(kw) :].lstrip()
                        if tail.startswith("{") or tail.startswith(";"):
                            _add_def(m_fn.group(1), "function", idx)
        elif language == "js_ts":
            m_js = JS_DEF_RE.match(line)
            if m_js:
                _add_def(m_js.group(2), m_js.group(1), idx)
                continue
            m_arrow = JS_ARROW_DEF_RE.match(line)
            if m_arrow:
                _add_def(m_arrow.group(1), "function", idx)
        elif language == "go":
            m_type = GO_TYPE_RE.match(line)
            if m_type:
                _add_def(m_type.group(1), "type", idx)
                continue
            m_fn = GO_FUNC_RE.match(line)
            if m_fn:
                _add_def(m_fn.group(1), "function", idx)
        elif language == "rust":
            m_rs = RS_DEF_RE.match(line)
            if m_rs:
                _add_def(m_rs.group(2), m_rs.group(1), idx)
        elif language == "java_kt":
            m_jt = JAVA_TYPE_RE.match(line)
            if m_jt:
                _add_def(m_jt.group(2), m_jt.group(1), idx)
                continue
            m_jm = JAVA_METHOD_RE.match(line)
            if m_jm and m_jm.group(1) not in C_KEYWORDS:
                _add_def(m_jm.group(1), "method", idx)
        elif language == "idl":
            m_idl = IDL_DEF_RE.match(line)
            if m_idl:
                _add_def(m_idl.group(2), m_idl.group(1), idx)

    refs = {m.group(1) for m in IDENT_RE.finditer(cleaned)}
    return defs, refs, imports


def _is_ignored_path(rel_path: str) -> bool:
    parts = rel_path.split("/")
    return any(part in IGNORED_DIRS for part in parts[:-1])


def _matches_path_prefix(alias: str, rel_path: str, prefixes: list[str]) -> bool:
    if not prefixes:
        return True
    norm_path = normalize_rel_path(rel_path)
    alias_cf = alias.casefold()
    for raw in prefixes:
        if ":" in raw:
            p_alias, p_rel = raw.split(":", 1)
            if p_alias.strip().casefold() != alias_cf:
                continue
            target = normalize_rel_path(p_rel).rstrip("/")
        else:
            target = normalize_rel_path(raw).rstrip("/")
        if not target or norm_path == target or norm_path.startswith(f"{target}/"):
            return True
    return False


def _index_repository(
    repo_info: dict[str, Any],
    path_prefixes: list[str],
    max_file_bytes: int,
    max_scan_files: int,
    cache: _BlobParseCache | None = None,
) -> tuple[list[IndexedFile], bool, int, int]:
    alias: str = repo_info["alias"]
    root: Path = repo_info["resolved_root"]
    sha: str = repo_info["commit"]

    candidates: list[tuple[str, str, str]] = []
    for oid, size, rel_path in list_tree_blobs(root, sha):
        if size > max_file_bytes or _is_ignored_path(rel_path):
            continue
        ext = Path(rel_path).suffix.lower()
        lang = SOURCE_EXTS.get(ext)
        if not lang:
            continue
        if not _matches_path_prefix(alias, rel_path, path_prefixes):
            continue
        candidates.append((oid, rel_path, lang))

    truncated = len(candidates) > max_scan_files
    if truncated:
        candidates.sort(
            key=lambda item: (
                1 if any(seg in {"test", "tests", "__tests__", "spec"} for seg in item[1].lower().split("/")) else 0,
                item[1],
            )
        )
        candidates = candidates[:max_scan_files]

    cached_map = cache.get_many([(oid, lang) for oid, _, lang in candidates]) if cache else {}
    missing_oids = [oid for oid, _, lang in candidates if (oid, lang) not in cached_map]
    blob_map = read_blobs_by_oids(root, missing_oids) if missing_oids else {}

    indexed: list[IndexedFile] = []
    to_store: list[tuple[str, str, list[SymbolDef], set[str], set[str]]] = []
    cache_hits = 0
    cache_misses = 0

    for oid, rel_path, lang in candidates:
        cached = cached_map.get((oid, lang))
        if cached is not None:
            defs, refs, imports = cached
            cache_hits += 1
            indexed.append(
                IndexedFile(
                    alias=alias,
                    root=root,
                    commit=sha,
                    oid=oid,
                    path=rel_path,
                    language=lang,
                    lines=None,
                    definitions=defs,
                    references=refs,
                    import_stems=imports,
                )
            )
            continue

        raw_bytes = blob_map.get(oid)
        if raw_bytes is None or b"\x00" in raw_bytes:
            continue
        cache_misses += 1
        text = raw_bytes.decode("utf-8", "replace")
        if lang == "python":
            defs, refs, imports = _extract_python(text)
        else:
            defs, refs, imports = _extract_non_python(lang, text)
        to_store.append((oid, lang, defs, refs, imports))
        indexed.append(
            IndexedFile(
                alias=alias,
                root=root,
                commit=sha,
                oid=oid,
                path=rel_path,
                language=lang,
                lines=text.splitlines(),
                definitions=defs,
                references=refs,
                import_stems=imports,
            )
        )

    if cache and to_store:
        cache.put_many(to_store)
    return indexed, truncated, cache_hits, cache_misses


def index_repositories(
    resolved_repos: dict[str, dict[str, Any]],
    *,
    path_prefixes: list[str] | None = None,
    max_file_bytes: int = 262_144,
    max_scan_files: int = 3000,
    cache_dir: Path | None = None,
) -> tuple[list[IndexedFile], list[dict[str, Any]], bool]:
    """Index all resolved repositories, optionally using a content-addressed SQLite cache."""
    cache = _BlobParseCache(cache_dir) if cache_dir else None
    all_files: list[IndexedFile] = []
    repo_summaries: list[dict[str, Any]] = []
    failed = False
    prefixes = path_prefixes or []

    try:
        for info in resolved_repos.values():
            if "error" in info:
                repo_summaries.append({"alias": info["alias"], "error": info["error"]})
                failed = True
                continue
            try:
                indexed, truncated, hits, misses = _index_repository(
                    info,
                    prefixes,
                    max_file_bytes,
                    max_scan_files,
                    cache=cache,
                )
                all_files.extend(indexed)
                summary: dict[str, Any] = {
                    "alias": info["alias"],
                    "commit": info["commit"],
                    "indexed_files": len(indexed),
                    "scan_truncated": truncated,
                }
                if cache is not None:
                    summary["cache_hits"] = hits
                    summary["cache_misses"] = misses
                repo_summaries.append(summary)
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                repo_summaries.append({"alias": info["alias"], "error": str(exc)})
                failed = True
    finally:
        if cache is not None:
            cache.close()

    return all_files, repo_summaries, failed


def _compute_pagerank(
    files: list[IndexedFile],
    focus_terms: list[str],
    damping: float = 0.85,
    iterations: int = 30,
) -> tuple[dict[tuple[str, str], float], dict[tuple[str, str], int], dict[tuple[str, str], int]]:
    if not files:
        return {}, {}, {}

    symbol_defs: dict[str, set[tuple[str, str]]] = defaultdict(set)
    stem_files: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for item in files:
        stem = Path(item.path).stem.casefold()
        if stem not in GENERIC_STEMS:
            stem_files[stem].add(item.node_id)
        for sym in item.definitions:
            if len(sym.name) >= 3 and sym.name.casefold() not in GENERIC_SYMBOLS:
                symbol_defs[sym.name].add(item.node_id)

    symbol_defs = {name: nodes for name, nodes in symbol_defs.items() if len(nodes) <= 20}

    outgoing: dict[tuple[str, str], dict[tuple[str, str], float]] = {f.node_id: defaultdict(float) for f in files}
    in_degree: dict[tuple[str, str], int] = {f.node_id: 0 for f in files}
    out_degree: dict[tuple[str, str], int] = {f.node_id: 0 for f in files}

    for src in files:
        src_id = src.node_id
        for sym in src.references:
            targets = symbol_defs.get(sym)
            if not targets:
                continue
            weight = 1.0 / len(targets)
            for dst_id in targets:
                if dst_id == src_id:
                    continue
                boost = 1.5 if dst_id[0] != src_id[0] else 1.0
                outgoing[src_id][dst_id] += weight * boost

        for imp_stem in src.import_stems:
            for dst_id in stem_files.get(imp_stem, ()):
                if dst_id != src_id:
                    outgoing[src_id][dst_id] += 1.0

    for src_id, edges in outgoing.items():
        out_degree[src_id] = len(edges)
        for dst_id in edges:
            in_degree[dst_id] += 1

    raw_p: dict[tuple[str, str], float] = {}
    focus_cf = [term.strip().casefold() for term in focus_terms if term.strip()]
    for item in files:
        matched = False
        if focus_cf:
            full_label = f"{item.alias}:{item.path}".casefold()
            def_names = {d.name.casefold() for d in item.definitions}
            for term in focus_cf:
                if term in full_label or term in def_names:
                    matched = True
                    break
        raw_p[item.node_id] = 10.0 if matched else (0.05 if focus_cf else 1.0)

    p_sum = sum(raw_p.values()) or 1.0
    personalization = {nid: val / p_sum for nid, val in raw_p.items()}
    ranks = dict(personalization)
    out_totals = {nid: sum(edges.values()) for nid, edges in outgoing.items()}

    for _ in range(iterations):
        new_ranks = {nid: (1.0 - damping) * personalization[nid] for nid in ranks}
        dangling_mass = sum(ranks[nid] for nid, total in out_totals.items() if total == 0.0)
        if dangling_mass > 0.0:
            for nid in new_ranks:
                new_ranks[nid] += damping * dangling_mass * personalization[nid]

        for src_id, edges in outgoing.items():
            total = out_totals[src_id]
            if total == 0.0:
                continue
            share = damping * ranks[src_id] / total
            for dst_id, weight in edges.items():
                new_ranks[dst_id] += share * weight
        ranks = new_ranks

    return ranks, in_degree, out_degree


def _hydrate_lines_for_items(items: list[IndexedFile]) -> None:
    """Lazily read Git blobs for cached IndexedFile entries that need line-level snippets."""
    by_root: dict[Path, list[IndexedFile]] = defaultdict(list)
    for item in items:
        if item.lines is None:
            by_root[item.root].append(item)
    for root, group in by_root.items():
        blobs = read_blobs_by_oids(root, [item.oid for item in group])
        for item in group:
            raw = blobs.get(item.oid)
            item.lines = raw.decode("utf-8", "replace").splitlines() if raw is not None else []


def query_symbols(files: list[IndexedFile], symbols: list[str], max_refs: int = 50) -> dict[str, Any]:
    """Query exact definitions and cross-file references for the requested symbol names."""
    clean_symbols = [s.strip() for s in symbols if s.strip()]
    need_lines = [item for item in files if any(sym in item.references for sym in clean_symbols)]
    _hydrate_lines_for_items(need_lines)

    results: list[dict[str, Any]] = []
    for clean in clean_symbols:
        pattern = re.compile(rf"\b{re.escape(clean)}\b")
        defs_found: list[dict[str, Any]] = []
        refs_found: list[dict[str, Any]] = []
        def_locations: set[tuple[str, str, int]] = set()

        for item in files:
            for sym in item.definitions:
                if sym.name == clean:
                    def_locations.add((item.alias, item.path, sym.line))
                    defs_found.append(
                        {
                            "citation": f"{item.alias}@{item.commit}:{item.path}:{sym.line}",
                            "alias": item.alias,
                            "path": item.path,
                            "line": sym.line,
                            "kind": sym.kind,
                            "signature": sym.signature,
                        }
                    )

        for item in files:
            if clean not in item.references or not item.lines:
                continue
            for idx, line_text in enumerate(item.lines, start=1):
                if (item.alias, item.path, idx) in def_locations:
                    continue
                if pattern.search(line_text):
                    refs_found.append(
                        {
                            "citation": f"{item.alias}@{item.commit}:{item.path}:{idx}",
                            "alias": item.alias,
                            "path": item.path,
                            "line": idx,
                            "snippet": line_text.strip()[:140],
                        }
                    )
                    if len(refs_found) >= max_refs:
                        break
            if len(refs_found) >= max_refs:
                break

        results.append(
            {
                "symbol": clean,
                "definition_count": len(defs_found),
                "definitions": defs_found,
                "reference_count": len(refs_found),
                "references_truncated": len(refs_found) >= max_refs,
                "references": refs_found,
            }
        )
    return {"queries": results}


def _definition_priority(sym: SymbolDef) -> tuple[int, int]:
    """Prioritize public types and API functions ahead of private helpers and macros."""
    is_private = sym.name.startswith("_")
    is_dunder = sym.name.startswith("__") and sym.name.endswith("__")
    if sym.kind == "macro":
        tier = 5
    elif sym.kind in {"class", "struct", "interface", "trait", "enum", "union", "service", "message", "type", "record", "object"}:
        tier = 3 if is_private else 0
    elif sym.kind in {"function", "rpc"}:
        tier = 3 if is_private else 1
    elif sym.kind == "method":
        tier = 4 if (is_dunder or is_private) else 2
    else:
        tier = 4
    return (tier, sym.line)


def build_ranked_map(
    files: list[IndexedFile],
    *,
    focus: list[str] | None = None,
    max_files: int = 40,
    max_lines: int = 250,
) -> list[dict[str, Any]]:
    """Rank indexed files via Personalized PageRank and fit skeletons within line/file budgets."""
    ranks, in_degree, out_degree = _compute_pagerank(files, focus or [])
    ranked_files = sorted(
        files,
        key=lambda f: (-ranks.get(f.node_id, 0.0), -len(f.definitions), f.alias, f.path),
    )

    map_entries: list[dict[str, Any]] = []
    used_lines = 0
    for item in ranked_files:
        if len(map_entries) >= max_files or used_lines >= max_lines:
            break
        remaining = max_lines - used_lines
        per_file_cap = min(len(item.definitions), max(1, remaining), 25)
        if len(item.definitions) > per_file_cap:
            picked_defs = sorted(
                sorted(item.definitions, key=_definition_priority)[:per_file_cap],
                key=lambda d: d.line,
            )
        else:
            picked_defs = list(item.definitions)
        used_lines += max(1, len(picked_defs))
        map_entries.append(
            {
                "alias": item.alias,
                "commit": item.commit,
                "path": item.path,
                "language": item.language,
                "rank": round(ranks.get(item.node_id, 0.0), 6),
                "in_degree": in_degree.get(item.node_id, 0),
                "out_degree": out_degree.get(item.node_id, 0),
                "definitions": [
                    {"name": d.name, "kind": d.kind, "line": d.line, "signature": d.signature}
                    for d in picked_defs
                ],
                "definitions_truncated": len(item.definitions) > len(picked_defs),
            }
        )
    return map_entries


def render_text_map(entries: list[dict[str, Any]]) -> str:
    """Format ranked repo-map entries as Aider-style compact elided skeletons."""
    blocks: list[str] = []
    for entry in entries:
        header = (
            f"{entry['alias']}@{entry['commit'][:12]}:{entry['path']} "
            f"(rank={entry['rank']:.4f}, in={entry['in_degree']}, out={entry['out_degree']})"
        )
        lines = [header]
        for sym in entry["definitions"]:
            lines.append(f"  L{sym['line']}: [{sym['kind']}] {sym['signature']}")
        if entry["definitions_truncated"]:
            lines.append("  ...")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def main() -> int:
    """CLI entrypoint for ranked repo-map generation and cross-repo symbol queries."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_repo_binding_args(parser)
    parser.add_argument(
        "--focus",
        action="append",
        default=[],
        help="File path substring or symbol name to boost via Personalized PageRank (repeatable)",
    )
    parser.add_argument(
        "--path-prefix",
        action="append",
        default=[],
        help="Limit indexing to specific directory prefix ('dir' or 'alias:dir', repeatable)",
    )
    parser.add_argument(
        "--symbol",
        action="append",
        default=[],
        help="Query exact definitions and cross-file references for symbol name(s)",
    )
    parser.add_argument(
        "--cache-dir",
        help="Optional directory for persistent SQLite blob-parse cache (keyed by Git blob OID)",
    )
    parser.add_argument("--max-files", type=int, default=40, help="Max ranked files in map output (default: 40)")
    parser.add_argument("--max-lines", type=int, default=250, help="Max total definition lines in map output")
    parser.add_argument("--max-refs", type=int, default=50, help="Max references returned per --symbol query")
    parser.add_argument("--max-file-bytes", type=int, default=262_144, help="Skip blobs larger than N bytes")
    parser.add_argument("--max-scan-files", type=int, default=3000, help="Max source files scanned per repo")
    parser.add_argument(
        "--format",
        choices=("json", "text"),
        default="json",
        help="Output format for repo-map mode (default: json)",
    )
    args = parser.parse_args()

    specs = load_repo_specs(parser, args.manifest, args.repo)
    resolved_repos, resolve_failed = resolve_repos(specs)
    cache_path = Path(args.cache_dir).resolve() if args.cache_dir else None

    all_files, repo_summaries, index_failed = index_repositories(
        resolved_repos,
        path_prefixes=args.path_prefix,
        max_file_bytes=args.max_file_bytes,
        max_scan_files=args.max_scan_files,
        cache_dir=cache_path,
    )
    failed = resolve_failed or index_failed

    if args.symbol:
        payload = {
            "repositories": repo_summaries,
            **query_symbols(all_files, args.symbol, max_refs=args.max_refs),
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 1 if failed else 0

    map_entries = build_ranked_map(
        all_files,
        focus=args.focus,
        max_files=args.max_files,
        max_lines=args.max_lines,
    )
    if args.format == "text":
        print(render_text_map(map_entries))
    else:
        payload = {
            "repositories": repo_summaries,
            "summary": {
                "total_indexed_files": len(all_files),
                "shown_files": len(map_entries),
                "focus": args.focus,
            },
            "files": map_entries,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
