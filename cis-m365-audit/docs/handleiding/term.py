"""Rendert terminal-weergaven (PowerShell 7 in Windows Terminal) van de echte scriptuitvoer."""
import textwrap, sys
from PIL import Image, ImageDraw, ImageFont
F = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf', 26)
FT = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 24)
C = dict(w='#CCCCCC', g='#16C60C', r='#E74856', y='#F9F1A5', c='#61D6D6', p='#F2F2F2', d='#767676')
COLS = 100
def render(path, title, lines, cols=COLS):
    rows = []
    for col, txt in lines:
        if txt == '':
            rows.append((col, '')); continue
        wrapped = textwrap.wrap(txt, cols, break_long_words=True, break_on_hyphens=False, subsequent_indent='') or ['']
        for w in wrapped: rows.append((col, w))
    cw = F.getbbox('M')[2]; lh = 36
    W = 40 + cw * cols + 40; H = 64 + 24 + lh * len(rows) + 24
    im = Image.new('RGB', (W, H), '#0C0C0C'); d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 64], fill='#202020')
    d.rounded_rectangle([12, 12, 12 + max(300, FT.getbbox(title)[2] + 80), 64], 10, fill='#0C0C0C')
    d.text((60, 24), title, font=FT, fill='#FFFFFF')
    d.text((26, 20), '>_', font=FT, fill='#61D6D6')
    for i, x in enumerate(['—', '☐', '✕']):
        d.text((W - 150 + i * 50, 18), x, font=FT, fill='#BBBBBB')
    y = 64 + 24
    for col, txt in rows:
        if not txt:
            y += lh; continue
        # PS-prompt in wit, commando in geel zoals PSReadLine
        if col == 'cmd':
            pr, _, cmd = txt.partition('> ')
            if _:
                d.text((40, y), pr + '> ', font=F, fill=C['w'])
                d.text((40 + F.getbbox(pr + '> ')[2], y), cmd, font=F, fill=C['y'])
            else:
                d.text((40, y), txt, font=F, fill=C['y'])
        else:
            d.text((40, y), txt, font=F, fill=C[col])
        y += lh
    im.save(path)
