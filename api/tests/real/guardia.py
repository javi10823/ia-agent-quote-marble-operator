"""Guardia de gasto del runner con el modelo real. Sin dependencias nuevas; no importa `app` al cargarse.

Qué protege (cada cosa tiene su test y su mutante en test_guardia.py):
- clave solo del entorno, con forma de clave real y con `--gastar` (verificar_permiso);
- tope duro por corrida (USD 3) y por mes (USD 15 en total, archivo común a todos los worktrees);
- antes de cada llamada se RESERVA el peor caso; si no entra, la llamada NO sale;
- un solo runner a la vez (flock) y reservas colgadas de una corrida muerta cuentan como gastadas;
- reintentos acotados ante 429/529 y corte inmediato ante error de crédito;
- los reportes se escriben sin nada con forma de clave.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import fcntl
import json
import math
import os
import re
import tempfile
import time
import uuid
from pathlib import Path

TOPE_CORRIDA_MAX = 3.0        # USD por corrida (decisión del dueño)
TOPE_MES = 15.0               # USD por mes, sumando todas las corridas de todos los worktrees
MINIMO_DISPONIBLE = 0.50      # con menos que esto en el mes, el runner se niega
TOPE_CASO_USD = 0.60          # un caso que pasa de esto se corta
MAX_LLAMADAS_CASO = 12        # un caso con más llamadas que esto se corta
MAX_REINTENTOS_LIMITE = 2     # la guardia reintenta hasta 2 veces (3 intentos) ante 429/529
LIMITES_SEGUIDOS_PARA_CORTAR = 3
DIVISOR_TOKENS = 3            # caracteres por token que se usa para la reserva (conservador) [H]
MODELOS_PERMITIDOS = ("claude-sonnet-4-6", "claude-haiku-4-5")   # por prefijo; Opus y Sonnet 5.5 no (sin tarifa verificada)
CLAVES_FALSAS = ("", "x", "sk-test-fake-key")
HOST_PERMITIDO = "api.anthropic.com"
URL_BASE_PERMITIDA = ("", "https://api.anthropic.com", "https://api.anthropic.com/")


class Rechazo(Exception):
    """El runner se niega a arrancar (clave, permiso, lock o mes sin presupuesto)."""


class PresupuestoAgotado(Exception):
    """La guardia NO hizo la llamada. La app suele tragar excepciones: el runner lee las banderas de la guardia."""


class CorridaCortada(PresupuestoAgotado):
    """Infra (429 seguidos, crédito agotado): se corta toda la corrida."""


# ── permiso para gastar ──────────────────────────────────────────────────────────────────────────────────────

def verificar_permiso(env, gastar: bool) -> str:
    """Devuelve la clave (solo de `env`, nunca de un archivo) o lanza Rechazo."""
    if not gastar:
        raise Rechazo("falta --gastar: sin eso no se llama al modelo")
    if env.get("PYTEST_CURRENT_TEST"):
        raise Rechazo("corre dentro de pytest: el runner real nunca se lanza desde un test")
    clave = (env.get("ANTHROPIC_API_KEY") or "").strip()
    if not clave:
        raise Rechazo("falta ANTHROPIC_API_KEY en el entorno (el runner no lee api/.env)")
    if clave in CLAVES_FALSAS or not clave.startswith("sk-ant-"):
        raise Rechazo("ANTHROPIC_API_KEY no parece una clave real (tiene que empezar con sk-ant-)")
    if (env.get("ANTHROPIC_BASE_URL") or "") not in URL_BASE_PERMITIDA:
        raise Rechazo("ANTHROPIC_BASE_URL apunta a otro lado que api.anthropic.com")
    modelo = env.get("ANTHROPIC_MODEL") or "claude-sonnet-4-6"
    if not modelo.startswith(MODELOS_PERMITIDOS):
        raise Rechazo(f"ANTHROPIC_MODEL={modelo}: sin tarifa verificada en _PRECIOS_USD; solo {', '.join(MODELOS_PERMITIDOS)}")
    return clave


# ── estimación y costo ───────────────────────────────────────────────────────────────────────────────────────

def _plano(o):
    return o.model_dump(mode="json", exclude_none=True) if hasattr(o, "model_dump") else str(o)


def _costo(modelo: str, entrada: int, salida: int, lectura: int, escritura: int) -> float:
    from app.modules.usage.registro import _costo_usd_vuelta

    return _costo_usd_vuelta(modelo, entrada, salida, lectura, escritura)


def estimar_reserva(kw: dict) -> float:
    """Peor caso de UNA llamada: todo lo que se manda a precio de escritura de caché + max_tokens a precio de salida."""
    chars = sum(len(json.dumps(kw.get(k) or "", default=_plano, ensure_ascii=False)) for k in ("system", "tools", "messages"))
    tokens = math.ceil(chars / DIVISOR_TOKENS)
    return round(_costo(str(kw.get("model") or ""), 0, int(kw.get("max_tokens") or 4096), 0, tokens), 6)


def costo_real(modelo: str, usage) -> float | None:
    if usage is None:
        return None
    n = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else 0  # noqa: E731
    return round(_costo(modelo, n(getattr(usage, "input_tokens", 0)), n(getattr(usage, "output_tokens", 0)),
                        n(getattr(usage, "cache_read_input_tokens", 0)), n(getattr(usage, "cache_creation_input_tokens", 0))), 6)


def clasificar_error(e: Exception) -> str:
    """'limite' (429/529), 'credito', 'cliente' (4xx: la API no cobró) u 'otro'."""
    estado = getattr(e, "status_code", None)
    texto = str(e).lower()
    if "credit balance" in texto or "usage limit" in texto or "billing" in texto:
        return "credito"
    if estado in (429, 529):
        return "limite"
    if isinstance(estado, int) and 400 <= estado < 500:
        return "cliente"
    return "otro"


def ruta_gasto(home: str | os.PathLike | None = None) -> Path:
    return Path(home if home is not None else Path.home()) / ".marble-real" / "gasto.json"


# ── la guardia ───────────────────────────────────────────────────────────────────────────────────────────────

def leer_mes(archivo: Path, mes: str) -> dict:
    try:
        datos = json.loads(Path(archivo).read_text(encoding="utf-8"))
    except FileNotFoundError:
        datos = {}
    except (OSError, ValueError) as e:
        raise Rechazo(f"{archivo} ilegible ({type(e).__name__}): no se gasta con un acumulado que no se puede leer") from e
    return datos if isinstance(datos, dict) else {}


class Guardia:
    def __init__(self, archivo: Path, lock_fd: int, mes: str, base_usd: float, tope_corrida: float, ahora, dormir) -> None:
        self.archivo, self._lock_fd, self.mes = Path(archivo), lock_fd, mes
        self.base_usd, self.tope_corrida = base_usd, tope_corrida
        self.ahora, self.dormir = ahora, dormir
        self.corrida_id = uuid.uuid4().hex[:8]
        self.inicio = ahora().isoformat(timespec="seconds")
        self.gastado = 0.0          # USD cobrados en esta corrida
        self.en_vuelo = 0.0         # reservas abiertas de esta corrida
        self.llamadas: list[dict] = []
        self.caso = ""
        self.caso_llamadas, self.caso_usd = 0, 0.0
        self.caso_cortado: str | None = None     # razón por la que el caso actual se cortó
        self.agotada: str | None = None           # razón por la que se agotó TODA la corrida (presupuesto)
        self.infra: str | None = None             # 'limite' | 'credito': corte de toda la corrida
        self.limites_seguidos = 0
        self.cerrada = False
        self._corridas_previas: list[dict] = []

    # -- arranque ---------------------------------------------------------------------------------------------
    @classmethod
    def abrir(cls, archivo: Path, presupuesto: float = TOPE_CORRIDA_MAX, *, ahora=None, dormir=time.sleep) -> "Guardia":
        ahora = ahora or _dt.datetime.now
        if not (0 < presupuesto <= TOPE_CORRIDA_MAX):
            raise Rechazo(f"--presupuesto tiene que estar entre 0 y {TOPE_CORRIDA_MAX} USD")
        archivo = Path(archivo)
        archivo.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(archivo.with_suffix(".lock")), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            os.close(fd)
            raise Rechazo("hay otra corrida real en curso (lock tomado): no se gasta en paralelo") from e
        try:
            mes = ahora().strftime("%Y-%m")
            datos = leer_mes(archivo, mes)
            m = datos.get(mes) or {}
            gastado_mes = float(m.get("usd", 0) or 0) + float(m.get("en_vuelo", 0) or 0)   # lo colgado cuenta como gastado
            disponible = TOPE_MES - gastado_mes
            if disponible < MINIMO_DISPONIBLE:
                raise Rechazo(f"al mes le quedan USD {max(disponible, 0):.2f} (gastado {gastado_mes:.2f} de {TOPE_MES:.0f}): "
                              f"mínimo {MINIMO_DISPONIBLE:.2f} para correr")
            g = cls(archivo, fd, mes, round(gastado_mes, 6), round(min(presupuesto, disponible), 6), ahora, dormir)
            for c in m.get("corridas", []):
                if c.get("estado") == "en curso":
                    c["estado"] = "interrumpida"
            g._corridas_previas = m.get("corridas", [])
            g._escribir()
            return g
        except BaseException:
            os.close(fd)
            raise

    # -- persistencia -----------------------------------------------------------------------------------------
    def _escribir(self) -> None:
        datos = leer_mes(self.archivo, self.mes)
        mia = {"id": self.corrida_id, "inicio": self.inicio, "usd": round(self.gastado, 6), "llamadas": len(self.llamadas),
               "estado": "cerrada" if self.cerrada else "en curso"}
        datos[self.mes] = {"usd": round(self.base_usd + self.gastado, 6), "en_vuelo": round(self.en_vuelo, 6),
                           "corridas": [*self._corridas_previas, mia]}
        fd, tmp = tempfile.mkstemp(dir=str(self.archivo.parent), prefix=".gasto-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.archivo)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def cerrar(self) -> None:
        if self.cerrada:
            return
        self.cerrada = True
        self._escribir()
        with contextlib.suppress(OSError):
            fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            os.close(self._lock_fd)

    # -- casos ------------------------------------------------------------------------------------------------
    def iniciar_caso(self, caso: str) -> None:
        self.caso, self.caso_llamadas, self.caso_usd, self.caso_cortado = caso, 0, 0.0, None

    # -- reserva y cobro --------------------------------------------------------------------------------------
    def _reservar(self, kw: dict) -> float:
        if self.infra:
            raise CorridaCortada(f"corrida cortada: {self.infra}")
        if self.agotada:
            raise PresupuestoAgotado(self.agotada)
        if self.caso_cortado:
            raise PresupuestoAgotado(self.caso_cortado)
        modelo = str(kw.get("model") or "")
        if not modelo.startswith(MODELOS_PERMITIDOS):
            self.caso_cortado = f"modelo no permitido: {modelo}"
            raise PresupuestoAgotado(self.caso_cortado)
        if self.caso_llamadas + 1 > MAX_LLAMADAS_CASO:
            self.caso_cortado = f"el caso pasó de {MAX_LLAMADAS_CASO} llamadas"
            raise PresupuestoAgotado(self.caso_cortado)
        reserva = estimar_reserva(kw)
        if self.caso_usd + reserva > TOPE_CASO_USD:
            self.caso_cortado = f"el caso pasaría de USD {TOPE_CASO_USD:.2f}"
            raise PresupuestoAgotado(self.caso_cortado)
        if self.gastado + self.en_vuelo + reserva > self.tope_corrida:
            self.agotada = f"se agotó el tope de la corrida (USD {self.tope_corrida:.2f})"
            raise PresupuestoAgotado(self.agotada)
        self.en_vuelo += reserva
        self.caso_llamadas += 1
        self._escribir()           # antes de llamar: si el proceso muere, la reserva queda anotada como gastada
        return reserva

    def _liquidar(self, reserva: float, modelo: str, usage, t0: float, estado: str, cobro: float | None) -> None:
        """Saca la reserva y cobra `cobro` (None = la reserva entera)."""
        usd = reserva if cobro is None else cobro
        self.en_vuelo = max(self.en_vuelo - reserva, 0.0)
        self.gastado += usd
        self.caso_usd += usd
        n = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else 0  # noqa: E731
        self.llamadas.append({"caso": self.caso, "modelo": modelo, "estado": estado, "usd": round(usd, 6),
                              "entrada": n(getattr(usage, "input_tokens", 0)), "salida": n(getattr(usage, "output_tokens", 0)),
                              "cache_lectura": n(getattr(usage, "cache_read_input_tokens", 0)),
                              "cache_escritura": n(getattr(usage, "cache_creation_input_tokens", 0)),
                              "segundos": round(time.monotonic() - t0, 3)})
        self._escribir()

    def _ok(self, reserva: float, modelo: str, usage, t0: float) -> None:
        self.limites_seguidos = 0
        real = costo_real(modelo, usage)
        self._liquidar(reserva, modelo, usage, t0, "ok" if real is not None else "sin_usage", None if real is None else max(real, 0.0))

    def _fallo(self, reserva: float, modelo: str, e: Exception, t0: float) -> str:
        tipo = clasificar_error(e)
        if tipo in ("limite", "credito", "cliente"):      # la API no procesó el pedido: no cobró
            self._liquidar(reserva, modelo, None, t0, f"error_{tipo}", 0.0)
        else:
            self._liquidar(reserva, modelo, None, t0, "error_otro", None)   # puede haber cobrado: se cuenta entero
        if tipo == "limite":
            self.limites_seguidos += 1
            if self.limites_seguidos >= LIMITES_SEGUIDOS_PARA_CORTAR:
                self.infra = "límite de tasa (429/529) tres veces seguidas"
        elif tipo == "credito":
            self.infra = "sin crédito / límite de uso de la cuenta"
        else:
            self.limites_seguidos = 0
        return tipo

    # -- el SDK -----------------------------------------------------------------------------------------------
    async def _create(self, original, sdk, kw: dict):
        modelo = str(kw.get("model") or "")
        for intento in range(1 + MAX_REINTENTOS_LIMITE):
            reserva = self._reservar(kw)
            t0 = time.monotonic()
            try:
                msg = await original(sdk, **kw)
            except Exception as e:  # noqa: BLE001
                tipo = self._fallo(reserva, modelo, e, t0)
                if tipo == "limite" and not self.infra and intento < MAX_REINTENTOS_LIMITE:
                    r = self.dormir(2.0 * (intento + 1))
                    if hasattr(r, "__await__"):
                        await r
                    continue
                raise
            self._ok(reserva, modelo, getattr(msg, "usage", None), t0)
            return msg
        raise AssertionError("inalcanzable")   # pragma: no cover

    def _stream(self, original, sdk, kw: dict):
        reserva = self._reservar(kw)
        return _Manager(self, original(sdk, **kw), reserva, str(kw.get("model") or ""))

    def instalar(self, monkeypatch) -> None:
        """Envuelve AsyncMessages.create y .stream A NIVEL DE CLASE (cubre self.client y los clientes de cada módulo)."""
        from anthropic.resources.messages import AsyncMessages

        g, o_create, o_stream = self, AsyncMessages.create, AsyncMessages.stream

        async def create(self_, **kw):
            return await g._create(o_create, self_, kw)

        def stream(self_, **kw):
            return g._stream(o_stream, self_, kw)

        monkeypatch.setattr(AsyncMessages, "create", create)
        monkeypatch.setattr(AsyncMessages, "stream", stream)

    def resumen(self) -> dict:
        return {"corrida": self.corrida_id, "tope_corrida_usd": self.tope_corrida, "gastado_usd": round(self.gastado, 6),
                "gastado_mes_usd": round(self.base_usd + self.gastado, 6), "tope_mes_usd": TOPE_MES,
                "llamadas": len(self.llamadas), "agotada": self.agotada, "infra": self.infra}


class _Manager:
    """Doble del administrador de `messages.stream(...)`: cobra lo real en get_final_message o la reserva entera si no hubo."""

    def __init__(self, guardia: Guardia, interno, reserva: float, modelo: str) -> None:
        self._g, self._interno, self._reserva, self._modelo = guardia, interno, reserva, modelo
        self._t0, self._cobrado = time.monotonic(), False

    def _cobrar(self, usage) -> None:
        if not self._cobrado:
            self._cobrado = True
            self._g._ok(self._reserva, self._modelo, usage, self._t0)

    async def __aenter__(self):
        self._t0 = time.monotonic()
        try:
            flujo = await self._interno.__aenter__()
        except Exception as e:  # noqa: BLE001
            self._cobrado = True
            self._g._fallo(self._reserva, self._modelo, e, self._t0)
            raise
        return _Flujo(flujo, self)

    async def __aexit__(self, et, ev, tb):
        try:
            return await self._interno.__aexit__(et, ev, tb)
        finally:
            if not self._cobrado:       # el stream falló tras abrirse (o nadie pidió el mensaje final): reserva entera
                self._cobrado = True
                self._g._liquidar(self._reserva, self._modelo, None, self._t0, "stream_sin_final", None)


class _Flujo:
    def __init__(self, flujo, manager: _Manager) -> None:
        self._flujo, self._m = flujo, manager

    def __aiter__(self):
        return self._flujo.__aiter__()

    def __getattr__(self, nombre):
        return getattr(self._flujo, nombre)

    async def get_final_message(self):
        msg = await self._flujo.get_final_message()
        self._m._cobrar(getattr(msg, "usage", None))
        return msg


# ── reportes sin claves ──────────────────────────────────────────────────────────────────────────────────────

_FORMA_CLAVE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{6,}")


def redactar(texto: str, clave: str | None = None) -> tuple[str, int]:
    """(texto sin nada con forma de clave ni el valor de la clave, cantidad de reemplazos)."""
    texto, n = _FORMA_CLAVE.subn("[CLAVE]", texto)
    if clave and len(clave) >= 8 and clave in texto:
        n += texto.count(clave)
        texto = texto.replace(clave, "[CLAVE]")
    return texto, n


def escribir_reporte(ruta: Path, texto: str, clave: str | None = None) -> int:
    """Escribe el reporte redactado. Aborta (sin escribir) si después de redactar queda algo con forma de clave."""
    limpio, n = redactar(texto, clave)
    if "sk-ant" in limpio or (clave and len(clave) >= 8 and clave in limpio):
        raise Rechazo("el reporte todavía tiene algo con forma de clave: no se escribe")
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    Path(ruta).write_text(limpio, encoding="utf-8")
    return n


def estado_mes(archivo: Path, presupuesto: float = TOPE_CORRIDA_MAX, ahora=None) -> dict:
    """Solo lectura (para --seco): lo gastado del mes, lo disponible, el tope efectivo y si el runner se negaría."""
    ahora = ahora or _dt.datetime.now
    mes = ahora().strftime("%Y-%m")
    m = leer_mes(archivo, mes).get(mes) or {}
    gastado = float(m.get("usd", 0) or 0) + float(m.get("en_vuelo", 0) or 0)
    disponible = TOPE_MES - gastado
    return {"mes": mes, "gastado": round(gastado, 6), "disponible": round(disponible, 6),
            "tope_efectivo": round(max(min(presupuesto, disponible), 0.0), 6), "se_niega": disponible < MINIMO_DISPONIBLE}
