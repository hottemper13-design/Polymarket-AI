#!/bin/bash
# Opens the packaged Mac app for real, checks that both bots come up, then quits it.
APP="${1:-dist/Poly AI.app}"
D="$HOME/Library/Application Support/Poly AI"
OUT=$(mktemp)
fail=0
python3 - <<'PY'
import socket, time
for name, f in (("getaddrinfo(own name)", lambda: socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)),
                ("getfqdn(0.0.0.0)", lambda: socket.getfqdn("0.0.0.0"))):
    t = time.time()
    try: f()
    except OSError as e: print(e)
    print(f"{name}: {time.time() - t:.1f}s", flush=True)
PY
open --stdout "$OUT" --stderr "$OUT" "$APP"
for i in $(seq 90); do
  curl -fs http://127.0.0.1:8791/api/debug && { echo " <- 5M up after ${i}s"; break; }
  [ "$i" = 45 ] && { echo "5M not up within 45s"; fail=1; }
  sleep 1
done
sleep 10
echo "--- processes";    pgrep -fl "Poly AI.app" || { echo "app is not running"; fail=1; }
echo "--- 15M";          curl -s -o /dev/null -w "phone page HTTP %{http_code}\n" http://127.0.0.1:8792/ || fail=1
echo "--- 5M";           curl -fs http://127.0.0.1:8791/api/debug || fail=1
echo; echo "--- app output"; tail -40 "$OUT"
K=$(sed -n 's/.*"PHONE_TOKEN": "\(.*\)".*/\1/p' "$D/15M Poly AI/settings.json")
echo "--- 15M state";    curl -s "http://127.0.0.1:8792/api/state?k=$K" | python3 -c '
import json, sys
s = json.load(sys.stdin)
print({k: s.get(k) for k in ("now", "version", "verdict", "spot", "strike", "m5")})
for e in s.get("events") or []: print(e["t"], e["x"])'
echo "--- files";        ls -lR "$D"
echo "--- app errors";   cat "$D/15M Poly AI/app_errors.log" 2>/dev/null
echo "--- 5M log";       tail -30 "$D/5M Poly AI/bot_output_5m.log" 2>/dev/null
if [ $fail = 1 ]; then
  python3 -m pip -q install py-spy
  sudo "$(python3 -c 'import sysconfig; print(sysconfig.get_path("scripts"))')/py-spy" dump --pid "$(pgrep -f "Poly AI.app" | head -1)"
  for f in "$HOME"/Library/Logs/DiagnosticReports/Poly*; do [ -f "$f" ] && head -c 6000 "$f"; done
fi
osascript -e 'tell application id "com.hottemper13.polyai" to quit' & Q=$!
for i in $(seq 25); do pgrep -f "Poly AI.app" >/dev/null || break; sleep 1; done
kill $Q 2>/dev/null
if pgrep -fl "Poly AI.app"; then echo "still running after quit"; pkill -9 -f "Poly AI.app"; fail=1; else echo "quit cleanly after ${i}s"; fi
exit $fail
