# Hermes Graphify

Native Graphify knowledge-graph integration for [Hermes Agent](https://github.com/NousResearch/hermes-agent). Drops a single tool into Hermes that loads Graphify's AST-based code maps and performs in-process BFS traversal — no subprocess, no CLI wrapping, ~1,500 tokens per query.

> **Graphify** (by [Safi Shamsi](https://github.com/safishamsi/graphify)) builds deterministic knowledge graphs from Tree-sitter AST parsing. It maps classes, functions, imports, and call graphs into nodes/edges/communities. Pass 1 (code structure) is fully local and requires zero API calls.

## What you get

| Feature | Detail |
|---|---|
| `graphify_query` tool | Native Hermes tool with OpenAI function-calling schema |
| 4 actions | `query` (BFS traversal), `explain` (symbol details), `path` (dependency chain), `build` (trigger rebuild) |
| Token cost | ~1,500 tokens per query (20 nodes, 30 edges, compact JSON) |
| Auto-detection | Walks up from CWD to find `graphify-out/graph.json` — works from any subdirectory |
| Stale detection | Warns when graph was built from a different commit than HEAD |
| Community labels | Names communities by their top 3 files (no LLM needed) |
| Cached loads | Module-level cache — first load 1-3s, subsequent loads 500ms |
| Cron script | `graphify-update.sh` — auto-detects project, no hardcoded paths |

## Quick Install

```bash
# One command:
curl -fsSL https://raw.githubusercontent.com/lesterppo/hermes-graphify/main/install.sh | bash
```

Or manually:

```bash
git clone https://github.com/lesterppo/hermes-graphify.git
cd hermes-graphify
bash install.sh
```

## Setup (30 seconds per project)

```bash
# 1. Install Graphify CLI (once)
uv tool install graphifyy

# 2. Build the graph for any project
cd /path/to/your-project
graphify update .          # AST-only, zero API cost

# 3. Or from within Hermes:
#    graphify_query(query=".", action="build")
```

## Usage

### Query architecture

```
graphify_query(query="How does authentication work?")
graphify_query(query="What modules depend on the database layer?")
```

### Explain a symbol

```
graphify_query(query="UserService", action="explain")
→ node: UserService | src/services/user.py:L42 | deg=15 | neighbors: [...]
```

### Trace a dependency path

```
graphify_query(query="Router | Database", action="path")
→ path: Router → AuthMiddleware → UserService → Database (3 hops)
```

### Build/rebuild the graph

```
graphify_query(query=".", action="build")
→ ok: true | nodes: 129327 | edges: 231177
```

### Cron auto-rebuild

```bash
cp scripts/graphify-update.sh ~/.hermes/scripts/
chmod +x ~/.hermes/scripts/graphify-update.sh

hermes cron create "0 */6 * * *" \
  --name "Graphify Rebuild" \
  --script graphify-update.sh \
  --no-agent
```

The script auto-detects the project from CWD — no hardcoded paths.

## How it works

1. **Graphify** (external CLI) parses your codebase with Tree-sitter and writes `graphify-out/graph.json`
2. **Hermes auto-discovers** the tool via `tools/registry.py` (any `.py` file with `registry.register()`)
3. **`check_fn`** gates the tool — only available when `graphify-out/graph.json` exists in the CWD or a parent directory
4. **On query**: loads the graph into memory (cached), runs keyword-seeded BFS with god-node pruning, returns a compact subgraph JSON
5. **On build**: shells out to `graphify update .` (AST-only, no API cost), clears the cache

## File structure

```
hermes-graphify/
├── README.md
├── SKILL.md                    # Drop into ~/.hermes/skills/graphify/
├── install.sh                  # One-command installer
├── tools/
│   └── graphify_tool.py        # Native Hermes tool (copy to hermes-agent/tools/)
└── scripts/
    └── graphify-update.sh      # Cron script for auto-rebuild
```

## Manual install (if you prefer)

```bash
# 1. Copy tool
cp tools/graphify_tool.py ~/.hermes/hermes-agent/tools/

# 2. Add to toolsets.py — insert after "cronjob" in _HERMES_CORE_TOOLS:
#    "graphify_query",

# 3. Copy skill
mkdir -p ~/.hermes/skills/graphify
cp SKILL.md ~/.hermes/skills/graphify/

# 4. Restart Hermes
```

## Requirements

- **Hermes Agent** (git-installed at `~/.hermes/hermes-agent/`)
- **Graphify CLI** (`uv tool install graphifyy` or `pip install graphifyy`)
- **Python 3.10+**

No API keys needed for code structure queries. Pass 3 (docs/images semantic extraction) requires an LLM API key.

## Credits

- **[Graphify](https://github.com/safishamsi/graphify)** by Safi Shamsi — the knowledge-graph engine. 60K+ stars, Y Combinator S26.
- **[Chase AI](https://youtu.be/ChskqGovoHg)** — YouTube breakdown of Graphify's 3-pass architecture that inspired this integration.
- **Gemini Pro** — collaborative architecture design for the Hermes-native tool (4-round multi-turn session).
- **[Hermes Agent](https://github.com/NousResearch/hermes-agent)** by Nous Research — the agent framework.

## License

MIT — same as Hermes Agent and Graphify.
