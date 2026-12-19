#!/usr/bin/env python3
"""Sample guard that fails closed: if it cannot read its input, it blocks."""
import json
import sys

try:
    data = json.load(sys.stdin)
    command = data["tool_input"]["command"]
except Exception as err:
    print(f"closed_guard: cannot read hook input ({err}); blocking", file=sys.stderr)
    sys.exit(2)

if "rm -rf /" in command:
    print("closed_guard: refusing to delete from the root", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
