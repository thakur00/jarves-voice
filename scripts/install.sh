#!/usr/bin/env bash
# One-shot JARVIS setup for macOS (Apple Silicon). Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Homebrew packages"
brew install python@3.12 python-tk@3.12 ollama portaudio ffmpeg brightness blueutil

echo "==> Starting Ollama and downloading the brain (gemma3:4b, ~3.3 GB)"
brew services start ollama
sleep 3
ollama pull gemma3:4b

echo "==> Python environment"
[ -d .venv ] || /opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

echo "==> Voice model (Kokoro)"
mkdir -p ~/.jarvis/models
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
[ -f ~/.jarvis/models/kokoro-v1.0.int8.onnx ] || curl -fL -o ~/.jarvis/models/kokoro-v1.0.int8.onnx "$base/kokoro-v1.0.int8.onnx"
[ -f ~/.jarvis/models/voices-v1.0.bin ] || curl -fL -o ~/.jarvis/models/voices-v1.0.bin "$base/voices-v1.0.bin"

echo "==> Pre-downloading wake word and speech models (so JARVIS works offline afterwards)"
.venv/bin/python - <<'PY'
import openwakeword
openwakeword.utils.download_models(["hey_jarvis"])
from faster_whisper import WhisperModel
for name in ("small", "base.en"):
    WhisperModel(name, device="cpu", compute_type="int8")
print("models ready")
PY

echo
echo "Done! Start JARVIS with:  ./jarvis.sh"
