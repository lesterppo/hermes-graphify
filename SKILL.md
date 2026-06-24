---
name: graphify
description: Codebase knowledge graph for architecture, control flow, and dependency questions.
version: 3.0.0
author: Hermes Graphify Integration
license: MIT
tags: [architecture, codebase, knowledge-graph, navigation, dependencies]
category: Context Gathering
---

# Graphify Skill — Hermes Agent Integration

Graphify builds a deterministic knowledge graph from AST parsing (Tree-sitter). The native `graphify_query` tool queries it in-process — structured subgraph results, ~1,500 tokens per query, no API calls. Works with any code project.

## Quick Start

```bash
# 1. Install Graphify CLI
uv tool install graphifyy

# 2. Drop this SKILL.md into your Hermes skills directory
mkdir -p ~/.hermes/skills/graphify
cp SKILL.md ~/.hermes/skills/graphify/

# 3. Build the graph for your project (AST-only, zero API cost)
cd /path/to/your-project
graphify update .
```

Or from within Hermes: `graphify_query(query=".", action="build")`

The tool auto-detects `graphify-out/graph.json` by walking up from the current directory. No per-project configuration needed.

## When to Use

- Architectural questions: "How does X call Y?", "Trace the auth flow", "What depends on this module?"
- Dependency mapping before refactoring
- Understanding module boundaries and community structure

## When NOT to Use

- Single-file changes — use `read_file` and `patch` directly
- Runtime behavior — the graph is static AST analysis
- No graph exists yet — run `graphify_query(action="build")` first

## Actions

| Action | Use | Example |
|---|---|---|
| `query` | BFS traversal from keyword-matched seeds | `graphify_query(query="How does auth work?")` |
| `explain` | Single code symbol + neighbors | `graphify_query(query="AIAgent", action="explain")` |
| `path` | Shortest dependency path | `graphify_query(query="Main | Database", action="path")` |
| `build` | Create or rebuild the graph | `graphify_query(query=".", action="build")` |

## Cron Auto-Rebuild

To keep the graph fresh automatically:

```bash
# Copy the script to Hermes scripts directory
cp scripts/graphify-update.sh ~/.hermes/scripts/
chmod +x ~/.hermes/scripts/graphify-update.sh

# Create a cron job (runs every 6 hours, no LLM tokens used)
hermes cron create "0 */6 * * *" \
  --name "Graphify Rebuild" \
  --script graphify-update.sh \
  --no-agent
```

## Pitfalls

- **First build takes 1-5 minutes** depending on project size
- **Graph is AST-only by default** — Pass 3 (docs/images) requires `graphify extract . --backend <name>` with an API key
- **Tool walks up from CWD** to find `graphify-out/` — works from any subdirectory
- **Stale graph warnings** appear when the graph was built from a different commit than HEAD

## Credits

- **Graphify** by [Safi Shamsi](https://github.com/safishamsi/graphify) — the knowledge graph engine. 60K+ GitHub stars, YC S26.
- **Chase AI** — [YouTube breakdown](https://youtu.be/ChskqGovoHg) that explained Graphify's architecture and inspired this integration.
- **Gemini Pro** — collaborative architecture design for the Hermes-native tool.
- **Hermes Agent** by [Nous Research](https://github.com/NousResearch/hermes-agent) — the agent framework this integrates with.
