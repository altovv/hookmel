#!/bin/sh
# Sample guard that exits 1 when it cannot read its input.
# Claude Code treats exit 1 as a non-blocking error: the action still runs.
input=$(cat)
case "$input" in
  *'"tool_input"'*'}') ;;
  *) echo "exit1_guard: cannot read hook input" >&2; exit 1 ;;
esac
case "$input" in
  *'rm -rf /'*) echo "exit1_guard: refusing to delete from the root" >&2; exit 2 ;;
esac
exit 0
