#!/usr/bin/env bash
# Optional: set up Ollama (the local AI OneNAS uses) on a Mac or Linux computer, and let the NAS
# reach it. Run it on the computer that will do the AI work (the more memory, the better):
#
#   bash setup-ollama.sh                 # the recommended models
#   MODEL=<model> bash setup-ollama.sh   # pick a smaller vision-capable model from ollama.com/library
#                                          if this computer has less than ~32 GB of memory
#
# A NAS with 8 GB of memory or more can run a small model itself instead: Add-ons > AI > Run it on this NAS.
set -euo pipefail

MODEL="${MODEL:-gemma4:26b}"           # filing + reading scans (needs a vision-capable model)
EMBED="${EMBED:-nomic-embed-text}"     # smart search
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
OS=$(uname -s)

say "Checking Ollama"
if ! command -v ollama >/dev/null 2>&1; then
  if [ "$OS" = "Linux" ]; then
    echo "Installing Ollama (official script from ollama.com)..."
    curl -fsSL https://ollama.com/install.sh | sh
  else
    echo "Install Ollama from https://ollama.com (download the Mac app), open it once, then run this again."
    exit 1
  fi
fi

say "Making Ollama reachable from your network (the NAS needs this)"
if [ "$OS" = "Darwin" ]; then
  launchctl setenv OLLAMA_HOST 0.0.0.0
  osascript -e 'quit app "Ollama"' 2>/dev/null || true
  sleep 3; open -a Ollama; sleep 5
else
  sudo mkdir -p /etc/systemd/system/ollama.service.d
  printf '[Service]\nEnvironment="OLLAMA_HOST=0.0.0.0"\n' | sudo tee /etc/systemd/system/ollama.service.d/onenas.conf >/dev/null
  sudo systemctl daemon-reload && sudo systemctl restart ollama
  sleep 3
fi
for _ in $(seq 1 20); do curl -s --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null && break; sleep 1; done
curl -s --max-time 3 http://127.0.0.1:11434/api/tags >/dev/null || { echo "Ollama didn't start."; exit 1; }
echo "Note: Ollama has no password. Only do this on a network you trust (home LAN, or a VPN like Tailscale)."

say "Downloading models: $MODEL and $EMBED (the first can be 10+ GB)"
ollama pull "$MODEL"
ollama pull "$EMBED"

IP=""
if command -v tailscale >/dev/null 2>&1; then IP=$(tailscale ip -4 2>/dev/null | head -1 || true); fi
if [ -z "$IP" ]; then
  if [ "$OS" = "Darwin" ]; then IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)
  else IP=$(hostname -I 2>/dev/null | awk '{print $1}'); fi
fi

say "Done"
echo "In OneNAS (Add-ons > AI), use this address:  http://${IP:-this-computer-ip}:11434"
echo "Keep this computer awake during the first big indexing run (it can take hours on a large NAS)."
