/**
 * ContextForm — grid de los 11 campos del paso 2 (mockup 01-A / 02-B).
 *
 * Estructura:
 *   - section-head + botón "Abrir chat"
 *   - banner ia-banner (estado A) o muted (estado B con N editados)
 *   - 3 grupos (Cliente · Proyecto · Material) con .ctx-group-head
 *   - .etable.cols-220-1fr-140-60 con 1 .row por campo
 *   - confirm-bar inferior con CTA "Confirmar y continuar a despiece"
 */
"use client";

import { MaterialesExtra } from "./MaterialesExtra";
import { PresupuestosDelPedido, siguientePendiente, useVariantes } from "./PresupuestosDelPedido";
import { usableBriefSummary } from "@/lib/contextBanner";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  confirmContext,
  saveContextAmbientes,
  streamChat,
  IS_REAL_API,
  ContextIncompleteError,
  type AmbienteContexto,
  type ContextConfirmInput,
  type ContextData,
  type ContextFaltante,
  type ContextResponse,
} from "@/lib/api";
import { ContextField } from "./ContextField";

// Maqueta: en producción solo estos campos se guardan y llegan al cálculo.
// Los demás se muestran de solo lectura (se corrigen por el chat).

export interface FieldDef {
  name: keyof ContextData;
  label: string;
  hint: string;
  type?: "text" | "boolean";
}

export interface Group {
  title: string;
  fields: FieldDef[];
}

// Exportado (Sprint 4 audit-copy-3-layer-state): fuente única de la
// estructura secciones/labels · el snapshot de [UI RENDER] del audit copy
// la reusa para garantizar que matchee el render real.
export const GROUPS: Group[] = [
  {
    title: "Cliente",
    fields: [
      { name: "cliente", label: "Cliente", hint: "arquitecta / razón social" },
      { name: "contacto", label: "Contacto", hint: "teléfono / email" },
      { name: "localidad", label: "Localidad", hint: "obra · ciudad" },
      { name: "plazo", label: "Plazo de entrega", hint: "desde confirmación de medidas" },
    ],
  },
  {
    title: "Proyecto",
    fields: [
      { name: "project", label: "Obra / Proyecto", hint: "título del sector en el PDF" },
      { name: "tipologia", label: "Tipología", hint: "cocina, baño, mesa, etc." },
      { name: "tipo_obra", label: "Tipo de obra", hint: "define colocación + flete" },
      { name: "material", label: "Material", hint: "piedra o engineered" },
    ],
  },
  {
    title: "Detalles",
    fields: [
      { name: "pileta", label: "Pileta", hint: "tipo + origen" },
      { name: "zocalo", label: "Zócalo", hint: "contra pared · si/no + alto" },
      { name: "regrueso", label: "Frentín / Regrueso", hint: "borde frontal grueso" },
      { name: "anafe", label: "Anafe", hint: "define MO ANAFE en paso 3", type: "boolean" },
    ],
  },
];

const PILETAS = ["Empotrada", "De apoyo", "Integrada", "Integrada a 45", "Integrada desagüe oculto", "No lleva"];

/** Datos que el presupuesto necesita sí o sí (los mismos que valida el backend). */
const REQUERIDOS: Array<{
  name: keyof ContextData;
  apiName: string;
  label: string;
  hint: string;
  type?: "text" | "boolean" | "opciones";
  opciones?: string[];
}> = [
  { name: "cliente", apiName: "client_name", label: "Cliente", hint: "arquitecta / razón social" },
  { name: "project", apiName: "project", label: "Obra", hint: "título del sector en el PDF" },
  {
    name: "material",
    apiName: "material",
    label: "Material",
    hint: "piedra o engineered, como figura en el catálogo",
  },
  {
    name: "localidad",
    apiName: "localidad",
    label: "Localidad",
    hint: "obra · ciudad (define el flete)",
  },
  { name: "anafe", apiName: "anafe", label: "Anafe", hint: "¿lleva anafe?", type: "boolean" },
  {
    name: "pileta",
    apiName: "pileta",
    label: "Pileta",
    hint: "tipo de pileta",
    type: "opciones",
    opciones: PILETAS,
  },
  {
    name: "zocalo",
    apiName: "zocalo",
    label: "Zócalo",
    hint: "contra pared · ¿lleva? ¿de cuánto?",
    type: "opciones",
    opciones: ["No lleva", "Sí, 5 cm", "Sí, 7 cm", "Sí, 10 cm"],
  },
];

function FaltaCampo({
  def,
  invalid,
  onCommit,
}: {
  def: (typeof REQUERIDOS)[number];
  invalid: boolean;
  onCommit: (value: string | boolean) => void;
}) {
  const [draft, setDraft] = useState("");
  const id = `falta-${def.name}`;
  return (
    <div data-testid={`context-falta-${def.name}`} style={{ display: "grid", gap: 4 }}>
      <label htmlFor={id} style={{ fontWeight: 600, fontSize: 14 }}>
        {def.label} <span style={{ fontWeight: 400, color: "var(--ink-mute)" }}>· {def.hint}</span>
      </label>
      {def.type === "opciones" ? (
        <div
          role="group"
          aria-label={def.label}
          style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
        >
          {(def.opciones ?? []).map((op) => (
            <button
              key={op}
              type="button"
              className="btn"
              style={{ minHeight: 44, minWidth: 88 }}
              data-testid={`context-falta-${def.name}-${op.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`}
              onClick={() => onCommit(op)}
            >
              {op}
            </button>
          ))}
        </div>
      ) : def.type === "boolean" ? (
        <div role="group" aria-label={def.label} style={{ display: "flex", gap: 8 }}>
          {[true, false].map((v) => (
            <button
              key={String(v)}
              type="button"
              className="btn"
              style={{ minHeight: 44, minWidth: 88 }}
              data-testid={`context-falta-${def.name}-${v ? "si" : "no"}`}
              onClick={() => onCommit(v)}
            >
              {v ? "Sí lleva" : "No lleva"}
            </button>
          ))}
        </div>
      ) : (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <input
            id={id}
            className="ctx-input"
            data-testid={`context-falta-input-${def.name}`}
            value={draft}
            maxLength={def.name === "project" ? 500 : 200}
            aria-invalid={invalid}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && draft.trim()) onCommit(draft.trim());
            }}
            style={{
              minHeight: 44,
              flex: "1 1 260px",
              background: "var(--bg-muted, #151a20)",
              color: "inherit",
              border: `1px solid ${invalid ? "var(--error)" : "var(--line, rgba(255,255,255,.2))"}`,
              borderRadius: 8,
              padding: "0 12px",
              font: "inherit",
            }}
          />
          <button
            type="button"
            className="btn"
            style={{ minHeight: 44 }}
            disabled={!draft.trim()}
            data-testid={`context-falta-save-${def.name}`}
            onClick={() => onCommit(draft.trim())}
          >
            Guardar
          </button>
        </div>
      )}
      {invalid && (
        <div style={{ color: "var(--error)", fontSize: 13 }}>
          Revisá este dato: el sistema no lo aceptó.
        </div>
      )}
    </div>
  );
}

const ZOCALOS = ["No lleva", "Sí, 5 cm", "Sí, 7 cm", "Sí, 10 cm"];

type RespAmb = { pileta?: string; zocalo?: string; anafe?: boolean };

/** Una fila por ambiente (cocina, baño…): cada uno lleva su propia pileta, zócalo y, si corresponde, anafe. */
function FilaAmbiente({
  amb,
  resp,
  invalid,
  completo,
  propias,
  onChange,
}: {
  amb: AmbienteContexto;
  resp: RespAmb;
  invalid: Set<string>;
  completo: boolean;
  propias?: RespAmb;
  onChange: (cambio: RespAmb) => void;
}) {
  // De dónde salió cada respuesta: lo que contestó el operador o lo que ya venía del pedido.
  const origen = (srv: "pileta" | "zocalo" | "anafe") =>
    resp[srv] === undefined ? null : (
      <span
        data-testid={`context-origen-${srv}-${amb.clave}`}
        style={{ marginLeft: 8, fontWeight: 400, fontSize: 12, color: "var(--ink-mute)" }}
      >
        {propias?.[srv] !== undefined ? "elegido por vos" : "del pedido"}
      </span>
    );
  const grupo = (srv: "pileta" | "zocalo", opciones: string[], etiqueta: string) => (
    <div data-testid={`context-falta-${srv}-${amb.clave}`} style={{ display: "grid", gap: 4 }}>
      <div style={{ fontWeight: 600, fontSize: 14 }}>
        {etiqueta}
        {origen(srv)}
        {invalid.has(`${srv}:${amb.clave}`) && (
          <span style={{ color: "var(--error)", fontWeight: 400 }}> · falta</span>
        )}
      </div>
      <div
        role="group"
        aria-label={`${etiqueta} · ${amb.etiqueta}`}
        style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
      >
        {opciones.map((op) => (
          <button
            key={op}
            type="button"
            className="btn"
            aria-pressed={resp[srv] === op}
            style={{
              minHeight: 44,
              minWidth: 88,
              ...(resp[srv] === op ? { outline: "2px solid var(--accent, #4ade80)" } : {}),
            }}
            data-testid={`context-falta-${srv}-${amb.clave}-${op.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`}
            onClick={() => onChange({ [srv]: op })}
          >
            {op}
          </button>
        ))}
      </div>
    </div>
  );
  return (
    <div
      data-testid={`context-ambiente-${amb.clave}`}
      style={{
        display: "grid",
        gap: 10,
        padding: "10px 0",
        borderTop: "1px solid var(--line, rgba(255,255,255,.12))",
      }}
    >
      <div style={{ fontWeight: 700 }}>
        {amb.etiqueta}{" "}
        <span style={{ fontWeight: 400, color: "var(--ink-mute)" }}>· {amb.piezas.join(", ")}</span>
        <span
          data-testid={`context-ambiente-estado-${amb.clave}`}
          style={{
            marginLeft: 8,
            fontWeight: 400,
            fontSize: 13,
            color: completo ? "var(--ok, #4ade80)" : "var(--warn, #f59e0b)",
          }}
        >
          {completo ? "✓ completo" : "⚠ falta contestar"}
        </span>
      </div>
      {amb.servicios.includes("pileta") && grupo("pileta", PILETAS, "Pileta")}
      {amb.servicios.includes("zocalo") && grupo("zocalo", ZOCALOS, "Zócalo")}
      {amb.servicios.includes("anafe") && (
        <div data-testid={`context-falta-anafe-${amb.clave}`} style={{ display: "grid", gap: 4 }}>
          <div style={{ fontWeight: 600, fontSize: 14 }}>
            Anafe
            {origen("anafe")}
            {invalid.has(`anafe:${amb.clave}`) && (
              <span style={{ color: "var(--error)", fontWeight: 400 }}> · falta</span>
            )}
          </div>
          <div
            role="group"
            aria-label={`Anafe · ${amb.etiqueta}`}
            style={{ display: "flex", gap: 8 }}
          >
            {[true, false].map((v) => (
              <button
                key={String(v)}
                type="button"
                className="btn"
                aria-pressed={resp.anafe === v}
                style={{
                  minHeight: 44,
                  minWidth: 88,
                  ...(resp.anafe === v ? { outline: "2px solid var(--accent, #4ade80)" } : {}),
                }}
                data-testid={`context-falta-anafe-${amb.clave}-${v ? "si" : "no"}`}
                onClick={() => onChange({ anafe: v })}
              >
                {v ? "Sí lleva" : "No lleva"}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

interface Props {
  quoteId: string;
  context: ContextResponse;
  briefSummary: string | null;
  isDirty: boolean;
  editedCount: number;
  saving: boolean;
  fieldError?: string | null;
  onUpdateField: <K extends keyof ContextData>(key: K, value: ContextData[K]) => void;
  onOpenChat: () => void;
  /** Corregir un campo de solo lectura: abre el chat apuntando a ese campo. */
  chatOpen: boolean;
}

export function ContextForm({
  quoteId,
  context,
  briefSummary,
  isDirty,
  editedCount,
  saving,
  fieldError,
  onUpdateField,
  onOpenChat,
  chatOpen,
}: Props) {
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [serverFaltantes, setServerFaltantes] = useState<ContextFaltante[]>([]);
  // Datos obligatorios: la IA ya los infirió del brief y del plano. Solo se piden los que no
  // aparecieron en ninguno de los dos (valor vacío, o anafe sin contestar).
  // Con 2 o más ambientes (cocina y baño…) pileta, zócalo y anafe se contestan por ambiente.
  const ambientes = context.ambientes ?? [];
  const porAmbiente = ambientes.length >= 2;
  const anafeEnAmbientes = porAmbiente && ambientes.some((a) => a.servicios.includes("anafe"));
  // Lo contestado por ambiente se recuerda al recargar o cambiar de presupuesto (hasta confirmar).
  const claveAmb = `ctx-amb:${quoteId}`;
  const [respAmb, setRespAmbEstado] = useState<Record<string, RespAmb>>(() => {
    try {
      return typeof window === "undefined"
        ? {}
        : JSON.parse(window.sessionStorage.getItem(claveAmb) ?? "{}");
    } catch {
      return {};
    }
  });
  const variantes = useVariantes(quoteId);
  const siguiente = siguientePendiente(variantes, quoteId);
  // Guarda en el servidor, al tocar, lo contestado de un ambiente (y se lo pasa a los otros presupuestos del pedido).
  const guardarAmbiente = (clave: string, cambio: RespAmb) => {
    if (!IS_REAL_API) return;
    saveContextAmbientes(quoteId, [{ clave, ...cambio }]).catch(() => undefined);
  };
  const setRespAmb = (fn: (prev: Record<string, RespAmb>) => Record<string, RespAmb>) =>
    setRespAmbEstado((prev) => {
      const next = fn(prev);
      try {
        window.sessionStorage.setItem(claveAmb, JSON.stringify(next));
      } catch {
        /* sin almacenamiento: queda en memoria */
      }
      return next;
    });
  // Otros materiales para las mismas piezas: cada uno genera su propio presupuesto al confirmar.
  const [materialesExtra, setMaterialesExtra] = useState<string[]>([]);
  const respDe = (a: AmbienteContexto): RespAmb => ({
    ...a.respuestas,
    ...(respAmb[a.clave] ?? {}),
  });
  const faltanAmb = new Set<string>();
  if (porAmbiente) {
    for (const a of ambientes) {
      const r = respDe(a);
      if (a.servicios.includes("pileta") && !r.pileta) faltanAmb.add(`pileta:${a.clave}`);
      if (a.servicios.includes("zocalo") && !r.zocalo) faltanAmb.add(`zocalo:${a.clave}`);
      if (a.servicios.includes("anafe") && r.anafe === undefined) faltanAmb.add(`anafe:${a.clave}`);
    }
  }
  // Con 2 o más ambientes esas filas viven en las tarjetas de cada ambiente (la tipología la dicen las tarjetas).
  const ocultoPorAmbiente = (name: string) =>
    porAmbiente &&
    (name === "pileta" ||
      name === "zocalo" ||
      name === "tipologia" ||
      (name === "anafe" && anafeEnAmbientes));
  const faltan = REQUERIDOS.filter((r) => {
    if (
      porAmbiente &&
      (r.name === "pileta" || r.name === "zocalo" || (r.name === "anafe" && anafeEnAmbientes))
    )
      return false;
    const f = context[r.name];
    if (r.type === "boolean") return f.origin === "FALTA" && f.edited !== true;
    // Material que no se pudo identificar con seguridad: se pregunta entre los más parecidos.
    if (r.name === "material" && f.opciones?.length && f.edited !== true) return true;
    return !String(f.value ?? "").trim();
  }).map((r) => {
    const f = context[r.name];
    return r.name === "material" && f.opciones?.length
      ? {
          ...r,
          type: "opciones" as const,
          opciones: f.opciones,
          hint: `no sé cuál es «${f.value ?? ""}» · elegí uno`,
        }
      : r;
  });
  const pendientesMaterial = faltan.some((r) => r.name === "material");
  const marcados = new Set(serverFaltantes.map((f) => f.campo));
  const marcadosAmb = new Set(
    serverFaltantes.filter((f) => f.ambiente).map((f) => `${f.campo}:${f.ambiente}`),
  );
  const pendientes = faltan.length + faltanAmb.size;
  const nombreSrv: Record<string, string> = { pileta: "pileta", zocalo: "zócalo", anafe: "anafe" };
  const faltanAmbTexto = Array.from(faltanAmb).map((k) => {
    const [srv, clave] = k.split(":");
    const a = ambientes.find((x) => x.clave === clave);
    return `${nombreSrv[srv] ?? srv} de ${(a?.etiqueta ?? clave).toLowerCase()}`;
  });

  // Sub-PR sprint-4/despiece-real-wire · cierra el gap del botón confirmar.
  // Antes: solo `router.push(/despiece)` · no triggereaba el segundo agent
  // call · `context_analysis_pending` quedaba sin promover a
  // `verified_context_analysis` · useDespiece mostraba status="failed".
  //
  // Ahora: POST /chat con prefijo `[CONTEXT_CONFIRMED]` (agent.py:1956
  // ya lo procesa) · drain del SSE para esperar persistencia · DESPUÉS
  // navegar a /despiece. Payload `{answers: []}` mínimo (text-only no
  // tiene pending_answers · agent las skip si _is_text_dispiece).
  function datosParaConfirmar(): ContextConfirmInput {
    const t = (v: unknown) => (typeof v === "string" && v.trim() ? v.trim() : undefined);
    const anafe = context.anafe;
    return {
      client_name: t(context.cliente.value),
      project: t(context.project.value),
      material: t(context.material.value),
      localidad: t(context.localidad.value),
      plazo: t(context.plazo.value),
      tipo_obra: context.tipo_obra.value,
      ...(materialesExtra.length ? { materiales_extra: materialesExtra } : {}),
      ...(porAmbiente
        ? {
            ambientes: ambientes.map((a) => ({
              clave: a.clave,
              ...(respDe(a).pileta ? { pileta: respDe(a).pileta } : {}),
              ...(respDe(a).zocalo ? { zocalo: respDe(a).zocalo } : {}),
              ...(respDe(a).anafe !== undefined ? { anafe: respDe(a).anafe } : {}),
            })),
            // Con un solo ambiente que lleva anafe, sigue siendo una respuesta común.
            ...(!anafeEnAmbientes && !(anafe.origin === "FALTA" && anafe.edited !== true)
              ? { anafe: anafe.value }
              : {}),
          }
        : {
            pileta: t(context.pileta.value),
            zocalo: t(context.zocalo.value),
            ...(anafe.origin === "FALTA" && anafe.edited !== true ? {} : { anafe: anafe.value }),
          }),
    };
  }

  // Confirmar el Paso 2: primero el backend valida que estén TODOS los datos obligatorios (si falta
  // alguno responde cuáles y no guarda nada); recién después se promueve el contexto y se pasa al despiece.
  async function handleConfirm(destino: "despiece" | "siguiente" = "despiece") {
    setConfirming(true);
    setConfirmError(null);
    setServerFaltantes([]);
    try {
      await confirmContext(quoteId, datosParaConfirmar());
      const payload = JSON.stringify({ answers: [] });
      const stream = streamChat(quoteId, `[CONTEXT_CONFIRMED]${payload}`, "contexto", {
        flow: true,
      });
      const reader = stream.getReader();
      let rechazo: string | null = null;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value?.type === "text" && value.content?.startsWith("Faltan datos del contexto"))
          rechazo = value.content;
      }
      if (rechazo) throw new Error(rechazo);
      router.push(
        destino === "siguiente" && siguiente
          ? `/quotes/${siguiente.v.id}/contexto`
          : `/quotes/${quoteId}/despiece`,
      );
    } catch (err) {
      if (err instanceof ContextIncompleteError) {
        setServerFaltantes(err.faltantes);
        setConfirmError("Faltan datos para seguir. Completá los marcados.");
      } else {
        setConfirmError(err instanceof Error ? err.message : "Error al confirmar contexto");
      }
      setConfirming(false);
    }
  }

  return (
    <div className="col" data-testid="context-form" data-state={isDirty ? "B" : "A"}>
      <div className="section-head">
        <div>
          <div className="meta">Paso 2 de 5 · Contexto</div>
          <h2>Contexto del presupuesto</h2>
        </div>
        <div className="right">
          {!chatOpen && (
            <button
              type="button"
              className="btn ghost"
              onClick={onOpenChat}
              data-testid="open-chat"
            >
              Abrir chat con Valentina
            </button>
          )}
        </div>
      </div>

      {/* Banner: cambia copy según pristine/dirty */}
      <div className={`ia-banner${isDirty ? " muted" : ""}`} data-testid="context-banner">
        <div className="vbubble" />
        <div className="text">
          {isDirty ? (
            <>
              Editaste {editedCount} campo{editedCount === 1 ? "" : "s"}.{" "}
              {IS_REAL_API
                ? "Los cambios se guardan al editar cada campo."
                : "Los cambios se aplican al cálculo del paso 3."}
              <div className="sub">
                Click en cualquier campo para seguir editando · ✏ marca los editados
              </div>
            </>
          ) : pendientes > 0 ? (
            <>
              <em>Valentina</em> extrajo del brief y del plano
              {usableBriefSummary(briefSummary)
                ? `: ${usableBriefSummary(briefSummary)}`
                : " todo lo que pudo"}
              . Solo te pido {pendientes === 1 ? "el dato" : "los datos"} que no aparecían.
              <div className="sub">
                El resto ya está cargado abajo: revisalo y editá lo que haga falta.
              </div>
            </>
          ) : (
            <>
              {usableBriefSummary(briefSummary) ? (
                <>
                  <em>Valentina</em> extrajo del brief: {usableBriefSummary(briefSummary)}. Revisalo
                  y editá lo que haga falta.
                </>
              ) : (
                <>
                  <em>Valentina</em> extrajo los datos del brief. Revisalos y editá lo que haga
                  falta.
                </>
              )}
              <div className="sub">
                {IS_REAL_API
                  ? "Tocá cualquier campo para editarlo (Tab/Enter confirma · Esc cancela)."
                  : "Click en cualquier campo para editar · Tab/Enter confirma · Esc cancela"}
              </div>
            </>
          )}
        </div>
      </div>

      {fieldError && (
        <div
          role="alert"
          className="error-msg"
          data-testid="context-field-error"
          style={{ color: "var(--color-error, #c33)", fontSize: 13 }}
        >
          {fieldError}
        </div>
      )}

      {(pendientes > 0 || serverFaltantes.length > 0) && (
        <section
          role="alert"
          className="missing-required"
          data-testid="context-missing"
          aria-labelledby="ctx-missing-title"
          style={{ display: "grid", gap: 10 }}
        >
          <div id="ctx-missing-title" className="mr-title">
            ⚠ Para seguir necesito {pendientes === 1 ? "este dato" : "estos datos"}
          </div>
          <div className="mr-text">
            No aparecen en el brief ni en el plano. El resto ya está cargado abajo: revisalo si
            querés.
          </div>
          {faltan
            .filter((r) => r.name !== "material")
            .map((r) => (
              <FaltaCampo
                key={r.name}
                def={r}
                invalid={marcados.has(r.apiName)}
                onCommit={(v) => onUpdateField(r.name, v as ContextData[typeof r.name])}
              />
            ))}
          {faltanAmb.size > 0 && (
            <div className="mr-text" data-testid="context-missing-ambientes">
              Faltan datos de los ambientes (abajo): {faltanAmbTexto.join(", ")}.
            </div>
          )}
          {serverFaltantes
            .filter((f) => !f.ambiente && !faltan.some((r) => r.apiName === f.campo))
            .map((f) => (
              <div
                key={f.code}
                data-testid={`context-server-error-${f.campo}`}
                style={{ color: "var(--error)", fontSize: 14 }}
              >
                {f.mensaje}
              </div>
            ))}
        </section>
      )}

      <section data-testid="context-material" style={{ display: "grid", gap: 8 }}>
        <div className="ctx-group-head">
          <span>Material de este presupuesto</span>
          <span className="ctx-count">
            vale para {porAmbiente ? "todos los ambientes de abajo" : "las piezas"}
          </span>
        </div>
        {faltan.some((r) => r.name === "material") ? (
          faltan
            .filter((r) => r.name === "material")
            .map((r) => (
              <FaltaCampo
                key={r.name}
                def={r}
                invalid={marcados.has(r.apiName)}
                onCommit={(v) => onUpdateField(r.name, v as ContextData[typeof r.name])}
              />
            ))
        ) : (
          <MaterialesExtra
            principal={String(context.material.value ?? "")}
            candidatos={[]}
            extras={materialesExtra}
            onChange={setMaterialesExtra}
          />
        )}
      </section>

      {porAmbiente && (
        <section data-testid="context-ambientes" style={{ display: "grid", gap: 4 }}>
          <div className="ctx-group-head">
            <span>Ambientes · pileta, zócalo y anafe de cada uno</span>
            <span className="ctx-count">
              {ambientes.length - new Set(Array.from(faltanAmb).map((k) => k.split(":")[1])).size}{" "}
              de {ambientes.length} completos
            </span>
          </div>
          {ambientes.map((a) => (
            <FilaAmbiente
              key={a.clave}
              amb={a}
              resp={respDe(a)}
              invalid={new Set(Array.from(faltanAmb).filter((k) => marcadosAmb.has(k)))}
              completo={!Array.from(faltanAmb).some((k) => k.endsWith(`:${a.clave}`))}
              propias={respAmb[a.clave]}
              onChange={(cambio) => {
                setRespAmb((prev) => ({
                  ...prev,
                  [a.clave]: { ...(prev[a.clave] ?? {}), ...cambio },
                }));
                guardarAmbiente(a.clave, cambio);
              }}
            />
          ))}
        </section>
      )}

      <PresupuestosDelPedido
        quoteId={quoteId}
        materialActual={String(context.material.value ?? "")}
        extras={materialesExtra}
        variants={variantes}
      />

      {GROUPS.map((group) => (
        <div key={group.title}>
          <div className="ctx-group-head">
            <span>
              {porAmbiente && group.title === "Detalles" ? "Para todo el presupuesto" : group.title}
            </span>
            <span className="ctx-count">
              {group.fields.filter((f) => !ocultoPorAmbiente(f.name)).length} campos
            </span>
          </div>
          <div className="etable cols-220-1fr-140-60 mb-16">
            <div className="colh">
              <div>Campo</div>
              <div>Valor</div>
              <div>Origen</div>
              <div />
            </div>
            {group.fields
              .filter((f) => !ocultoPorAmbiente(f.name))
              .map((f) => (
                <ContextField
                  key={f.name}
                  name={f.name}
                  label={f.label}
                  hint={f.hint}
                  type={f.type}
                  maxLength={f.name === "project" ? 500 : undefined}
                  field={context[f.name]}
                  originLabel={
                    f.name === "project" && context.project.origin === "INFERIDO"
                      ? "SUGERIDO"
                      : undefined
                  }
                  onCommit={(value) => onUpdateField(f.name, value as ContextData[typeof f.name])}
                />
              ))}
          </div>
        </div>
      ))}

      <div className="confirm-bar">
        <div className="summary">
          {saving ? (
            <span className="font-mono" style={{ fontSize: 12 }}>
              guardando…
            </span>
          ) : isDirty ? (
            <>
              <strong>{editedCount}</strong> campo{editedCount === 1 ? "" : "s"} editado
              {editedCount === 1 ? "" : "s"} · listo para despiece
            </>
          ) : (
            <>Contexto extraído por Valentina · listo para despiece</>
          )}
        </div>
        <button
          type="button"
          className="btn primary"
          data-testid="confirm-context"
          onClick={() => handleConfirm("despiece")}
          disabled={confirming || saving || pendientes > 0}
          title={
            pendientes > 0
              ? `Falta: ${[...faltan.map((f) => f.label), ...faltanAmbTexto].join(", ")}`
              : undefined
          }
        >
          {confirming ? "Confirmando…" : "Confirmar y continuar a despiece →"}
        </button>
        {siguiente && (
          <button
            type="button"
            className="btn"
            style={{ marginLeft: 8 }}
            data-testid="confirm-context-siguiente"
            onClick={() => handleConfirm("siguiente")}
            disabled={confirming || saving || pendientes > 0}
            title="Confirma este presupuesto y abre el siguiente del pedido, que ya tiene cargado lo que contestaste"
          >
            Confirmar y seguir con el {siguiente.letra} →
          </button>
        )}
        {pendientes > 0 && (
          <div
            data-testid="context-confirm-reason"
            style={{ marginTop: 8, fontSize: 13, color: "var(--ink-mute)" }}
          >
            Para continuar completá: {[...faltan.map((f) => f.label), ...faltanAmbTexto].join(", ")}
            .
          </div>
        )}
        {confirmError && (
          <div
            className="error-msg"
            data-testid="confirm-context-error"
            style={{ color: "var(--color-error, #c33)", marginTop: 8, fontSize: 13 }}
          >
            {confirmError}
          </div>
        )}
      </div>
    </div>
  );
}
