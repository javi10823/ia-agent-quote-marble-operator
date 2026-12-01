# Demo video · final narration (2026-12-01, v2)

Video: `Valentina-demo.mp4` (4:09, 1920×1080, voz OpenAI gpt-4o-mini-tts "ash" a 1.08×, subtítulos en inglés quemados; `Valentina-demo.en.srt` aparte).
Grabado contra producción: brief de texto (presupuesto 3e990d31, 3 variantes) y un plano en PDF de solo imagen (presupuesto bd318d75), sin ninguna corrección del operador.

Medido en la grabación: brief → 3 presupuestos en 21 s; despiece → cálculo en 27 s; PDF generado en 20 s; total $1.197.829 + USD 4.829 (= golden); auditoría del Silestone: 21 eventos, 18.331 / 1.066 tokens, USD 0,3957. Plano: 280×62 + 118×62 (2,47 m²) leído sin tocar nada, 2.ª pata en VERIFICAR (medida derivada).
Cifras del operador (no medidas): 30–60 min → menos de 5 por presupuesto complejo; 60+ presupuestos por mes.

| # | Narración |
|---|---|
| 01 | This is Valentina, a quoting agent running in production at a marble workshop. Before I touch the screen, here is how it's built, because the interesting part is where we chose not to use AI. |
| 02 | One rule drives the architecture: the model reasons, the code calculates. Claude reads the brief and the blueprint, and explains its decisions. It never produces a price. Prices come from versioned catalogs, through a tool call. Square meters, labor, tax and totals come from a deterministic calculator. And the PDF, from a fixed template. |
| 03 | The agent itself is a plain loop. Claude streams, calls a tool, reads the result, and continues, capped at fifteen iterations. The system prompt carries the business rules and is cached, so each turn only pays for what changed. |
| 04 | Models are routed by task. Haiku parses context, cheaply. Sonnet runs the agent loop. Opus is called only for vision, when a blueprint has to be read, and a second, independent pass checks the measurements. |
| 05 | Models fail in specific ways, so every failure we saw in production became a guard in code. A retry limit, so the model can't invent values to get past a validator. Authority rules: discounts and freight come from the operator's words, never from the model. Over twenty-seven hundred backend tests hold that line. |
| 06 | Here is a real-shaped request: one client, three rooms, three materials, a dozen services. I paste it as plain text. |
| 07 | Twenty seconds later, it's three quotes, one per material. The model only groups line numbers. Code checks that every line lands in exactly one group, so nothing is rewritten, and nothing is lost. |
| 08 | Context is extracted, and every field is editable in place. What's missing is flagged, not guessed. |
| 09 | This is the human checkpoint: six pieces, exactly as briefed. Any correction asks for a reason, and that log is our evaluation data for where the model gets it wrong. |
| 10 | From here on, no AI. Every line traces to a catalog entry and a formula, and the total matches our golden test to the peso. Freight is charged once per job, across the three quotes. |
| 11 | I can ask why a line is there. A question is answered, not executed: when the message is a question, the tools that modify the quote are removed from the model's toolset. That's enforced in code, not in the prompt. |
| 12 | One click renders the PDF and the spreadsheet, and files them in Drive. |
| 14 | Every model turn and every tool call lands in an audit trail. This quote: twenty-one events, eighteen thousand tokens, forty cents in model calls. And its input is only the kitchen lines, after the split. |
| 13 | Second case: no measurements in the text, just a scanned drawing. The model has only pixels. It reads the outer dimensions, two hundred eighty centimeters and one hundred eighty, with a depth of sixty-two, and counts the corner of the L once, so the second leg is one hundred eighteen. Because that number is derived, it's marked verify, and the operator checks it against the drawing. Then the rules run in code: this granite never carries waste, and the client supplies the sink. |
| 15 | In production, complex quotes that took thirty to sixty minutes now take under five. And the workshop issues more than sixty quotes a month, so that's dozens of hours back. |
| 16 | AI where language and vision are needed. Code wherever a number has to be right. |
