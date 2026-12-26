"""Generador de 20 planos sinteticos de mesadas (PDF vectorial con texto real).

Escribe v01.pdf..v20.pdf y v01.json..v20.json en la carpeta de este script.
Todas las coordenadas de dibujo se dan en el sistema VISIBLE de la hoja; la clase
Plano las lleva al mediabox cuando la hoja tiene /Rotate 90 o 270.
"""
import json
import os
import pymupdf as fz

OUT = os.path.dirname(os.path.abspath(__file__))
FONT = "helv"
FILL = (0.93, 0.88, 0.82)
GREY = (0.35, 0.35, 0.35)
BLACK = (0, 0, 0)


def fmt(v, u, prefix=""):
    cm = round(v * 100)
    mm = round(v * 1000)
    s = {
        "m.": f"{v:.2f}",
        "m,": f"{v:.2f}".replace(".", ","),
        "cm": str(cm),
        "cm_s": f"{cm} cm",
        "cm_s2": f"{cm}cm",
        "m_s,": f"{v:.2f} m".replace(".", ","),
        "m_s.": f"{v:.2f}m",
        "mm": str(mm),
        "mm_s": f"{mm} mm",
    }[u]
    return prefix + s


class Plano:
    def __init__(self, num, paper, landscape=False, rot=0, desc=""):
        self.num = num
        self.paper = paper
        self.landscape = landscape
        self.rot = rot
        self.desc = desc
        w, h = fz.paper_size(paper)
        if landscape:
            w, h = h, w
        self.W, self.H = w, h  # visible
        self.doc = fz.open()
        if rot in (90, 270):
            self.page = self.doc.new_page(width=h, height=w)
        else:
            self.page = self.doc.new_page(width=w, height=h)
        if rot:
            self.page.set_rotation(rot)
        self.M = self.page.derotation_matrix if rot else fz.Identity
        self.cotas, self.no, self.pieces, self.texts = [], [], [], []
        self.zoc = 0.0
        self.ox = self.oy = 0
        self.s = 100
        self.fs = 9

    # ---------- transformaciones ----------
    def P(self, x, y):
        return fz.Point(x, y) * self.M

    def view(self, ext_w, ext_h, scale, anchor="center", margin=60):
        """Ubica un dibujo de ext_w x ext_h metros con 'scale' pt/m."""
        self.s = scale
        dw, dh = ext_w * scale, ext_h * scale
        ax = {"l": margin, "c": (self.W - dw) / 2, "r": self.W - dw - margin}
        ay = {"t": margin, "c": (self.H - dh) / 2, "b": self.H - dh - margin}
        hx, vy = "c", "c"
        for ch in anchor:
            if ch in "lr":
                hx = ch
            if ch in "tb":
                vy = ch
        if anchor == "center":
            hx = vy = "c"
        self.ox, self.oy = ax[hx], ay[vy]

    def V(self, x, y):  # plano (m) -> visible (pt)
        return self.ox + x * self.s, self.oy + y * self.s

    # ---------- primitivas visibles ----------
    def line(self, x1, y1, x2, y2, w=0.6, color=BLACK, dashes=None):
        self.page.draw_line(self.P(x1, y1), self.P(x2, y2), color=color, width=w, dashes=dashes)

    def rect(self, x1, y1, x2, y2, fill=None, color=BLACK, w=0.8):
        r = fz.Rect(self.P(x1, y1), self.P(x2, y2))
        r.normalize()
        self.page.draw_rect(r, color=color, fill=fill, width=w)

    def circle(self, x, y, r, color=BLACK, w=0.6, fill=None):
        self.page.draw_circle(self.P(x, y), r, color=color, width=w, fill=fill)

    def text(self, x, y, s, size=None, rot=0, kind=None, center=False, color=BLACK):
        """(x,y) visible. rot = rotacion visible 0/90/270. kind: 'no' => no es cota."""
        size = size or self.fs
        L = fz.get_text_length(s, fontname=FONT, fontsize=size)
        if center:
            if rot == 0:
                x -= L / 2
            elif rot == 90:
                y += L / 2
            elif rot == 270:
                y -= L / 2
        self.page.insert_text(self.P(x, y), s, fontname=FONT, fontsize=size,
                              rotate=(rot + self.rot) % 360, color=color)
        self.texts.append({"s": s, "rot": rot, "kind": kind})
        if kind == "no":
            self.no.append(s)

    # ---------- primitivas de plano (metros) ----------
    def piece(self, name, x, y, w, h, largo=None, ancho=None, fill=FILL, record=True):
        a, b = self.V(x, y)
        c, d = self.V(x + w, y + h)
        self.rect(a, b, c, d, fill=fill, w=1.0)
        if record:
            L = largo if largo is not None else max(w, h)
            A = ancho if ancho is not None else min(w, h)
            self.pieces.append({"nombre": name, "largo_m": round(L, 3), "ancho_m": round(A, 3)})

    def label(self, x, y, s, size=None, rot=0, kind=None):
        vx, vy = self.V(x, y)
        self.text(vx, vy, s, size=size, rot=rot, kind=kind, center=True)

    def cota_h(self, x1, x2, y, off, u, prefix="", size=None, rot=0, record=True, ext=True):
        """Cota horizontal entre x1 y x2 (m) referida a la linea y (m), desplazada off pt."""
        v = round(abs(x2 - x1), 3)
        a, yy = self.V(x1, y)
        b, _ = self.V(x2, y)
        yl = yy + off
        size = size or self.fs
        self.line(a, yl, b, yl, w=0.5, color=GREY)
        if ext:
            self.line(a, yy, a, yl + (3 if off > 0 else -3), w=0.3, color=GREY)
            self.line(b, yy, b, yl + (3 if off > 0 else -3), w=0.3, color=GREY)
        for px in (a, b):
            self.line(px - 3, yl + 3, px + 3, yl - 3, w=0.8)
        s = fmt(v, u, prefix)
        if rot == 0:
            self.text((a + b) / 2, yl - 2.5, s, size=size, center=True, kind="cota")
        else:
            self.text((a + b) / 2 - 3, yl - 3, s, size=size, rot=rot, center=False, kind="cota")
        if record:
            self.cotas.append(v)
        return v

    def cota_v(self, y1, y2, x, off, u, prefix="", size=None, rot=90, record=True, ext=True):
        v = round(abs(y2 - y1), 3)
        xx, a = self.V(x, y1)
        _, b = self.V(x, y2)
        xl = xx + off
        size = size or self.fs
        self.line(xl, a, xl, b, w=0.5, color=GREY)
        if ext:
            self.line(xx, a, xl + (3 if off > 0 else -3), a, w=0.3, color=GREY)
            self.line(xx, b, xl + (3 if off > 0 else -3), b, w=0.3, color=GREY)
        for py in (a, b):
            self.line(xl - 3, py + 3, xl + 3, py - 3, w=0.8)
        s = fmt(v, u, prefix)
        m = (a + b) / 2
        if rot == 90:
            self.text(xl - 2.5, m, s, size=size, rot=90, center=True, kind="cota")
        elif rot == 270:
            self.text(xl + 2.5, m, s, size=size, rot=270, center=True, kind="cota")
        else:  # horizontal al costado
            L = fz.get_text_length(s, fontname=FONT, fontsize=size)
            if off < 0:
                self.text(xl - L - 4, m + size / 3, s, size=size, kind="cota")
            else:
                self.text(xl + 4, m + size / 3, s, size=size, kind="cota")
        if record:
            self.cotas.append(v)
        return v

    def chain_h(self, xs, y, off, u, **kw):
        for i in range(len(xs) - 1):
            self.cota_h(xs[i], xs[i + 1], y, off, u, **kw)

    def chain_v(self, ys, x, off, u, **kw):
        for i in range(len(ys) - 1):
            self.cota_v(ys[i], ys[i + 1], x, off, u, **kw)

    def zocalo(self, x1, y1, x2, y2, mark=None, size=None, rot=0, dx=0, dy=0):
        a, b = self.V(x1, y1)
        c, d = self.V(x2, y2)
        self.line(a, b, c, d, w=3.0, color=(0.25, 0.25, 0.25))
        self.zoc += abs(x2 - x1) + abs(y2 - y1)
        if mark:
            self.text((a + c) / 2 + dx, (b + d) / 2 + dy, mark, size=size, rot=rot, center=True)

    def bacha(self, cx, cy, rw, rh, diam_label=None, size=None):
        a, b = self.V(cx - rw / 2, cy - rh / 2)
        c, d = self.V(cx + rw / 2, cy + rh / 2)
        r = fz.Rect(self.P(a, b), self.P(c, d))
        r.normalize()
        self.page.draw_oval(r, color=BLACK, width=0.6)
        if diam_label:
            self.text((a + c) / 2, d + (size or self.fs) + 2, diam_label, size=size, center=True, kind="no")

    def pileta(self, x, y, w, h):
        a, b = self.V(x, y)
        c, d = self.V(x + w, y + h)
        r = fz.Rect(self.P(a, b), self.P(c, d))
        r.normalize()
        self.page.draw_rect(r, color=BLACK, width=0.6, radius=0.15)
        self.circle((a + c) / 2, (b + d) / 2, 3)

    def anafe(self, x, y, w, h):
        a, b = self.V(x, y)
        c, d = self.V(x + w, y + h)
        self.rect(a, b, c, d, fill=(1, 1, 1), w=0.6)
        rr = min(c - a, d - b) * 0.18
        for fx in (0.28, 0.72):
            for fy in (0.3, 0.7):
                self.circle(a + (c - a) * fx, b + (d - b) * fy, rr)

    def walls(self, pts, w=5):
        for i in range(len(pts) - 1):
            a = self.V(*pts[i])
            b = self.V(*pts[i + 1])
            self.line(a[0], a[1], b[0], b[1], w=w, color=(0.4, 0.4, 0.4))

    def cajetin(self, x, y, w, rows, size=None, cols=2):
        """rows: [(etiqueta, valor, es_numero)]. Dibuja una grilla en (x,y) visibles."""
        size = size or self.fs
        rh = size * 2.4
        h = rh * len(rows)
        self.rect(x, y, x + w, y + h, w=1.0)
        for i, (lab, val, isnum) in enumerate(rows):
            yy = y + i * rh
            if i:
                self.line(x, yy, x + w, yy, w=0.4)
            self.line(x + w * 0.42, yy, x + w * 0.42, yy + rh, w=0.4)
            self.text(x + 4, yy + rh * 0.65, lab, size=size * 0.8)
            self.text(x + w * 0.42 + 4, yy + rh * 0.68, val, size=size, kind="no" if isnum else None)
        return h

    def note(self, x, y, lines, size=None, nums=()):
        """Notas en visibles; 'nums' = textos numericos que no son cotas (se registran)."""
        size = size or self.fs
        for i, ln in enumerate(lines):
            self.text(x, y + i * size * 1.45, ln, size=size)
        for n in nums:
            self.no.append(n)

    def save(self):
        base = f"v{self.num:02d}"
        self.doc.save(os.path.join(OUT, base + ".pdf"), garbage=3, deflate=True)
        m2 = round(sum(p["largo_m"] * p["ancho_m"] for p in self.pieces), 4)
        data = {
            "cotas_m": [round(c, 3) for c in self.cotas],
            "no_son_cotas": self.no,
            "piezas": self.pieces,
            "m2_mesadas": m2,
            "zocalo_ml": round(self.zoc, 3),
            "descripcion": self.desc,
            "_hoja": {"papel": self.paper, "apaisada": self.landscape, "rotate": self.rot,
                      "ancho_pt": round(self.W, 1), "alto_pt": round(self.H, 1)},
            "_textos": self.texts,
        }
        with open(os.path.join(OUT, base + ".json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)


# =====================================================================
# Los 20 planos
# =====================================================================

def v01():
    p = Plano(1, "a4", True, desc="Recta 2.40x0.60, metros con punto, carátula abajo-derecha con escala, fecha y N° de hoja; 'ZÓCALO 10 cm' rotulado.")
    p.view(2.40, 0.60, 230, "center")
    p.walls([(-0.05, -0.05), (2.45, -0.05)])
    p.piece("Mesada cocina", 0, 0, 2.40, 0.60)
    p.pileta(0.40, 0.10, 0.70, 0.40)
    p.zocalo(0, 0, 2.40, 0)
    p.label(1.70, -0.15, "ZÓCALO 10 cm", kind=None)
    p.no.append("10")
    p.label(1.70, 0.35, "GRANITO NEGRO BRASIL 2 cm")
    p.no.append("2")
    p.cota_h(0, 2.40, 0.60, 35, "m.")
    p.cota_v(0, 0.60, 2.40, 30, "m.", rot=90)
    p.cajetin(p.W - 260, p.H - 110, 220, [("OBRA", "Cocina Fernández", False), ("ESCALA", "1:20", True),
                                         ("FECHA", "12/10/26", True), ("HOJA", "1", True)])
    p.save()


def v02():
    p = Plano(2, "a3", False, desc="L con metros y coma decimal; cotas verticales con texto girado 90 (abajo-arriba); carátula ARRIBA; 'Z' en los bordes con zócalo.")
    p.view(3.20, 1.85, 140, "c", margin=60)
    p.oy = 330
    # tramo largo arriba + tramo corto bajando a la derecha
    p.piece("Tramo A", 0, 0, 3.20, 0.62)
    p.piece("Tramo B", 2.58, 0.62, 0.62, 1.23)
    p.zocalo(0, 0, 3.20, 0, mark="Z", dy=-6)
    p.zocalo(3.20, 0, 3.20, 1.85, mark="Z", dx=9, rot=90)
    p.anafe(0.70, 0.10, 0.60, 0.42)
    p.pileta(2.65, 0.85, 0.48, 0.65)
    p.cota_h(0, 3.20, 0, -32, "m,")
    p.cota_v(0, 0.62, 0, -28, "m,", rot=90)
    p.cota_v(0, 1.85, 3.20, 40, "m,", rot=90)
    p.cota_h(2.58, 3.20, 1.85, 30, "m,")
    p.label(1.4, 0.95, "SILESTONE BLANCO ZEUS", size=10)
    p.cajetin(40, 40, 340, [("PROYECTO", "Cocina Barrio Norte", False), ("PLANO N°", "07", True),
                           ("ESCALA", "1:25", True), ("FECHA", "03/11/2026", True)], size=11)
    p.save()


def v03():
    p = Plano(3, "a4", False, desc="Baño con bacha en centímetros enteros, dibujo pegado al borde superior; 'Ø40' de la bacha y 'h=10' del zócalo son números no-cota; repisa de 0,40.")
    p.view(1.20, 0.50, 300, "t", margin=25)
    p.oy = 45
    p.piece("Mesada baño", 0, 0, 0.80, 0.50)
    p.piece("Repisa", 0.85, 0.10, 0.40, 0.30)
    p.bacha(0.40, 0.25, 0.30, 0.30, diam_label="Ø40")
    p.zocalo(0, 0, 0.80, 0)
    p.label(0.40, -0.04, "h=10", kind="no")
    p.cota_h(0, 0.80, 0.50, 40, "cm")
    p.cota_v(0, 0.50, 0, -25, "cm", rot=90)
    p.cota_h(0.85, 1.25, 0.40, 40, "cm")
    p.cota_v(0.10, 0.40, 1.25, 25, "cm", rot=0)
    p.note(60, 560, ["BAÑO PRINCIPAL", "Mármol travertino 2 cm, bacha de apoyo", "Grifería monocomando de pared"], size=11, nums=["2"])
    p.save()


def v04():
    p = Plano(4, "a2", True, desc="U en milímetros, dibujo muy chico en la esquina de una A2; cajetín lleno de números (plano N°, revisión, fechas, escala, hoja x de y).")
    p.view(2.85, 2.10, 75, "tl", margin=70)
    p.piece("Tramo izquierdo", 0, 0, 0.60, 2.10)
    p.piece("Tramo fondo", 0.60, 0, 1.65, 0.60)
    p.piece("Tramo derecho", 2.25, 0, 0.60, 1.90)
    p.fs = 7
    p.cota_h(0, 2.85, 0, -25, "mm")
    p.cota_v(0, 2.10, 0, -22, "mm", rot=90)
    p.cota_v(0, 1.90, 2.85, 22, "mm", rot=90)
    p.cota_h(0, 0.60, 2.10, 18, "mm")
    p.cota_h(2.25, 2.85, 1.90, 18, "mm")
    p.zocalo(0, 0, 2.85, 0)
    p.zocalo(0, 0, 0, 2.10)
    p.zocalo(2.85, 0, 2.85, 1.90)
    p.cajetin(p.W - 560, p.H - 330, 500, [
        ("PLANO N°", "0472", True), ("REVISIÓN", "3", True), ("FECHA", "03/11/2026", True),
        ("MODIFICADO", "18/11/2026", True), ("ESCALA", "1:50", True), ("HOJA", "2 de 5", True),
        ("EXPTE.", "2026-118", True), ("CLIENTE", "Estudio Rivas", False)], size=14)
    p.text(p.W - 560, p.H - 350, "ZÓCALOS 7 cm EN TODO EL PERÍMETRO DE PARED", size=13)
    p.no.append("7")
    p.save()


def v05():
    p = Plano(5, "a0", True, desc="A0 apaisada, isla + recta, cotas con sufijo ' cm' (número y unidad separados), dibujo centrado grande; isla 'sin zócalo'.")
    p.view(3.60, 2.60, 520, "center")
    p.fs = 26
    p.piece("Mesada pared", 0, 0, 3.20, 0.60)
    p.piece("Isla", 0.70, 1.65, 1.80, 0.95)
    p.anafe(1.00, 0.08, 0.75, 0.45)
    p.pileta(2.20, 0.10, 0.70, 0.40)
    p.zocalo(0, 0, 3.20, 0)
    p.label(1.60, -0.08, "ZÓCALO 10 cm", size=24)
    p.no.append("10")
    p.label(1.60, 2.20, "sin zócalo", size=24)
    p.cota_h(0, 3.20, 0.60, 80, "cm_s")
    p.cota_v(0, 0.60, 3.20, 70, "cm_s", rot=270)
    p.cota_h(0.70, 2.50, 2.60, 80, "cm_s")
    p.cota_v(1.65, 2.60, 0.70, -70, "cm_s", rot=90)
    p.cajetin(p.W - 900, p.H - 330, 800, [("OBRA", "Casa Pilar lote 214", False), ("ESCALA", "1:10", True)], size=28)
    p.no.append("214")
    p.save()


def v06():
    p = Plano(6, "a4", True, rot=90, desc="A4 apaisada visible armada como mediabox vertical + /Rotate 90 (coordenadas internas giradas); cadena de cotas (tramo-anafe-tramo) + total con prefijo 'L='.")
    p.view(2.75, 0.60, 170, "c", margin=50)
    p.piece("Mesada", 0, 0, 2.75, 0.60)
    p.anafe(0.90, 0.05, 0.60, 0.50)
    p.zocalo(0, 0, 2.75, 0, mark="Z", dy=-5)
    p.chain_h([0, 0.90, 1.50, 2.75], 0.60, 25, "m,")
    p.cota_h(0, 2.75, 0.60, 55, "m,", prefix="L=")
    p.cota_v(0, 0.60, 0, -25, "m,", rot=90)
    p.note(50, 120, ["MESADA COCINA", "Granito gris mara, pulido", "Anafe a gas empotrado"], size=11)
    p.save()


def v07():
    p = Plano(7, "a3", True, rot=270, desc="A3 apaisada visible, mediabox vertical + /Rotate 270; mezcla en la misma hoja de metros con sufijo ('3.10m') y centímetros con sufijo ('62cm', '1,45 m').")
    p.view(3.10, 1.45, 140, "center")
    p.piece("Tramo largo", 0, 0, 3.10, 0.62)
    p.piece("Tramo corto", 0, 0.62, 0.62, 0.83)
    p.pileta(1.20, 0.10, 0.75, 0.42)
    p.cota_h(0, 3.10, 0, -30, "m_s.")
    p.cota_v(0.0, 0.62, 3.10, 25, "cm_s2", rot=270)
    p.cota_v(0, 1.45, 0, -30, "m_s,", rot=90)
    p.cota_h(0, 0.62, 1.45, 25, "cm_s2")
    p.zocalo(0, 0, 3.10, 0)
    p.zocalo(0, 0, 0, 1.45)
    p.label(1.6, -0.40, "Zócalo h=5 en paredes", kind=None)
    p.no.append("h=5")
    p.cajetin(40, p.H - 120, 260, [("FECHA", "21/11/26", True), ("ESC.", "1:25", True), ("REV.", "B", False)])
    p.save()


def v08():
    p = Plano(8, "a4", False, desc="Sin carátula; tres tramos sueltos pegados al borde izquierdo con sufijo ' m' y coma ('1,50 m'); cotas verticales leídas de arriba a abajo (270).")
    p.view(1.60, 2.70, 150, "l", margin=40)
    p.oy = 140
    p.piece("Tramo 1", 0, 0, 1.50, 0.60)
    p.piece("Tramo 2", 0, 1.00, 0.45, 0.60)
    p.piece("Tramo 3", 0, 2.00, 0.60, 0.98)
    p.cota_h(0, 1.50, 0, -15, "m_s,")
    p.cota_v(0, 0.60, 1.50, 20, "m_s,", rot=270)
    p.cota_h(0, 0.45, 1.00, -15, "m_s,")
    p.cota_v(1.00, 1.60, 0.45, 20, "m_s,", rot=270)
    p.cota_h(0, 0.60, 2.00, -15, "m_s,")
    p.cota_v(2.00, 2.98, 0.60, 20, "m_s,", rot=270)
    p.note(330, 160, ["3 tramos sueltos", "Neolith Calacatta 12 mm", "sin zócalo"], size=11, nums=["3", "12"])
    p.save()


def v09():
    p = Plano(9, "a3", False, desc="Milímetros con un tramo de 6450 (>6 m) y otro de 4200, dibujo pegado al borde inferior; vertical en 90.")
    p.view(6.45, 4.20, 55, "b", margin=50)
    p.fs = 8
    p.piece("Tramo largo", 0, 0, 6.45, 0.65)
    p.piece("Tramo lateral", 5.80, 0.65, 0.65, 3.55)
    p.cota_h(0, 6.45, 0, -22, "mm")
    p.cota_v(0, 4.20, 6.45, 22, "mm", rot=90)
    p.cota_v(0, 0.65, 0, -20, "mm", rot=90)
    p.cota_h(5.80, 6.45, 4.20, 18, "mm")
    p.zocalo(0, 0, 6.45, 0, mark="Z", dy=-4)
    p.zocalo(6.45, 0, 6.45, 4.20)
    p.label(3.0, 0.40, "DEKTON KEON 20 mm", size=9)
    p.no.append("20")
    p.cajetin(p.W - 260, 40, 220, [("PLANO", "C-12", True), ("ESCALA", "1:100", True), ("FECHA", "02/12/2026", True)])
    p.save()


def v10():
    p = Plano(10, "a2", False, desc="Tramo de 7.20 (>6 m) + isla, metros con punto mezclados con sufijo sin espacio ('1.05m'); cotas repetidas a ambos lados.")
    p.view(7.20, 3.40, 120, "c")
    p.fs = 12
    p.piece("Mesada corrida", 0, 0, 7.20, 0.60)
    p.piece("Isla", 2.50, 2.35, 2.10, 1.05)
    p.anafe(1.20, 0.08, 0.75, 0.45)
    p.pileta(4.80, 0.08, 0.80, 0.44)
    p.cota_h(0, 7.20, 0, -35, "m.")
    p.cota_h(0, 7.20, 0.60, 35, "m.")
    p.cota_v(0, 0.60, 7.20, 30, "m.", rot=90)
    p.cota_h(2.50, 4.60, 3.40, 30, "m.")
    p.cota_v(2.35, 3.40, 4.60, 30, "m_s.", rot=270)
    p.zocalo(0, 0, 7.20, 0)
    p.label(3.6, 1.45, "ZÓCALO 10 cm SOLO EN PARED", size=12)
    p.no.append("10")
    p.label(3.55, 2.95, "ISLA SIN ZÓCALO", size=12)
    p.save()


def v11():
    p = Plano(11, "a4", True, desc="Dos baños iguales cotados dos veces (cotas repetidas 1,20/0,50), carátula a la izquierda, bacha Ø35 en cada uno.")
    p.view(3.00, 0.50, 150, "c")
    p.ox = 300
    for i, x0 in enumerate((0, 1.80)):
        p.piece(f"Baño {i+1}", x0, 0, 1.20, 0.50)
        p.bacha(x0 + 0.60, 0.25, 0.32, 0.32, diam_label="Ø35")
        p.cota_h(x0, x0 + 1.20, 0, -25, "m,")
        p.cota_v(0, 0.50, x0 + 1.20, 25, "m,", rot=90)
        p.zocalo(x0, 0, x0 + 1.20, 0)
        p.label(x0 + 0.60, 0.80, f"BAÑO {i+1}", size=10)
        p.no.append(str(i + 1))
    p.rect(20, 20, 250, p.H - 20, w=1.2)
    p.cajetin(30, 40, 210, [("OBRA", "Duplex Rosario", False), ("FECHA", "09/12/26", True), ("ESCALA", "1:20", True),
                           ("HOJA", "3", True), ("REV", "01", True)])
    p.note(30, 260, ["2 baños iguales", "Zócalo 8 cm", "Mármol Carrara"], size=9, nums=["2", "8"])
    p.save()


def v12():
    p = Plano(12, "a0", False, desc="A0 vertical con un dibujo mínimo (tocador 0,40x0,35 y estante 0,55x0,40) en cm; carátula enorme con muchos números.")
    p.view(1.10, 0.40, 160, "c")
    p.fs = 8
    p.piece("Tocador", 0, 0, 0.40, 0.35)
    p.piece("Estante", 0.55, 0, 0.55, 0.40)
    p.cota_h(0, 0.40, 0.35, 15, "cm")
    p.cota_v(0, 0.35, 0, -14, "cm", rot=90)
    p.cota_h(0.55, 1.10, 0.40, 15, "cm")
    p.cota_v(0, 0.40, 1.10, 14, "cm", rot=90)
    p.cajetin(p.W - 900, p.H - 520, 840, [
        ("PROYECTO", "Toilette PB", False), ("PLANO N°", "A-203", True), ("FECHA", "15/11/2026", True),
        ("ESCALA", "1:5", True), ("HOJA", "4/9", True), ("REVISIÓN", "2", True), ("TEL.", "341 555 0192", True),
        ("COD. OBRA", "8841", True)], size=26)
    p.save()


def v13():
    p = Plano(13, "a4", False, rot=90, desc="A4 vertical visible, mediabox apaisado + /Rotate 90; cocina con anafe y pileta dibujados, esquinas 'R15' (radio, no cota) y cotas en cm.")
    p.view(2.90, 1.60, 150, "center")
    p.piece("Tramo pileta", 0, 0, 2.90, 0.62)
    p.piece("Tramo anafe", 2.28, 0.62, 0.62, 0.98)
    p.pileta(0.50, 0.10, 0.80, 0.42)
    p.anafe(2.33, 0.85, 0.52, 0.60)
    p.cota_h(0, 2.90, 0, -28, "cm")
    p.cota_v(0, 0.62, 0, -25, "cm", rot=90)
    p.cota_v(0, 1.60, 2.90, 28, "cm", rot=270)
    p.cota_h(2.28, 2.90, 1.60, 22, "cm")
    x, y = p.V(2.28, 1.60)
    p.text(x - 30, y + 4, "R15", kind="no")
    x, y = p.V(0, 0.62)
    p.text(x - 4, y + 14, "R15", kind="no")
    p.label(1.2, 1.10, "PURASTONE GRIS 20 mm  SIN ZÓCALO", size=9)
    p.no.append("20")
    p.save()


def v14():
    p = Plano(14, "a3", True, desc="Cadena de cotas en mm (600+900+1800+700) más total 4000 repetido, profundidad 640; dibujo pegado al borde derecho.")
    p.view(4.00, 0.64, 180, "r", margin=40)
    p.piece("Mesada", 0, 0, 4.00, 0.64)
    p.pileta(0.65, 0.10, 0.80, 0.44)
    p.anafe(1.55, 0.06, 0.75, 0.52)
    p.chain_h([0, 0.60, 1.50, 3.30, 4.00], 0.64, 25, "mm")
    p.cota_h(0, 4.00, 0.64, 55, "mm")
    p.cota_h(0, 4.00, 0, -30, "mm")
    p.cota_v(0, 0.64, 4.00, 22, "mm", rot=90)
    p.zocalo(0, 0, 4.00, 0, mark="ZÓCALO", dy=-5)
    p.cajetin(40, p.H - 140, 300, [("FECHA", "01/12/2026", True), ("ESC", "1:25", True), ("N°", "14", True)])
    p.save()


def v15():
    p = Plano(15, "a2", True, desc="Recta 5,50 + isla 2,40x1,20 en metros con coma; notas con muchos números (espesor, modelos de pileta, cantidades); 'sin zócalo' en isla.")
    p.view(5.50, 3.00, 170, "c")
    p.fs = 13
    p.piece("Mesada pared", 0, 0, 5.50, 0.60)
    p.piece("Isla", 1.50, 1.80, 2.40, 1.20)
    p.pileta(3.50, 0.08, 0.80, 0.44)
    p.anafe(0.80, 0.06, 0.70, 0.48)
    p.cota_h(0, 5.50, 0, -40, "m,")
    p.cota_v(0, 0.60, 5.50, 35, "m,", rot=90)
    p.cota_h(1.50, 3.90, 3.00, 35, "m,")
    p.cota_v(1.80, 3.00, 1.50, -35, "m,", rot=90)
    p.zocalo(0, 0, 5.50, 0)
    p.label(2.75, -0.42, "ZÓCALO 10 cm", size=12)
    p.no.append("10")
    p.label(2.70, 2.45, "sin zócalo", size=12)
    p.note(80, p.H - 220, ["NOTAS:", "- Espesor 2 cm, canto recto pulido", "- Pileta Johnson Quadra 71 pegada de abajo",
                           "- 2 griferías monocomando", "- Anafe 4 hornallas 60 cm"], size=14,
           nums=["2", "71", "2", "4", "60"])
    p.save()


def v16():
    p = Plano(16, "a4", True, desc="U que ocupa toda la hoja, mezcla de unidades en la misma hoja (2,10 en m, 185 en cm, 60 sin unidad).")
    p.view(2.10, 1.85, 230, "c", margin=15)
    p.piece("Lado izq", 0, 0, 0.60, 1.85)
    p.piece("Fondo", 0.60, 0, 0.90, 0.60)
    p.piece("Lado der", 1.50, 0, 0.60, 1.85)
    p.cota_h(0, 2.10, 0, -10, "m,")
    p.cota_v(0, 1.85, 0, -12, "cm", rot=90)
    p.cota_v(0, 1.85, 2.10, 12, "cm", rot=90)
    p.cota_h(0.60, 1.50, 0.60, 12, "cm")
    p.cota_h(0, 0.60, 1.85, 12, "cm")
    p.cota_h(1.50, 2.10, 1.85, 12, "m,")
    p.zocalo(0, 0, 2.10, 0)
    p.zocalo(0, 0, 0, 1.85)
    p.zocalo(2.10, 0, 2.10, 1.85)
    p.label(1.05, 1.20, "Z en paredes, h 6 cm", size=10)
    p.no.append("6")
    p.save()


def v17():
    p = Plano(17, "a3", False, rot=270, desc="A3 vertical visible, mediabox apaisado + /Rotate 270; vanitory doble bacha 1,60 m con dos Ø y 'h=15'; zócalo con sufijo.")
    p.view(1.60, 0.50, 300, "c")
    p.piece("Vanitory", 0, 0, 1.60, 0.50)
    p.bacha(0.40, 0.25, 0.34, 0.30, diam_label="Ø38")
    p.bacha(1.20, 0.25, 0.34, 0.30, diam_label="Ø38")
    p.zocalo(0, 0, 1.60, 0)
    p.label(0.80, 0.08, "h=15", kind="no")
    p.cota_h(0, 1.60, 0.50, 45, "m_s,")
    p.cota_v(0, 0.50, 1.60, 30, "m_s,", rot=90)
    p.chain_h([0, 0.40, 1.20, 1.60], 0, -30, "cm_s")
    p.cajetin(p.W - 300, p.H - 120, 260, [("BAÑO", "Suite", False), ("FECHA", "28/11/26", True), ("ESCALA", "1:10", True)])
    p.save()


def v18():
    p = Plano(18, "a4", False, desc="L en cm con cotas verticales giradas 270 (arriba-abajo) y otra en 90; 'Z' en bordes; carátula abajo a la derecha.")
    p.view(2.45, 1.60, 170, "t", margin=70)
    p.piece("Tramo A", 0, 0, 2.45, 0.60)
    p.piece("Tramo B", 0, 0.60, 0.60, 1.00)
    p.pileta(1.20, 0.08, 0.70, 0.44)
    p.zocalo(0, 0, 2.45, 0, mark="Z", dy=-5)
    p.zocalo(0, 0, 0, 1.60, mark="Z", dx=-10, rot=90)
    p.cota_h(0, 2.45, 0, -25, "cm")
    p.cota_v(0, 1.60, 0, -30, "cm", rot=270)
    p.cota_v(0, 0.60, 2.45, 22, "cm", rot=90)
    p.cota_h(0, 0.60, 1.60, 20, "cm")
    p.cajetin(p.W - 240, p.H - 100, 200, [("FECHA", "30/11/2026", True), ("ESC", "1:20", True), ("HOJA", "1/1", True)])
    p.save()


def v19():
    p = Plano(19, "a0", True, desc="A0 en mm con tramo de 8300 (>6 m), retorno de 3400, prof. 650; vertical en 270; isla 2600x1100.")
    p.view(8.30, 3.40, 230, "c")
    p.fs = 22
    p.piece("Tramo largo", 0, 0, 8.30, 0.65)
    p.piece("Retorno", 7.65, 0.65, 0.65, 2.75)
    p.piece("Isla", 2.50, 2.30, 2.60, 1.10)
    p.anafe(1.20, 0.08, 0.80, 0.50)
    p.pileta(4.50, 0.08, 0.90, 0.48)
    p.cota_h(0, 8.30, 0, -60, "mm")
    p.cota_v(0, 3.40, 8.30, 60, "mm", rot=270)
    p.cota_v(0, 0.65, 0, -55, "mm", rot=270)
    p.cota_h(2.50, 5.10, 3.40, 55, "mm")
    p.cota_v(2.30, 3.40, 2.50, -55, "mm", rot=270)
    p.zocalo(0, 0, 8.30, 0)
    p.zocalo(8.30, 0, 8.30, 3.40)
    p.label(4.0, 1.50, "ZÓCALO 100 mm EN PAREDES / ISLA SIN ZÓCALO", size=24)
    p.no.append("100")
    p.cajetin(p.W - 900, p.H - 300, 820, [("OBRA", "Chacra 33 Funes", False), ("PLANO", "M-01", True),
                                         ("FECHA", "04/12/2026", True), ("ESCALA", "1:20", True)], size=26)
    p.no.append("33")
    p.save()


def v20():
    p = Plano(20, "a4", True, desc="Cuatro piezas sueltas con formatos mezclados ('1.50m', '0,90 m', '75 cm', '600'), carátula arriba-izquierda y muchos números no-cota (Ø40, h=10, 1:25, 12/10/26).")
    p.view(4.00, 1.20, 150, "b", margin=70)
    p.piece("Cocina", 0, 0, 1.50, 0.60)
    p.piece("Lavadero", 1.80, 0, 0.90, 0.55)
    p.piece("Baño", 3.00, 0, 0.75, 0.45)
    p.piece("Barra", 0, 0.95, 0.60, 0.40)
    p.bacha(3.375, 0.225, 0.28, 0.28, diam_label="Ø40")
    p.cota_h(0, 1.50, 0, -15, "m_s.")
    p.cota_v(0, 0.60, 1.50, 15, "m_s.", rot=0)
    p.cota_h(1.80, 2.70, 0, -15, "m_s,")
    p.cota_v(0, 0.55, 2.70, 15, "cm_s", rot=0)
    p.cota_h(3.00, 3.75, 0, -15, "cm_s")
    p.cota_v(0, 0.45, 3.75, 15, "cm_s", rot=90)
    p.cota_h(0, 0.60, 1.35, 15, "mm")
    p.cota_v(0.95, 1.35, 0, -15, "mm", rot=90)
    p.zocalo(3.00, 0, 3.75, 0)
    x, y = p.V(3.00, 0.45)
    p.text(x, y + 24, "Zócalo h=10", kind=None)
    p.no.append("h=10")
    p.cajetin(30, 30, 260, [("PLANO N°", "15", True), ("ESCALA", "1:25", True), ("FECHA", "12/10/26", True)])
    p.note(320, 40, ["Material: Silestone Tigris Sand 2 cm", "Pileta lavadero 50x40", "Baño: bacha redonda"],
           size=10, nums=["2", "50x40"])
    p.save()


if __name__ == "__main__":
    for fn in [v01, v02, v03, v04, v05, v06, v07, v08, v09, v10, v11, v12, v13, v14, v15, v16, v17, v18, v19, v20]:
        fn()
    print("ok")
