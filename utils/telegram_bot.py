"""
Bot de Telegram de la herramienta de financiación.

Hace tres cosas, con los bots y las personas autorizadas que se configuran en el .env:

1. AVISOS: todo lo que antes iba a un solo chat (monitor de concesiones, duplicados...) se envía
   ahora a todos los chats autorizados, y además se avisa de la actividad del equipo
   (convocatorias nuevas, cambios, ampliaciones, resoluciones...).
2. MINI-FRONTAL: la persona escribe al bot y consulta la herramienta: buscar, ver la ficha de una
   convocatoria, ver lo que cierra pronto, las novedades o un resumen. Se maneja con un menú de
   botones; también vale escribir sin más (una palabra = búsqueda, un número = código BDNS).
3. ASISTENTE «Encuentra tu convocatoria»: unas pocas preguntas con botones y devuelve las
   convocatorias afines (usa el mismo recomendador que la web).

Funciona con webhook: Telegram llama a /telegram/<ruta> (ver app.py) cada vez que alguien escribe.
No hay ningún proceso aparte. Solo responde a los chats autorizados; a los demás les dice cuál es su
identificador para que se lo pasen a quien administra el servidor.

Variables de entorno (por bot, con sufijo _2, _3...):
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID    -> primer bot y sus chats autorizados (separados por comas)
    TELEGRAM_BOT_TOKEN_2, TELEGRAM_CHAT_ID_2 -> segundo bot, etc.
    PUBLIC_BASE_URL                          -> por defecto https://financiacion.fade.es
"""

import hashlib
import hmac
import html
import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode

import requests

logger = logging.getLogger(__name__)

API = 'https://api.telegram.org/bot{token}/{metodo}'
BDNS_API = 'https://www.infosubvenciones.es/bdnstrans/api/convocatorias'
BDNS_WEB = 'https://www.infosubvenciones.es/bdnstrans/GE/es/convocatorias/{codigo}'
POR_PAGINA = 6
MAX_RESULTADOS_ASISTENTE = 8
ESTADO_CADUCA_HORAS = 24

ICONO = {'abierta': '🟢', 'cierre_proximo': '🟠', 'sin_fechas': '🟢', 'proxima': '🔵', 'cerrada': '⚫'}


def _base_url():
    return os.environ.get('PUBLIC_BASE_URL', 'https://financiacion.fade.es').rstrip('/')


def _datos_dir():
    base = os.environ.get('DATABASE_PATH') or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'programas_financiacion.json')
    return os.path.dirname(base)


# ============================================================================
# BOTS CONFIGURADOS
# ============================================================================

def _ids(valor):
    return [x.strip() for x in str(valor or '').replace(';', ',').split(',') if x.strip()]


def _secreto(token, sal):
    clave = os.environ.get('SECRET_KEY', 'sin-clave')
    return hashlib.sha256(f'{clave}|{token}|{sal}'.encode()).hexdigest()


def bots():
    """Bots configurados: [{'nombre', 'token', 'chats': [ids autorizados], 'ruta', 'secreto'}]."""
    salida = []
    for sufijo in ('', '_2', '_3', '_4'):
        token = os.environ.get('TELEGRAM_BOT_TOKEN' + sufijo)
        if not token:
            continue
        salida.append({
            'nombre': 'bot' + (sufijo or '_1'),
            'token': token,
            'chats': _ids(os.environ.get('TELEGRAM_CHAT_ID' + sufijo)),
            'ruta': _secreto(token, 'ruta')[:24],          # parte de la URL del webhook
            'secreto': _secreto(token, 'cabecera')[:48],   # cabecera que Telegram envía con cada llamada
        })
    return salida


def bot_por_ruta(ruta):
    for b in bots():
        if hmac.compare_digest(b['ruta'], ruta):
            return b
    return None


def url_webhook(bot):
    return f"{_base_url()}/telegram/{bot['ruta']}"


# ============================================================================
# LLAMADAS A LA API DE TELEGRAM
# ============================================================================

def _api(token, metodo, **params):
    """Llama a la API de Telegram. Devuelve el 'result' o None si falla (sin volcar el token al log)."""
    try:
        r = requests.post(API.format(token=token, metodo=metodo), json=params, timeout=12)
        datos = r.json()
        if not datos.get('ok'):
            logger.warning(f"Telegram {metodo}: {datos.get('description')}")
            return None
        return datos.get('result')
    except Exception as e:
        logger.warning(f"Telegram {metodo}: error de red ({type(e).__name__})")
        return None


def _recortar(texto, maximo=3900):
    return texto if len(texto) <= maximo else texto[:maximo - 1].rstrip() + '…'


def enviar(bot, chat_id, texto, parse_mode='HTML', botones=None, preview=False):
    params = {'chat_id': chat_id, 'text': _recortar(texto), 'disable_web_page_preview': not preview}
    if parse_mode:
        params['parse_mode'] = parse_mode
    if botones:
        params['reply_markup'] = {'inline_keyboard': botones}
    return _api(bot['token'], 'sendMessage', **params) is not None


def editar(bot, chat_id, mensaje_id, texto, parse_mode='HTML', botones=None):
    params = {'chat_id': chat_id, 'message_id': mensaje_id, 'text': _recortar(texto),
              'disable_web_page_preview': True}
    if parse_mode:
        params['parse_mode'] = parse_mode
    params['reply_markup'] = {'inline_keyboard': botones or []}
    return _api(bot['token'], 'editMessageText', **params) is not None


def enviar_a_todos(texto, parse_mode='HTML', botones=None):
    """Envía un aviso a todos los chats autorizados de todos los bots. True si llegó a alguno."""
    ok = False
    destinos = [(b, c) for b in bots() for c in b['chats']]
    if not destinos:
        logger.info("Telegram no configurado (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID); se omite el aviso")
        return False
    for b, chat in destinos:
        if enviar(b, chat, texto, parse_mode, botones):
            ok = True
    return ok


def enviar_en_segundo_plano(texto, parse_mode='HTML', botones=None):
    """Para los avisos de actividad: que enviar a Telegram no retrase la respuesta al usuario."""
    threading.Thread(target=enviar_a_todos, args=(texto, parse_mode, botones), daemon=True).start()


# ============================================================================
# ESTADO DE LA CONVERSACIÓN (pequeña base SQLite, compartida por los procesos de gunicorn)
# ============================================================================

def _db():
    con = sqlite3.connect(os.path.join(_datos_dir(), '.telegram_estado.sqlite'), timeout=10)
    con.execute('CREATE TABLE IF NOT EXISTS estado (bot TEXT, chat TEXT, datos TEXT, ts REAL, PRIMARY KEY (bot, chat))')
    return con


def _estado_get(bot, chat):
    try:
        con = _db()
        fila = con.execute('SELECT datos, ts FROM estado WHERE bot=? AND chat=?', (bot['nombre'], str(chat))).fetchone()
        con.close()
        if fila and time.time() - fila[1] < ESTADO_CADUCA_HORAS * 3600:
            return json.loads(fila[0])
    except Exception as e:
        logger.warning(f"Telegram: no se pudo leer el estado ({e})")
    return {}


def _estado_set(bot, chat, datos):
    try:
        con = _db()
        con.execute('INSERT OR REPLACE INTO estado VALUES (?,?,?,?)',
                    (bot['nombre'], str(chat), json.dumps(datos, ensure_ascii=False), time.time()))
        con.execute('DELETE FROM estado WHERE ts < ?', (time.time() - 7 * 86400,))
        con.commit()
        con.close()
    except Exception as e:
        logger.warning(f"Telegram: no se pudo guardar el estado ({e})")


# ============================================================================
# DATOS Y FORMATO
# ============================================================================

def _h(texto):
    return html.escape(str(texto if texto is not None else ''), quote=False)


def _programas():
    from utils import financing_dashboard
    return financing_dashboard.load_all_financing_programs()


def _por_id(pid):
    return next((p for p in _programas() if p.get('id') == pid), None)


def _nombre(p):
    return p.get('nombre_coloquial') or p.get('nombre') or p.get('id') or '(sin nombre)'


def _url_ficha(p):
    return f"{_base_url()}/financiacion/programa/{quote(str(p.get('id')), safe='')}"


def _euros(valor):
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    return f'{n:,.0f}'.replace(',', '.') + ' €'


def _fecha(valor):
    from utils import recomendador
    return recomendador._fecha(valor)


def _estado_texto(p, hoy=None):
    """('🟢', 'Abierta · cierra el 16/01/2027 (quedan 12 días)')"""
    from utils import recomendador
    hoy = hoy or date.today()
    estado, dias = recomendador._estado(p, hoy)
    conv = p.get('convocatoria') or {}
    cierre, apertura = _fecha(conv.get('fecha_cierre')), _fecha(conv.get('fecha_apertura'))
    if p.get('resuelta'):
        return '✅', 'Resuelta'
    if estado == 'cierre_proximo':
        txt = 'Cierra hoy' if dias == 0 else f'Cierre próximo · cierra el {cierre:%d/%m/%Y} (quedan {dias} día{"s" if dias != 1 else ""})'
    elif estado == 'abierta':
        txt = f'Abierta · cierra el {cierre:%d/%m/%Y} (quedan {dias} días)'
    elif estado == 'sin_fechas':
        txt = 'Abierta (sin fecha de cierre)'
    elif estado == 'proxima':
        txt = 'Próxima apertura' + (f' · {apertura:%d/%m/%Y}' if apertura else '')
    else:
        txt = 'Cerrada' + (f' el {cierre:%d/%m/%Y}' if cierre else '')
    return ICONO.get(estado, '⚪'), txt


def _orden(p, hoy=None):
    from utils import recomendador
    estado, dias = recomendador._estado(p, hoy or date.today())
    prioridad = {'cierre_proximo': 0, 'abierta': 0, 'sin_fechas': 1, 'proxima': 2, 'cerrada': 3}.get(estado, 3)
    return (prioridad, dias if dias is not None else 9999, _nombre(p).casefold())


def texto_ficha(p):
    from utils import recomendador
    fin = p.get('financiacion') or {}
    icono, estado = _estado_texto(p)
    lineas = [f"<b>{_h(_nombre(p))}</b>"]
    if p.get('interes_fade'):
        lineas[0] = '⭐ ' + lineas[0]
    lineas.append(f"🏛 {_h(p.get('organismo') or '—')} · {_h(p.get('ambito') or '')}".rstrip(' ·'))
    lineas.append(f"{icono} {_h(estado)}")
    tipos = ', '.join(recomendador._lista(p.get('tipo_ayuda')))
    if tipos:
        lineas.append(f"🏷 {_h(tipos)}")
    dot = _euros(fin.get('presupuesto_total')) or _euros(fin.get('importe_maximo'))
    ampl = sum(float(a.get('importe') or 0) for a in (p.get('ampliaciones_credito') or []))
    if dot:
        lineas.append(f"💶 Dotación: {dot}" + (f" (+ {_euros(ampl)} de ampliaciones)" if ampl else ''))
    if fin.get('intensidad'):
        intensidad = str(fin['intensidad'])
        lineas.append(f"📐 {_h(intensidad[:170] + ('…' if len(intensidad) > 170 else ''))}")
    benef = ', '.join(recomendador._lista(p.get('beneficiarios')))
    if benef:
        lineas.append(f"👥 {_h(benef[:200])}")
    if p.get('resumen_breve'):
        lineas += ['', f"<i>{_h(str(p['resumen_breve'])[:420])}</i>"]
    extra = []
    if p.get('resuelta') and p.get('concesiones'):
        total = p.get('total_concesiones') or len(p['concesiones'])
        importe = sum(c.get('importe') or 0 for c in p['concesiones'])
        extra.append(f"✅ {total} concesiones" + (f" por {_euros(importe)}" if importe else ''))
    if p.get('resoluciones_manuales'):
        extra.append(f"📝 {len(p['resoluciones_manuales'])} resolución(es) anotada(s)")
    if extra:
        lineas += ['', ' · '.join(extra)]
    if p.get('codigo_bdns'):
        lineas.append(f"\nBDNS {_h(p['codigo_bdns'])}")
    return '\n'.join(lineas)


def botones_ficha(p, volver=None):
    filas = [[{'text': '🔗 Abrir en la herramienta', 'url': _url_ficha(p)}]]
    from utils.concesiones_monitor import _normalizar_bdns
    codigo = _normalizar_bdns(p.get('codigo_bdns'))
    if codigo:
        filas[0].append({'text': '🏛 BDNS', 'url': BDNS_WEB.format(codigo=codigo)})
    if volver:
        filas.append([{'text': '◀ Volver a la lista', 'callback_data': volver}])
    return filas


def _linea_lista(i, p, extra=''):
    icono, estado = _estado_texto(p)
    corto = estado.split(' · ')[0]
    return f"{i}. {icono} <b>{_h(_nombre(p))}</b>\n    {_h(corto)}{extra}"


def _teclado_numeros(n, inicio=0, prefijo='f:'):
    botones = [{'text': str(i + 1), 'callback_data': f'{prefijo}{inicio + i}'} for i in range(n)]
    return [botones[i:i + 4] for i in range(0, len(botones), 4)]


MENU = [
    [{'text': '🔎 Buscar', 'callback_data': 'ayuda_buscar'}, {'text': '🧭 Encuentra tu convocatoria', 'callback_data': 'w:ini'}],
    [{'text': '⏰ Cierran pronto', 'callback_data': 'cierres'}, {'text': '🆕 Novedades', 'callback_data': 'novedades'}],
    [{'text': '🔢 Consultar un BDNS', 'callback_data': 'ayuda_bdns'}, {'text': '📊 Resumen', 'callback_data': 'resumen'}],
]

TEXTO_MENU = (
    "👋 <b>Herramienta de financiación FADE</b>\n\n"
    "Pulsa una opción o escribe directamente:\n"
    "• una <b>palabra</b> (p. ej. <i>digitalización</i>) → busco convocatorias\n"
    "• un <b>código BDNS</b> (p. ej. <i>930250</i>) → te digo si ya está en la herramienta\n\n"
    "Comandos: /buscar /ficha /bdns /encuentra /cierres /novedades /resumen"
)


# ============================================================================
# ACCIONES
# ============================================================================

def accion_menu(bot, chat, st):
    enviar(bot, chat, TEXTO_MENU, botones=MENU)


def accion_buscar(bot, chat, st, consulta, pagina=0, editar_id=None):
    from utils import financing_dashboard
    if consulta is None:
        consulta = st.get('busqueda', {}).get('q', '')
    if not consulta:
        enviar(bot, chat, "Escribe lo que buscas, por ejemplo: <i>/buscar digitalización</i>, o envíame la palabra sin más.")
        return
    if pagina == 0 or st.get('busqueda', {}).get('q') != consulta:
        encontrados = financing_dashboard.load_financing_programs(search_term=consulta)
        encontrados.sort(key=_orden)
        st['busqueda'] = {'q': consulta, 'ids': [p['id'] for p in encontrados]}
    ids = st['busqueda']['ids']
    st['lista'] = ids
    _estado_set(bot, chat, st)
    if not ids:
        enviar(bot, chat, f"No he encontrado nada para «{_h(consulta)}». Prueba con otra palabra o usa /encuentra.")
        return
    total = len(ids)
    paginas = (total + POR_PAGINA - 1) // POR_PAGINA
    pagina = max(0, min(pagina, paginas - 1))
    inicio = pagina * POR_PAGINA
    todos = {p['id']: p for p in _programas()}
    trozo = [todos[i] for i in ids[inicio:inicio + POR_PAGINA] if i in todos]
    lineas = [f"🔎 <b>{total} resultado{'s' if total != 1 else ''}</b> para «{_h(consulta)}»"
              + (f" (página {pagina + 1}/{paginas})" if paginas > 1 else ''), '']
    lineas += [_linea_lista(inicio + i + 1, p) for i, p in enumerate(trozo)]
    teclado = _teclado_numeros(len(trozo), inicio)
    nav = []
    if pagina > 0:
        nav.append({'text': '◀ Anteriores', 'callback_data': f'bp:{pagina - 1}'})
    if pagina < paginas - 1:
        nav.append({'text': 'Siguientes ▶', 'callback_data': f'bp:{pagina + 1}'})
    if nav:
        teclado.append(nav)
    texto = '\n'.join(lineas) + "\n\nPulsa un número para ver la ficha."
    if editar_id:
        editar(bot, chat, editar_id, texto, botones=teclado)
    else:
        enviar(bot, chat, texto, botones=teclado)


def accion_ficha_id(bot, chat, st, pid, volver=None):
    p = _por_id(pid)
    if not p:
        enviar(bot, chat, "No encuentro esa convocatoria (puede haberse eliminado).")
        return
    enviar(bot, chat, texto_ficha(p), botones=botones_ficha(p, volver))


def accion_ficha(bot, chat, st, arg):
    """/ficha <id, código BDNS o parte del nombre>"""
    arg = (arg or '').strip()
    if not arg:
        enviar(bot, chat, "Dime cuál: <i>/ficha 930250</i> (código BDNS) o <i>/ficha huella de carbono</i> (parte del nombre).")
        return
    codigo = _codigo_bdns(arg)
    programas = _programas()
    if codigo:
        from utils.concesiones_monitor import _normalizar_bdns
        hallados = [p for p in programas if _normalizar_bdns(p.get('codigo_bdns')) == codigo]
    else:
        hallados = [p for p in programas if p.get('id') == arg]
        if not hallados:
            from utils import financing_dashboard
            hallados = financing_dashboard.load_financing_programs(search_term=arg)
            hallados.sort(key=_orden)
    if not hallados:
        enviar(bot, chat, f"No he encontrado «{_h(arg)}» en la herramienta.")
    elif len(hallados) == 1:
        enviar(bot, chat, texto_ficha(hallados[0]), botones=botones_ficha(hallados[0]))
    else:
        accion_buscar(bot, chat, st, arg)


def _codigo_bdns(texto):
    """Extrae un código BDNS (5-9 dígitos) de un texto o de una dirección web."""
    t = (texto or '').strip()
    m = re.fullmatch(r'(?:bdns\s*)?(\d{4,9})', t, flags=re.I)
    if m:
        return m.group(1)
    m = re.search(r'convocatorias?/(\d{5,9})', t)
    return m.group(1) if m else None


def _consultar_bdns(codigo):
    try:
        r = requests.get(BDNS_API, params={'numConv': codigo}, headers={'User-Agent': 'Mozilla/5.0'}, timeout=12)
        if r.status_code != 200:
            return None
        d = r.json()
        return d if d.get('codigoBDNS') else None
    except Exception:
        return False   # error de red: distinto de «no existe»


def accion_bdns(bot, chat, st, codigo):
    from utils.concesiones_monitor import _normalizar_bdns
    if not codigo:
        enviar(bot, chat, "Envíame el código BDNS, por ejemplo: <i>/bdns 930250</i>.")
        return
    existentes = [p for p in _programas() if _normalizar_bdns(p.get('codigo_bdns')) == codigo]
    enlace = BDNS_WEB.format(codigo=codigo)
    if existentes:
        cab = f"✅ <b>Sí está en la herramienta</b> (BDNS {codigo})"
        if len(existentes) > 1:
            cab += f"\nOjo: aparece <b>{len(existentes)} veces</b>."
        enviar(bot, chat, cab)
        for p in existentes[:3]:
            enviar(bot, chat, texto_ficha(p), botones=botones_ficha(p))
        return
    d = _consultar_bdns(codigo)
    lineas = [f"❌ <b>No está en la herramienta</b> (BDNS {codigo})"]
    if d:
        organo = d.get('organo')
        if isinstance(organo, dict):
            organo = ' · '.join(x for x in (organo.get('nivel2'), organo.get('nivel3')) if x) or organo.get('nivel1')
        lineas += ['', 'En la BDNS figura así:', f"<b>{_h((d.get('descripcion') or '').strip()[:300])}</b>"]
        if organo:
            lineas.append(f"🏛 {_h(organo)}")
        if d.get('fechaFinSolicitud'):
            lineas.append(f"📅 Fin de solicitudes: {_h(d['fechaFinSolicitud'])}")
        if d.get('presupuestoTotal'):
            lineas.append(f"💶 Presupuesto: {_euros(d['presupuestoTotal']) or _h(d['presupuestoTotal'])}")
        lineas += ['', "Para añadirla: Administración → Añadir desde BDNS."]
    elif d is False:
        lineas += ['', "No he podido consultar la BDNS ahora mismo. Puedes comprobarla en el enlace."]
    else:
        lineas += ['', "Tampoco he encontrado ese código en la BDNS: revisa que esté bien escrito."]
    enviar(bot, chat, '\n'.join(lineas), botones=[[{'text': '🏛 Ver en la BDNS', 'url': enlace}]])


def accion_cierres(bot, chat, st):
    from utils import recomendador
    hoy = date.today()
    proximas = []
    for p in _programas():
        estado, dias = recomendador._estado(p, hoy)
        if estado in ('abierta', 'cierre_proximo') and dias is not None and dias <= 30:
            proximas.append((dias, p))
    proximas.sort(key=lambda x: (x[0], _nombre(x[1]).casefold()))
    if not proximas:
        enviar(bot, chat, "No hay convocatorias que cierren en los próximos 30 días.")
        return
    mostradas = proximas[:10]
    st['lista'] = [p['id'] for _, p in mostradas]
    _estado_set(bot, chat, st)
    lineas = [f"⏰ <b>Cierran en los próximos 30 días</b> ({len(proximas)})", '']
    for i, (dias, p) in enumerate(mostradas, 1):
        icono = '🟠' if dias <= 15 else '🟢'
        cuando = 'hoy' if dias == 0 else f'en {dias} día{"s" if dias != 1 else ""}'
        lineas.append(f"{i}. {icono} <b>{_h(_nombre(p))}</b>\n    cierra {cuando} ({_fecha((p.get('convocatoria') or {}).get('fecha_cierre')):%d/%m})")
    enviar(bot, chat, '\n'.join(lineas), botones=_teclado_numeros(len(mostradas)))


def accion_resumen(bot, chat, st):
    from utils import recomendador
    hoy = date.today()
    cuenta = {'abierta': 0, 'cierre_proximo': 0, 'sin_fechas': 0, 'proxima': 0, 'cerrada': 0}
    programas = _programas()
    for p in programas:
        cuenta[recomendador._estado(p, hoy)[0]] += 1
    resueltas = sum(1 for p in programas if p.get('resuelta'))
    interes = sum(1 for p in programas if p.get('interes_fade'))
    abiertas = cuenta['abierta'] + cuenta['cierre_proximo'] + cuenta['sin_fechas']
    ultimas = leer_actividad(1)
    lineas = ["📊 <b>Resumen de la herramienta</b>", '',
              f"Convocatorias: <b>{len(programas)}</b>",
              f"🟢 Abiertas: <b>{abiertas}</b> (de ellas {cuenta['cierre_proximo']} cierran en 15 días o menos)",
              f"🔵 Próxima apertura: {cuenta['proxima']}",
              f"⚫ Cerradas: {cuenta['cerrada']} (resueltas: {resueltas})",
              f"⭐ Interesantes para FADE: {interes}"]
    if ultimas:
        lineas.append(f"\nÚltima actividad: {_h(ultimas[0]['resumen'])} ({ultimas[0]['ts'][:10]})")
    enviar(bot, chat, '\n'.join(lineas), botones=[[{'text': '🔗 Abrir la herramienta', 'url': _base_url()}]])


def accion_novedades(bot, chat, st):
    eventos = leer_actividad(14)
    if not eventos:
        enviar(bot, chat, "No hay actividad registrada en los últimos 14 días.")
        return
    lineas = ["🆕 <b>Últimas novedades</b> (14 días)", '']
    ids = []
    for e in eventos[:10]:
        ids.append(e.get('id'))
        lineas.append(f"{len(ids)}. {e['icono']} {_h(e['resumen'])}\n    {_h(e['ts'][:16].replace('T', ' '))} · {_h(e.get('usuario') or '')}")
    st['lista'] = ids
    _estado_set(bot, chat, st)
    existentes = {p['id'] for p in _programas()}
    teclado = [b for b in _teclado_numeros(len(ids))]
    # los botones de ficha solo para los que siguen existiendo
    teclado = [[b for b in fila if ids[int(b['callback_data'][2:])] in existentes] for fila in teclado]
    enviar(bot, chat, '\n'.join(lineas), botones=[f for f in teclado if f])


# ============================================================================
# ASISTENTE «ENCUENTRA TU CONVOCATORIA»
# ============================================================================

def _w_texto_y_teclado(bot, chat, st):
    from utils import recomendador as R
    w = st['wizard']
    paso = w['paso']
    cancelar = [{'text': '✖ Cancelar', 'callback_data': 'w:x'}]
    if paso == 'entidad':
        filas = []
        pf = R.PERFILES
        for i in range(0, len(pf), 2):
            filas.append([{'text': p['label'], 'callback_data': f"w:e:{p['id']}"} for p in pf[i:i + 2]])
        return ("🧭 <b>Encuentra tu convocatoria</b> · 1/7\n¿Quién eres?", filas + [cancelar])
    if paso == 'sector':
        opciones = R.opciones_formulario(_programas())
        w['_opts_sector'] = opciones
        sel = set(w['sectores'])
        filas = []
        for i in range(0, len(opciones), 2):
            filas.append([{'text': ('✅ ' if o in sel else '') + o, 'callback_data': f'w:s:{i + j}'}
                          for j, o in enumerate(opciones[i:i + 2])])
        filas.append([{'text': 'Siguiente ▶', 'callback_data': 'w:n:sector'}] + cancelar)
        return ("🧭 2/7 · ¿En qué <b>sector</b> trabajas? (opcional, puedes marcar varios; sin marcar = cualquiera)", filas)
    if paso == 'gasto':
        sel = set(w['gastos'])
        filas = [[{'text': ('✅ ' if g['id'] in sel else '') + g['label'], 'callback_data': f"w:g:{g['id']}"}] for g in R.GASTOS]
        filas.append([{'text': 'Siguiente ▶', 'callback_data': 'w:n:gasto'}] + cancelar)
        return ("🧭 3/7 · ¿Qué quieres <b>financiar</b>? (opcional, varios)", filas)
    if paso == 'tipo':
        sel = set(w['tipos'])
        filas = [[{'text': ('✅ ' if t['id'] in sel else '') + t['label'], 'callback_data': f"w:t:{t['id']}"}] for t in R.TIPOS_FINANCIACION]
        filas.append([{'text': 'Siguiente ▶', 'callback_data': 'w:n:tipo'}] + cancelar)
        return ("🧭 4/7 · ¿Qué <b>tipo de financiación</b> buscas? (opcional, varios; sin marcar = todos)", filas)
    if paso == 'presupuesto':
        filas = [[{'text': r['label'], 'callback_data': f"w:p:{r['id']}"}] for r in R.PRESUPUESTOS]
        filas.append([{'text': 'Aún no lo sé', 'callback_data': 'w:p:-'}] + cancelar)
        return ("🧭 5/7 · ¿Cuál es el <b>presupuesto</b> de tu proyecto?", filas)
    if paso == 'ubicacion':
        filas = [[{'text': txt, 'callback_data': f'w:u:{k}'}] for k, txt in R.UBICACIONES.items()]
        return ("🧭 6/7 · ¿<b>Dónde</b>?", filas + [cancelar])
    filas = [[{'text': txt, 'callback_data': f'w:z:{k}'}] for k, txt in R.PLAZOS.items()]
    return ("🧭 7/7 · ¿<b>Cuándo</b> lo necesitas?", filas + [cancelar])


def _w_mostrar(bot, chat, st, editar_id=None):
    texto, teclado = _w_texto_y_teclado(bot, chat, st)
    _estado_set(bot, chat, st)
    if editar_id:
        editar(bot, chat, editar_id, texto, botones=teclado)
    else:
        enviar(bot, chat, texto, botones=teclado)


def _w_resultados(bot, chat, st, editar_id=None):
    from utils import recomendador as R
    w = st['wizard']
    programas = _programas()
    r = R.recomendar(programas, w['entidad'], w['sectores'], w['gastos'], w['ubicacion'], w['plazo'],
                     w['presupuesto'] or None, tipos=w['tipos'])
    perfil = R.PERFIL_POR_ID[w['entidad']]
    ok = r['recomendadas'][:MAX_RESULTADOS_ASISTENTE]
    resto = MAX_RESULTADOS_ASISTENTE - len(ok)
    revisar = r['revisar'][:resto] if resto > 0 else []
    mostrar = ok + revisar
    st['lista'] = [x['id'] for x in mostrar]
    st['wizard'] = None
    _estado_set(bot, chat, st)
    lineas = [f"🧭 <b>Resultado para: {_h(perfil['label'])}</b>"]
    n_rec, n_rev = len(r['recomendadas']), len(r['revisar'])
    if not mostrar:
        lineas += ['', "No he encontrado convocatorias que encajen con estos datos. Prueba a ampliar el plazo («Estoy planificando») o a quitar algún filtro."]
    else:
        lineas.append(f"{n_rec} encaja{'n' if n_rec != 1 else ''}" + (f" y {n_rev} más puede{'n' if n_rev != 1 else ''} encajar (revisar bases)" if n_rev else '') + ':')
        lineas.append('')
        for i, x in enumerate(mostrar, 1):
            extra = ''
            if x.get('ayuda_estimada'):
                extra = f"\n    💶 Ayuda orientativa: {_h(x['ayuda_estimada']['texto'])}"
            elif x.get('dotacion'):
                extra = f"\n    💶 Dotación: {_euros(x['dotacion'])}"
            icono = {'abierta': '🟢', 'cierre_proximo': '🟠', 'sin_fechas': '🟢', 'proxima': '🔵', 'cerrada': '⚫'}.get(x['estado'], '⚪')
            aviso = ' ⚠️' if x in revisar else ''
            motivo = x['motivos'][-1] if x['motivos'] else ''
            lineas.append(f"{i}. {icono} <b>{_h(x['nombre'])}</b>{aviso}\n    {_h(motivo)}{extra}")
    consulta = [('entidad', w['entidad']), ('ubicacion', w['ubicacion']), ('plazo', w['plazo']), ('buscar', '1')]
    consulta += [('sector', s) for s in w['sectores']] + [('gasto', g) for g in w['gastos']] + [('tipo', t) for t in w['tipos']]
    if w['presupuesto']:
        consulta.append(('presupuesto', w['presupuesto']))
    teclado = _teclado_numeros(len(mostrar))
    teclado.append([{'text': '🔗 Ver todos en la herramienta', 'url': f"{_base_url()}/financiacion/busca-tu-convocatoria?{urlencode(consulta)}"}])
    teclado.append([{'text': '🧭 Nueva búsqueda', 'callback_data': 'w:ini'}])
    texto = '\n'.join(lineas) + ("\n\nPulsa un número para ver la ficha." if mostrar else '')
    if editar_id:
        editar(bot, chat, editar_id, texto, botones=teclado)
    else:
        enviar(bot, chat, texto, botones=teclado)


def accion_wizard(bot, chat, st, datos, mensaje_id):
    """datos: lo que sigue a 'w:' en el callback."""
    from utils import recomendador as R
    if datos == 'x':
        st['wizard'] = None
        _estado_set(bot, chat, st)
        editar(bot, chat, mensaje_id, "Búsqueda cancelada. Escribe /menu cuando quieras volver.", botones=[])
        return
    if datos == 'ini':
        st['wizard'] = {'paso': 'entidad', 'entidad': '', 'sectores': [], 'gastos': [], 'tipos': [],
                        'presupuesto': '', 'ubicacion': 'asturias', 'plazo': 'todas'}
        _w_mostrar(bot, chat, st)
        return
    w = st.get('wizard')
    if not w:
        enviar(bot, chat, "Esa búsqueda ha caducado. Escribe /encuentra para empezar otra.")
        return
    tipo, _, valor = datos.partition(':')
    sig = None
    if tipo == 'e' and valor in R.PERFIL_POR_ID:
        w['entidad'], sig = valor, 'sector'
    elif tipo == 's':
        opciones = w.get('_opts_sector') or R.opciones_formulario(_programas())
        try:
            etiqueta = opciones[int(valor)]
        except (ValueError, IndexError):
            return
        w['sectores'] = [s for s in w['sectores'] if s != etiqueta] if etiqueta in w['sectores'] else w['sectores'] + [etiqueta]
    elif tipo == 'g' and valor in R.GASTO_POR_ID:
        w['gastos'] = [g for g in w['gastos'] if g != valor] if valor in w['gastos'] else w['gastos'] + [valor]
    elif tipo == 't' and valor in R.TIPO_FINANCIACION_POR_ID:
        w['tipos'] = [t for t in w['tipos'] if t != valor] if valor in w['tipos'] else w['tipos'] + [valor]
    elif tipo == 'n':
        sig = {'sector': 'gasto', 'gasto': 'tipo', 'tipo': 'presupuesto'}.get(valor)
    elif tipo == 'p':
        w['presupuesto'] = '' if valor == '-' else (valor if valor in R.PRESUPUESTO_POR_ID else '')
        sig = 'ubicacion'
    elif tipo == 'u' and valor in R.UBICACIONES:
        w['ubicacion'], sig = valor, 'plazo'
    elif tipo == 'z' and valor in R.PLAZOS:
        w['plazo'] = valor
        _w_resultados(bot, chat, st, editar_id=mensaje_id)
        return
    else:
        return
    if sig:
        w['paso'] = sig
    _w_mostrar(bot, chat, st, editar_id=mensaje_id)


# ============================================================================
# REGISTRO DE ACTIVIDAD Y AVISOS AL EQUIPO
# ============================================================================

def _ruta_actividad():
    return os.path.join(_datos_dir(), 'actividad.jsonl')


def registrar_actividad(evento):
    try:
        with open(_ruta_actividad(), 'a', encoding='utf-8') as f:
            f.write(json.dumps(evento, ensure_ascii=False) + '\n')
    except Exception as e:
        logger.warning(f"No se pudo registrar la actividad: {e}")


def leer_actividad(dias):
    """Eventos de los últimos `dias` días, del más reciente al más antiguo."""
    limite = (datetime.now() - timedelta(days=dias)).isoformat()
    try:
        with open(_ruta_actividad(), encoding='utf-8') as f:
            eventos = [json.loads(l) for l in f if l.strip()]
    except FileNotFoundError:
        return []
    except Exception as e:
        logger.warning(f"No se pudo leer la actividad: {e}")
        return []
    return [e for e in reversed(eventos) if e.get('ts', '') >= limite]


CAMPOS_COMPARADOS = [
    ('nombre_coloquial', 'Nombre'), ('organismo', 'Organismo'), ('tipo_ayuda', 'Tipo de ayuda'), ('ambito', 'Ámbito'),
    ('codigo_bdns', 'Código BDNS'), ('resumen_breve', 'Resumen'), ('descripcion_detallada', 'Descripción'),
    ('descripcion_es_objeto', 'Marca de objeto oficial'), ('beneficiarios', 'Beneficiarios'), ('sectores', 'Sectores'),
    ('tipo_proyecto', 'Tipo de proyecto'), ('fondos_europeos', 'Fondos europeos'), ('requisitos', 'Requisitos'),
    ('gastos_subvencionables', 'Gastos subvencionables'), ('comentarios', 'Comentarios'),
    ('interes_fade', 'Interesante para FADE'),
    ('convocatoria.fecha_apertura', 'Fecha de apertura'), ('convocatoria.fecha_cierre', 'Fecha de cierre'),
    ('financiacion.intensidad', 'Intensidad'), ('financiacion.presupuesto_total', 'Dotación total'),
    ('financiacion.presupuesto_minimo', 'Presupuesto mínimo'), ('financiacion.presupuesto_maximo', 'Presupuesto máximo'),
    ('financiacion.importe_minimo_subvencionable', 'Importe mínimo'), ('financiacion.importe_maximo_subvencionable', 'Importe máximo'),
    ('enlaces.url_bdns', 'Enlace BDNS'), ('enlaces.convocatoria', 'Enlace de la convocatoria'),
    ('enlaces.bases_reguladoras', 'Enlace de las bases'), ('enlaces.extracto', 'Enlace del extracto'),
]


def _valor(p, ruta):
    v = p
    for k in ruta.split('.'):
        v = v.get(k) if isinstance(v, dict) else None
    return v


def _norm(v):
    """Para comparar: vacíos iguales, números como número, textos sin espacios sobrantes."""
    if v in (None, '', [], {}, 'null', 'nan', False):
        return None
    if isinstance(v, list):
        return tuple(_norm(x) for x in v if _norm(x) is not None) or None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        t = ' '.join(v.split())
        try:
            return float(t)
        except ValueError:
            return t
    return v


def diferencias(antes, despues):
    """Lista de (etiqueta, antes, despues) de los campos que han cambiado."""
    cambios = []
    for ruta, etiqueta in CAMPOS_COMPARADOS:
        a, d = _norm(_valor(antes, ruta)), _norm(_valor(despues, ruta))
        if a != d:
            cambios.append((etiqueta, _valor(antes, ruta), _valor(despues, ruta)))
    return cambios


def _corto(v):
    if isinstance(v, list):
        v = ', '.join(str(x) for x in v)
    if v in (None, ''):
        return '—'
    t = ' '.join(str(v).split())
    return t if len(t) <= 45 else t[:44] + '…'


def notificar_actividad(tipo, programa, usuario, cambios=None, detalle=''):
    """
    Avisa al equipo de lo que acaba de hacer alguien. tipo: nueva | modificada | eliminada |
    ampliacion | resolucion | interes. Nunca debe romper la operación que lo origina.
    """
    try:
        nombre = _nombre(programa)
        icono, titulo = {
            'nueva': ('🆕', 'Convocatoria nueva'), 'modificada': ('✏️', 'Convocatoria modificada'),
            'eliminada': ('🗑', 'Convocatoria eliminada'), 'ampliacion': ('💶', 'Ampliación de crédito anotada'),
            'resolucion': ('📝', 'Resolución anotada'), 'interes': ('⭐', 'Marca «interesante para FADE»'),
        }[tipo]
        lineas = [f"{icono} <b>{titulo}</b>", f"<b>{_h(nombre)}</b>"]
        if tipo == 'nueva':
            _, estado = _estado_texto(programa)
            lineas.append(f"🏛 {_h(programa.get('organismo') or '—')}")
            lineas.append(f"📅 {_h(estado)}")
            if programa.get('codigo_bdns'):
                lineas.append(f"BDNS {_h(programa['codigo_bdns'])}")
        if cambios:
            lineas.append('')
            for etiqueta, antes, despues in cambios[:8]:
                if etiqueta in ('Resumen', 'Descripción', 'Requisitos', 'Gastos subvencionables', 'Comentarios'):
                    lineas.append(f"• {_h(etiqueta)}")
                else:
                    lineas.append(f"• {_h(etiqueta)}: {_h(_corto(antes))} → {_h(_corto(despues))}")
            if len(cambios) > 8:
                lineas.append(f"• … y {len(cambios) - 8} cambio(s) más")
        if detalle:
            lineas.append(f"\n{_h(detalle)}")
        lineas.append(f"\n👤 {_h(usuario or 'administración')}")
        botones = None
        if tipo != 'eliminada' and programa.get('id'):
            botones = [[{'text': '🔗 Abrir la ficha', 'url': _url_ficha(programa)}]]
        registrar_actividad({
            'ts': datetime.now().isoformat(timespec='seconds'), 'tipo': tipo, 'id': programa.get('id'),
            'usuario': usuario, 'icono': icono,
            'resumen': f"{titulo}: {nombre}",
        })
        enviar_en_segundo_plano('\n'.join(lineas), botones=botones)
    except Exception as e:
        logger.warning(f"No se pudo avisar de la actividad por Telegram: {e}")


# ============================================================================
# ENTRADA: UNA ACTUALIZACIÓN DE TELEGRAM
# ============================================================================

COMANDOS_BOT = [
    ('menu', 'Menú principal'), ('buscar', 'Buscar convocatorias'), ('ficha', 'Ver la ficha de una convocatoria'),
    ('bdns', 'Comprobar si un BDNS está en la herramienta'), ('encuentra', 'Asistente: encuentra tu convocatoria'),
    ('cierres', 'Convocatorias que cierran pronto'), ('novedades', 'Últimas novedades del equipo'),
    ('resumen', 'Resumen de la herramienta'), ('ayuda', 'Ayuda'),
]


def procesar(bot, update):
    """Atiende una actualización (mensaje o pulsación de botón) de un chat autorizado."""
    cb = update.get('callback_query')
    msg = (cb or {}).get('message') or update.get('message') or update.get('edited_message')
    if not msg:
        return
    chat = msg['chat']['id']
    if str(chat) not in bot['chats']:
        logger.warning(f"Telegram: chat no autorizado {chat} en {bot['nombre']}")
        if cb:
            _api(bot['token'], 'answerCallbackQuery', callback_query_id=cb['id'])
        enviar(bot, chat, "Este bot es de uso interno de FADE.\n\nTu identificador de chat es "
                          f"<code>{chat}</code>. Si formas parte del equipo, pásaselo a quien administra "
                          "la herramienta para que te dé acceso.")
        return

    st = _estado_get(bot, chat)
    try:
        if cb:
            _api(bot['token'], 'answerCallbackQuery', callback_query_id=cb['id'])
            _callback(bot, chat, st, cb.get('data') or '', msg['message_id'])
        else:
            _mensaje(bot, chat, st, (msg.get('text') or '').strip())
    except Exception:
        logger.exception("Telegram: error atendiendo la actualización")
        enviar(bot, chat, "Ha ocurrido un error al atender tu petición. Inténtalo de nuevo en unos minutos.")


def _mensaje(bot, chat, st, texto):
    if not texto:
        return
    if texto.startswith('/'):
        cmd, _, arg = texto[1:].partition(' ')
        cmd, arg = cmd.split('@')[0].lower(), arg.strip()
        if cmd in ('start', 'menu', 'ayuda', 'help'):
            return accion_menu(bot, chat, st)
        if cmd == 'buscar':
            return accion_buscar(bot, chat, st, arg)
        if cmd == 'ficha':
            return accion_ficha(bot, chat, st, arg)
        if cmd == 'bdns':
            return accion_bdns(bot, chat, st, _codigo_bdns(arg) if arg else None)
        if cmd in ('encuentra', 'asistente'):
            return accion_wizard(bot, chat, st, 'ini', None)
        if cmd == 'cierres':
            return accion_cierres(bot, chat, st)
        if cmd == 'novedades':
            return accion_novedades(bot, chat, st)
        if cmd == 'resumen':
            return accion_resumen(bot, chat, st)
        if cmd == 'cancelar':
            st['wizard'] = None
            _estado_set(bot, chat, st)
            return enviar(bot, chat, "Hecho. Escribe /menu para ver las opciones.")
        return enviar(bot, chat, "No conozco ese comando. Escribe /menu para ver lo que puedo hacer.")
    codigo = _codigo_bdns(texto)
    if codigo:
        return accion_bdns(bot, chat, st, codigo)
    return accion_buscar(bot, chat, st, texto)


def _callback(bot, chat, st, datos, mensaje_id):
    if datos == 'm':
        return accion_menu(bot, chat, st)
    if datos == 'ayuda_buscar':
        return enviar(bot, chat, "🔎 Escribe lo que buscas (una palabra o dos, por ejemplo <i>digitalización</i> o <i>contratar personal</i>) y te enseño las convocatorias.")
    if datos == 'ayuda_bdns':
        return enviar(bot, chat, "🔢 Envíame el <b>código BDNS</b> (por ejemplo <i>930250</i>) y te digo si ya está en la herramienta.")
    if datos == 'cierres':
        return accion_cierres(bot, chat, st)
    if datos == 'novedades':
        return accion_novedades(bot, chat, st)
    if datos == 'resumen':
        return accion_resumen(bot, chat, st)
    if datos.startswith('w:'):
        return accion_wizard(bot, chat, st, datos[2:], mensaje_id)
    if datos.startswith('bp:'):
        try:
            pagina = int(datos[3:])
        except ValueError:
            return
        q = st.get('busqueda', {}).get('q')
        if not q:
            return enviar(bot, chat, "Esa búsqueda ha caducado. Escribe lo que buscas de nuevo.")
        return accion_buscar(bot, chat, st, q, pagina, editar_id=mensaje_id)
    if datos.startswith('f:'):
        try:
            pid = (st.get('lista') or [])[int(datos[2:])]
        except (ValueError, IndexError):
            return enviar(bot, chat, "Esa lista ha caducado. Vuelve a lanzar la búsqueda.")
        return accion_ficha_id(bot, chat, st, pid)


# ============================================================================
# CONFIGURACIÓN DE LOS BOTS (webhook y menú de comandos)
# ============================================================================

def configurar_bot(bot, quitar=False):
    """Registra (o quita) el webhook y el menú de comandos de un bot. Devuelve un resumen legible."""
    if quitar:
        ok = _api(bot['token'], 'deleteWebhook', drop_pending_updates=False)
        return f"{bot['nombre']}: webhook {'quitado' if ok is not None else 'NO se pudo quitar'}"
    ok = _api(bot['token'], 'setWebhook', url=url_webhook(bot), secret_token=bot['secreto'],
              allowed_updates=['message', 'callback_query'], drop_pending_updates=False)
    _api(bot['token'], 'setMyCommands', commands=[{'command': c, 'description': d} for c, d in COMANDOS_BOT])
    info = _api(bot['token'], 'getWebhookInfo') or {}
    return (f"{bot['nombre']}: webhook {'activado' if ok is not None else 'NO se pudo activar'} · "
            f"pendientes: {info.get('pending_update_count')} · último error: {info.get('last_error_message') or 'ninguno'}")
