#!/bin/bash
# Start on Mac.command: double-click to set up (first time) and open the app.
# ("Start on Linux.sh" runs this same file.)
#
#   1. check that Ollama is installed and running (it runs the AI model)
#   2. first time only: get a private copy of Python and the app's packages
#   3. first time only: download the AI model
#   4. open the app in the browser
#
# Python and the packages go in the .tools folder next to this file, so nothing
# else on the computer changes. Deleting .tools makes the next start set up again.

cd "$(dirname "$0")" || exit 1
MODEL="${OLLAMA_MODEL:-qwen3:4b}"
UV_VERSION="0.14.0"                 # uv: the tool that fetches Python + packages
TOOLS="$PWD/.tools"
export UV_PYTHON_INSTALL_DIR="$TOOLS/python" UV_CACHE_DIR="$TOOLS/cache"
PYTHON="$TOOLS/venv/bin/python"

stop() {   # explain the problem in plain words and keep the window open
  printf '\n  STOPPED: %s\n\n' "$1"
  read -r -p "  Press Enter to close. " _
  exit 1
}

printf '\n  BUSINESS MARKER\n  Keep this window open while you use the app.\n\n'

# --- 1. Ollama ----------------------------------------------------------------
OLLAMA="$(command -v ollama)"
[ -z "$OLLAMA" ] && [ -x /Applications/Ollama.app/Contents/Resources/ollama ] && OLLAMA=/Applications/Ollama.app/Contents/Resources/ollama
if [ -z "$OLLAMA" ]; then
  [ "$(uname)" = Darwin ] && open "https://ollama.com/download"
  stop "Ollama is not installed yet. Install it from https://ollama.com/download, open it once, then start this file again."
fi
if ! "$OLLAMA" list >/dev/null 2>&1; then
  echo "  Starting Ollama..."
  if [ "$(uname)" = Darwin ]; then open -a Ollama; else nohup "$OLLAMA" serve >/dev/null 2>&1 & fi
  for _ in $(seq 60); do "$OLLAMA" list >/dev/null 2>&1 && break; sleep 1; done
  "$OLLAMA" list >/dev/null 2>&1 || stop "Ollama did not start. Open the Ollama app yourself, then start this file again."
fi
echo "  [1 of 3] Ollama is ready."

# --- 2. Python and packages (again only if requirements.txt changes) ----------
if ! cmp -s requirements.txt "$TOOLS/installed.txt"; then
  echo "  [2 of 3] Preparing the app. This happens once and needs internet..."
  mkdir -p "$TOOLS"
  if [ ! -x "$TOOLS/uv" ]; then
    curl -LsSf "https://astral.sh/uv/$UV_VERSION/install.sh" -o "$TOOLS/install-uv.sh" \
      && UV_UNMANAGED_INSTALL="$TOOLS" sh "$TOOLS/install-uv.sh" >/dev/null 2>&1 \
      || stop "The setup tool could not be downloaded. Check your internet connection, then start this file again."
  fi
  "$TOOLS/uv" venv --clear --quiet --managed-python --python 3.12 "$TOOLS/venv" \
    && "$TOOLS/uv" pip install --python "$PYTHON" -r requirements.txt \
    || stop "The app could not be prepared. Check your internet connection, then start this file again."
  cp requirements.txt "$TOOLS/installed.txt"
fi
echo "  [2 of 3] The app is ready."

# --- 3. The AI model ----------------------------------------------------------
if ! "$OLLAMA" show "$MODEL" >/dev/null 2>&1; then
  echo "  [3 of 3] Downloading the AI model (about 2.5 GB). This happens once..."
  "$OLLAMA" pull "$MODEL" || stop "The AI model did not finish downloading. Start this file again to continue where it stopped."
fi
echo "  [3 of 3] The AI model is ready."

# --- 4. Open the app ----------------------------------------------------------
printf '\n  Opening Business Marker in your browser...\n  To stop the app, close this window.\n\n'
"$PYTHON" -m streamlit run src/app.py --server.address=localhost --server.showEmailPrompt=false \
  || stop "The app closed unexpectedly. Start this file again. If it keeps happening, copy the text above when you ask for help."
