# Checklist · CÁLCULO y SERVICIOS
Comparar con `scripts/golden_expected.py`. Cada servicio pedido en el brief debe aparecer con la cantidad correcta; ninguno que no se pidió.
## Material
- [ ] **K1 (CRÍTICO)** Material del cálculo = material del presupuesto (con variante Leather/Fiamatado si se pidió); precio USD/m² del catálogo.
- [ ] **K2 (CRÍTICO)** m² de material = suma de piezas del despiece (+ regrueso 0,05 m²/ml si corresponde); merma/sobrante según la regla del material.
- [ ] **K3 (CRÍTICO)** Descuento (5% arquitecta) solo sobre material, no sobre mano de obra ni flete; lo pidió el operador.
## Servicios (mano de obra)
- [ ] **S1 (CRÍTICO)** Pileta: producto del modelo pedido (Luxor S171, O340L…) con cantidad y precio del catálogo **+** agujero y pegado; pileta de apoyo = agujero de apoyo (no pegado).
- [ ] **S2 (CRÍTICO)** Pegados = total de piletas (varios modelos suman).
- [ ] **S3 (CRÍTICO)** Anafe: agujero × cantidad pedida.
- [ ] **S4 (CRÍTICO)** Tomas de corriente: solo con alzada y × cantidad pedida; si no hay alzada, aviso claro.
- [ ] **S5 (CRÍTICO)** Regrueso por ml: «Mano de obra regrueso x ml» × 6,50, y suma m² al material. No aparece como pieza ni como faldón.
- [ ] **S6 (CRÍTICO)** Faldón: «Armado frentín» = ml de las piezas faldón × cantidad; **Corte 45 = 2 × ml**.
- [ ] **S7 (CRÍTICO)** Colocación: m² correctos (incluye faldón), mínimo 1 m² por ambiente solo si hay ambientes separados.
- [ ] **S8 (CRÍTICO)** **Flete** a la localidad pedida (Funes): línea con precio; el total lo incluye. `skip_flete` solo si el operador dijo «retira/sin flete».
- [ ] **S9** Pulido y otros servicios del brief, si los hay.
## Totales y pantalla
- [ ] **K4 (CRÍTICO)** Total ARS (MO + flete) y USD (material) = suma de las líneas mostradas. Con IVA «Desglose IVA» coherente (×1,21).
- [ ] **K5** Sin líneas con guiones (`—`) donde debería haber precio; sin «Vigencia días» sin número.
- [ ] **K6** El encabezado (material, m²) se actualiza con el cálculo.
- [ ] **K7** «Re-calcular» y el cambio Particular/Edificio no rompen ni pierden datos.
- [ ] **K8** El cálculo no depende de que el modelo «se acuerde»: repetirlo da lo mismo (determinismo).
