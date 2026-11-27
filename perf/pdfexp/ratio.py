"""Variants run back to back in one process, round after round: the ratio to the baseline holds
even when the Mac is busy. python ratio.py <rounds> <variant> [variant...]"""
import gc, json, os, statistics, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import variants
rounds = int(sys.argv[1]); names = ["baseline"] + sys.argv[2:]
html = open("/tmp/pdfexp/report.html").read()
for n in names:                       # warm up (imports, fonts, the one-time preparation)
    getattr(variants, n)(html)
t = {n: [] for n in names}
for r in range(rounds):
    for n in names:
        gc.collect(); a = time.process_time(); getattr(variants, n)(html); t[n].append(time.process_time() - a)
for n in names:
    ratios = [b / x for b, x in zip(t["baseline"], t[n])]
    print(json.dumps({"variant": n, "times_faster": round(statistics.median(ratios), 2),
                      "range": [round(min(ratios), 2), round(max(ratios), 2)], "cpu_s_median": round(statistics.median(t[n]), 2)}))
