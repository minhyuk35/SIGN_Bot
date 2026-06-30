#!/bin/bash
set -e

while true; do
    echo "[bot] Starting..."
    python main.py || true
    echo "[bot] Exited or crashed. Restarting in 5s..."
    sleep 5
done
