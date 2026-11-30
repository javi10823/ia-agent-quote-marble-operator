/**
 * Número de pieza que ve el operador en la columna «#» del despiece.
 *
 * El id interno de una pieza armada desde texto es `t2` y el de sus zócalos / faldones
 * `t2-z1` / `t2-f1`: no dice nada. Se muestran como `2`, `2.z1` y `2.f1`. Las piezas agregadas a
 * mano (`manual_2`, `manual_2-z1`) llevan un «+» (`+2`, `+2.z1`) para no mezclarlas con las del
 * pedido, y para que el id largo no se pise con el nombre. Cualquier otro id (R1, PRES-…) se deja igual.
 */
export function displayPieceNumber(id: string): string {
  const manual = id.match(/^manual_(\d+)(?:-([zf])(\d+))?$/i);
  if (manual) return manual[2] ? `+${manual[1]}.${manual[2].toLowerCase()}${manual[3]}` : `+${manual[1]}`;
  const main = id.match(/^t(\d+)$/i);
  if (main) return main[1];
  const sub = id.match(/^t(\d+)-([zf])(\d+)$/i);
  if (sub) return `${sub[1]}.${sub[2].toLowerCase()}${sub[3]}`;
  return id;
}
