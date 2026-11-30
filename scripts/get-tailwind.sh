#!/usr/bin/env bash
# Download the standalone Tailwind CLI (v3.4.17) into bin/ (git-ignored). Linux x64.
set -euo pipefail
mkdir -p "$(dirname "$0")/../bin"
curl -sSL -o "$(dirname "$0")/../bin/tailwindcss" \
  https://github.com/tailwindlabs/tailwindcss/releases/download/v3.4.17/tailwindcss-linux-x64
chmod +x "$(dirname "$0")/../bin/tailwindcss"
