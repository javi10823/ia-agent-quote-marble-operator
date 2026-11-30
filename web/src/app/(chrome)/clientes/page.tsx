/**
 * Clientes · placeholder · Sprint 4 sidebar-and-navigation-fix.
 *
 * Cierra ruta 404. Backend no expone CRUD de clientes todavía · sub-PR
 * posterior agrega endpoints + vista.
 */
export default function ClientesPage() {
  return (
    <>
      <div className="topbar">
        <div className="crumbs">
          <span className="now">Clientes</span>
        </div>
      </div>
      <div className="body" data-testid="clientes-placeholder">
        <p>La gestión de clientes todavía no está disponible.</p>
        <p style={{ color: "var(--ink-mute)", fontSize: 12, marginTop: 8 }}>
          Por ahora el cliente se carga en cada presupuesto, en el paso Contexto.
        </p>
      </div>
    </>
  );
}
