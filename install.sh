#!/bin/bash
# Hermes Graphify — one-command installer
#
# Installs the Graphify knowledge-graph tool into your Hermes Agent.
# Drops the tool into hermes-agent/tools/, adds it to toolsets.py,
# and copies the skill + cron script.
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/lesterppo/hermes-graphify/main/install.sh | bash
#   or: bash install.sh
#
# Prerequisites:
#   - Hermes Agent installed (hermes command on PATH)
#   - Graphify CLI installed (uv tool install graphifyy)

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
NC='\033[0m'

log()  { echo -e "${CYAN}[hermes-graphify]${NC} $*"; }
ok()   { echo -e "${GREEN}  OK${NC} $*"; }
err()  { echo -e "${RED}  ERROR${NC} $*"; exit 1; }

# ── Find Hermes Agent source ──────────────────────────────────────────
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
HERMES_AGENT="$HERMES_HOME/hermes-agent"

if [ ! -d "$HERMES_AGENT" ]; then
    err "Hermes Agent source not found at $HERMES_AGENT"
fi

TOOLS_DIR="$HERMES_AGENT/tools"
TOOLSETS_FILE="$HERMES_AGENT/toolsets.py"
SKILLS_DIR="$HERMES_HOME/skills/graphify"
SCRIPTS_DIR="$HERMES_HOME/scripts"

# ── Determine source directory (repo or extracted archive) ────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── 1. Copy the tool ──────────────────────────────────────────────────
log "Installing graphify_tool.py → $TOOLS_DIR/"
cp "$SCRIPT_DIR/tools/graphify_tool.py" "$TOOLS_DIR/"
ok "graphify_tool.py"

# ── 2. Add to toolsets.py if not already present ─────────────────────
if grep -q "graphify_query" "$TOOLSETS_FILE" 2>/dev/null; then
    ok "graphify_query already in toolsets.py"
else
    log "Adding graphify_query to _HERMES_CORE_TOOLS..."
    # Insert after "cronjob" line
    if grep -q '"cronjob"' "$TOOLSETS_FILE"; then
        sed -i '/"cronjob"/a\    # Graphify knowledge graph — codebase architecture queries (auto-installed)\n    "graphify_query",' "$TOOLSETS_FILE"
        ok "Added to toolsets.py"
    else
        err "Could not find 'cronjob' entry in toolsets.py — add 'graphify_query' manually"
    fi
fi

# ── 3. Copy SKILL.md ──────────────────────────────────────────────────
log "Installing SKILL.md → $SKILLS_DIR/"
mkdir -p "$SKILLS_DIR"
cp "$SCRIPT_DIR/SKILL.md" "$SKILLS_DIR/"
ok "SKILL.md"

# ── 4. Copy cron script ──────────────────────────────────────────────
log "Installing graphify-update.sh → $SCRIPTS_DIR/"
mkdir -p "$SCRIPTS_DIR"
cp "$SCRIPT_DIR/scripts/graphify-update.sh" "$SCRIPTS_DIR/"
chmod +x "$SCRIPTS_DIR/graphify-update.sh"
ok "graphify-update.sh"

# ── 5. Verify Graphify CLI ───────────────────────────────────────────
if command -v graphify &>/dev/null; then
    ok "Graphify CLI found: $(which graphify)"
else
    log "Graphify CLI not found. Install with: uv tool install graphifyy"
fi

# ── Done ──────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}Hermes Graphify installed!${NC}"
echo ""
echo "Next steps:"
echo "  1. Restart Hermes (or /reset in an active session)"
echo "  2. Build your first graph:"
echo "     cd /path/to/your-project"
echo "     graphify update ."
echo "  3. Or from within Hermes: graphify_query(query=\".\", action=\"build\")"
echo ""
echo "Cron auto-rebuild (optional):"
echo "  hermes cron create \"0 */6 * * *\" --name \"Graphify\" --script graphify-update.sh --no-agent"
echo ""
echo "Credits: safishamsi/graphify (engine) + Chase AI (inspiration) + Gemini Pro (architecture)"
