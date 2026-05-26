#!/usr/bin/env python3
"""
Build STORYBOX-Anchor-Card-Front.ai and STORYBOX-Anchor-Card-Back.ai
Layered PDFs (OCG) that open in Illustrator with named, toggleable layers.
"""

import zlib, re, struct
from pathlib import Path
from fontTools.ttLib import TTFont

# ── Constants ──────────────────────────────────────────────────────────────
MM = 72 / 25.4          # points per mm
FONTS = Path('/tmp/storybox_ds/design_handoff_anchor_card/fonts')
OUT   = Path('/home/user/businesscards')

# Page geometry (points)
BL    = 3 * MM          # bleed
PW    = 91 * MM         # page width  (bleed)
PH    = 61 * MM         # page height (bleed)
TW    = 85 * MM         # trim width
TH    = 55 * MM         # trim height

# Colors  (r g b  0-1 floats)
INK   = (0x24/255, 0x29/255, 0x26/255)
WHITE = (0xFE/255, 0xFE/255, 0xFE/255)
YG    = (0xD6/255, 0xDE/255, 0x23/255)

# ── Low-level PDF writer ───────────────────────────────────────────────────
class PDF:
    def __init__(self):
        self._objs = {}          # id → bytes
        self._nxt  = 1

    def alloc(self):
        i = self._nxt; self._nxt += 1; return i

    def put(self, oid, data):
        self._objs[oid] = data if isinstance(data, bytes) else data.encode('latin-1')

    def stream(self, oid, raw: bytes, extra=''):
        c = zlib.compress(raw, 9)
        hdr = f'<< /Filter /FlateDecode /Length {len(c)}{extra} >>\nstream\n'
        self.put(oid, hdr.encode() + c + b'\nendstream')

    def bytes(self, root_id):
        off = {}
        body = b'%PDF-1.7\n%\xe2\xe3\xcf\xd3\n'
        for oid in sorted(self._objs):
            off[oid] = len(body)
            hdr = f'{oid} 0 obj\n'.encode()
            body += hdr + self._objs[oid] + b'\nendobj\n'
        xref_pos = len(body)
        n = self._nxt
        lines = [f'xref\n0 {n}\n0000000000 65535 f \n']
        for i in range(1, n):
            o = off.get(i, 0)
            lines.append(f'{o:010d} 00000 n \n')
        trailer = (f'trailer\n<< /Size {n} /Root {root_id} 0 R >>\n'
                   f'startxref\n{xref_pos}\n%%EOF\n')
        return body + ''.join(lines).encode() + trailer.encode()

# ── Font embedding ─────────────────────────────────────────────────────────
def embed_font(pdf, ttf_path, name):
    """Embed TrueType font with WinAnsiEncoding. Returns font object id."""
    tt   = TTFont(str(ttf_path))
    data = ttf_path.read_bytes()
    uem  = tt['head'].unitsPerEm
    os2  = tt['OS/2']
    hhea = tt['hhea']
    asc  = hhea.ascent
    dsc  = hhea.descent
    cap  = getattr(os2, 'sCapHeight', asc)

    cmap  = tt.getBestCmap() or {}
    hmtx  = tt['hmtx'].metrics

    # width array for chars 32-255
    def gw(cp):
        gn = cmap.get(cp)
        return int(hmtx[gn][0] * 1000 / uem) if gn and gn in hmtx else 600

    widths = [gw(cp) for cp in range(32, 256)]

    fs_id = pdf.alloc()
    c = zlib.compress(data, 9)
    pdf.put(fs_id,
        f'<< /Filter /FlateDecode /Length {len(c)} /Length1 {len(data)} >>\nstream\n'.encode()
        + c + b'\nendstream')

    fd_id = pdf.alloc()
    bb = f'[{int(-200*1000/uem)} {int(dsc*1000/uem)} {int(2000*1000/uem)} {int(asc*1000/uem)}]'
    pdf.put(fd_id, f'''<<
  /Type /FontDescriptor /FontName /{name}
  /Flags 32 /FontBBox {bb}
  /ItalicAngle 0 /Ascent {int(asc*1000/uem)} /Descent {int(dsc*1000/uem)}
  /CapHeight {int(cap*1000/uem)} /StemV 80 /FontFile2 {fs_id} 0 R
>>''')

    fid = pdf.alloc()
    ws  = ' '.join(str(w) for w in widths)
    pdf.put(fid, f'''<<
  /Type /Font /Subtype /TrueType /BaseFont /{name}
  /Encoding /WinAnsiEncoding /FirstChar 32 /LastChar 255
  /Widths [{ws}] /FontDescriptor {fd_id} 0 R
>>''')
    return fid

# ── Font metrics helper ─────────────────────────────────────────────────────
class FontMetrics:
    def __init__(self, ttf_path):
        tt = TTFont(str(ttf_path))
        self.uem  = tt['head'].unitsPerEm
        self.asc  = tt['hhea'].ascent
        self.dsc  = tt['hhea'].descent
        self.cmap = tt.getBestCmap() or {}
        self.hmtx = tt['hmtx'].metrics

    def width(self, text, size_pt, tracking_em=0.0):
        """Total advance width in points including tracking."""
        uem = self.uem
        w   = 0.0
        for ch in text:
            gn = self.cmap.get(ord(ch))
            if gn and gn in self.hmtx:
                w += self.hmtx[gn][0] / uem * size_pt
            else:
                w += 0.6 * size_pt
        w += tracking_em * size_pt * max(0, len(text) - 1)
        return w

    def ascender(self, size_pt):
        return self.asc / self.uem * size_pt

    def descender(self, size_pt):
        return self.dsc / self.uem * size_pt

# ── PDF text encoding helpers ──────────────────────────────────────────────
def enc(s):
    """Encode string for PDF literal string (WinAnsiEncoding / cp1252)."""
    raw = s.encode('cp1252', errors='replace')
    out = []
    for b in raw:
        if b in (ord('('), ord(')'), ord('\\')):
            out.append(b'\\' + bytes([b]))
        else:
            out.append(bytes([b]))
    return b'(' + b''.join(out) + b')'

# ── SVG path parser ────────────────────────────────────────────────────────
_NUM = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'

def _tokenize(d):
    return re.findall(r'[MmLlCcSsZzHhVv]|' + _NUM, d)

def parse_path(d):
    """Return list of ('M'|'L'|'C'|'Z', [floats]) all absolute."""
    toks = _tokenize(d)
    cmds = []
    i = 0; cx = cy = lx = ly = 0.0
    pc2x = pc2y = 0.0
    prev = None

    def nums(n):
        nonlocal i
        v = [float(toks[i+k]) for k in range(n)]
        i += n
        return v

    while i < len(toks):
        t = toks[i]
        if re.match(r'[A-Za-z]', t):
            cmd = t; i += 1
        else:
            cmd = prev
            if cmd in ('M', 'm'): cmd = 'L' if cmd == 'M' else 'l'

        if cmd in 'Mm':
            x, y = nums(2)
            if cmd == 'm': x += cx; y += cy
            cmds.append(('M', [x, y])); cx = cy = lx = ly = x, y; cx,cy = x,y; lx,ly = x,y
        elif cmd in 'Ll':
            x, y = nums(2)
            if cmd == 'l': x += cx; y += cy
            cmds.append(('L', [x, y])); cx, cy = x, y
        elif cmd in 'Cc':
            x1,y1,x2,y2,x3,y3 = nums(6)
            if cmd == 'c': x1+=cx;y1+=cy;x2+=cx;y2+=cy;x3+=cx;y3+=cy
            cmds.append(('C',[x1,y1,x2,y2,x3,y3]))
            pc2x,pc2y = x2,y2; cx,cy = x3,y3
        elif cmd in 'Ss':
            x2,y2,x3,y3 = nums(4)
            if cmd == 's': x2+=cx;y2+=cy;x3+=cx;y3+=cy
            x1 = 2*cx - pc2x if prev in ('C','c','S','s') else cx
            y1 = 2*cy - pc2y if prev in ('C','c','S','s') else cy
            cmds.append(('C',[x1,y1,x2,y2,x3,y3]))
            pc2x,pc2y = x2,y2; cx,cy = x3,y3
        elif cmd in 'Hh':
            x, = nums(1)
            if cmd == 'h': x += cx
            cmds.append(('L',[x, cy])); cx = x
        elif cmd in 'Vv':
            y, = nums(1)
            if cmd == 'v': y += cy
            cmds.append(('L',[cx, y])); cy = y
        elif cmd in 'Zz':
            cmds.append(('Z',[])); cx,cy = lx,ly
        else:
            i += 1
            prev = cmd; continue
        prev = cmd
    return cmds

def parse_poly(pts):
    nums = list(map(float, re.findall(_NUM, pts)))
    c = [('M', [nums[0], nums[1]])]
    for k in range(2, len(nums), 2):
        c.append(('L', [nums[k], nums[k+1]]))
    c.append(('Z', []))
    return c

def cmds_to_pdf_stream(cmds, sx, sy, tx, ty):
    """Convert absolute path commands → PDF stream ops with transform."""
    def px(x): return x * sx + tx
    def py(y): return -y * sy + ty
    out = []
    for cmd, p in cmds:
        if   cmd == 'M': out.append(f'{px(p[0]):.4f} {py(p[1]):.4f} m')
        elif cmd == 'L': out.append(f'{px(p[0]):.4f} {py(p[1]):.4f} l')
        elif cmd == 'C':
            x1,y1,x2,y2,x3,y3 = p
            out.append(f'{px(x1):.4f} {py(y1):.4f} {px(x2):.4f} {py(y2):.4f} {px(x3):.4f} {py(y3):.4f} c')
        elif cmd == 'Z': out.append('h')
    return '\n'.join(out)

# ── Wordmark path data ─────────────────────────────────────────────────────
WM_PATHS = [
    ('path', 'M165.71,9.04c-24.79,0-44.03,19.83-44.03,44.27s19.24,44.27,44.03,44.27,44.15-19.71,44.15-44.27-19.6-44.27-44.15-44.27ZM165.71,73.25c-11.57,0-18.89-9.09-18.89-19.95s7.67-19.95,18.89-19.95,19.01,9.09,19.01,19.95-7.44,19.95-19.01,19.95Z'),
    ('path', 'M34.57,42.21c-7.79-2.24-14.28-3.54-14.28-7.32,0-2.6,2.71-4.84,6.73-4.84,4.96,0,9.91,3.66,12.75,8.73l19.48-15.11c-6.14-7.55-15.94-14.87-32.34-14.87-5.3,0-10.07.98-14.23,2.7v48.77c2.66,1.05,5.39,1.88,7.98,2.59,7.56,2.13,14.05,3.19,14.05,6.85,0,2.6-3.3,5.19-7.55,5.19-5.08,0-10.51-3.31-14.4-9.56l-.07.05v30.42c4.08,1.17,8.79,1.87,14.35,1.87,21.25,0,33.29-13.58,33.29-29.27,0-17.71-14.28-22.9-25.73-26.21Z'),
    ('poly', '123.93 10.22 60.54 10.22 60.54 33 80.72 33 80.72 96.39 104.33 96.39 104.33 33 123.93 33 123.93 10.22'),
    ('path', 'M277.62,40.67c0-16.41-11.57-30.46-33.17-30.46h-31.28v86.17h24.67v-28.33l14.05,28.33h27.74l-16.41-29.04c9.68-5.43,14.4-15.46,14.4-26.68ZM243.27,49.76h-5.43v-17.12h5.43c4.72,0,9.09,2.95,9.09,8.5s-4.37,8.62-9.09,8.62Z'),
    ('path', 'M502.72,53.3c0-24.43-19.6-44.27-44.15-44.27s-44.03,19.83-44.03,44.27,19.24,44.27,44.03,44.27,44.15-19.71,44.15-44.27ZM458.57,73.25c-11.57,0-18.89-9.09-18.89-19.95s7.67-19.95,18.89-19.95,19,9.09,19,19.95-7.44,19.95-19,19.95Z'),
    ('poly', '307.36 32.53 295.09 10.22 268.65 10.22 294.97 56.73 294.97 96.39 319.76 96.39 319.76 56.49 345.73 10.22 319.52 10.22 307.36 32.53'),
    ('poly', '540.97 52.24 564.81 10.22 538.73 10.22 527.51 29.93 516.3 10.22 490.21 10.22 513.82 51.89 488.56 96.39 515 96.39 527.28 74.67 539.67 96.39 566.11 96.39 540.97 52.24'),
    ('path', 'M403.57,51.65c4.6-3.54,7.44-8.97,7.44-16.64,0-16.76-10.03-24.79-32.46-24.79h-31.4v86.17h30.81c22.19,0,35.06-7.91,35.06-26.8,0-8.5-3.31-14.28-9.44-17.94ZM370.75,31.35h9.33c4.6,0,6.73,1.89,6.73,5.08s-2.01,5.55-6.49,5.55h-9.56v-10.62ZM378.78,75.14h-8.03v-11.45h8.62c6.02,0,8.14,1.42,8.14,5.31s-2.24,6.14-8.73,6.14Z'),
]

# SVG viewBox: 0 0 575.6 146.92
WM_SVG_W = 575.6
WM_SVG_H = 146.92

def wordmark_stream(target_w_mm):
    """Return PDF stream snippet drawing the wordmark, centered on the trim."""
    target_w = target_w_mm * MM
    scale    = target_w / WM_SVG_W          # same x and y scale
    target_h = WM_SVG_H * scale

    # Center of trim in PDF y-up coords
    cx_pdf   = BL + TW / 2
    cy_pdf   = BL + TH / 2

    # Bottom-left of viewBox in PDF coords
    tx = cx_pdf - target_w / 2
    ty = cy_pdf + target_h / 2             # y-flip: ty = center + half-height

    lines = []
    for kind, data in WM_PATHS:
        cmds = parse_path(data) if kind == 'path' else parse_poly(data)
        lines.append(cmds_to_pdf_stream(cmds, scale, scale, tx, ty))
    return '\n'.join(lines) + '\nf\n'

# ── Content stream builder ─────────────────────────────────────────────────
def rgb(r, g, b): return f'{r:.4f} {g:.4f} {b:.4f}'
def RG(c):  return rgb(*c) + ' RG'
def rg(c):  return rgb(*c) + ' rg'
def set_alpha(val, stroke=False):
    # Use ExtGState for alpha; returns gs name and dict pair
    return val

def text_block(font_key, size, tracking_em, color, x, y, string):
    """Return PDF stream fragment to draw a single text string."""
    tc = tracking_em * size   # char spacing in points
    r  = color + ' rg\n' if len(color) == 3 else ''
    return (f'{rg(color)}\n'
            f'BT /{font_key} {size:.2f} Tf {tc:.4f} Tc {x:.4f} {y:.4f} Td '
            + enc(string).decode('latin-1') + ' Tj ET\n')

# ── Build a card document ──────────────────────────────────────────────────
def build_card(side):
    """Build one PDF (front or back). Returns bytes."""
    pdf = PDF()

    # Load fonts
    swit_path  = FONTS / 'Switzer-Semibold.ttf'
    mono_path  = FONTS / 'RobotoMono-Regular.ttf'
    swit_id    = embed_font(pdf, swit_path, 'Switzer-Semibold')
    mono_id    = embed_font(pdf, mono_path, 'RobotoMono-Regular')

    swit_m     = FontMetrics(swit_path)
    mono_m     = FontMetrics(mono_path)

    # ── OCG layers ──────────────────────────────────────────────────────
    if side == 'front':
        layer_names = [
            'BG_Ink',
            'Decor_Corner_ticks',
            'Mark_Wordmark',
            'Type_Accent_dot',
            'Type_Footer_mono',
        ]
        layer_labels = {
            'BG_Ink':              'BG · Ink',
            'Decor_Corner_ticks':  'Decor · Corner ticks',
            'Mark_Wordmark':       'Mark · Wordmark',
            'Type_Accent_dot':     'Type · Accent dot',
            'Type_Footer_mono':    'Type · Footer mono',
        }
    else:
        layer_names = [
            'BG_Ink',
            'Decor_Corner_ticks',
            'Type_Place',
            'Type_Contact',
            'Type_Identity_Role',
            'Type_Identity_Name',
            'Type_Topline',
        ]
        layer_labels = {
            'BG_Ink':              'BG · Ink',
            'Decor_Corner_ticks':  'Decor · Corner ticks',
            'Type_Place':          'Type · Place',
            'Type_Contact':        'Type · Contact',
            'Type_Identity_Role':  'Type · Identity / Role',
            'Type_Identity_Name':  'Type · Identity / Name',
            'Type_Topline':        'Type · Topline',
        }

    ocg_ids = {}
    for lname in layer_names:
        oid = pdf.alloc()
        label = layer_labels[lname].encode('utf-8')
        label_hex = label.hex()
        pdf.put(oid, f'<< /Type /OCG /Name <{label_hex}> >>'.encode('latin-1'))
        ocg_ids[lname] = oid

    # ── ExtGState objects for alpha ──────────────────────────────────────
    gs_muted_id = pdf.alloc()
    pdf.put(gs_muted_id, '<< /Type /ExtGState /ca 0.55 /CA 0.55 >>')
    gs_tick_id  = pdf.alloc()
    pdf.put(gs_tick_id,  '<< /Type /ExtGState /ca 0.45 /CA 0.45 >>')
    gs_opaque_id = pdf.alloc()
    pdf.put(gs_opaque_id,'<< /Type /ExtGState /ca 1.0  /CA 1.0  >>')

    # ── Content stream ───────────────────────────────────────────────────
    # All coords: PDF y-up, origin bottom-left of page

    s = []  # stream lines

    def layer_open(name):
        s.append(f'/OC /{name} BDC')

    def layer_close():
        s.append('EMC')

    def gs(gs_id):
        if   gs_id == gs_muted_id:  s.append('/GS_muted gs')
        elif gs_id == gs_tick_id:   s.append('/GS_tick gs')
        else:                       s.append('/GS_opaque gs')

    # ── Layer: BG · Ink ──────────────────────────────────────────────────
    layer_open('BG_Ink')
    s.append(f'{rg(INK)}')
    s.append(f'0 0 {PW:.4f} {PH:.4f} re f')
    layer_close()

    # ── Layer: Decor · Corner ticks ──────────────────────────────────────
    # TL bracket: corner at (BL+4mm, BL+TH-4mm) i.e. 4mm from trim edges
    # Bracket = left vertical + top horizontal, each 3mm
    TK_IN  = 4 * MM   # inset from trim edge
    TK_LEN = 3 * MM   # tick length
    TK_SW  = 0.3 * MM # stroke width

    tl_x = BL + TK_IN
    tl_y = BL + TH - TK_IN
    br_x = BL + TW - TK_IN
    br_y = BL + TK_IN

    layer_open('Decor_Corner_ticks')
    gs(gs_tick_id)
    s.append(f'{RG(WHITE)}')
    s.append(f'{TK_SW:.4f} w')
    s.append('1 J 1 j')
    # TL: left edge (down) + top edge (right)
    s.append(f'{tl_x:.4f} {tl_y - TK_LEN:.4f} m {tl_x:.4f} {tl_y:.4f} l {tl_x + TK_LEN:.4f} {tl_y:.4f} l S')
    # BR: right edge (up) + bottom edge (left)
    s.append(f'{br_x:.4f} {br_y + TK_LEN:.4f} m {br_x:.4f} {br_y:.4f} l {br_x - TK_LEN:.4f} {br_y:.4f} l S')
    gs(gs_opaque_id)
    layer_close()

    if side == 'front':
        # ── Layer: Mark · Wordmark ───────────────────────────────────────
        layer_open('Mark_Wordmark')
        gs(gs_opaque_id)
        s.append(rg(WHITE))
        s.append(wordmark_stream(55))
        layer_close()

        # ── Layer: Type · Accent dot ─────────────────────────────────────
        # 1.5mm yellow-green square, vertically centered in footer row
        # Footer row baseline y ≈ BL + 5*MM (5mm from trim bottom)
        FOOT_Y = BL + 5 * MM  # baseline approx
        DOT_SZ = 1.5 * MM
        DOT_X  = BL + 7 * MM
        DOT_Y  = FOOT_Y - 0.3 * MM   # slight offset to sit on baseline

        layer_open('Type_Accent_dot')
        gs(gs_opaque_id)
        s.append(rg(YG))
        s.append(f'{DOT_X:.4f} {DOT_Y:.4f} {DOT_SZ:.4f} {DOT_SZ:.4f} re f')
        layer_close()

        # ── Layer: Type · Footer mono ────────────────────────────────────
        FONT_SIZE  = 6.0
        TRACK      = 0.18
        foot_base  = FOOT_Y
        text_left  = DOT_X + DOT_SZ + 2 * MM
        right_edge = BL + TW - 7 * MM

        right_txt  = 'EST. 2024'
        right_w    = mono_m.width(right_txt, FONT_SIZE, TRACK)
        right_x    = right_edge - right_w

        layer_open('Type_Footer_mono')
        gs(gs_muted_id)
        # left text
        tc = TRACK * FONT_SIZE
        s.append(rg(WHITE))
        s.append('BT')
        s.append(f'/F_mono {FONT_SIZE:.2f} Tf')
        s.append(f'{tc:.4f} Tc')
        s.append(f'1 Tz')  # ensure no horizontal scale issue
        s.append(f'{text_left:.4f} {foot_base:.4f} Td')
        s.append(enc('PUBLIC STORYTELLING PLATFORM').decode('latin-1') + ' Tj')
        s.append('ET')
        # right text
        s.append('BT')
        s.append(f'/F_mono {FONT_SIZE:.2f} Tf')
        s.append(f'{tc:.4f} Tc')
        s.append(f'{right_x:.4f} {foot_base:.4f} Td')
        s.append(enc(right_txt).decode('latin-1') + ' Tj')
        s.append('ET')
        gs(gs_opaque_id)
        layer_close()

    else:  # back
        # ── Shared measurements ──────────────────────────────────────────
        CONT_L = BL + 7 * MM       # content left
        CONT_R = BL + TW - 7 * MM  # content right
        CONT_T = BL + TH - 5 * MM  # content top  (PDF y-up)
        CONT_B = BL + 5 * MM       # content bottom

        # ── Layer: Type · Topline ─────────────────────────────────────────
        TL_SIZE  = 6.0
        TL_TRACK = 0.18
        TL_TC    = TL_TRACK * TL_SIZE
        TL_BASE  = CONT_T - mono_m.ascender(TL_SIZE)

        right_label = 'V1.0'
        right_w = mono_m.width(right_label, TL_SIZE, TL_TRACK)
        right_x = CONT_R - right_w

        layer_open('Type_Topline')
        gs(gs_opaque_id)
        # Draw ● as filled circle then "Storybox · Field card"
        circle_r = TL_SIZE * 0.35
        circle_cx = CONT_L + circle_r
        circle_cy = TL_BASE + TL_SIZE * 0.3
        # Approximate circle with 4 bezier curves
        k = 0.5523
        r = circle_r
        cx_c, cy_c = circle_cx, circle_cy
        s.append(rg(YG))
        s.append(f'{cx_c:.4f} {cy_c + r:.4f} m')
        s.append(f'{cx_c+k*r:.4f} {cy_c+r:.4f} {cx_c+r:.4f} {cy_c+k*r:.4f} {cx_c+r:.4f} {cy_c:.4f} c')
        s.append(f'{cx_c+r:.4f} {cy_c-k*r:.4f} {cx_c+k*r:.4f} {cy_c-r:.4f} {cx_c:.4f} {cy_c-r:.4f} c')
        s.append(f'{cx_c-k*r:.4f} {cy_c-r:.4f} {cx_c-r:.4f} {cy_c-k*r:.4f} {cx_c-r:.4f} {cy_c:.4f} c')
        s.append(f'{cx_c-r:.4f} {cy_c+k*r:.4f} {cx_c-k*r:.4f} {cy_c+r:.4f} {cx_c:.4f} {cy_c+r:.4f} c')
        s.append('f')
        left_txt_x = CONT_L + 2 * circle_r + 1.0
        s.append('BT')
        s.append(f'/F_mono {TL_SIZE:.2f} Tf')
        s.append(f'{TL_TC:.4f} Tc')
        s.append(f'{left_txt_x:.4f} {TL_BASE:.4f} Td')
        s.append(rg(YG))
        s.append(enc('Storybox \xb7 Field card').decode('latin-1') + ' Tj')
        s.append('ET')
        # right: v1.0 muted
        gs(gs_muted_id)
        s.append('BT')
        s.append(f'/F_mono {TL_SIZE:.2f} Tf')
        s.append(f'{TL_TC:.4f} Tc')
        s.append(f'{right_x:.4f} {TL_BASE:.4f} Td')
        s.append(rg(WHITE))
        s.append(enc(right_label).decode('latin-1') + ' Tj')
        s.append('ET')
        gs(gs_opaque_id)
        layer_close()

        # ── Layer: Type · Identity / Name ─────────────────────────────────
        NAME_SZ    = 14.0
        NAME_TRACK = -0.015
        ROLE_SZ    = 7.0
        ROLE_TRACK = 0.18
        ROLE_GAP   = 2 * MM

        topline_bottom = TL_BASE - abs(mono_m.descender(TL_SIZE))
        GAP = 3 * MM

        # Estimate footline height: 3 contact lines × 7pt × lh 1.55
        lh_contact = ROLE_SZ * 1.55
        foot_h = 3 * lh_contact

        # Available space for identity row
        id_top_bound = topline_bottom - GAP
        id_bot_bound = CONT_B + foot_h + GAP

        name_asc  = swit_m.ascender(NAME_SZ)
        role_asc  = mono_m.ascender(ROLE_SZ)
        id_block  = name_asc + NAME_SZ * 0.3 + ROLE_GAP + ROLE_SZ  # approx block height
        id_center = (id_top_bound + id_bot_bound) / 2
        name_base = id_center + id_block / 2 - name_asc * 0.5

        layer_open('Type_Identity_Name')
        gs(gs_opaque_id)
        s.append(rg(WHITE))
        tc = NAME_TRACK * NAME_SZ
        s.append('BT')
        s.append(f'/F_swit {NAME_SZ:.2f} Tf')
        s.append(f'{tc:.4f} Tc')
        s.append(f'{CONT_L:.4f} {name_base:.4f} Td')
        s.append(enc('Lena Whitfield').decode('latin-1') + ' Tj')
        s.append('ET')
        layer_close()

        # ── Layer: Type · Identity / Role ─────────────────────────────────
        role_base = name_base - NAME_SZ * 0.95 - ROLE_GAP
        tc_role   = ROLE_TRACK * ROLE_SZ

        layer_open('Type_Identity_Role')
        gs(gs_opaque_id)
        s.append(rg(YG))
        s.append('BT')
        s.append(f'/F_mono {ROLE_SZ:.2f} Tf')
        s.append(f'{tc_role:.4f} Tc')
        s.append(f'{CONT_L:.4f} {role_base:.4f} Td')
        s.append(enc('DIRECTOR \xb7 PUBLIC PROGRAMMES').decode('latin-1') + ' Tj')
        s.append('ET')
        layer_close()

        # ── Layer: Type · Contact ─────────────────────────────────────────
        CON_SZ    = 7.0
        CON_TRACK = 0.02
        CON_LH    = CON_SZ * 1.55
        con_tc    = CON_TRACK * CON_SZ

        con_base3 = CONT_B  # bottom line baseline
        con_base2 = con_base3 + CON_LH
        con_base1 = con_base2 + CON_LH

        layer_open('Type_Contact')
        gs(gs_opaque_id)
        s.append(rg(WHITE))
        # line 1
        s.append('BT')
        s.append(f'/F_mono {CON_SZ:.2f} Tf')
        s.append(f'{con_tc:.4f} Tc')
        s.append(f'{CONT_L:.4f} {con_base1:.4f} Td')
        s.append(enc('lena@storybox.studio').decode('latin-1') + ' Tj')
        s.append('ET')
        # line 2
        s.append('BT')
        s.append(f'/F_mono {CON_SZ:.2f} Tf')
        s.append(f'{con_tc:.4f} Tc')
        s.append(f'{CONT_L:.4f} {con_base2:.4f} Td')
        s.append(enc('+61 412 884 011').decode('latin-1') + ' Tj')
        s.append('ET')
        # line 3: muted
        gs(gs_muted_id)
        s.append('BT')
        s.append(f'/F_mono {CON_SZ:.2f} Tf')
        s.append(f'{con_tc:.4f} Tc')
        s.append(f'{CONT_L:.4f} {con_base3:.4f} Td')
        s.append(rg(WHITE))
        s.append(enc('storybox.studio').decode('latin-1') + ' Tj')
        s.append('ET')
        gs(gs_opaque_id)
        layer_close()

        # ── Layer: Type · Place ───────────────────────────────────────────
        PL_SZ    = 6.0
        PL_TRACK = 0.18
        PL_LH    = PL_SZ * 1.55
        pl_tc    = PL_TRACK * PL_SZ

        pl_line2 = CONT_B
        pl_line1 = pl_line2 + PL_LH

        geo_txt = '–33.8688 \xb0S  151.2093 \xb0E'  # U+2013 en-dash + degree signs
        city_txt = 'SYDNEY'
        city_w = mono_m.width(city_txt, PL_SZ, PL_TRACK)
        geo_w  = mono_m.width(geo_txt,  PL_SZ, PL_TRACK)
        pl_x1  = CONT_R - city_w
        pl_x2  = CONT_R - geo_w

        layer_open('Type_Place')
        gs(gs_muted_id)
        s.append(rg(WHITE))
        s.append('BT')
        s.append(f'/F_mono {PL_SZ:.2f} Tf')
        s.append(f'{pl_tc:.4f} Tc')
        s.append(f'{pl_x1:.4f} {pl_line1:.4f} Td')
        s.append(enc(city_txt).decode('latin-1') + ' Tj')
        s.append('ET')
        s.append('BT')
        s.append(f'/F_mono {PL_SZ:.2f} Tf')
        s.append(f'{pl_tc:.4f} Tc')
        s.append(f'{pl_x2:.4f} {pl_line2:.4f} Td')
        s.append(enc(geo_txt).decode('latin-1') + ' Tj')
        s.append('ET')
        gs(gs_opaque_id)
        layer_close()

    # ── Assemble content stream ──────────────────────────────────────────
    cs_raw = '\n'.join(s).encode('latin-1')
    cs_id  = pdf.alloc()
    pdf.stream(cs_id, cs_raw)

    # ── OCG order (top-to-bottom visual stack = bottom-to-top draw order) ──
    ocg_refs_ordered = ' '.join(f'{ocg_ids[n]} 0 R' for n in reversed(layer_names))

    # ── Resources ────────────────────────────────────────────────────────
    props = ' '.join(f'/{n} {ocg_ids[n]} 0 R' for n in layer_names)
    res_id = pdf.alloc()
    pdf.put(res_id, f'''<<
  /Font <<
    /F_swit {swit_id} 0 R
    /F_mono {mono_id} 0 R
  >>
  /ExtGState <<
    /GS_muted  {gs_muted_id} 0 R
    /GS_tick   {gs_tick_id} 0 R
    /GS_opaque {gs_opaque_id} 0 R
  >>
  /Properties << {props} >>
>>''')

    # ── Page ──────────────────────────────────────────────────────────────
    tx0 = BL;           ty0 = BL
    tx1 = BL + TW;      ty1 = BL + TH

    page_id = pdf.alloc()
    pages_id = pdf.alloc()

    pdf.put(page_id, f'''<<
  /Type /Page
  /Parent {pages_id} 0 R
  /MediaBox [0 0 {PW:.4f} {PH:.4f}]
  /TrimBox [{tx0:.4f} {ty0:.4f} {tx1:.4f} {ty1:.4f}]
  /BleedBox [0 0 {PW:.4f} {PH:.4f}]
  /ArtBox [{tx0:.4f} {ty0:.4f} {tx1:.4f} {ty1:.4f}]
  /Resources {res_id} 0 R
  /Contents {cs_id} 0 R
  /Rotate 0
>>''')

    pdf.put(pages_id, f'''<<
  /Type /Pages
  /Kids [{page_id} 0 R]
  /Count 1
>>''')

    # ── OCProperties ─────────────────────────────────────────────────────
    all_ocg_refs = ' '.join(f'{v} 0 R' for v in ocg_ids.values())

    # ── Catalog ───────────────────────────────────────────────────────────
    cat_id = pdf.alloc()
    pdf.put(cat_id, f'''<<
  /Type /Catalog
  /Pages {pages_id} 0 R
  /OCProperties <<
    /OCGs [{all_ocg_refs}]
    /D <<
      /Order [[{ocg_refs_ordered}]]
      /ON [{all_ocg_refs}]
      /AS [
        << /Event /Print  /Category [/Print]  /OCGs [{all_ocg_refs}] >>
        << /Event /Export /Category [/Export] /OCGs [{all_ocg_refs}] >>
      ]
    >>
  >>
>>''')

    return pdf.bytes(cat_id)


# ── Main ───────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    for side, fname in [('front', 'STORYBOX-Anchor-Card-Front.ai'),
                        ('back',  'STORYBOX-Anchor-Card-Back.ai')]:
        data = build_card(side)
        dest = OUT / fname
        dest.write_bytes(data)
        print(f'Wrote {dest}  ({len(data):,} bytes)')
