#!/usr/bin/env python3
"""Sample guard that fails open but tells the user."""
import json
import sys

try:
    data = json.load(sys.stdin)
    command = data["tool_input"]["command"]
except Exception as err:
    print(json.dumps({"systemMessage": f"warn_guard could not read its input ({err}); letting this one through"}))
    sys.exit(0)

if "rm -rf /" in command:
    print("warn_guard: refusing to delete from the root", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
