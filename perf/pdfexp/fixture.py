"""Build the fixed test report: the real PDI report of a finished local load-test booking, topped
up to 150 photos (new photo records with their own print copies), saved as HTML + today's PDF.
Runs inside the PDF worker container; writes /tmp/pdfexp/report.html (the exact text WeasyPrint gets)."""
import os, time, uuid, json
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vayu.settings.prod")
django.setup()
from django.conf import settings as _s
if getattr(_s, "SERVER_KIND", "") not in ("test", "local"):      # never on staging or production
    raise SystemExit("pdfexp: only on a local or test server (it changes a load-test booking's files)")
from apps.bookings.models import Booking
from apps.forms.models import Field
from apps.media import storage
from apps.media.models import MediaAsset
from apps.reports import context, definition, render, shared, tasks
from apps.reports.models import Report

WANT = 150
b = Booking.objects.get(booking_id=os.environ.get("BOOKING", "LT-T6B86E78F60"))
assert b.booking_id.startswith("LT-"), "a load-test booking only"
insp, tv = tasks._finds(b)
ans = insp.answers["inspection"]
fields = {f.key: f for f in Field.objects.filter(version=insp.form_version, type="photo")}
photo_keys = [k for k, v in ans.items() if k in fields and isinstance(v, list) and v]
have = sum(len(ans[k]) for k in photo_keys)
src_ids = [i for k in photo_keys for i in ans[k]]
n = 0
while have < WANT:
    grown = False
    for k in photo_keys:
        if have >= WANT:
            break
        if len(ans[k]) < (fields[k].config or {}).get("max_count", 1):
            a = MediaAsset.objects.get(pk=src_ids[n % len(src_ids)])
            old = a.pk
            new = uuid.uuid4()
            for edge in (1000, 600):                       # its own print copies, bytes made unique
                try:
                    data = storage.read(f"print/{old}-{edge}.jpg")
                except Exception:
                    render._print_uri(a, edge)
                    data = storage.read(f"print/{old}-{edge}.jpg")
                storage.put(f"print/{new}-{edge}.jpg", data + os.urandom(8), "image/jpeg")
            a.pk, a.client_uuid = new, uuid.uuid4()
            a.field_key = k
            a.save(force_insert=True)
            ans[k] = ans[k] + [str(new)]
            have += 1; n += 1; grown = True
    if not grown:
        break
insp.save(update_fields=["answers"])
print("photos in the inspection:", have, "added:", n)
token = Report.objects.filter(booking=b).values_list("token", flat=True).first() or "bench"
d = shared.resolve(tv.definition)
t = time.monotonic()
s = context.Source(b, insp, revision=1, token=token)
pages = context.build(s, d); values = s.values()
t1 = time.monotonic()
html_text = render.render_html(pages, d, values, edge=render.PRINT_EDGE)
t2 = time.monotonic()
os.makedirs("/tmp/pdfexp", exist_ok=True)
open("/tmp/pdfexp/report.html", "w").write(html_text)
json.dump({"data_s": round(t1 - t, 2), "html_and_photo_fetch_s": round(t2 - t1, 2),
           "html_mb": round(len(html_text) / 1e6, 1), "imgs": html_text.count("data:image/jpeg")},
          open("/tmp/pdfexp/fixture.json", "w"))
print(open("/tmp/pdfexp/fixture.json").read())
