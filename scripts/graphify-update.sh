#!/bin/bash
# Graphify auto-rebuild — project-agnostic, AST-only, no LLM cost.
# Finds the nearest git repo with graphify-out/ starting from CWD
# and runs 'graphify update .' if the graph is stale.
#
# Usage:
#   graphify-update.sh              # auto-detect from CWD
#   graphify-update.sh /path/to/repo # explicit project
#
# Install as a Hermes cron job (no_agent=true) for automatic graph refresh:
#   hermes cron create "0 */6 * * *" --script graphify-update.sh --no-agent

set -euo pipefail

find_repo() {
    local dir="${1:-${TERMINAL_CWD:-$(pwd)}}"
    dir="$(realpath "$dir")"
    while [ "$dir" != "/" ]; do
        if [ -d "$dir/graphify-out" ] && [ -d "$dir/.git" ]; then
            echo "$dir"
            return 0
        fi
        dir="$(dirname "$dir")"
    done
    return 1
}

REPO_DIR="${1:-}"
if [ -z "$REPO_DIR" ]; then
    REPO_DIR="$(find_repo)" || {
        echo "No project with graphify-out/ and .git found"
        exit 1
    }
fi

cd "$REPO_DIR"

GRAPH_COMMIT=$(grep -oP 'Built from commit: \x60\K[a-f0-9]+' graphify-out/GRAPH_REPORT.md 2>/dev/null || echo "")
HEAD_COMMIT=$(git rev-parse --short HEAD 2>/dev/null || echo "")

if [ "$GRAPH_COMMIT" = "$HEAD_COMMIT" ] && [ -f graphify-out/graph.json ]; then
    echo "[$(basename "$REPO_DIR")] Graph up to date (commit $HEAD_COMMIT)"
    exit 0
fi

echo "[$(basename "$REPO_DIR")] Updating knowledge graph..."
graphify update . 2>&1

if [ -f graphify-out/graph.json ]; then
    NODES=$(python3 -c "import json; g=json.load(open('graphify-out/graph.json')); print(len(g.get('nodes',[])))" 2>/dev/null || echo "?")
    echo "[$(basename "$REPO_DIR")] Done — $NODES nodes"
else
    echo "[$(basename "$REPO_DIR")] WARNING: graph.json not created"
fi
