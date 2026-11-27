"""Time and memory of one way of turning /tmp/pdfexp/report.html into a PDF (fresh process each).
    python bench.py <variant> [runs]   -> JSON line; PDF saved as /tmp/pdfexp/out-<variant>.pdf"""
import cProfile, gc, io, json, os, pstats, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import variants

name = sys.argv[1]; runs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
html = open("/tmp/pdfexp/report.html").read()

def rss():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
peak = [0.0]
def sample():
    while True:
        peak[0] = max(peak[0], rss()); time.sleep(0.02)
threading.Thread(target=sample, daemon=True).start()
fn = getattr(variants, name)
times, cpu = [], []
for i in range(runs):
    t = time.monotonic(); c = time.process_time(); pdf = fn(html)
    times.append(round(time.monotonic() - t, 2)); cpu.append(round(time.process_time() - c, 2)); gc.collect()
open(f"/tmp/pdfexp/out-{name}.pdf", "wb").write(pdf)
if os.environ.get("PROFILE"):
    pr = cProfile.Profile(); pr.enable(); fn(html); pr.disable()
    s = io.StringIO(); pstats.Stats(pr, stream=s).sort_stats(os.environ.get("SORT","cumulative")).print_stats(45); print(s.getvalue())
import statistics
warm = times[1:] or times
print(json.dumps({"variant": name, "first_s": times[0], "median_s": round(statistics.median(warm), 2), "best_s": min(times), "all": times,
                  "cpu_median_s": round(statistics.median(cpu[1:] or cpu), 2),
                  "peak_mb": round(peak[0]), "pdf_mb": round(len(pdf) / 1e6, 1)}))
