"""Build an Aider-inspired symbol graph, Personalized PageRank repo map, and symbol query CLI.

Reads tracked source blobs directly from pinned Git commits via batched `git cat-file --batch`
so results are deterministic, read-only, and unaffected by dirty working trees.
"""

from __future__ import annotations

import argparse
import ast
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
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

C_TYPE_DEF_RE = re.compile(r"^\s*(?:typedef\s+)?(struct|enum|union|class|namespace)\s+([A-Za-z_][A-Za-z0-9_]*)")
C_MACRO_DEF_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]{2,})(?:\([^)]*\))?")
C_FUNC_DEF_RE = re.compile(
    r"^\s*(?:(?:static|inline|extern|virtual|constexpr|const|unsigned|signed|struct|enum)\s+)*"
    r"[A-Za-z_][A-Za-z0-9_:*&<>]*\s+([A-Za-z_][A-Za-z0-9_~]*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:\{|;)"
)
C_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]')
C_KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "catch", "else", "do", "goto", "case"}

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
    commit: str
    path: str
    language: str
    lines: list[str]
    definitions: list[SymbolDef]
    references: set[str]
    import_stems: set[str]

    @property
    def node_id(self) -> tuple[str, str]:
        return (self.alias, self.path)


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
            m_fn = C_FUNC_DEF_RE.match(line)
            if m_fn and m_fn.group(1) not in C_KEYWORDS:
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
) -> tuple[list[IndexedFile], bool]:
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

    # Prefer non-test source files if truncating massive repositories.
    truncated = len(candidates) > max_scan_files
    if truncated:
        candidates.sort(
            key=lambda item: (
                1 if any(seg in {"test", "tests", "__tests__", "spec"} for seg in item[1].lower().split("/")) else 0,
                item[1],
            )
        )
        candidates = candidates[:max_scan_files]

    blob_map = read_blobs_by_oids(root, [oid for oid, _, _ in candidates])
    indexed: list[IndexedFile] = []
    for oid, rel_path, lang in candidates:
        raw_bytes = blob_map.get(oid)
        if raw_bytes is None or b"\x00" in raw_bytes:
            continue
        text = raw_bytes.decode("utf-8", "replace")
        if lang == "python":
            defs, refs, imports = _extract_python(text)
        else:
            defs, refs, imports = _extract_non_python(lang, text)
        indexed.append(
            IndexedFile(
                alias=alias,
                commit=sha,
                path=rel_path,
                language=lang,
                lines=text.splitlines(),
                definitions=defs,
                references=refs,
                import_stems=imports,
            )
        )
    return indexed, truncated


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
        stem_files[Path(item.path).stem.casefold()].add(item.node_id)
        for sym in item.definitions:
            if len(sym.name) >= 3 and sym.name.casefold() not in GENERIC_SYMBOLS:
                symbol_defs[sym.name].add(item.node_id)

    # Ignore symbols defined in too many files (noise/boilerplate).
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

    # Personalization vector boosted by --focus matches (paths or defined symbol names).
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


def _query_symbols(files: list[IndexedFile], symbols: list[str], max_refs: int) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for query in symbols:
        clean = query.strip()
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
            if clean not in item.references:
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


def _render_text_map(entries: list[dict[str, Any]]) -> str:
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
    resolved_repos, repo_failed = resolve_repos(specs)

    all_files: list[IndexedFile] = []
    repo_summaries: list[dict[str, Any]] = []
    for info in resolved_repos.values():
        if "error" in info:
            repo_summaries.append({"alias": info["alias"], "error": info["error"]})
            continue
        try:
            indexed, truncated = _index_repository(
                info,
                args.path_prefix,
                args.max_file_bytes,
                args.max_scan_files,
            )
            all_files.extend(indexed)
            repo_summaries.append(
                {
                    "alias": info["alias"],
                    "commit": info["commit"],
                    "indexed_files": len(indexed),
                    "scan_truncated": truncated,
                }
            )
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            repo_summaries.append({"alias": info["alias"], "error": str(exc)})
            repo_failed = True

    if args.symbol:
        payload = {
            "repositories": repo_summaries,
            **_query_symbols(all_files, args.symbol, args.max_refs),
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 1 if repo_failed else 0

    ranks, in_degree, out_degree = _compute_pagerank(all_files, args.focus)
    ranked_files = sorted(
        all_files,
        key=lambda f: (-ranks.get(f.node_id, 0.0), -len(f.definitions), f.alias, f.path),
    )

    map_entries: list[dict[str, Any]] = []
    used_lines = 0
    for item in ranked_files:
        if len(map_entries) >= args.max_files or used_lines >= args.max_lines:
            break
        remaining = args.max_lines - used_lines
        per_file_cap = min(len(item.definitions), max(1, remaining), 25)
        picked_defs = item.definitions[:per_file_cap]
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

    if args.format == "text":
        print(_render_text_map(map_entries))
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
    return 1 if repo_failed else 0


if __name__ == "__main__":
    sys.exit(main())
