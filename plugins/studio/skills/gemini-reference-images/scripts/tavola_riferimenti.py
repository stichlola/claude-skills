"""py tavola_riferimenti.py SHEET.png OUT.png x0,y0,x1,y1 [x0,y0,x1,y1 ...] [h=700] -> crops of one part from a client sheet, enlarged and laid out on white, ready to attach in Gemini
Coordinates are pixels of the original picture. h = height of every crop. Rows wrap at 2000 px. Never overwrites."""
import sys, pathlib
from PIL import Image

opt = dict(a.split('=') for a in sys.argv[1:] if '=' in a)
a = [x for x in sys.argv[1:] if '=' not in x]
if len(a) < 3: sys.exit(__doc__)
if pathlib.Path(a[1]).exists(): sys.exit('already there: ' + a[1])
src = Image.open(a[0]).convert('RGB'); h = int(opt.get('h', 700)); gap = 24; W = 2000
x = y = 0; place = []
for box in a[2:]:
    b = tuple(int(v) for v in box.split(','))
    if len(b) != 4 or b[0] >= b[2] or b[1] >= b[3] or min(b) < 0 or b[2] > src.width or b[3] > src.height:
        sys.exit('bad box %s, the picture is %dx%d' % (box, *src.size))
    c = src.crop(b); c = c.resize((max(1, round(c.width * h / c.height)), h), Image.LANCZOS)
    if x and x + c.width > W: x, y = 0, y + h + gap
    place.append((c, x, y)); x += c.width + gap
out = Image.new('RGB', (max(p[1] + p[0].width for p in place), y + h), 'white')
for c, px, py in place: out.paste(c, (px, py))
out.save(a[1]); print('%s %dx%d, %d crops' % (a[1], *out.size, len(place)))
