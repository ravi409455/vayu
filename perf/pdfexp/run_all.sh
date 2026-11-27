#!/bin/bash
# The whole PDF measurement, start to end, in a quiet Mac: refuses to measure while the Mac is busy.
OUT=${1:-/tmp/pdfexp-results.jsonl}; : > "$OUT"
W=vayu-pdf-worker-1
quiet() {   # wait until the 1-minute load is under 4; say so if it has to wait
  local n=0
  while :; do
    l=$(sysctl -n vm.loadavg | awk '{print $2}')
    awk -v l="$l" 'BEGIN{exit !(l < 4)}' && return 0
    n=$((n+1)); echo "{\"busy\": \"load $l before $1\"}" >> "$OUT"; sleep 20
    [ $n -gt 30 ] && { echo "{\"gave_up\": \"$1\"}" >> "$OUT"; return 1; }
  done
}
docker cp "$(dirname "$0")/." $W:/tmp/exp/ >/dev/null
docker exec $W sh -c 'rm -f /tmp/pdfexp/report.html.orig /tmp/pdfexp/out-*.pdf /tmp/pdfexp/e2e-*.pdf; rm -rf /tmp/pdfcache'
docker exec -w /app -e PYTHONPATH=/app $W python /tmp/exp/fixture.py 2>&1 | grep -v r2.call | tail -1 | sed 's/^/{"fixture": /; s/$/}/' >> "$OUT"
for v in baseline full_fonts photo_table photo_table_fonts table_fonts_fetch all_bytes all_bytes_subset all_bytes_nogc classes_nogc rows_bytes_nogc all_bytes_cap; do
  quiet $v || exit 1
  r=$(docker exec -w /app $W python /tmp/exp/bench.py $v 6 2>&1 | tail -1)
  [ $v = baseline ] && docker exec $W cp /tmp/pdfexp/out-baseline.pdf /tmp/pdfexp/base.pdf
  same=$(docker exec $W python /tmp/exp/compare.py /tmp/pdfexp/base.pdf /tmp/pdfexp/out-$v.pdf /tmp/pdfexp/d-$v 2>&1 | tail -1 | cut -c1-60)
  echo "${r%\}}, \"same\": \"$same\"}" >> "$OUT"
done
quiet ratio && docker exec -w /app $W python /tmp/exp/ratio.py 6 full_fonts photo_table_fonts all_bytes all_bytes_nogc classes_nogc 2>&1 | tail -6 | sed 's/^{/{"ratio": true, /' >> "$OUT"
for m in today fast fast_cache today fast fast_cache; do
  quiet e2e-$m || exit 1
  docker exec -w /app -e PYTHONPATH=/app $W python /tmp/exp/e2e.py $m 5 2>&1 | grep -v r2.call | tail -1 >> "$OUT"
done
for m in fast fast_cache; do
  echo "{\"e2e_same\": \"$m\", \"same\": \"$(docker exec $W python /tmp/exp/compare.py /tmp/pdfexp/e2e-today.pdf /tmp/pdfexp/e2e-$m.pdf 2>&1 | tail -1 | cut -c1-60)\"}" >> "$OUT"
done
docker cp $W:/tmp/pdfexp/report.html "$PX/pdfexp/report.html" 2>/dev/null
for c in px-python-3-14-slim:python px-pypy-3-11-slim:pypy3; do
  for v in baseline all_bytes_nogc; do
    quiet ${c%%:*}-$v || exit 1
    docker exec ${c%%:*} ${c##*:} /tmp/exp/bench.py $v 8 2>&1 | tail -1 | sed "s/^{/{\"runtime\": \"${c##*:}\", /" >> "$OUT"
  done
done
echo '{"done": true}' >> "$OUT"
