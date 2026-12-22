#!/usr/bin/env bash
# Wait until screen.py finds a passer or a stop condition, printing progress.
cd /tmp/free-home-line/scripts || exit 1
for i in $(seq 1 240); do
  out=$(python3 - <<'PY'
import json, os
from collections import Counter
try:
    r = json.load(open('screen-results.json'))
except Exception:
    r = []
c = Counter(x.get('verdict') for x in r)
passers = [x for x in r if x.get('round2_pass')]
print(json.dumps({"n": len(r), "verdicts": dict(c), "passers": len(passers),
                  "last": (r[-1].get('verdict') if r else None),
                  "last_ip": (r[-1].get('exit_ip') if r else None),
                  "last_isp": ((r[-1].get('ip_api') or {}).get('isp') if r else None)}))
PY
)
  echo "JCODE_PROGRESS $out"
  passers=$(python3 -c "import json,sys;print(json.loads(sys.argv[1])['passers'])" "$out")
  alive=$(pgrep -f 'screen[.]py screen' | wc -l)
  if [ "$passers" -ge 1 ]; then echo "PASSER_FOUND"; break; fi
  if [ "$alive" -eq 0 ]; then echo "SCREENER_EXITED"; break; fi
  sleep 20
done
