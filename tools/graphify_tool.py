#!/usr/bin/env python3
"""
Graphify native tool for Hermes Agent.

Drop this file into ~/.hermes/hermes-agent/tools/ and add "graphify_query"
to _HERMES_CORE_TOOLS in toolsets.py. Hermes auto-discovers the tool and
makes it available whenever graphify-out/graph.json exists in the current
project directory (or any parent).

Loads the local Graphify knowledge graph and performs in-process BFS traversal.
No subprocess, no CLI wrapping, no API calls for queries. Compact output format
targets ~1,200 tokens per query.

Built against graphify v0.8.47 by safishamsi/graphify.
"""

import json
import os
import re
import subprocess
from collections import deque
from pathlib import Path
from typing import Any


# =============================================================================
# Module-level cache — load graph.json once per project, reuse across calls
# =============================================================================

_cache: dict[str, Any] | None = None
_cache_path: Path | None = None
_cache_mtime: float = 0.0
_community_labels: dict[int, str] = {}


def _cached_graph(graph_path: Path) -> dict[str, Any]:
    """Return cached graph data, reloading only if the file changed."""
    global _cache, _cache_path, _cache_mtime
    try:
        mtime = graph_path.stat().st_mtime
    except OSError:
        mtime = 0.0

    if _cache is not None and _cache_path == graph_path and _cache_mtime == mtime:
        return _cache

    with open(graph_path, encoding="utf-8") as f:
        _cache = json.load(f)
    _cache_path = graph_path
    _cache_mtime = mtime

    global _community_labels
    _community_labels = _build_community_labels(_cache)

    return _cache


def _build_community_labels(graph: dict[str, Any]) -> dict[int, str]:
    """Assign human-readable labels to communities from their top files."""
    nodes = graph.get("nodes", [])
    comm_files: dict[int, list[str]] = {}
    for n in nodes:
        c = n.get("community", 0)
        sf = n.get("source_file", "")
        ft = n.get("file_type", "")
        if sf and ft == "code":
            comm_files.setdefault(c, []).append(sf)

    labels: dict[int, str] = {}
    for c, files in comm_files.items():
        unique = list(dict.fromkeys(files))
        unique.sort(key=lambda p: (p.count("/"), len(p)))
        top = unique[:3]
        labels[c] = ", ".join(p.split("/")[-1] for p in top) if top else f"community_{c}"
    return labels


def _cached_index(graph_path: Path) -> tuple[dict[str, dict], dict[str, list[str]], dict[str, int], int]:
    """Return (node_map, adjacency, degree, god_threshold) from cache."""
    graph = _cached_graph(graph_path)
    nodes = graph.get("nodes", [])
    edges = graph.get("links", [])
    if not edges:
        edges = graph.get("edges", [])

    node_map: dict[str, dict] = {}
    for n in nodes:
        node_map[n["id"]] = n

    adjacency: dict[str, list[str]] = {}
    degree: dict[str, int] = {}
    for nid in node_map:
        adjacency[nid] = []
        degree[nid] = 0

    for e in edges:
        src = e.get("source", "")
        tgt = e.get("target", "")
        if src in adjacency and tgt in adjacency:
            adjacency[src].append(tgt)
            adjacency[tgt].append(src)
            degree[src] += 1
            degree[tgt] += 1

    if degree:
        sorted_deg = sorted(degree.values())
        idx = int(len(sorted_deg) * 0.95)
        god_threshold = max(200, sorted_deg[idx])
    else:
        god_threshold = 200

    return node_map, adjacency, degree, god_threshold


# =============================================================================
# Graph discovery — walks up directory tree
# =============================================================================

def _get_project_root() -> Path:
    cwd = os.environ.get("TERMINAL_CWD") or os.getcwd()
    return Path(cwd).resolve()


def _find_graph() -> Path | None:
    """Find graphify-out/graph.json by walking up from CWD."""
    start = _get_project_root()
    for parent in [start] + list(start.parents):
        candidate = parent / "graphify-out" / "graph.json"
        if candidate.is_file():
            return candidate
    return None


def check_graphify_requirements() -> bool:
    return _find_graph() is not None


# =============================================================================
# Stale-graph detection
# =============================================================================

def _check_staleness(graph_path: Path) -> tuple[bool, str]:
    """Return (is_stale, message). Compares graph commit vs git HEAD."""
    graph_dir = graph_path.parent
    report_path = graph_dir / "GRAPH_REPORT.md"

    graph_commit = ""
    try:
        text = report_path.read_text(encoding="utf-8")
        for line in text.split("\n"):
            if "Built from commit:" in line:
                m = re.search(r"`([a-f0-9]+)`", line)
                if m:
                    graph_commit = m.group(1)
                break
    except (OSError, UnicodeDecodeError):
        return False, ""

    if not graph_commit:
        return False, ""

    try:
        project_root = graph_dir.parent
        while project_root != project_root.parent and not (project_root / ".git").exists():
            project_root = project_root.parent
    except Exception:
        return False, ""

    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
            cwd=str(project_root),
        )
        head_commit = result.stdout.strip()
    except (subprocess.TimeoutExpired, OSError, FileNotFoundError):
        return False, ""

    if not head_commit or not graph_commit:
        return False, ""

    if graph_commit != head_commit:
        return True, f"Graph built at commit {graph_commit}, HEAD is {head_commit}. Run 'graphify update .' to refresh (zero API cost)."

    return False, ""


# =============================================================================
# Seed matching
# =============================================================================

def _tokenize(query: str) -> list[str]:
    cleaned = query.lower().replace(".", " ").replace("_", " ").replace("-", " ").replace("(", " ").replace(")", " ")
    return [t for t in cleaned.split() if len(t) >= 3]


def _find_seeds(
    query: str,
    node_map: dict[str, dict],
    max_seeds: int = 10,
    min_score: float = 2.0,
    cwd_prefix: str = "",
) -> list[str]:
    """Keyword-based seed matching with length penalty for rationale nodes."""
    terms = _tokenize(query)
    if not terms:
        return []

    query_lower = query.strip().lower()
    scored: list[tuple[float, str]] = []

    for nid, node in node_map.items():
        label = (node.get("label") or "").strip()
        label_lower = label.lower()
        source = (node.get("source_file") or "").lower()
        norm_label = (node.get("norm_label") or "").lower()
        file_type = node.get("file_type", "")

        score: float = 0.0

        if label_lower == query_lower:
            score += 50

        for term in terms:
            if label_lower.startswith(term):
                score += 5
            elif term in label_lower:
                score += 3
            if norm_label and term in norm_label:
                score += 2
            if term in source:
                score += 1

        if cwd_prefix and source.startswith(cwd_prefix):
            score += 2

        label_len = len(label)
        if label_len > 60:
            score = score * max(0.25, 1.0 - (label_len / 500))

        if file_type == "code":
            score += 0.5

        if score > 0:
            scored.append((score, nid))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [nid for score, nid in scored[:max_seeds] if score >= min_score]


# =============================================================================
# BFS traversal
# =============================================================================

def _bfs_subgraph(
    seed_ids: list[str],
    node_map: dict[str, dict],
    adjacency: dict[str, list[str]],
    degree: dict[str, int],
    god_threshold: int,
    max_depth: int = 2,
    max_nodes: int = 20,
) -> dict[str, Any]:
    """BFS from seed nodes with god-node pruning."""
    visited: dict[str, int] = {}
    queue: deque[tuple[str, int]] = deque()
    god_ids: set[str] = set()

    for nid in seed_ids:
        if nid in node_map:
            queue.append((nid, 0))
            visited[nid] = 0
            if degree.get(nid, 0) >= god_threshold:
                god_ids.add(nid)

    collected: list[str] = []

    while queue and len(collected) < max_nodes:
        current, depth = queue.popleft()
        if depth > max_depth:
            continue
        if current not in collected:
            collected.append(current)

        if depth >= max_depth:
            continue

        for neighbor in adjacency.get(current, []):
            is_god = degree.get(neighbor, 0) >= god_threshold
            if is_god:
                god_ids.add(neighbor)

            if neighbor not in visited:
                visited[neighbor] = depth + 1
                if not is_god or depth == 0:
                    queue.append((neighbor, depth + 1))

    collected_set = set(collected)

    edge_scores: list[tuple[float, str, str]] = []
    for src_id, neighbors in adjacency.items():
        if src_id not in collected_set:
            continue
        src_node = node_map.get(src_id, {})
        src_comm = src_node.get("community", 0)
        for tgt_id in neighbors:
            if tgt_id in collected_set and src_id < tgt_id:
                tgt_node = node_map.get(tgt_id, {})
                tgt_comm = tgt_node.get("community", 0)
                priority = 1.0 if src_comm == tgt_comm else 0.5
                edge_scores.append((priority, src_id, tgt_id))

    edge_scores.sort(key=lambda x: x[0], reverse=True)
    top_edges = edge_scores[:30]

    def _compact_node(nid: str) -> dict:
        n = node_map.get(nid, {})
        return {"l": n.get("label", "")[:80], "f": n.get("source_file", "")}

    comm_counts: dict[int, int] = {}
    for nid in collected:
        c = node_map.get(nid, {}).get("community", 0)
        comm_counts[c] = comm_counts.get(c, 0) + 1
    top_comms = sorted(comm_counts.items(), key=lambda x: x[1], reverse=True)[:5]

    return {
        "n": len(collected),
        "e": len(top_edges),
        "d": max_depth,
        "s": [
            {"f": (node_map.get(s, {}).get("source_file", "")), "l": (node_map.get(s, {}).get("label", "")[:80])}
            for s in seed_ids[:5]
        ],
        "g": len(god_ids - collected_set),
        "cm": [{"c": c, "n": n, "lbl": _community_labels.get(c, f"community_{c}")} for c, n in top_comms],
        "nd": [_compact_node(nid) for nid in collected[:max_nodes]],
        "ed": [
            {"s": src, "t": tgt, "sl": (node_map.get(src, {}).get("label", "")[:60]), "tl": (node_map.get(tgt, {}).get("label", "")[:60])}
            for _, src, tgt in top_edges
        ],
    }


# =============================================================================
# Build action — trigger graphify update from within the tool
# =============================================================================

def _do_build(path_hint: str = "") -> str:
    """Run 'graphify update .' in the project root."""
    if path_hint and path_hint.strip():
        project_root = Path(path_hint.strip()).resolve()
        if not project_root.is_dir():
            return json.dumps({"error": f"directory not found: {path_hint}"})
    else:
        project_root = _get_project_root()
        while project_root != project_root.parent and not (project_root / ".git").exists():
            project_root = project_root.parent
        if not (project_root / ".git").exists():
            return json.dumps({"error": "no git repository found — provide a path to the project root"})

    try:
        result = subprocess.run(
            ["graphify", "update", "."],
            capture_output=True, text=True, timeout=600,
            cwd=str(project_root),
        )
        stdout = result.stdout.strip()
        stderr = result.stderr.strip()

        global _cache, _cache_path, _cache_mtime, _community_labels
        _cache = None
        _cache_path = None
        _cache_mtime = 0.0
        _community_labels = {}

        graph_json = project_root / "graphify-out" / "graph.json"
        if graph_json.is_file():
            with open(graph_json) as f:
                g = json.load(f)
            nodes = len(g.get("nodes", []))
            edges = len(g.get("links", g.get("edges", [])))
            return json.dumps({
                "a": "build",
                "ok": True,
                "project": str(project_root),
                "nodes": nodes,
                "edges": edges,
                "exit_code": result.returncode,
            })
        else:
            return json.dumps({
                "a": "build",
                "ok": False,
                "error": f"graph.json not created (exit {result.returncode})",
                "stderr": stderr[-500:] if stderr else "",
                "stdout": stdout[-500:] if stdout else "",
            })
    except subprocess.TimeoutExpired:
        return json.dumps({"error": "build timed out after 10 minutes — the project may be too large"})
    except FileNotFoundError:
        return json.dumps({"error": "graphify CLI not found — install with: uv tool install graphifyy"})


# =============================================================================
# Tool handler
# =============================================================================

def graphify_query(
    query: str,
    action: str = "query",
    max_depth: int = 2,
    max_nodes: int = 20,
    task_id: str | None = None,
) -> str:
    """Query the local Graphify knowledge graph."""
    query = (query or "").strip()
    if not query:
        return json.dumps({"error": "empty query — provide a question about the codebase"})

    if action == "path" and ("|" not in query and " to " not in query):
        return json.dumps({"error": "path action requires two node names separated by '|' or ' to '"})

    if action == "build":
        return _do_build(query)

    graph_path = _find_graph()
    if graph_path is None:
        return json.dumps({
            "error": "no knowledge graph found",
            "hint": "Run 'graphify update .' in the project root to build (AST-only, zero API cost).",
        })

    try:
        node_map, adjacency, degree, god_threshold = _cached_index(graph_path)
    except Exception as e:
        return json.dumps({"error": f"failed to load graph: {e}"})

    is_stale, stale_msg = _check_staleness(graph_path)

    cwd = _get_project_root()
    project_root = graph_path.parent.parent
    try:
        cwd_prefix = str(cwd.relative_to(project_root)).lower() + "/" if project_root in cwd.parents or project_root == cwd else ""
    except ValueError:
        cwd_prefix = ""

    max_depth = max(1, min(3, max_depth))
    max_nodes = max(10, min(60, max_nodes))

    if action == "explain":
        seeds = _find_seeds(query, node_map, max_seeds=20, min_score=4.0, cwd_prefix=cwd_prefix)
        code_seeds = [s for s in seeds
                      if node_map[s].get("file_type") == "code"
                      and node_map[s].get("source_file", "").strip()]
        if code_seeds and " " not in query:
            qlen = len(query)
            query_lower = query.lower()
            similar = [s for s in code_seeds
                       if node_map[s].get("label", "").lower().startswith(query_lower)
                       or (abs(len(node_map[s].get("label", "")) - qlen) <= 10
                           and query_lower in node_map[s].get("label", "").lower())]
            code_seeds = similar
        if not code_seeds:
            return json.dumps({"error": f"no code nodes matching '{query[:60]}'", "hint": "Try the query action for broader architectural questions."})

        target_id = code_seeds[0]
        node = node_map.get(target_id)
        if node is None:
            return json.dumps({"error": f"node '{target_id}' not found"})

        neighbors = []
        for nid in adjacency.get(target_id, [])[:20]:
            nb = node_map.get(nid)
            if nb:
                neighbors.append({"id": nid, "l": nb.get("label", "")[:80], "f": nb.get("source_file", "")})

        comm = node.get("community", 0)
        result = {
            "a": "explain",
            "nd": {"id": target_id, "l": node.get("label", "")[:80], "f": node.get("source_file", ""), "ln": node.get("source_location", "")},
            "nb": neighbors,
            "deg": degree.get(target_id, 0),
            "cm": _community_labels.get(comm, f"community_{comm}"),
        }
        if is_stale:
            result["stale"] = True
            result["stale_msg"] = stale_msg
        return json.dumps(result, indent=2)

    elif action == "path":
        parts = query.rsplit("|", 1) if "|" in query else query.rsplit(" to ", 1)
        if len(parts) != 2:
            parts = [query, query]

        src_raw = parts[0].strip()
        tgt_raw = parts[1].strip()
        src_seeds = _find_seeds(src_raw, node_map, max_seeds=1)
        tgt_seeds = _find_seeds(tgt_raw, node_map, max_seeds=1)

        if not src_seeds:
            return json.dumps({"error": f"source '{src_raw}' not found"})
        if not tgt_seeds:
            return json.dumps({"error": f"target '{tgt_raw}' not found"})

        src = src_seeds[0]
        tgt = tgt_seeds[0]
        src_node = node_map.get(src, {})
        tgt_node = node_map.get(tgt, {})

        parent: dict[str, str | None] = {src: None}
        q: deque[str] = deque([src])
        found = False
        while q:
            cur = q.popleft()
            if cur == tgt:
                found = True
                break
            for nb in adjacency.get(cur, []):
                if nb not in parent:
                    parent[nb] = cur
                    q.append(nb)

        if not found:
            return json.dumps({"error": f"no path between '{src_raw}' and '{tgt_raw}'"})

        path = []
        curr = tgt
        while curr is not None:
            n = node_map.get(curr, {})
            path.append({"id": curr, "l": n.get("label", "")[:80], "f": n.get("source_file", "")})
            curr = parent[curr]
        path.reverse()

        result = {
            "a": "path",
            "fr": src_raw,
            "fr_m": src_node.get("label", src_raw)[:80],
            "to": tgt_raw,
            "to_m": tgt_node.get("label", tgt_raw)[:80],
            "len": len(path) - 1,
            "p": path,
        }
        if is_stale:
            result["stale"] = True
            result["stale_msg"] = stale_msg
        return json.dumps(result, indent=2)

    else:
        seeds = _find_seeds(query, node_map, cwd_prefix=cwd_prefix)
        if not seeds:
            return json.dumps({"error": f"no matching nodes for '{query[:60]}'"})

        result = _bfs_subgraph(
            seeds, node_map, adjacency, degree, god_threshold,
            max_depth=max_depth, max_nodes=max_nodes,
        )
        result["a"] = "query"
        result["q"] = query[:80]
        if is_stale:
            result["stale"] = True
            result["stale_msg"] = stale_msg
        return json.dumps(result, indent=2)


# =============================================================================
# Schema
# =============================================================================

GRAPHIFY_QUERY_SCHEMA = {
    "name": "graphify_query",
    "description": (
        "Query the local Graphify knowledge graph (AST-based code structure map). "
        "Returns a compact subgraph of matching nodes and their relationships. "
        "Use for architectural questions: 'How does X work?', 'What calls Y?', "
        "'Trace the auth flow'. The graph requires no API calls.\n\n"
        "Actions: query (BFS traversal), explain (single node + neighbors), "
        "path (shortest dependency path between two nodes, use '|' separator), "
        "build (run 'graphify update .' to create/rebuild the graph).\n\n"
        "The result includes a 'stale' warning if the graph is from an older commit."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Architectural question or symbol name. For path: 'AIAgent|delegate_task'.",
            },
            "action": {
                "type": "string",
                "enum": ["query", "explain", "path", "build"],
                "description": "query: BFS traversal. explain: single node details. path: dependency path. build: run 'graphify update .' to create/rebuild the graph (AST-only, no API cost).",
            },
            "max_depth": {
                "type": "integer",
                "description": "BFS traversal depth (1-3, default 2). Higher = more context but more tokens.",
                "default": 2,
            },
            "max_nodes": {
                "type": "integer",
                "description": "Cap on returned nodes (10-60, default 20).",
                "default": 20,
            },
        },
        "required": ["query"],
    },
}


# =============================================================================
# Registry
# =============================================================================

from tools.registry import registry, tool_error  # noqa: E402

registry.register(
    name="graphify_query",
    toolset="graphify",
    schema=GRAPHIFY_QUERY_SCHEMA,
    handler=lambda args, **kw: graphify_query(
        query=args.get("query", ""),
        action=args.get("action", "query"),
        max_depth=args.get("max_depth", 2),
        max_nodes=args.get("max_nodes", 20),
        task_id=kw.get("task_id"),
    ),
    check_fn=check_graphify_requirements,
)
