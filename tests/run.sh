#!/bin/bash
# Every free test, side by side. Needs git, Python 3 and Node.js; no network, no model.
cd "$(dirname "$0")/.." || exit 1
export PYTHONDONTWRITEBYTECODE=1
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
pids=()
node --test tests/*.test.mjs > "$out/workflow" 2>&1 & pids+=($!)
for c in $(grep -oE '^class [A-Z][A-Za-z]+\(Base\)' tests/test_prgo.py | sed -E 's/class ([A-Za-z]+).*/\1/'); do
  (cd tests && python3 -m unittest "test_prgo.$c") > "$out/$c" 2>&1 & pids+=($!)
done
bad=0
for p in "${pids[@]}"; do wait "$p" || bad=1; done
grep -hE '^(Ran|# pass|# fail|FAILED)' "$out"/*
[ $bad = 0 ] && echo "all pass" || { cat "$out"/*; echo "some tests fail"; }
exit $bad
