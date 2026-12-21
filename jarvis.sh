#!/usr/bin/env bash
# Launch JARVIS. Pass --text to type instead of talk.
# If JARVIS ever crashes it is restarted automatically (quitting normally or Ctrl+C stops it).
cd "$(dirname "$0")"
pgrep -x ollama >/dev/null || brew services start ollama >/dev/null

restarts=0
while true; do
  .venv/bin/python -m jarvis.main "$@"
  code=$?
  # 0 = quit normally, 130 = Ctrl+C, 143 = stopped
  if [ $code -eq 0 ] || [ $code -eq 130 ] || [ $code -eq 143 ] || [[ " $* " == *" --text "* ]]; then
    exit $code
  fi
  restarts=$((restarts + 1))
  echo "JARVIS stopped unexpectedly (code $code) — restarting ($restarts)..." | tee -a ~/.jarvis/logs/jarvis.log
  if [ $restarts -ge 10 ]; then
    echo "Too many crashes, giving up. See ~/.jarvis/logs/jarvis.log"
    exit $code
  fi
  export JARVIS_RESTARTED=1
  sleep 2
done
