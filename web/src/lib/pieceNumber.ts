/**
 * Número de pieza que ve el operador en la columna «#» del despiece.
 *
 * El id interno de una pieza armada desde texto es `t2` y el de sus zócalos / faldones
 * `t2-z1` / `t2-f1`: no dice nada. Se muestran como `2`, `2.z1` y `2.f1`. Cualquier otro id
 * (R1, PRES-…) se deja igual.
 */
export function displayPieceNumber(id: string): string {
  const main = id.match(/^t(\d+)$/i);
  if (main) return main[1];
  const sub = id.match(/^t(\d+)-([zf])(\d+)$/i);
  if (sub) return `${sub[1]}.${sub[2].toLowerCase()}${sub[3]}`;
  return id;
}
