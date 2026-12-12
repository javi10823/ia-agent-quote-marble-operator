# Banco de briefs (texto, sin plano)

Dos partes, a propósito separadas:

1. **Determinística, en la CI:** `api/tests/bench_briefs/`. Sin modelo, sin gasto. Cada expectativa (obra, material, anafe, flete,
   alternativas, localidades…) es un test con nombre propio y hay un % global (piso 95 %). Probada con mutantes: apagar un arreglo
   hace fallar el banco. Para agregar un caso: sumá el brief a `briefs_data.py` y sus expectativas a `CHEQUEOS`.
2. **Con el modelo real, a mano:** estos scripts corren el flujo completo (`POST /quotes/{id}/chat`, `/context/confirm`, cálculo)
   sobre SQLite en memoria. Gastan API de Anthropic (≈ USD 1 por 3 casos): `run_full.py` corta si pasa de un tope y frena ante un
   error de límite. Correrlo antes de cambios grandes al flujo de texto, no en cada PR.

```bash
cd api && python scripts/bench_briefs/run_full.py   # lee ANTHROPIC_API_KEY de api/.env; salidas en scripts/bench_briefs/out/
```

No mezclar con el banco de planos (`bench-planos/`): ese mide lectura de planos y es el del piso de eficiencia global del 95 %.
Hallazgos conocidos sin arreglar (11/12/2026): pileta mezclada entre sectores, faldón sobre los lados de las patas, Corte 45 en la
unión tapa-pata (decide el taller), frentín en Purastone (las reglas se contradicen).
