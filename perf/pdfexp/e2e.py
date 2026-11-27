"""The whole job as the worker does it (read the booking, fetch 150 photos, draw, PDF bytes):
today's code vs the fast way, monkeypatched here only (no change to the real code).
    python e2e.py today|fast|fast_cache [runs]"""
import gc, json, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vayu.settings.prod")
django.setup()
from django.conf import settings as _s
if getattr(_s, "SERVER_KIND", "") not in ("test", "local"):      # never on staging or production
    raise SystemExit("pdfexp: only on a local or test server (it changes a load-test booking's files)")
from apps.bookings.models import Booking
from apps.media import storage
from apps.media.models import MediaAsset
from apps.reports import context, definition, render, shared, tasks
from apps.reports.models import Report
import variants

mode = sys.argv[1]; runs = int(sys.argv[2]) if len(sys.argv) > 2 else 4
b = Booking.objects.get(booking_id="LT-T6B86E78F60")
assert b.booking_id.startswith("LT-")
insp, tv = tasks._finds(b)
token = Report.objects.filter(booking=b).values_list("token", flat=True).first() or "bench"

if not os.path.exists("/tmp/pdfexp/prints-unique"):       # one time: no two print copies alike
    for i, a in enumerate(MediaAsset.objects.filter(booking=b, kind="photo")):
        for edge in (1000, 600):
            k = f"print/{a.pk}-{edge}.jpg"
            try:
                storage.put(k, storage.read(k) + i.to_bytes(4, "big") + os.urandom(4), "image/jpeg")
            except Exception:
                pass
    open("/tmp/pdfexp/prints-unique", "w").write("1")

def rss():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
peak = [0.0]
def sample():
    while True:
        peak[0] = max(peak[0], rss()); time.sleep(0.02)
threading.Thread(target=sample, daemon=True).start()

STORE = []
MEMO = {}
def fast():
    STORE.clear(); MEMO.clear()
    if mode != "today": SEEN.clear()
    d = shared.resolve(tv.definition)
    src = context.Source(b, insp, revision=1, token=token)
    pages = context.build(src, d); values = src.values()
    T.append(("data", time.monotonic(), time.process_time()))
    html = render.render_html(pages, d, values, edge=render.PRINT_EDGE)
    variants.IMGCLS[0] = True
    html = variants.classes_html(html)
    T.append(("fetch+html", time.monotonic(), time.process_time()))
    gc.disable()
    try:
        return variants._wp_store(html, STORE, full_fonts=True)
    finally:
        gc.enable(); gc.collect()

if mode != "today":
    SEEN = {}
    def keep(data):                                   # photos as bytes, named photo:N (a photo
        if data not in SEEN:
            STORE.append(data); SEEN[data] = len(STORE) - 1   # shown twice is kept once)
        return f"photo:{SEEN[data]}"
    render._jpeg_uri = keep
    import base64
    def fonts():
        out = []
        for family, weights in render.FONT_FILES.items():
            for w in weights:
                out.append(f'@font-face {{ font-family: "{family}"; font-weight: {w}; src: url('
                           f'{keep((render.FONTS_DIR / f"{family.replace(" ", "")}-{w}.ttf").read_bytes())}) format("truetype") }}')
        return "\n".join(out)
    render.font_faces = fonts
if mode == "fast":                                    # a photo shown twice is fetched once
    real0 = storage.read
    def read1(key, c=None):
        if key not in MEMO:
            MEMO[key] = real0(key, c)
        return MEMO[key]
    storage.read = read1
if mode == "fast_cache":                              # print copies kept on the worker's disk
    real = storage.read
    def read(key, c=None):
        if not key.startswith("print/"):
            return real(key, c)
        p = "/tmp/pdfcache/" + key.replace("/", "_")
        try:
            return open(p, "rb").read()
        except OSError:
            data = real(key, c); os.makedirs("/tmp/pdfcache", exist_ok=True); open(p, "wb").write(data); return data
    storage.read = read

def today():
    d = shared.resolve(tv.definition)
    src = context.Source(b, insp, revision=1, token=token)
    pages = context.build(src, d); values = src.values()
    T.append(("data", time.monotonic(), time.process_time()))
    html = render.render_html(pages, d, values, edge=render.PRINT_EDGE)
    T.append(("fetch+html", time.monotonic(), time.process_time()))
    return render.render_pdf(html)

T = []
rows = []
for i in range(runs):
    T.clear(); T.append(("start", time.monotonic(), time.process_time()))
    pdf = today() if mode == "today" else fast()
    T.append(("draw", time.monotonic(), time.process_time())); gc.collect()
    rows.append({n: (round(w - T[k][1], 2), round(c - T[k][2], 2)) for k, (n, w, c) in enumerate(T[1:])}
                | {"total": (round(T[-1][1] - T[0][1], 2), round(T[-1][2] - T[0][2], 2))})
open(f"/tmp/pdfexp/e2e-{mode}.pdf", "wb").write(pdf)
best = sorted(rows[1:] or rows, key=lambda r: r["total"][0])[len(rows[1:] or rows) // 2]      # the median run, by wall seconds
print(json.dumps({"mode": mode, "wall_cpu_median": best, "first": rows[0]["total"],
                  "peak_mb": round(peak[0]), "pdf_mb": round(len(pdf) / 1e6, 1)}))
