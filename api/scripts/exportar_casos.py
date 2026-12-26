"""Baja el ZIP anonimizado de casos de la IA (GET /api/admin/casos/export).

Uso (desde api/):
    CASOS_URL=https://<api> CASOS_USUARIO=... CASOS_CLAVE=... \\
        python scripts/exportar_casos.py [--desde 2026-12-01] [--hasta 2026-12-31] [--planos] [--salida casos.zip]

La sesión sale de las variables de entorno (nunca por argumentos, para que no queden en el historial).
Uso interno: con --planos los PDF pueden traer nombre y dirección en la carátula.
"""
import argparse
import os
import sys
from datetime import date

import httpx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desde")
    ap.add_argument("--hasta")
    ap.add_argument("--planos", action="store_true", help="incluir los planos (JPG/PNG sin EXIF; PDF tal cual)")
    ap.add_argument("--salida", default=f"casos-ia-{date.today().isoformat()}.zip")
    a = ap.parse_args(argv)

    url = os.environ.get("CASOS_URL", "").rstrip("/")
    usuario, clave = os.environ.get("CASOS_USUARIO"), os.environ.get("CASOS_CLAVE")
    if not (url and usuario and clave):
        print("Faltan CASOS_URL, CASOS_USUARIO o CASOS_CLAVE en el entorno.", file=sys.stderr)
        return 2
    params = {"planos": "si" if a.planos else "no"}
    if a.desde:
        params["desde"] = a.desde
    if a.hasta:
        params["hasta"] = a.hasta
    with httpx.Client(base_url=url, timeout=600) as c:
        r = c.post("/api/auth/login", json={"username": usuario, "password": clave})
        if r.status_code != 200:
            print(f"Login falló: HTTP {r.status_code}", file=sys.stderr)
            return 1
        token = r.json().get("token")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        with c.stream("GET", "/api/admin/casos/export", params=params, headers=headers) as resp:
            if resp.status_code != 200:
                print(f"Export falló: HTTP {resp.status_code}", file=sys.stderr)
                return 1
            with open(a.salida, "wb") as f:
                for bloque in resp.iter_bytes():
                    f.write(bloque)
    print(f"Listo: {a.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
