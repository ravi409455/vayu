"""The same report page drawn by Chromium (the browser engine), for speed and look.
    python chromium_test.py [runs]   -> /tmp/pdfexp/out-chromium.pdf"""
import json, statistics, subprocess, sys, time
from playwright.sync_api import sync_playwright
runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
def mem():      # all Chromium processes together, MB
    out = subprocess.run("ps -eo rss,comm | grep -i -E 'chrom|headless' | awk '{s+=$1} END {print s/1024}'", shell=True, capture_output=True, text=True).stdout
    return float(out or 0)
t, peak = [], 0.0
with sync_playwright() as p:
    b = p.chromium.launch()
    for i in range(runs):
        page = b.new_page()
        a = time.monotonic()
        page.goto("file:///tmp/pdfexp/report.html", wait_until="load")
        pdf = page.pdf(prefer_css_page_size=True, print_background=True)
        t.append(round(time.monotonic() - a, 2)); peak = max(peak, mem()); page.close()
    b.close()
open("/tmp/pdfexp/out-chromium.pdf", "wb").write(pdf)
print(json.dumps({"engine": "chromium", "median_s": statistics.median(t[1:] or t), "all": t, "peak_mb": round(peak), "pdf_mb": round(len(pdf) / 1e6, 1)}))
