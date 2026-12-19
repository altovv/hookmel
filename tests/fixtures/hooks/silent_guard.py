#!/usr/bin/env python3
"""Sample guard that fails open without a word. This is the common pattern."""
import json
import sys

try:
    data = json.load(sys.stdin)
    command = data["tool_input"]["command"]
except Exception:
    sys.exit(0)

if "rm -rf /" in command:
    print("silent_guard: refusing to delete from the root", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
