"use client";

/**
 * Stepper v2 — los 5 pasos del flow.
 *
 * Reusa clases legacy `.stepper`, `.step`, `.step.done`, `.step.now`
 * y `.n` de operator-shared.css.
 *
 * Sprint 2: usa `usePathname()` para detectar el paso actual de la
 * URL. NO interactivo — los `<div>` no son `<Link>` todavía. Click
 * handlers + navigation real vienen en sub-PRs siguientes.
 *
 * Lógica de estados (igual que `chrome.js` legacy):
 *   - paso < currentStep ⇒ `.done` (✓ verde)
 *   - paso === currentStep ⇒ `.now` (celeste, número visible)
 *   - paso > currentStep ⇒ pendiente (sin clase, número mute)
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { STEPS, getCurrentStep, type StepId } from "@/lib/mocks/canonicalQuote";
import { progressOrder } from "@/lib/quoteProgress";

export function Stepper({ status }: { status?: string }) {
  const pathname = usePathname() ?? "";
  const currentStep: StepId = getCurrentStep(pathname);
  const currentOrder = STEPS.find((s) => s.id === currentStep)?.order ?? 1;
  // Un presupuesto ya validado tiene todos los pasos hechos aunque estés mirando uno anterior.
  const progress = progressOrder(status);
  const quoteId = pathname.match(/^\/quotes\/([^/]+)/)?.[1] ?? null;

  return (
    <nav className="stepper" data-current-step={currentStep}>
      {STEPS.map((step) => {
        const isNow = step.order === currentOrder;
        const isDone = !isNow && (step.order < currentOrder || step.order <= progress);
        const cls = ["step", isDone ? "done" : "", isNow ? "now" : ""].filter(Boolean).join(" ");
        const inner = (
          <>
            <span className="n">{isDone ? "" : step.order}</span>
            <span>{step.label}</span>
          </>
        );
        // Los pasos ya hechos se pueden abrir para volver a ellos.
        return isDone && quoteId ? (
          <Link
            key={step.id}
            href={`/quotes/${quoteId}/${step.id}`}
            className={cls}
            data-step={step.id}
            style={{ textDecoration: "none", color: "inherit" }}
          >
            {inner}
          </Link>
        ) : (
          <div key={step.id} className={cls} data-step={step.id}>
            {inner}
          </div>
        );
      })}
    </nav>
  );
}
