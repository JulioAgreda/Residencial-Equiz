"""
Conexión a Supabase para el Sistema de Control del Residencial.
"""
import streamlit as st
from supabase import create_client, Client


@st.cache_resource
def get_client() -> Client:
    """Cliente público para operaciones ordinarias sujetas a las políticas existentes."""
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)


@st.cache_resource
def get_service_client() -> Client:
    """Cliente de servidor para RPC financieras protegidas.

    SUPABASE_SERVICE_ROLE_KEY debe configurarse únicamente en los Secrets del
    servidor Streamlit. Nunca debe incluirse en código cliente ni compartirse.
    """
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets.get("SUPABASE_SERVICE_ROLE_KEY")
    if not key:
        raise RuntimeError(
            "Falta configurar SUPABASE_SERVICE_ROLE_KEY en los Secrets de Streamlit. "
            "Las operaciones de garantías requieren esta clave privada de servidor."
        )
    return create_client(url, key)


# ---------- Apartamentos ----------

_ORDEN_PISO_CODIGO = {"PB": 0, "PP": 1, "SP": 2, "TP": 3}
_MESES_ORDEN = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
                "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


def clave_orden_apartamento(codigo):
    """Orden natural de códigos: PB (planta baja), PP (primer piso), SP (segundo piso),
    TP (tercer piso), y dentro de cada uno por número (PB-1, PB-2, ... PB-10)."""
    import re
    texto = (codigo or "").strip().upper()
    m = re.match(r"^([A-Z]+)[\s\-_]*(\d+)", texto)
    if m:
        return (_ORDEN_PISO_CODIGO.get(m.group(1), 99), m.group(1), int(m.group(2)), texto)
    return (99, texto, 0, texto)


def _ordenar_periodos(periodos):
    """Más reciente primero (año, mes) y, dentro de cada mes, apartamentos en orden PB, PP, SP, TP."""
    def clave(p):
        mes_idx = _MESES_ORDEN.index(p["mes"]) if p.get("mes") in _MESES_ORDEN else 0
        codigo = (p.get("apartamentos") or {}).get("codigo")
        return (-int(p.get("anio") or 0), -mes_idx, clave_orden_apartamento(codigo))
    return sorted(periodos, key=clave)


def listar_apartamentos():
    sb = get_client()
    res = sb.table("apartamentos").select("*").execute()
    return sorted(res.data or [], key=lambda a: clave_orden_apartamento(a.get("codigo")))


def obtener_apartamento(apartamento_id):
    sb = get_client()
    res = sb.table("apartamentos").select("*").eq("id", apartamento_id).single().execute()
    return res.data


def crear_apartamento(payload: dict):
    sb = get_client()
    return sb.table("apartamentos").insert(payload).execute()


def actualizar_apartamento(apartamento_id, payload: dict):
    sb = get_client()
    return sb.table("apartamentos").update(payload).eq("id", apartamento_id).execute()


def eliminar_apartamento(apartamento_id):
    sb = get_client()
    return sb.table("apartamentos").delete().eq("id", apartamento_id).execute()


# ---------- Historial de inquilinos (salida de un inquilino / ingreso de otro) ----------

def deuda_activa_apartamento(apartamento_id):
    """Deuda pendiente del inquilino actual (solo periodos abiertos): alquiler, electricidad y agua."""
    sb = get_client()
    deudas = {}
    for clave, tabla, tabla_pagos in [
        ("alquiler", "periodos_alquiler", "pagos"),
        ("electricidad", "periodos_electricidad", "pagos_electricidad"),
        ("agua", "periodos_agua", "pagos_agua"),
    ]:
        res = (
            sb.table(tabla)
            .select(f"monto_esperado, {tabla_pagos}(monto)")
            .eq("apartamento_id", apartamento_id)
            .is_("inquilino_historial_id", "null")
            .execute()
        )
        total = 0.0
        for p in res.data or []:
            pagado = sum(float(x["monto"]) for x in (p.get(tabla_pagos) or []))
            total += max(0.0, float(p.get("monto_esperado") or 0) - pagado)
        deudas[clave] = round(total, 2)
    return deudas


def registrar_salida_inquilino(apartamento_id, fecha_salida, observacion, registrado_por):
    """Archiva la ficha del inquilino, cierra sus periodos (su deuda queda a su nombre) y deja
    el apartamento libre. Todo se hace en una sola operación en la base de datos (todo o nada)."""
    sb = get_client()
    res = sb.rpc("registrar_salida_inquilino", {
        "p_apartamento_id": apartamento_id,
        "p_fecha_salida": str(fecha_salida),
        "p_observacion": observacion or None,
        "p_registrado_por": registrado_por,
    }).execute()
    return res.data


def listar_inquilinos_historial(apartamento_id=None):
    sb = get_client()
    q = sb.table("inquilinos_historial").select("*")
    if apartamento_id:
        q = q.eq("apartamento_id", apartamento_id)
    res = q.order("fecha_salida", desc=True).order("id", desc=True).execute()
    return res.data or []


def deuda_actual_por_inquilino_historial():
    """Deuda que todavía tiene cada inquilino que salió (según sus periodos cerrados):
    {historial_id: {"alquiler": x, "electricidad": y, "agua": z}}"""
    sb = get_client()
    resultado = {}
    for clave, tabla, tabla_pagos in [
        ("alquiler", "periodos_alquiler", "pagos"),
        ("electricidad", "periodos_electricidad", "pagos_electricidad"),
        ("agua", "periodos_agua", "pagos_agua"),
    ]:
        res = (
            sb.table(tabla)
            .select(f"inquilino_historial_id, monto_esperado, {tabla_pagos}(monto)")
            .gt("inquilino_historial_id", 0)
            .execute()
        )
        for p in res.data or []:
            hid = p["inquilino_historial_id"]
            pagado = sum(float(x["monto"]) for x in (p.get(tabla_pagos) or []))
            deuda = max(0.0, float(p.get("monto_esperado") or 0) - pagado)
            d = resultado.setdefault(hid, {"alquiler": 0.0, "electricidad": 0.0, "agua": 0.0})
            d[clave] = round(d[clave] + deuda, 2)
    return resultado


# ---------- Periodos de alquiler (un registro por apartamento + mes/año) ----------

def listar_periodos(apartamento_id=None, anio=None, mes=None, solo_activos=False):
    """Trae los periodos junto con el apartamento y todos sus pagos (abonos) asociados.
    solo_activos=True excluye los periodos cerrados de inquilinos que ya salieron."""
    sb = get_client()
    q = sb.table("periodos_alquiler").select(
        "*, apartamentos(codigo, piso, inquilino_nombre), pagos(id, fecha, monto, metodo_pago, observacion)"
    )
    if apartamento_id:
        q = q.eq("apartamento_id", apartamento_id)
    if anio:
        q = q.eq("anio", anio)
    if mes:
        q = q.eq("mes", mes)
    if solo_activos:
        q = q.is_("inquilino_historial_id", "null")
    res = q.order("anio", desc=True).execute()
    return _ordenar_periodos(res.data or [])


def obtener_periodo(apartamento_id, mes, anio):
    sb = get_client()
    res = (
        sb.table("periodos_alquiler")
        .select("*, pagos(id, fecha, monto, metodo_pago, observacion)")
        .eq("apartamento_id", apartamento_id)
        .eq("mes", mes)
        .eq("anio", anio)
        .is_("inquilino_historial_id", "null")
        .execute()
    )
    data = res.data or []
    return data[0] if data else None


def crear_periodo(payload: dict):
    sb = get_client()
    res = sb.table("periodos_alquiler").insert(payload).execute()
    return res.data[0]


def actualizar_periodo(periodo_id, payload: dict):
    sb = get_client()
    return sb.table("periodos_alquiler").update(payload).eq("id", periodo_id).execute()


def obtener_o_crear_periodo(apartamento_id, mes, anio, monto_esperado, inquilino_nombre=None):
    """Devuelve el periodo (abierto) existente para ese apartamento/mes/año, o lo crea si no existe.
    El periodo guarda el nombre del inquilino de ese momento."""
    periodo = obtener_periodo(apartamento_id, mes, anio)
    if periodo:
        return periodo
    nuevo = crear_periodo({
        "apartamento_id": apartamento_id,
        "mes": mes,
        "anio": anio,
        "monto_esperado": monto_esperado,
        "inquilino_nombre": inquilino_nombre,
    })
    nuevo["pagos"] = []
    return nuevo


# ---------- Pagos (abonos individuales dentro de un periodo) ----------

def crear_pago(payload: dict):
    sb = get_client()
    return sb.table("pagos").insert(payload).execute()


def actualizar_pago(pago_id, payload: dict):
    sb = get_client()
    return sb.table("pagos").update(payload).eq("id", pago_id).execute()


def eliminar_pago(pago_id):
    sb = get_client()
    return sb.table("pagos").delete().eq("id", pago_id).execute()


# ---------- Electricidad y agua (misma estructura: una sola implementación) ----------
#
# Cada servicio tiene su tabla de periodos (un registro por apartamento + mes/año con la lectura del medidor),
# su tabla de pagos (abonos) y su tarifa vigente en `configuracion`. Las funciones de abajo reciben el nombre del
# servicio ('electricidad' o 'agua') y sirven para los dos.

SERVICIOS = {
    "electricidad": {"periodos": "periodos_electricidad", "pagos": "pagos_electricidad", "tarifa": "tarifa_kwh",
                     "lectura_actual": "kwh_actual"},
    "agua": {"periodos": "periodos_agua", "pagos": "pagos_agua", "tarifa": "tarifa_agua",
             "lectura_actual": "lectura_actual"},
}
_COLUMNAS_ABONO = "id, fecha, monto, metodo_pago, observacion"


def _cfg_servicio(servicio):
    try:
        return SERVICIOS[servicio]
    except KeyError:
        raise ValueError(f"Servicio desconocido: {servicio!r} (usa 'electricidad' o 'agua')") from None


def obtener_tarifa(servicio):
    columna = _cfg_servicio(servicio)["tarifa"]
    res = get_client().table("configuracion").select(columna).eq("id", 1).execute()
    data = res.data or []
    return float(data[0][columna]) if data else 0.0


def guardar_tarifa(servicio, valor):
    columna = _cfg_servicio(servicio)["tarifa"]
    return get_client().table("configuracion").upsert({"id": 1, columna: valor}).execute()


def listar_periodos_servicio(servicio, apartamento_id=None, anio=None, mes=None, solo_activos=False):
    """Periodos del servicio con el apartamento y todos sus abonos. solo_activos=True excluye los periodos
    cerrados de inquilinos que ya salieron."""
    cfg = _cfg_servicio(servicio)
    q = get_client().table(cfg["periodos"]).select(
        f"*, apartamentos(codigo, piso, inquilino_nombre), {cfg['pagos']}({_COLUMNAS_ABONO})"
    )
    if apartamento_id:
        q = q.eq("apartamento_id", apartamento_id)
    if anio:
        q = q.eq("anio", anio)
    if mes:
        q = q.eq("mes", mes)
    if solo_activos:
        q = q.is_("inquilino_historial_id", "null")
    res = q.order("anio", desc=True).execute()
    return _ordenar_periodos(res.data or [])


def obtener_periodo_servicio(servicio, apartamento_id, mes, anio):
    """Periodo ABIERTO (inquilino actual) de ese apartamento/mes/año, con sus abonos; None si no existe."""
    cfg = _cfg_servicio(servicio)
    res = (
        get_client().table(cfg["periodos"])
        .select(f"*, {cfg['pagos']}({_COLUMNAS_ABONO})")
        .eq("apartamento_id", apartamento_id)
        .eq("mes", mes)
        .eq("anio", anio)
        .is_("inquilino_historial_id", "null")
        .execute()
    )
    data = res.data or []
    return data[0] if data else None


def ultimo_periodo_servicio(servicio, apartamento_id):
    """Último periodo registrado (por año y fecha de creación), para precargar la lectura anterior."""
    res = (
        get_client().table(_cfg_servicio(servicio)["periodos"])
        .select("*")
        .eq("apartamento_id", apartamento_id)
        .order("anio", desc=True)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    data = res.data or []
    return data[0] if data else None


def crear_periodo_servicio(servicio, payload: dict):
    res = get_client().table(_cfg_servicio(servicio)["periodos"]).insert(payload).execute()
    return res.data[0]


def actualizar_periodo_servicio(servicio, periodo_id, payload: dict):
    return get_client().table(_cfg_servicio(servicio)["periodos"]).update(payload).eq("id", periodo_id).execute()


def crear_pago_servicio(servicio, payload: dict):
    return get_client().table(_cfg_servicio(servicio)["pagos"]).insert(payload).execute()


def actualizar_pago_servicio(servicio, pago_id, payload: dict):
    return get_client().table(_cfg_servicio(servicio)["pagos"]).update(payload).eq("id", pago_id).execute()


def eliminar_pago_servicio(servicio, pago_id):
    return get_client().table(_cfg_servicio(servicio)["pagos"]).delete().eq("id", pago_id).execute()


# ---------- Usuarios (roles y permisos) ----------

def listar_usuarios():
    sb = get_client()
    res = sb.table("usuarios").select("*").order("username").execute()
    return res.data or []


def obtener_usuario_por_username(username):
    sb = get_client()
    res = sb.table("usuarios").select("*").eq("username", username).execute()
    data = res.data or []
    return data[0] if data else None


def crear_usuario(payload: dict):
    sb = get_client()
    return sb.table("usuarios").insert(payload).execute()


def actualizar_usuario(usuario_id, payload: dict):
    sb = get_client()
    return sb.table("usuarios").update(payload).eq("id", usuario_id).execute()


def eliminar_usuario(usuario_id):
    sb = get_client()
    return sb.table("usuarios").delete().eq("id", usuario_id).execute()


# ---------- Reportes por usuario (cobrador) ----------


# ---------- Compras (gastos) ----------

def listar_compras(fecha_desde=None, fecha_hasta=None, categoria=None):
    sb = get_client()
    q = sb.table("compras").select("*")
    if fecha_desde:
        q = q.gte("fecha_compra", fecha_desde)
    if fecha_hasta:
        q = q.lte("fecha_compra", fecha_hasta)
    if categoria:
        q = q.eq("categoria", categoria)
    res = q.order("fecha_compra", desc=True).execute()
    return res.data or []


def crear_compra(payload: dict):
    sb = get_client()
    return sb.table("compras").insert(payload).execute()


def actualizar_compra(compra_id, payload: dict):
    sb = get_client()
    return sb.table("compras").update(payload).eq("id", compra_id).execute()


def eliminar_compra(compra_id):
    sb = get_client()
    return sb.table("compras").delete().eq("id", compra_id).execute()


# ---------- Pagos generales (tercera opción de Movimientos, sin comprobante) ----------

def listar_pagos_generales(fecha_desde=None, fecha_hasta=None, categoria=None):
    sb = get_client()
    q = sb.table("pagos_generales").select("*")
    if fecha_desde:
        q = q.gte("fecha_pago", fecha_desde)
    if fecha_hasta:
        q = q.lte("fecha_pago", fecha_hasta)
    if categoria:
        q = q.eq("categoria", categoria)
    res = q.order("fecha_pago", desc=True).execute()
    return res.data or []


def crear_pago_general(payload: dict):
    sb = get_client()
    return sb.table("pagos_generales").insert(payload).execute()


def actualizar_pago_general(pago_id, payload: dict):
    sb = get_client()
    return sb.table("pagos_generales").update(payload).eq("id", pago_id).execute()


def eliminar_pago_general(pago_id):
    sb = get_client()
    return sb.table("pagos_generales").delete().eq("id", pago_id).execute()


# ---------- Ventas (ingresos extraordinarios) ----------

def listar_ventas(fecha_desde=None, fecha_hasta=None, concepto=None):
    sb = get_client()
    q = sb.table("ventas").select("*")
    if fecha_desde:
        q = q.gte("fecha_venta", fecha_desde)
    if fecha_hasta:
        q = q.lte("fecha_venta", fecha_hasta)
    if concepto:
        q = q.eq("concepto", concepto)
    res = q.order("fecha_venta", desc=True).execute()
    return res.data or []


def crear_venta(payload: dict):
    sb = get_client()
    return sb.table("ventas").insert(payload).execute()


def actualizar_venta(venta_id, payload: dict):
    sb = get_client()
    return sb.table("ventas").update(payload).eq("id", venta_id).execute()


def eliminar_venta(venta_id):
    sb = get_client()
    return sb.table("ventas").delete().eq("id", venta_id).execute()


# ---------- Pendientes (tareas / to-dos de colaboradores) ----------

def listar_pendientes(estado=None, prioridad=None, asignado_a=None, apartamento_id=None):
    """Trae los pendientes con el apartamento embebido. Los nombres de 'asignado_a' y
    'creado_por' se resuelven en la app con un diccionario de usuarios (evita usar
    joins ambiguos hacia la misma tabla usuarios, que son frágiles en Postgrest)."""
    sb = get_client()
    q = sb.table("pendientes").select("*, apartamentos(codigo, piso)")
    if estado:
        q = q.eq("estado", estado)
    if prioridad:
        q = q.eq("prioridad", prioridad)
    if asignado_a:
        q = q.eq("asignado_a", asignado_a)
    if apartamento_id:
        q = q.eq("apartamento_id", apartamento_id)
    res = q.order("created_at", desc=True).execute()
    return res.data or []


def crear_pendiente(payload: dict):
    sb = get_client()
    res = sb.table("pendientes").insert(payload).execute()
    return res.data[0]


def actualizar_pendiente(pendiente_id, payload: dict):
    sb = get_client()
    return sb.table("pendientes").update(payload).eq("id", pendiente_id).execute()


def cambiar_estado_pendiente(pendiente_id, nuevo_estado: str):
    """Actualiza el estado y, si pasa a 'Terminado', registra la fecha de cierre
    (si sale de 'Terminado' hacia otro estado, limpia la fecha de cierre)."""
    payload = {"estado": nuevo_estado}
    if nuevo_estado == "Terminado":
        from datetime import datetime, timezone
        payload["fecha_completado"] = datetime.now(timezone.utc).isoformat()
    else:
        payload["fecha_completado"] = None
    sb = get_client()
    return sb.table("pendientes").update(payload).eq("id", pendiente_id).execute()


def eliminar_pendiente(pendiente_id):
    sb = get_client()
    return sb.table("pendientes").delete().eq("id", pendiente_id).execute()


# ---------- Servicios Básicos (dentro del módulo de Pendientes) ----------

def listar_servicios_basicos():
    sb = get_client()
    res = sb.table("servicios_basicos").select("*").order("nombre_servicio").execute()
    return res.data or []


def crear_servicio_basico(payload: dict):
    sb = get_client()
    return sb.table("servicios_basicos").insert(payload).execute()


def actualizar_servicio_basico(servicio_id, payload: dict):
    sb = get_client()
    return sb.table("servicios_basicos").update(payload).eq("id", servicio_id).execute()


def eliminar_servicio_basico(servicio_id):
    sb = get_client()
    return sb.table("servicios_basicos").delete().eq("id", servicio_id).execute()


# ---------- Reuniones (área administrativa) ----------

def listar_reuniones(fecha_desde=None, fecha_hasta=None):
    """Trae las reuniones (sin embeds anidados, que son frágiles en Postgrest).
    Los participantes se resuelven aparte con listar_participantes_reuniones()."""
    sb = get_client()
    q = sb.table("reuniones").select("*")
    if fecha_desde:
        q = q.gte("fecha", fecha_desde)
    if fecha_hasta:
        q = q.lte("fecha", fecha_hasta)
    res = q.order("fecha", desc=True).execute()
    return res.data or []


def listar_participantes_reuniones():
    """Trae todas las filas de reuniones_participantes (tabla chica) para mapear
    en la app qué usuarios participaron en cada reunión."""
    sb = get_client()
    res = sb.table("reuniones_participantes").select("reunion_id, usuario_id").execute()
    return res.data or []


def crear_reunion(payload: dict, participantes_ids=None):
    """Crea la reunión y, si se pasan ids de usuarios, los vincula como participantes."""
    sb = get_client()
    res = sb.table("reuniones").insert(payload).execute()
    reunion = res.data[0]
    if participantes_ids:
        filas = [{"reunion_id": reunion["id"], "usuario_id": uid} for uid in participantes_ids]
        sb.table("reuniones_participantes").insert(filas).execute()
    return reunion


def actualizar_reunion(reunion_id, payload: dict, participantes_ids=None):
    """Actualiza los datos de la reunión y sincroniza la lista de participantes
    (borra los anteriores y registra los nuevos)."""
    sb = get_client()
    sb.table("reuniones").update(payload).eq("id", reunion_id).execute()
    sb.table("reuniones_participantes").delete().eq("reunion_id", reunion_id).execute()
    if participantes_ids:
        filas = [{"reunion_id": reunion_id, "usuario_id": uid} for uid in participantes_ids]
        sb.table("reuniones_participantes").insert(filas).execute()
    return True


def eliminar_reunion(reunion_id):
    sb = get_client()
    return sb.table("reuniones").delete().eq("id", reunion_id).execute()


# ---------- Almacenamiento de comprobantes ----------


# ---------- Moras (Dashboard): periodos abiertos con sus abonos ----------

_TABLAS_MORA = {
    "alquiler": ("periodos_alquiler", "pagos"),
    "electricidad": ("periodos_electricidad", "pagos_electricidad"),
    "agua": ("periodos_agua", "pagos_agua"),
}


def listar_periodos_abiertos(tipo):
    """Todos los periodos del inquilino ACTUAL (sin los cerrados de inquilinos que ya salieron),
    con solo las columnas necesarias para calcular deuda y listar los pagos. tipo: 'alquiler' | 'electricidad' | 'agua'.
    PostgREST corta en 1000 filas por consulta sin avisar; aquí se pide por páginas hasta traer
    todo, para que ninguna deuda quede fuera del cálculo."""
    tabla, tabla_pagos = _TABLAS_MORA[tipo]
    sb = get_client()
    filas, inicio, tam = [], 0, 1000
    while True:
        res = (
            sb.table(tabla)
            .select(f"id, apartamento_id, mes, anio, monto_esperado, {tabla_pagos}(id, monto, fecha, metodo_pago, observacion)")
            .is_("inquilino_historial_id", "null")
            .order("id")
            .range(inicio, inicio + tam - 1)
            .execute()
        )
        datos = res.data or []
        filas.extend(datos)
        if len(datos) < tam:
            return filas
        inicio += tam


def listar_periodos_cerrados(tipo):
    """Todos los periodos CERRADOS (de inquilinos que ya salieron), con la misma forma que listar_periodos_abiertos y el
    id del historial al que pertenecen. Sirven para la deuda y los pagos de los ex inquilinos.
    tipo: 'alquiler' | 'electricidad' | 'agua'. Se pide por páginas (PostgREST corta en 1000 filas sin avisar)."""
    tabla, tabla_pagos = _TABLAS_MORA[tipo]
    sb = get_client()
    filas, inicio, tam = [], 0, 1000
    while True:
        res = (
            sb.table(tabla)
            .select(f"id, apartamento_id, inquilino_historial_id, mes, anio, monto_esperado, "
                    f"{tabla_pagos}(id, monto, fecha, metodo_pago, observacion)")
            .gt("inquilino_historial_id", 0)
            .order("id")
            .range(inicio, inicio + tam - 1)
            .execute()
        )
        datos = res.data or []
        filas.extend(datos)
        if len(datos) < tam:
            return filas
        inicio += tam


# ---------- Inventario (artículos, movimientos de entrada/salida y Kardex) ----------

def listar_inventario_articulos():
    res = get_client().table("inventario_articulos").select("*").order("nombre").execute()
    return res.data or []


def crear_inventario_articulo(payload: dict):
    res = get_client().table("inventario_articulos").insert(payload).execute()
    return res.data[0]


def actualizar_inventario_articulo(articulo_id, payload: dict):
    return get_client().table("inventario_articulos").update(payload).eq("id", articulo_id).execute()


def eliminar_inventario_articulo(articulo_id):
    """Solo funciona si el artículo no tiene movimientos (la base lo impide); si los tiene, se desactiva."""
    return get_client().table("inventario_articulos").delete().eq("id", articulo_id).execute()


def listar_inventario_movimientos():
    """Todos los movimientos de inventario, por páginas (PostgREST corta en 1000 filas sin avisar)."""
    sb = get_client()
    filas, inicio, tam = [], 0, 1000
    while True:
        res = (
            sb.table("inventario_movimientos")
            .select("*")
            .order("fecha")
            .order("id")
            .range(inicio, inicio + tam - 1)
            .execute()
        )
        datos = res.data or []
        filas.extend(datos)
        if len(datos) < tam:
            return filas
        inicio += tam


def crear_inventario_movimiento(payload: dict):
    res = get_client().table("inventario_movimientos").insert(payload).execute()
    return res.data[0]


def actualizar_inventario_movimiento(movimiento_id, payload: dict):
    return get_client().table("inventario_movimientos").update(payload).eq("id", movimiento_id).execute()


def eliminar_inventario_movimiento(movimiento_id):
    return get_client().table("inventario_movimientos").delete().eq("id", movimiento_id).execute()


# ---------- Reporte de actividad por usuario ----------

_TABLAS_ACTIVIDAD = {
    "pagos_generales": "fecha_pago",
    "compras": "fecha_compra",
    "ventas": "fecha_venta",
}


def listar_actividad_rango(tabla, fecha_desde, fecha_hasta):
    """Todos los registros de 'pagos_generales', 'compras' o 'ventas' entre dos fechas (ambas
    inclusive). PostgREST corta en 1000 filas por consulta sin avisar; aquí se pide por páginas
    hasta traer todo, para que un reporte de varios meses nunca quede incompleto."""
    campo_fecha = _TABLAS_ACTIVIDAD[tabla]
    sb = get_client()
    filas, inicio, tam = [], 0, 1000
    while True:
        res = (
            sb.table(tabla).select("*")
            .gte(campo_fecha, str(fecha_desde)).lte(campo_fecha, str(fecha_hasta))
            .order(campo_fecha).order("id")
            .range(inicio, inicio + tam - 1)
            .execute()
        )
        datos = res.data or []
        filas.extend(datos)
        if len(datos) < tam:
            return filas
        inicio += tam


# ---------- Compromisos de pago ----------

def listar_compromisos(apartamento_id=None, estado=None):
    """Historial de compromisos (más recientes primero) con el apartamento embebido.
    Se pide por páginas: PostgREST corta en 1000 filas por consulta sin avisar."""
    sb = get_client()
    filas, inicio, tam = [], 0, 1000
    while True:
        q = sb.table("compromisos_pago").select("*, apartamentos(codigo, piso)")
        if apartamento_id is not None:
            q = q.eq("apartamento_id", apartamento_id)
        if estado:
            q = q.eq("estado", estado)
        res = (q.order("fecha_registro", desc=True).order("id", desc=True)
                .range(inicio, inicio + tam - 1).execute())
        datos = res.data or []
        filas.extend(datos)
        if len(datos) < tam:
            return filas
        inicio += tam


def crear_compromiso(payload: dict):
    sb = get_client()
    res = sb.table("compromisos_pago").insert(payload).execute()
    return res.data[0]


def actualizar_compromiso(compromiso_id, payload: dict):
    sb = get_client()
    return sb.table("compromisos_pago").update(payload).eq("id", compromiso_id).execute()


def eliminar_compromiso(compromiso_id):
    sb = get_client()
    return sb.table("compromisos_pago").delete().eq("id", compromiso_id).execute()


# ---------- Estados de Compras / Pagos / Ventas ----------

def columna_disponible(tabla, columna):
    """True si la columna existe en la tabla. Sirve para que la app siga funcionando si todavía no se
    ejecutó la migración SQL que la crea. Solo un error de 'columna inexistente' da False: un fallo de
    red u otro error se vuelve a lanzar (no se debe ocultar un problema real como si faltara la migración)."""
    sb = get_client()
    try:
        sb.table(tabla).select(columna).limit(1).execute()
        return True
    except Exception as e:
        texto = str(e).lower()
        if "42703" in texto or "pgrst204" in texto or "does not exist" in texto or "could not find" in texto:
            return False
        raise


# ---------- Acceso de cada usuario a ciertos apartamentos ----------

def listar_accesos_apartamentos():
    """Todas las asignaciones (usuario_id, apartamento_id). Se pide por páginas: PostgREST corta en 1000 filas."""
    sb = get_client()
    filas, inicio, tam = [], 0, 1000
    while True:
        res = (sb.table("usuarios_apartamentos").select("usuario_id, apartamento_id")
               .order("usuario_id").order("apartamento_id").range(inicio, inicio + tam - 1).execute())
        datos = res.data or []
        filas.extend(datos)
        if len(datos) < tam:
            return filas
        inicio += tam


def guardar_acceso_apartamentos(usuario_id, acceso_todos, apartamento_ids=()):
    """Guarda a qué apartamentos accede un usuario.
    Si acceso_todos es falso, primero se sincronizan las asignaciones (solo se agregan y se quitan las diferencias) y
    AL FINAL se marca al usuario como restringido: si algo falla a medias, nunca queda restringido con una lista vacía
    por accidente. Si acceso_todos es verdadero, las asignaciones guardadas no se tocan (se ignoran)."""
    sb = get_client()
    if not acceso_todos:
        res = sb.table("usuarios_apartamentos").select("apartamento_id").eq("usuario_id", usuario_id).execute()
        actuales = {r["apartamento_id"] for r in (res.data or [])}
        nuevos = {int(a) for a in apartamento_ids}
        if nuevos - actuales:
            sb.table("usuarios_apartamentos").insert(
                [{"usuario_id": usuario_id, "apartamento_id": a} for a in sorted(nuevos - actuales)]).execute()
        if actuales - nuevos:
            sb.table("usuarios_apartamentos").delete().eq("usuario_id", usuario_id).in_(
                "apartamento_id", sorted(actuales - nuevos)).execute()
    sb.table("usuarios").update({"acceso_todos_apartamentos": bool(acceso_todos)}).eq("id", usuario_id).execute()


# ---------- Finanzas V12: obligaciones y cuentas por cobrar ----------

def _generar_codigo_financiero(sb, tabla, prefijo):
    """Calcula el siguiente código anual consultando los códigos ya guardados.

    La restricción UNIQUE de la columna codigo en Supabase es la protección
    definitiva frente a duplicados concurrentes; crear_* reintenta si dos
    usuarios intentan guardar al mismo tiempo.
    """
    import re
    from datetime import datetime
    from zoneinfo import ZoneInfo

    anio = datetime.now(ZoneInfo("America/La_Paz")).year
    base = f"{prefijo}-{anio}-"
    res = sb.table(tabla).select("codigo").like("codigo", f"{base}%").execute()
    patron = re.compile(rf"^{re.escape(prefijo)}-{anio}-(\d+)$")
    mayor = 0
    for fila in (res.data or []):
        coincidencia = patron.match(str(fila.get("codigo") or ""))
        if coincidencia:
            mayor = max(mayor, int(coincidencia.group(1)))
    return f"{base}{mayor + 1:03d}"

def _insertar_con_codigo_unico(tabla, prefijo, payload):
    """Genera el código y guarda el registro; reintenta colisiones concurrentes."""
    sb = get_client()
    for intento in range(5):
        codigo = _generar_codigo_financiero(sb, tabla, prefijo)
        datos = {**payload, "codigo": codigo}
        try:
            resultado = sb.table(tabla).insert(datos).execute()
            if getattr(resultado, "data", None):
                return resultado
            # Algunas configuraciones de PostgREST usan retorno mínimo en INSERT.
            # Consultamos el código recién asignado para devolverlo a la interfaz.
            return sb.table(tabla).select("*").eq("codigo", codigo).single().execute()
        except Exception as exc:
            mensaje = str(exc).lower()
            es_duplicado = (
                "23505" in mensaje
                or "duplicate key" in mensaje
                or "unique constraint" in mensaje
                or "already exists" in mensaje
            )
            if not es_duplicado or intento == 4:
                raise
    raise RuntimeError("No se pudo asignar un código único. Intenta nuevamente.")

def listar_obligaciones_financieras():
    sb = get_client()
    res = sb.table("obligaciones_financieras").select("*").order("fecha_origen", desc=True).execute()
    return res.data or []

def crear_obligacion_financiera(payload):
    # El código nunca se recibe del formulario: lo asigna la capa de datos.
    datos = {k: v for k, v in dict(payload).items() if k != "codigo"}
    return _insertar_con_codigo_unico("obligaciones_financieras", "OBL", datos)

def listar_movimientos_obligaciones():
    sb = get_client()
    res = sb.table("movimientos_obligaciones").select("*").order("fecha", desc=True).execute()
    return res.data or []

def actualizar_saldo_apertura_obligacion(obligacion_id, saldo_apertura):
    """Corrige saldo inicial solo si la obligación todavía no tiene movimientos.

    Se usa para registros creados por error con saldo cero cuando el capital
    completo continúa pendiente. La comprobación se repite en la capa de datos.
    """
    sb = get_client()
    existentes = (
        sb.table("movimientos_obligaciones")
        .select("id")
        .eq("obligacion_id", obligacion_id)
        .limit(1)
        .execute()
    )
    if existentes.data:
        raise ValueError("No se puede corregir el saldo inicial porque la obligación ya tiene movimientos.")
    saldo = float(saldo_apertura)
    if saldo < 0:
        raise ValueError("El saldo inicial no puede ser negativo.")
    obligacion = (
        sb.table("obligaciones_financieras")
        .select("id,monto_original")
        .eq("id", obligacion_id)
        .single()
        .execute()
    )
    fila = obligacion.data or {}
    monto_original = float(fila.get("monto_original") or 0)
    if saldo > monto_original:
        raise ValueError("El saldo inicial no puede superar el monto original.")
    return (
        sb.table("obligaciones_financieras")
        .update({"saldo_apertura": saldo})
        .eq("id", obligacion_id)
        .execute()
    )

def crear_movimiento_obligacion(payload):
    sb = get_client()
    return sb.table("movimientos_obligaciones").insert(payload).execute()

def listar_cuentas_por_cobrar():
    sb = get_client()
    res = sb.table("cuentas_por_cobrar").select("*").order("fecha_origen", desc=True).execute()
    return res.data or []

def crear_cuenta_por_cobrar(payload):
    # El código CXC también se asigna automáticamente para evitar duplicados.
    datos = {k: v for k, v in dict(payload).items() if k != "codigo"}
    return _insertar_con_codigo_unico("cuentas_por_cobrar", "CXC", datos)

def actualizar_saldo_apertura_cuenta_por_cobrar(cuenta_id, saldo_apertura):
    """Actualiza el saldo inicial de una cuenta por cobrar existente.

    La interfaz debe comprobar previamente que no existan movimientos asociados.
    """
    sb = get_client()
    existentes = (
        sb.table("movimientos_cuentas_cobrar")
        .select("id")
        .eq("cuenta_id", cuenta_id)
        .limit(1)
        .execute()
    )
    if existentes.data:
        raise ValueError("No se puede corregir el saldo inicial porque la cuenta ya tiene movimientos.")
    return (
        sb.table("cuentas_por_cobrar")
        .update({"saldo_apertura": float(saldo_apertura)})
        .eq("id", cuenta_id)
        .execute()
    )

def listar_movimientos_cuentas_cobrar():
    sb = get_client()
    res = sb.table("movimientos_cuentas_cobrar").select("*").order("fecha", desc=True).execute()
    return res.data or []

def crear_movimiento_cuenta_cobrar(payload):
    sb = get_client()
    return sb.table("movimientos_cuentas_cobrar").insert(payload).execute()

# ---------- Historial persistente de conciliaciones bancarias ----------
def guardar_conciliacion_bancaria(payload: dict):
    """Guarda una versión inmutable de la conciliación. Solo conserva referencias/detalle JSON;
    nunca inserta ni modifica ingresos, egresos o pagos del sistema."""
    sb = get_client()
    datos = dict(payload or {})
    # En la primera versión se omite grupo_id para que Supabase genere uno por defecto.
    if datos.get("grupo_id") is None:
        datos.pop("grupo_id", None)
    res = sb.table("conciliaciones_bancarias").insert(datos).execute()
    return (res.data or [None])[0]


def listar_conciliaciones_bancarias(limite=100):
    sb = get_client()
    res = (sb.table("conciliaciones_bancarias")
           .select("id, grupo_id, version, estado, periodo_desde, periodo_hasta, cuenta, total_movimientos, conciliados, pendientes, monto_banco, creado_por, created_at")
           .order("created_at", desc=True).limit(int(limite)).execute())
    return res.data or []


def obtener_conciliacion_bancaria(conciliacion_id):
    sb = get_client()
    res = sb.table("conciliaciones_bancarias").select("*").eq("id", conciliacion_id).limit(1).execute()
    return (res.data or [None])[0]


# ---------- Entregas parciales del capital anticrético ----------
def listar_entregas_anticretico(apartamento_id, incluir_anuladas=True):
    """Lista todas las entregas del apartamento, sin perder filas por el límite de PostgREST.

    apartamento_id es BIGINT en Supabase; se normaliza a entero para evitar que un
    identificador recibido como texto provoque una consulta sin coincidencias.
    """
    sb = get_client()
    try:
        apartamento_id = int(apartamento_id)
    except (TypeError, ValueError):
        raise ValueError(f"Identificador de apartamento no válido: {apartamento_id!r}")

    filas, inicio, tam = [], 0, 500
    while True:
        q = (sb.table("entregas_anticretico").select("*")
             .eq("apartamento_id", apartamento_id)
             .order("fecha_entrega", desc=False).order("created_at", desc=False)
             .range(inicio, inicio + tam - 1))
        if not incluir_anuladas:
            q = q.eq("estado", "vigente")
        res = q.execute()
        datos = res.data or []
        filas.extend(datos)
        if len(datos) < tam:
            return filas
        inicio += tam


def registrar_entrega_anticretico(payload):
    """Registra una entrega mediante RPC transaccional; valida capital y moneda."""
    sb = get_client()
    res = sb.rpc("registrar_entrega_anticretico", payload).execute()
    data = res.data
    if isinstance(data, list):
        return data[0] if data else None
    return data


def anular_entrega_anticretico(entrega_id, motivo, anulado_por):
    """Anula sin borrar el recibo original; conserva trazabilidad."""
    sb = get_client()
    res = sb.rpc("anular_entrega_anticretico", {
        "p_entrega_id": entrega_id,
        "p_motivo": motivo,
        "p_anulado_por": anulado_por,
    }).execute()
    data = res.data
    if isinstance(data, list):
        return data[0] if data else None
    return data


# ---------- Compatibilidad: garantías y devoluciones existentes ----------
def listar_garantias_alquiler(apartamento_id=None, estado=None):
    sb = get_client()
    q = sb.table("garantias_alquiler").select("*").order("fecha_recepcion", desc=True)
    if apartamento_id is not None:
        q = q.eq("apartamento_id", apartamento_id)
    if estado:
        q = q.eq("estado", estado)
    res = q.execute()
    return res.data or []


def crear_garantia_alquiler(payload: dict):
    """Registra garantía y entrada de tesorería en una sola transacción SQL."""
    sb = get_service_client()
    return sb.rpc("registrar_garantia_y_movimiento", {"p_payload": payload}).execute()


def registrar_pago_garantia(payload: dict):
    """Registra un abono parcial y su entrada de tesorería en una transacción."""
    sb = get_service_client()
    return sb.rpc("registrar_pago_garantia_y_movimiento", {"p_payload": payload}).execute()


def listar_pagos_garantia(garantia_id):
    sb = get_service_client()
    res = sb.rpc("listar_pagos_garantia", {"p_garantia_id": garantia_id}).execute()
    return res.data or []


def actualizar_monto_acordado_garantia(garantia_id, monto_acordado):
    sb = get_service_client()
    return sb.rpc("actualizar_monto_acordado_garantia", {
        "p_garantia_id": garantia_id,
        "p_monto_acordado": float(monto_acordado),
    }).execute()


def listar_danos_garantia(garantia_id):
    sb = get_client()
    res = (sb.table("danos_garantia_alquiler").select("*")
           .eq("garantia_id", garantia_id).order("fecha", desc=False).execute())
    return res.data or []


def crear_dano_garantia(payload: dict):
    sb = get_client()
    return sb.table("danos_garantia_alquiler").insert(payload).execute()


def actualizar_garantia_alquiler(garantia_id, payload: dict):
    sb = get_client()
    return sb.table("garantias_alquiler").update(payload).eq("id", garantia_id).execute()


def registrar_devolucion_garantia(payload: dict):
    """Registra devolución y salida de tesorería en una sola transacción SQL."""
    sb = get_client()
    return sb.rpc("registrar_devolucion_garantia_y_movimiento", {"p_payload": payload}).execute()


def listar_devoluciones_garantia(garantia_id):
    sb = get_client()
    res = (sb.table("devoluciones_garantia_alquiler").select("*")
           .eq("garantia_id", garantia_id).order("fecha", desc=True).execute())
    return res.data or []


def listar_devoluciones_anticretico(apartamento_id):
    """Lista devoluciones de capital anticrético de un apartamento, sin modificar el contrato."""
    sb = get_client()
    res = (sb.table("devoluciones_anticretico")
           .select("*")
           .eq("apartamento_id", apartamento_id)
           .order("fecha", desc=True)
           .execute())
    return res.data or []


def registrar_devolucion_anticretico(payload: dict):
    """Registra una devolución parcial o total de capital anticrético."""
    sb = get_client()
    return sb.table("devoluciones_anticretico").insert(payload).execute()


def listar_movimientos_garantias_tesoreria():
    """Consulta únicamente entradas y salidas originadas por garantías de alquiler."""
    sb = get_client()
    res = sb.rpc("listar_movimientos_garantias_tesoreria").execute()
    return res.data or []
