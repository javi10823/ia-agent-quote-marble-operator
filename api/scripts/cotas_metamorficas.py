"""Prueba metamórfica del extractor de cotas.

Toma los planos con texto del banco (bench-planos/c*/plano.pdf), los transforma
(posición, tamaño de hoja, escala, rotación) y chequea que las cotas leídas no
cambien. Lo que cambia es un umbral o una dirección de texto que el extractor
no contempla (así se encontraron la carátula del 10 % y el texto girado 180°).

Uso (necesita pymupdf y pdfplumber; pymupdf es solo de desarrollo):
    python scripts/cotas_metamorficas.py <carpeta api> <carpeta bench-planos>
Ej:  python scripts/cotas_metamorficas.py . ../bench-planos

Ojo: c05 y c09 ya traen /Rotate 270 de origen, y las variantes de rotación
sobre ellas no son fieles (dan falsos faltantes). 1_0.8_* agrega algún número
chico de más en los baños: es ruido conocido, no una cota perdida.
"""
import sys, glob, io, warnings
warnings.filterwarnings("ignore")
import pymupdf, pdfplumber
sys.path.insert(0, sys.argv[1])
from app.modules.quote_engine.cotas_extractor import extract_cotas_from_drawing

def cotas(pdf_bytes):
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pg = pdf.pages[0]
        cs = extract_cotas_from_drawing(pg, table_x0=float(pg.width), dpi=200)
    return sorted(round(c.value, 2) for c in cs)

def variante(src, kind):
    d = pymupdf.open(src); p = d[0]; w, h = p.rect.width, p.rect.height
    out = pymupdf.open()
    if kind.startswith("rot"):
        np_ = out.new_page(width=w, height=h); np_.show_pdf_page(np_.rect, d, 0)
        np_.set_rotation(int(kind[3:])); return out.tobytes()
    cw, ch, anchor, esc = {"A3-":(w*1.41,h*1.41,"c",1.0)}.get(kind, (w, h, "c", 1.0))
    parts = kind.split("_")  # canvas_escala_ancla
    f = float(parts[0]); esc = float(parts[1]); anchor = parts[2]
    cw, ch = w*f, h*f; rw, rh = w*esc, h*esc
    x = {"l":0,"r":cw-rw,"c":(cw-rw)/2}[anchor[1]]; y = {"t":0,"b":ch-rh,"c":(ch-rh)/2}[anchor[0]]
    np_ = out.new_page(width=cw, height=ch)
    np_.show_pdf_page(pymupdf.Rect(x, y, x+rw, y+rh), d, 0)
    return out.tobytes()

KINDS = ["1_1_tl","1_1_br","1_0.8_tl","1_0.8_br","1_0.8_cc","1.41_1.41_tl","1.41_1_tl","1.41_1_br","2_1_tl","2_2_cc","1_1.0_tr","1_1_bl","rot90","rot180","rot270"]
for f in sorted(glob.glob(sys.argv[2] + "/c*/plano.pdf")):
    caso = f.split("/")[-2]
    try: base = cotas(open(f, "rb").read())
    except Exception as e: print(caso, "ERR base", e); continue
    if len(base) < 3: print(caso, "(sin cotas con texto, se omite)", len(base)); continue
    malos = []
    for k in KINDS:
        try: v = cotas(variante(f, k))
        except Exception as e: malos.append((k, "ERR "+str(e)[:40])); continue
        if v != base:
            faltan = [x for x in base if x not in v]; sobran = [x for x in v if x not in base]
            malos.append((k, f"faltan {faltan} sobran {sobran}"))
    print(caso, len(base), "OK" if not malos else "")
    for k, m in malos: print("   ", k, m)
