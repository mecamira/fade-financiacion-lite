"""
FADE - Herramienta de Financiación (Versión Producción Lite)
Solo incluye: Dashboard Público, Gestión Convocatorias, Análisis Compatibilidad
"""

# Cargar variables de entorno desde .env
from dotenv import load_dotenv
load_dotenv()

from flask import Flask, render_template, request, jsonify, session, redirect, url_for, send_from_directory
from functools import wraps
import os
import json
from datetime import datetime
import logging
import traceback

# Importar utilidades necesarias
from utils import financing_dashboard
from utils import pdf_processor
from utils.convocatoria_extractor_updated import ConvocatoriaExtractor
from utils.bdns_scraper import BDNSScraper
from utils.compatibility_analyzer import CompatibilityAnalyzer

# Configuración
from config import Config

# Inicializar Flask
app = Flask(__name__)
app.config.from_object(Config)

# La app va detrás de nginx en el mismo servidor: tomar la IP y el esquema
# (http/https) de sus cabeceras. Solo es seguro porque el puerto 8000 se publica
# únicamente en 127.0.0.1 (docker-compose.yml) y nadie más puede falsearlas.
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# Endurecer la cookie de sesión (SESSION_COOKIE_SECURE se activa desde .env
# cuando el sitio ya va por HTTPS; ver config.py)
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# ============================================================================
# FILTROS PERSONALIZADOS DE JINJA2
# ============================================================================

@app.template_filter('format_importe')
def format_importe_filter(valor):
    """
    Filtro Jinja2 para formatear importes al estilo español.
    Formato: 15.000,00 € (punto para miles, coma para decimales, 2 decimales)
    """
    if not valor or valor == 'null' or valor == 'nan':
        return 'No especificado'

    try:
        # Convertir a float
        numero = float(valor)

        # Formatear con separador de miles español (punto) y decimales (coma)
        # Formatear primero con punto decimal estándar
        formatted = f"{numero:,.2f}"

        # Intercambiar coma y punto para formato español
        # En formato US: 1,234.56 -> En formato ES: 1.234,56
        formatted = formatted.replace(',', 'TEMP')  # Guardar comas temporalmente
        formatted = formatted.replace('.', ',')      # Punto decimal → coma
        formatted = formatted.replace('TEMP', '.')   # Comas de miles → puntos

        return f"{formatted} €"
    except (ValueError, TypeError):
        return 'No especificado'

# Crear directorio de logs si no existe
log_dir = app.config.get('LOG_DIR', 'logs')
os.makedirs(log_dir, exist_ok=True)

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(log_dir, 'app.log')),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Inicializar componentes
convocatoria_extractor = ConvocatoriaExtractor()
bdns_scraper = BDNSScraper()
compatibility_analyzer = CompatibilityAnalyzer()


# ============================================================================
# DECORADOR DE AUTENTICACIÓN
# ============================================================================

def login_required(f):
    """Decorador para proteger rutas de administración"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login', next=request.url))
        return f(*args, **kwargs)
    return decorated_function


def destino_seguro(destino):
    """Devuelve la ruta interna a la que redirigir tras el login, o None si apunta fuera de este sitio"""
    from urllib.parse import urlparse
    if not destino:
        return None
    u = urlparse(destino)
    if u.scheme not in ('', 'http', 'https') or (u.netloc and u.netloc != request.host):
        return None
    ruta = u.path or '/'
    if not ruta.startswith('/') or ruta.startswith('//'):
        return None
    return ruta + (('?' + u.query) if u.query else '')


def admin_api_required(f):
    """Como login_required, pero para APIs: responde 401 en JSON en vez de redirigir al login"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'error': 'Se requiere sesión de administración'}), 401
        return f(*args, **kwargs)
    return decorated_function


# ============================================================================
# CABECERAS DE SEGURIDAD
# ============================================================================

# Todo el front se sirve desde nuestro propio dominio (librerías en static/vendor).
# 'unsafe-inline' hace falta porque las plantillas llevan scripts y estilos en línea.
CSP = ("default-src 'self'; "
       "script-src 'self' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; "
       "font-src 'self' data:; "
       "connect-src 'self'; worker-src 'self' blob:; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; "
       "frame-ancestors 'none'")


@app.after_request
def cabeceras_seguridad(resp):
    resp.headers.setdefault('Content-Security-Policy', CSP)
    resp.headers.setdefault('X-Frame-Options', 'DENY')
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    resp.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    resp.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=(), usb=()')
    # Páginas y datos dinámicos (detrás de la sesión de socio): que ningún navegador ni proxy los guarde.
    # Los estáticos y /guia ya traen su propia política de caché.
    if 'Cache-Control' not in resp.headers and resp.mimetype in ('text/html', 'application/json'):
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
        resp.headers['Pragma'] = 'no-cache'
    return resp


# ============================================================================
# RUTAS DE AUTENTICACIÓN
# ============================================================================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Login para administradores (usuario + contraseña hasheada, con rate limiting)"""
    from utils import admin_auth

    ip = request.headers.get('X-Real-IP') or request.remote_addr or 'desconocida'

    if request.method == 'POST':
        # Bloqueo temporal tras demasiados intentos fallidos
        restante = admin_auth.comprobar_bloqueo(ip)
        if restante > 0:
            minutos = max(1, restante // 60)
            logger.warning(f"Login bloqueado por rate limit — IP: {ip}")
            return render_template(
                'admin_login.html',
                error=f"Demasiados intentos fallidos. Inténtalo de nuevo en {minutos} minuto(s)."
            )

        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''

        nombre = admin_auth.verify_credentials(username, password)
        if nombre:
            admin_auth.limpiar_intentos(ip)
            session.clear()
            session['admin_logged_in'] = True
            session['admin_username'] = nombre
            session.permanent = True
            logger.info(f"Admin login exitoso — usuario: {username} — IP: {ip}")

            return redirect(destino_seguro(request.args.get('next')) or url_for('gestionar_convocatorias'))
        else:
            admin_auth.registrar_intento_fallido(ip)
            logger.warning(f"Intento de login fallido — usuario: {username!r} — IP: {ip}")
            return render_template('admin_login.html', error="Usuario o contraseña incorrectos",
                                   sin_usuarios=not admin_auth.hay_usuarios_configurados())

    return render_template('admin_login.html',
                           sin_usuarios=not admin_auth.hay_usuarios_configurados())


@app.route('/admin/logout')
def admin_logout():
    """Cerrar sesión de administrador"""
    session.pop('admin_logged_in', None)
    logger.info("Admin logout")
    return redirect(url_for('dashboard'))


# ============================================================================
# ACCESO DE SOCIOS (enlace firmado desde la zona privada de fade.es)
# ============================================================================

# Rutas accesibles sin sesión de socio aunque el acceso sea obligatorio
RUTAS_SIN_SESION_SOCIO = {'acceso_socios', 'admin_login', 'admin_logout', 'health_check', 'static', 'telegram_webhook'}


def _destino_valido(ruta):
    """Solo se recuerdan páginas del buscador (nunca otras direcciones)."""
    return bool(ruta) and ruta.startswith(('/financiacion/', '/guia')) and not ruta.startswith('//') \
        and not ruta.startswith('/financiacion/gestionar') and not ruta.startswith('/financiacion/editar') \
        and '\n' not in ruta and '\r' not in ruta


@app.before_request
def exigir_sesion_socio():
    """Con SOCIOS_ACCESO_OBLIGATORIO=1, solo entran socios (vía /acceso) y admins"""
    # Intermark enlaza al dashboard con el token (?token=): se acepta igual que en /acceso,
    # y se redirige al dashboard limpio para que el token no se quede en la barra de direcciones
    if request.endpoint == 'dashboard' and request.method == 'GET' and request.args.get('token'):
        return acceso_socios()
    if not app.config['SOCIOS_ACCESO_OBLIGATORIO']:
        return None
    if request.endpoint in RUTAS_SIN_SESION_SOCIO:
        return None
    if session.get('socio_id') or session.get('admin_logged_in'):
        return None
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Sesión caducada. Accede desde la zona privada de fade.es.'}), 401
    # Con enlace profundo (ficha de un correo) se va a la URL de fade.es que genera el token, que lleva al login
    # si hace falta y vuelve con el token; sin él, al login como siempre
    destino_valido = request.method == 'GET' and _destino_valido(request.path)
    respuesta = redirect(app.config['SOCIOS_ENTRADA_URL'] if destino_valido else app.config['SOCIOS_LOGIN_URL'])
    if destino_valido:
        # Enlace profundo (p. ej. la ficha de un correo): se recuerda 30 min para llevar al socio
        # allí cuando vuelva de fade.es con su enlace firmado
        destino = request.path + (('?' + request.query_string.decode('utf-8', 'ignore')) if request.query_string else '')
        respuesta.set_cookie('destino_fade', destino, max_age=1800, httponly=True,
                             secure=request.is_secure, samesite='Lax')
    return respuesta


@app.route('/acceso')
def acceso_socios():
    """Entrada desde la zona privada de fade.es con un token firmado (JWT)"""
    import tempfile
    from utils import acceso_socios as acceso

    ip = request.headers.get('X-Real-IP') or request.remote_addr or 'desconocida'
    try:
        socio_id = acceso.validar_token(
            request.args.get('token', ''),
            app.config['SOCIOS_JWT_SECRET'],
            # Registro de tokens usados: basta con que dure lo que un token (2 min),
            # y /tmp del contenedor siempre es escribible y común a los workers
            tempfile.gettempdir(),
        )
    except acceso.TokenInvalido as e:
        logger.warning(f"Acceso de socio rechazado — {e} — IP: {ip}")
        return redirect(app.config['SOCIOS_LOGIN_URL'])

    session.clear()
    session['socio_id'] = socio_id
    session.permanent = True
    logger.info(f"Acceso de socio — id: {socio_id} — IP: {ip}")
    destino = request.cookies.get('destino_fade', '')
    respuesta = redirect(destino if _destino_valido(destino.split('?')[0]) else url_for('dashboard'))
    respuesta.delete_cookie('destino_fade')
    return respuesta


@app.route('/telegram/<ruta>', methods=['POST'])
def telegram_webhook(ruta):
    """Telegram avisa aquí de cada mensaje que recibe el bot (ver utils/telegram_bot.py).
    Solo se atiende si la ruta y la cabecera secreta corresponden a un bot configurado."""
    import hmac
    from utils import telegram_bot
    bot = telegram_bot.bot_por_ruta(ruta)
    cabecera = request.headers.get('X-Telegram-Bot-Api-Secret-Token', '')
    if not bot or not hmac.compare_digest(cabecera, bot['secreto']):
        return '', 404
    try:
        telegram_bot.procesar(bot, request.get_json(silent=True) or {})
    except Exception:
        logger.exception("Error en el webhook de Telegram")
    return '', 200      # siempre 200: si no, Telegram reintenta la misma actualización


@app.route('/guia')
def guia_usuario():
    """Guía de usuario interactiva (HTML autocontenido; se regenera con docs/presentacion).
    Pasa por la puerta de socios; admite #N para abrir en una diapositiva concreta."""
    respuesta = send_from_directory(os.path.join(app.root_path, 'guia'), 'guia.html',
                                    mimetype='text/html', max_age=0)  # revalida siempre (ETag): un cambio llega a todos
    respuesta.cache_control.must_revalidate = True
    return respuesta


# ============================================================================
# MÓDULO 1: DASHBOARD PÚBLICO DE PROGRAMAS
# ============================================================================

@app.route('/')
@app.route('/financiacion/dashboard')
def dashboard():
    """Dashboard público de programas de financiación"""
    try:
        # Obtener estadísticas
        stats = financing_dashboard.get_financing_stats()
        
        # Obtener opciones para filtros
        filter_options = financing_dashboard.get_financing_filter_options()
        
        # Obtener todos los programas inicialmente
        programas = financing_dashboard.load_all_financing_programs()
        
        return render_template(
            'financiacion_dashboard.html',
            stats=stats,
            filter_options=filter_options,
            programas=programas
        )
    except Exception as e:
        logger.error(f"Error en dashboard: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.route('/financiacion/busca-tu-convocatoria')
def busca_convocatoria():
    """
    Recomendador orientativo: la persona indica su figura, sector, qué quiere
    financiar, ubicación, cuándo lo necesita y el presupuesto de su proyecto, y se
    le muestran las convocatorias que encajan (con una ayuda orientativa cuando
    se puede calcular).
    El resultado se calcula en el servidor con reglas deterministas
    (utils/recomendador.py), sin IA ni servicios externos.
    El formulario envía por GET para que cada búsqueda tenga una URL compartible.
    """
    from utils import recomendador

    contexto = {
        'perfiles': recomendador.PERFILES, 'ubicaciones': recomendador.UBICACIONES,
        'gastos_opts': recomendador.GASTOS, 'plazos': recomendador.PLAZOS,
        'presupuestos': recomendador.PRESUPUESTOS, 'sectores_opts': [], 'tipos_opts': recomendador.TIPOS_FINANCIACION,
        'sel': {'entidad': '', 'sectores': [], 'gastos': [], 'tipos': [], 'ubicacion': 'asturias',
                'plazo': 'todas', 'presupuesto': ''},
        'buscado': 'buscar' in request.args, 'resultado': None, 'perfil': None, 'error': None,
    }
    try:
        programas = financing_dashboard.load_all_financing_programs()
        sectores_opts = recomendador.opciones_formulario(programas)
        sel = contexto['sel']
        sel['entidad'] = request.args.get('entidad', '')
        sel['sectores'] = recomendador.filtrar_validos(request.args.getlist('sector'), sectores_opts)
        sel['gastos'] = [g for g in request.args.getlist('gasto') if g in recomendador.GASTO_POR_ID]
        sel['tipos'] = [t for t in request.args.getlist('tipo') if t in recomendador.TIPO_FINANCIACION_POR_ID]
        sel['ubicacion'] = request.args.get('ubicacion', 'asturias')
        if sel['ubicacion'] not in recomendador.UBICACIONES:
            sel['ubicacion'] = 'asturias'
        sel['plazo'] = request.args.get('plazo', 'todas')
        if sel['plazo'] not in recomendador.PLAZOS:
            sel['plazo'] = 'todas'
        sel['presupuesto'] = request.args.get('presupuesto', '')
        if sel['presupuesto'] not in recomendador.PRESUPUESTO_POR_ID:
            sel['presupuesto'] = ''
        contexto['sectores_opts'] = sectores_opts

        if contexto['buscado']:
            if sel['entidad'] not in recomendador.PERFIL_POR_ID:
                contexto['error'] = 'Elige primero quién eres para poder buscar.'
            else:
                contexto['perfil'] = recomendador.PERFIL_POR_ID[sel['entidad']]
                resultado = recomendador.recomendar(
                    programas, sel['entidad'], sel['sectores'], sel['gastos'], sel['ubicacion'],
                    sel['plazo'], sel['presupuesto'] or None, tipos=sel['tipos'])
                contexto['resultado'] = resultado
                logger.info(
                    f"Recomendador: figura={sel['entidad']} sectores={len(sel['sectores'])} "
                    f"gastos={','.join(sel['gastos']) or '-'} tipos={','.join(sel['tipos']) or '-'} ubicacion={sel['ubicacion']} "
                    f"plazo={sel['plazo']} presupuesto={sel['presupuesto'] or '-'} -> "
                    f"{len(resultado['recomendadas'])} recomendadas, {len(resultado['revisar'])} a revisar")
    except Exception as e:
        logger.error(f"Error en el recomendador: {e}")
        logger.error(traceback.format_exc())
        contexto['resultado'] = None
        contexto['error'] = 'Ha ocurrido un error al buscar. Inténtalo de nuevo en unos minutos.'
    return render_template('busca_convocatoria.html', **contexto)


@app.route('/api/programas-financiacion', methods=['GET'])
def get_programas():
    """API para obtener programas con filtros"""
    try:
        # Obtener parámetros de filtro (cada uno puede repetirse para elegir varios valores)
        organismo = request.args.getlist('organismo')
        tipo_ayuda = request.args.getlist('tipo_ayuda')
        ambito = request.args.getlist('ambito')
        beneficiario = request.args.getlist('beneficiario')
        sector = request.args.getlist('sector')
        tipo_proyecto = request.args.getlist('tipo_proyecto')
        fondos_europeos = request.args.getlist('fondos_europeos')
        origen_fondos = request.args.getlist('origen_fondos')  # Compatibilidad hacia atrás
        estado = request.args.getlist('estado')
        search_term = request.args.get('search')
        bdns = request.args.get('bdns')

        # Cargar programas con filtros
        programas = financing_dashboard.load_financing_programs(
            organismo=organismo,
            tipo_ayuda=tipo_ayuda,
            ambito=ambito,
            beneficiario=beneficiario,
            sector=sector,
            tipo_proyecto=tipo_proyecto,
            fondos_europeos=fondos_europeos,
            origen_fondos=origen_fondos,
            estado=estado,
            search_term=search_term,
            bdns=bdns
        )
        
        if not session.get('admin_logged_in'):
            programas = [financing_dashboard.quitar_campos_internos(p) for p in programas]

        return jsonify({
            'success': True,
            'programas': programas,
            'total': len(programas)
        })
        
    except Exception as e:
        logger.error(f"Error al obtener programas: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/financiacion/programa/<programa_id>')
def detalle_programa(programa_id):
    """Vista de detalle de un programa de financiación"""
    try:
        # Obtener el programa por ID
        programa = financing_dashboard.get_programa_by_id(programa_id)
        
        if not programa:
            return render_template('404.html'), 404
        
        if not session.get('admin_logged_in'):
            programa = financing_dashboard.quitar_campos_internos(programa)

        return render_template('programa_detalle.html', programa=programa)
        
    except Exception as e:
        logger.error(f"Error al obtener detalle del programa: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


# ============================================================================
# MÓDULO 2: GESTIÓN DE CONVOCATORIAS (ADMIN)
# ============================================================================

@app.route('/financiacion/gestionar-convocatorias')
@login_required
def gestionar_convocatorias():
    """Panel de gestión de convocatorias (solo admin)"""
    try:
        return render_template('financiacion_gestionar.html')
    except Exception as e:
        logger.error(f"Error en gestión convocatorias: {str(e)}")
        return jsonify({'error': 'Error al cargar gestión'}), 500


@app.route('/financiacion/editar-convocatorias')
@login_required
def editar_convocatorias():
    """Panel de edición manual de convocatorias (solo admin)"""
    try:
        # Obtener opciones para filtros
        filter_options = financing_dashboard.get_financing_filter_options()
        from utils import duplicados
        return render_template('financiacion_editar.html', filter_options=filter_options,
                               duplicados=duplicados.cargar_duplicados())
    except Exception as e:
        logger.error(f"Error en edición convocatorias: {str(e)}")
        return jsonify({'error': 'Error al cargar edición'}), 500


@app.route('/api/extraer-convocatoria', methods=['POST'])
@login_required
def extraer_convocatoria():
    """Extraer información de convocatoria con Gemini AI"""
    try:
        # Obtener datos adicionales del formulario
        codigo_bdns = None
        fecha_publicacion = None
        url_bdns = None
        convocatoria_url = None
        bases_reguladoras_url = None
        nombre_oficial = None
        extracto_url = None

        # Intentar obtener datos como JSON o como form data
        if request.is_json:
            data = request.get_json()
            texto_convocatoria = data.get('texto')
            codigo_bdns = data.get('codigo_bdns')
            fecha_publicacion = data.get('fecha_publicacion')
            url_bdns = data.get('url_bdns')
            convocatoria_url = data.get('convocatoria_url')
            bases_reguladoras_url = data.get('bases_reguladoras_url')
            nombre_oficial = data.get('nombre_oficial')
            extracto_url = data.get('extracto')
        else:
            # Datos de formulario
            texto_convocatoria = request.form.get('convocatoria_text')
            codigo_bdns = request.form.get('codigo_bdns')
            fecha_publicacion = request.form.get('fecha_publicacion')
            url_bdns = request.form.get('url_bdns')
            convocatoria_url = request.form.get('convocatoria_url')
            bases_reguladoras_url = request.form.get('bases_reguladoras_url')
            nombre_oficial = request.form.get('nombre_oficial')
            extracto_url = request.form.get('extracto')
            
            # Si viene un PDF, extraer el texto
            if 'convocatoria_pdf' in request.files:
                pdf_file = request.files['convocatoria_pdf']
                if pdf_file and pdf_file.filename:
                    # Guardar temporalmente el PDF
                    import tempfile
                    import os
                    
                    temp_pdf = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
                    pdf_file.save(temp_pdf.name)
                    temp_pdf.close()
                    
                    # Extraer texto del PDF
                    texto_convocatoria = pdf_processor.extraer_texto_pdf(temp_pdf.name)
                    
                    # Limpiar archivo temporal
                    try:
                        os.unlink(temp_pdf.name)
                    except:
                        pass
        
        if not texto_convocatoria:
            return jsonify({'success': False, 'error': 'No se proporcionó texto de la convocatoria'}), 400

        # Log de parámetros recibidos
        logger.info(f"Extrayendo convocatoria con parámetros:")
        logger.info(f"  - codigo_bdns: {codigo_bdns}")
        logger.info(f"  - fecha_publicacion: {fecha_publicacion}")
        logger.info(f"  - nombre_oficial: {nombre_oficial}")
        logger.info(f"  - extracto_url: {extracto_url}")
        logger.info(f"  - Longitud texto: {len(texto_convocatoria)} caracteres")

        # Extraer información con Gemini, pasando los parámetros adicionales
        try:
            resultado = convocatoria_extractor.extract_convocatoria_info(
                texto_convocatoria,
                codigo_bdns=codigo_bdns,
                fecha_publicacion=fecha_publicacion,
                url_bdns=url_bdns,
                convocatoria_url=convocatoria_url,
                bases_reguladoras_url=bases_reguladoras_url,
                nombre_oficial=nombre_oficial,
                extracto_url=extracto_url
            )
        except Exception as extraction_error:
            logger.error(f"Error durante extract_convocatoria_info: {str(extraction_error)}")
            logger.error(traceback.format_exc())
            return jsonify({
                'success': False,
                'error': f'Error al procesar con IA: {str(extraction_error)}'
            }), 500

        # Verificar si hay error
        if 'error' in resultado:
            logger.error(f"Error en resultado de extracción: {resultado.get('error')}")
            return jsonify({
                'success': False,
                'error': resultado.get('error', 'Error desconocido')
            }), 500
        
        # Verificar duplicados
        try:
            programas_existentes = financing_dashboard.load_all_financing_programs()
            duplicados = convocatoria_extractor.verificar_duplicados(resultado, programas_existentes)
        except Exception as e:
            logger.warning(f"Error al verificar duplicados: {str(e)}")
            duplicados = []
        
        logger.info("Extracción de convocatoria exitosa con Gemini")
        return jsonify({
            'success': True,
            'data': resultado,
            'validation': {
                'duplicados': duplicados
            }
        })
        
    except Exception as e:
        logger.error(f"Error en extracción: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/obtener-info-bdns', methods=['POST'])
@login_required
def obtener_info_bdns():
    """Scraping de BDNS con Selenium"""
    try:
        data = request.get_json()
        url_o_codigo = data.get('url_bdns') or data.get('codigo_bdns')
        
        if not url_o_codigo:
            return jsonify({'success': False, 'error': 'No se proporcionó código BDNS o URL'}), 400
        
        # Extraer código BDNS de la URL si es necesario
        from utils.bdns_scraper import BDNSScraper
        codigo_bdns = BDNSScraper.extraer_codigo_bdns(url_o_codigo)
        
        if not codigo_bdns:
            return jsonify({'success': False, 'error': 'No se pudo extraer el código BDNS de la URL proporcionada'}), 400
        
        # Ejecutar scraping
        info_bdns = bdns_scraper.obtener_info_convocatoria(codigo_bdns)
        
        if not info_bdns or not info_bdns.get('success'):
            return jsonify({'success': False, 'error': info_bdns.get('error', 'No se encontró información')}), 404
        
        logger.info(f"Scraping BDNS exitoso para código: {codigo_bdns}")
        return jsonify({
            'success': True,
            'codigo_bdns': info_bdns.get('codigo_bdns'),
            'url_bdns': info_bdns.get('url_bdns'),  # URL de la página BDNS
            'bases_reguladoras_url': info_bdns.get('bases_reguladoras_url'),  # URL del PDF de bases
            'nombre_oficial': info_bdns.get('nombre_oficial'),  # Título oficial de la convocatoria
            'extracto': info_bdns.get('extracto'),  # URL del extracto oficial
            'fecha_publicacion': info_bdns.get('fecha_publicacion'),  # Fecha de publicación del extracto
            'documentos': info_bdns.get('documentos', [])
        })
        
    except Exception as e:
        logger.error(f"Error en scraping BDNS: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/extraer-desde-pdf-bdns', methods=['POST'])
@login_required
def extraer_desde_pdf_bdns():
    """Extraer información desde PDF descargado por el scraper de BDNS"""
    try:
        data = request.get_json()
        pdf_path = data.get('pdf_path')
        
        if not pdf_path:
            return jsonify({'success': False, 'error': 'No se proporcionó la ruta del PDF'}), 400
        
        # Verificar que el archivo existe
        import os
        if not os.path.exists(pdf_path):
            return jsonify({'success': False, 'error': 'El archivo PDF no existe'}), 400
        
        # Extraer texto del PDF usando la función del módulo pdf_processor
        texto_pdf = pdf_processor.extraer_texto_pdf(pdf_path)
        
        if not texto_pdf:
            return jsonify({'success': False, 'error': 'No se pudo extraer texto del PDF'}), 400
        
        logger.info(f"Extracción de texto desde PDF exitosa: {len(texto_pdf)} caracteres")
        return jsonify({
            'success': True,
            'texto_extraido': texto_pdf
        })
        
    except Exception as e:
        logger.error(f"Error en extracción PDF: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/guardar-programa', methods=['POST'])
@login_required
def guardar_programa():
    """Guardar nuevo programa de financiación"""
    try:
        data = request.get_json()
        
        # Validar datos requeridos (con compatibilidad para nombre_coloquial)
        if not data.get('nombre_coloquial') and not data.get('nombre'):
            return jsonify({'success': False, 'error': 'Falta el campo: nombre_coloquial o nombre'}), 400
        if not data.get('organismo'):
            return jsonify({'success': False, 'error': 'Falta el campo: organismo'}), 400
        # tipo_ayuda puede ser array o string
        tipo_ayuda = data.get('tipo_ayuda')
        if not tipo_ayuda or (isinstance(tipo_ayuda, list) and len(tipo_ayuda) == 0):
            return jsonify({'success': False, 'error': 'Falta el campo: tipo_ayuda'}), 400
        
        # Guardar en base de datos
        forzar = bool(data.pop('forzar_duplicado', False))
        try:
            programa_id = financing_dashboard.agregar_programa(data, permitir_duplicado=forzar)
        except financing_dashboard.ProgramaDuplicado as e:
            logger.warning(f"Alta rechazada por BDNS duplicado: {e}")
            return jsonify({'success': False, 'error': str(e), 'duplicado_id': e.existente.get('id')}), 409

        if not programa_id:
            logger.error("agregar_programa devolvió None — revisa los logs del proceso")
            return jsonify({'success': False, 'error': 'Error interno al guardar el programa. Revisa los logs.'}), 500

        logger.info(f"Programa guardado exitosamente: {programa_id}")
        try:
            from utils import telegram_bot
            telegram_bot.notificar_actividad('nueva', dict(data, id=programa_id), session.get('admin_username'))
        except Exception as e:
            logger.warning(f"Aviso de Telegram (nueva convocatoria) no enviado: {e}")
        return jsonify({
            'success': True,
            'programa_id': programa_id,
            'message': 'Programa guardado exitosamente'
        })
        
    except Exception as e:
        logger.error(f"Error al guardar programa: {str(e)}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/programa/<programa_id>', methods=['GET'])
@login_required
def obtener_programa(programa_id):
    """Obtener datos de un programa específico"""
    try:
        programa = financing_dashboard.get_programa_by_id(programa_id)
        
        if not programa:
            return jsonify({'success': False, 'error': 'Programa no encontrado'}), 404
        
        return jsonify({
            'success': True,
            'programa': programa
        })
        
    except Exception as e:
        logger.error(f"Error al obtener programa: {str(e)}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/programa/<programa_id>', methods=['PUT'])
@login_required
def actualizar_programa(programa_id):
    """Actualizar un programa existente"""
    try:
        data = request.get_json()
        
        # Validar datos requeridos (con compatibilidad para nombre_coloquial)
        if not data.get('nombre_coloquial') and not data.get('nombre'):
            return jsonify({'success': False, 'error': 'Falta el campo: nombre_coloquial o nombre'}), 400
        if not data.get('organismo'):
            return jsonify({'success': False, 'error': 'Falta el campo: organismo'}), 400
        # tipo_ayuda puede ser array o string
        tipo_ayuda = data.get('tipo_ayuda')
        if not tipo_ayuda or (isinstance(tipo_ayuda, list) and len(tipo_ayuda) == 0):
            return jsonify({'success': False, 'error': 'Falta el campo: tipo_ayuda'}), 400
        
        # Actualizar en base de datos
        forzar = bool(data.pop('forzar_duplicado', False))
        antes = financing_dashboard.get_programa_by_id(programa_id)
        try:
            success = financing_dashboard.actualizar_programa(programa_id, data, permitir_duplicado=forzar)
        except financing_dashboard.ProgramaDuplicado as e:
            logger.warning(f"Edición rechazada por BDNS duplicado: {e}")
            return jsonify({'success': False, 'error': str(e), 'duplicado_id': e.existente.get('id')}), 409
        
        if not success:
            return jsonify({'success': False, 'error': 'Programa no encontrado'}), 404
        
        logger.info(f"Programa actualizado exitosamente: {programa_id}")
        try:
            from utils import telegram_bot
            cambios = telegram_bot.diferencias(antes or {}, data) if antes else []
            if cambios:   # guardar sin cambiar nada no avisa
                telegram_bot.notificar_actividad('modificada', dict(data, id=programa_id), session.get('admin_username'), cambios)
        except Exception as e:
            logger.warning(f"Aviso de Telegram (modificación) no enviado: {e}")
        return jsonify({
            'success': True,
            'message': 'Programa actualizado exitosamente'
        })
        
    except Exception as e:
        logger.error(f"Error al actualizar programa: {str(e)}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/programa/<programa_id>', methods=['DELETE'])
@login_required
def eliminar_programa(programa_id):
    """Eliminar un programa"""
    try:
        # Eliminar de base de datos
        antes = financing_dashboard.get_programa_by_id(programa_id)
        success = financing_dashboard.eliminar_programa(programa_id)
        
        if not success:
            return jsonify({'success': False, 'error': 'Programa no encontrado'}), 404
        
        logger.info(f"Programa eliminado exitosamente: {programa_id}")
        try:
            from utils import telegram_bot
            if antes:
                telegram_bot.notificar_actividad('eliminada', antes, session.get('admin_username'))
        except Exception as e:
            logger.warning(f"Aviso de Telegram (eliminación) no enviado: {e}")
        return jsonify({
            'success': True,
            'message': 'Programa eliminado exitosamente'
        })
        
    except Exception as e:
        logger.error(f"Error al eliminar programa: {str(e)}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/programa/<programa_id>/interes-fade', methods=['PUT'])
@admin_api_required
def marcar_interes_fade(programa_id):
    """Marca o desmarca una convocatoria como interesante para FADE (marca interna, solo administración)"""
    datos = request.get_json(silent=True) or {}
    if not isinstance(datos.get('valor'), bool):
        return jsonify({'success': False, 'error': 'Falta el campo «valor» (true o false)'}), 400
    try:
        if not financing_dashboard.marcar_interes_fade(programa_id, datos['valor']):
            return jsonify({'success': False, 'error': 'Programa no encontrado'}), 404
    except Exception as e:
        logger.error(f"Error al marcar interés de {programa_id}: {e}")
        return jsonify({'success': False, 'error': 'Error interno al guardar'}), 500
    logger.info(f"Interés FADE de {programa_id} = {datos['valor']} — {session.get('admin_username')}")
    try:
        from utils import telegram_bot
        p = financing_dashboard.get_programa_by_id(programa_id)
        if p:
            telegram_bot.notificar_actividad('interes', p, session.get('admin_username'),
                                             detalle='Marcada como interesante' if datos['valor'] else 'Desmarcada')
    except Exception as e:
        logger.warning(f"Aviso de Telegram (interés) no enviado: {e}")
    return jsonify({'success': True, 'interes_fade': datos['valor']})


@app.route('/api/programa/<programa_id>/datos-manuales', methods=['PUT'])
def guardar_datos_manuales(programa_id):
    """Ampliaciones de crédito y resoluciones registradas a mano (solo administración)"""
    if not session.get('admin_logged_in'):
        return jsonify({'success': False, 'error': 'Sesión de administración caducada. Vuelve a entrar.'}), 401
    datos = request.get_json(silent=True) or {}
    previo = financing_dashboard.get_programa_by_id(programa_id) or {}
    try:
        programa = financing_dashboard.guardar_datos_manuales(
            programa_id, datos.get('ampliaciones_credito'), datos.get('resoluciones_manuales'),
            session.get('admin_username') or 'admin')
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception as e:
        logger.error(f"Error al guardar datos manuales de {programa_id}: {e}")
        return jsonify({'success': False, 'error': 'Error interno al guardar'}), 500
    if programa is None:
        return jsonify({'success': False, 'error': 'Programa no encontrado'}), 404
    logger.info(f"Datos manuales de {programa_id} actualizados por {session.get('admin_username')}")
    try:
        from utils import telegram_bot
        ya = {x.get('id') for x in (previo.get('ampliaciones_credito') or [])}
        for x in programa.get('ampliaciones_credito') or []:
            if x.get('id') not in ya:
                telegram_bot.notificar_actividad('ampliacion', programa, session.get('admin_username'),
                                                 detalle=f"+ {x.get('importe'):,.0f} € ({x.get('fecha')})".replace(',', '.'))
        ya = {x.get('id') for x in (previo.get('resoluciones_manuales') or [])}
        for x in programa.get('resoluciones_manuales') or []:
            if x.get('id') not in ya:
                telegram_bot.notificar_actividad('resolucion', programa, session.get('admin_username'),
                                                 detalle=f"{(x.get('tipo') or '').capitalize()} del {x.get('fecha')}")
    except Exception as e:
        logger.warning(f"Aviso de Telegram (datos manuales) no enviado: {e}")
    return jsonify({'success': True, 'ampliaciones_credito': programa['ampliaciones_credito'],
                    'resoluciones_manuales': programa['resoluciones_manuales']})


# ============================================================================
# MÓDULO 3: ANÁLISIS DE COMPATIBILIDAD
# ============================================================================

@app.route('/financiacion/analizar-compatibilidad')
@login_required
def analizar_compatibilidad():
    """Vista para análisis de compatibilidad proyecto-convocatoria"""
    try:
        # Verificar si hay un result_id en la URL
        result_id = request.args.get('result_id')
        
        if result_id:
            # Cargar el resultado del análisis
            result = compatibility_analyzer.get_result(result_id)
            if result:
                return render_template('financiacion_adecuacion.html', result=result)
            else:
                logger.warning(f"No se encontró resultado para ID: {result_id}")
        
        # Si no hay result_id o no se encontró, mostrar el formulario vacío
        return render_template('financiacion_adecuacion.html')
    except Exception as e:
        logger.error(f"Error en análisis compatibilidad: {str(e)}")
        return jsonify({'error': 'Error al cargar análisis'}), 500


@app.route('/api/analizar-compatibilidad', methods=['POST'])
@admin_api_required
def analizar_compatibilidad_api():
    """API para análisis de compatibilidad con Gemini AI"""
    try:
        # Obtener datos del proyecto
        datos_empresa = {
            'nombre': request.form.get('empresa_nombre'),
            'cnae': request.form.get('empresa_cnae'),
            'descripcion_proyecto': request.form.get('proyecto_descripcion'),
            'presupuesto': request.form.get('presupuesto'),
            'tamano_empresa': request.form.get('tamano_empresa')
        }
        
        # Obtener convocatoria (puede ser ID o PDF)
        convocatoria_id = request.form.get('convocatoria_id')
        pdf_file = request.files.get('convocatoria_pdf')  # Cambiado de pdf_convocatoria a convocatoria_pdf
        
        # Si es un ID de convocatoria, no está implementado aún
        if convocatoria_id:
            return jsonify({'success': False, 'error': 'Análisis por ID de convocatoria no implementado aún'}), 400
        
        if not pdf_file:
            return jsonify({'success': False, 'error': 'Debe proporcionar un PDF de la convocatoria'}), 400
        
        # Realizar análisis con Gemini AI (pasarle el PDF directamente)
        resultado = compatibility_analyzer.analyze_compatibility(
            empresa_nombre=datos_empresa.get('nombre', ''),
            empresa_cnae=datos_empresa.get('cnae', ''),
            proyecto_descripcion=datos_empresa.get('descripcion_proyecto', ''),
            convocatoria_pdf=pdf_file
        )
        
        # Verificar si hubo error
        if 'error' in resultado:
            logger.error(f"Error en análisis: {resultado.get('error')}")
            return jsonify({'success': False, 'error': resultado.get('error')}), 400
        
        # Si todo fue bien, resultado contiene {'success': True, 'result_id': '...'}
        logger.info("Análisis de compatibilidad completado")
        return jsonify(resultado)
        
    except Exception as e:
        logger.error(f"Error en análisis: {str(e)}")
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================================================
# MÓDULO 4: VIGILANCIA BDNS
# ============================================================================

@app.route('/financiacion/vigilancia-bdns')
@login_required
def vigilancia_bdns():
    """Visor de convocatorias en tiempo real desde la BDNS"""
    return render_template('vigilancia_bdns.html')


@app.route('/api/bdns-proxy')
@admin_api_required
def bdns_proxy():
    """Proxy hacia infosubvenciones.es para evitar CORS en el navegador"""
    import requests as req_lib
    endpoint = request.args.get('endpoint', '')
    params = {k: v for k, v in request.args.items() if k != 'endpoint'}
    url = f'https://www.infosubvenciones.es/bdnstrans/api/{endpoint}'
    try:
        r = req_lib.get(url, params=params, timeout=30,
                        headers={'User-Agent': 'Mozilla/5.0'})
        return app.response_class(r.content, status=r.status_code,
                                  mimetype='application/json')
    except Exception as e:
        logger.error(f"Error en proxy BDNS: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/bdns-debug-fields')
@login_required
def bdns_debug_fields():
    """Debug temporal: muestra los campos nivel1/nivel2/nivel3 de los primeros resultados de GE."""
    import requests as req_lib
    url = 'https://www.infosubvenciones.es/bdnstrans/api/convocatorias/busqueda'
    r = req_lib.get(url, params={'vpd': 'GE', 'order': 'fechaRecepcion',
                                  'direccion': 'desc', 'pageSize': 30, 'page': 0},
                    timeout=20, headers={'User-Agent': 'Mozilla/5.0'})
    items = r.json().get('content', [])
    sample = []
    for it in items:
        sample.append({
            'codigoBDNS': it.get('codigoBDNS') or it.get('numeroConvocatoria'),
            'descripcion': (it.get('descripcion') or '')[:60],
            'nivel1': it.get('nivel1'),
            'nivel2': it.get('nivel2'),
            'nivel3': it.get('nivel3'),
            'all_keys': list(it.keys()),
        })
    return jsonify(sample)


@app.route('/api/bdns-asturias-extended')
@admin_api_required
def bdns_asturias_extended():
    """
    Vigilancia BDNS — cámaras de comercio asturianas + entidades locales de Asturias.

    El parámetro nivel2 del endpoint de búsqueda de BDNS no funciona como
    filtro de órgano en el portal GE (se ignora y devuelve todos los resultados).
    Solución: pedir páginas de GE sin filtro de órgano y filtrar server-side
    comprobando si nivel2 o nivel3 del item están en la lista canónica asturiana.
    """
    import requests as req_lib
    import concurrent.futures
    import unicodedata
    import itertools
    from datetime import datetime as _dt, timedelta as _td

    # ── Órganos asturianos de interés ────────────────────────────────────────
    ORGANOS_ASTURIAS = {
        # Cámaras de Comercio
        'CÁMARA DE COMERCIO DE AVILÉS',
        'CÁMARA DE COMERCIO DE GIJÓN',
        'CÁMARA DE COMERCIO DE OVIEDO',
        # Entidades locales asturianas (municipios y mancomunidades)
        'ALLER', 'AVILÉS', 'BIMENES', 'BOAL', 'CABRANES', 'CANDAMO',
        'CANGAS DEL NARCEA', 'CARAVIA', 'CARREÑO', 'CASTRILLÓN', 'CASTROPOL',
        'COAÑA', 'COLUNGA', 'CORVERA DE ASTURIAS', 'CUDILLERO',
        'GIJÓN', 'GOZÓN', 'GRADO', 'GRANDAS DE SALIME',
        'IBIAS', 'ILLAS', 'LANGREO', 'LENA', 'LLANERA', 'LLANES',
        'MANCOMUNIDAD "COMARCA DE LA SIDRA"',
        'MANCOMUNIDAD DE CONCEJOS DE CANGAS DE ONÍS, AMIEVA, ONÍS Y PONGA',
        'MANCOMUNIDAD DE LOS CONCEJOS DE LLANES Y RIBADEDEVA',
        'MIERES', 'NAVA', 'NAVIA', 'NOREÑA', 'OVIEDO', 'PARRES',
        'PEÑAMELLERA BAJA', 'PILOÑA', 'PRAVIA', 'QUIRÓS', 'REGUERAS, LAS',
        'RIBADEDEVA', 'RIBADESELLA', 'RIBERA DE ARRIBA', 'SALAS',
        'SAN MARTÍN DE OSCOS', 'SAN MARTÍN DEL REY AURELIO',
        'SANTA EULALIA DE OSCOS', 'SARIEGO', 'SIERO', 'SOBRESCOBIO',
        'SOTO DEL BARCO', 'TAPIA DE CASARIEGO', 'TARAMUNDI', 'TEVERGA',
        'TINEO', 'VALDÉS', 'VEGADEO', 'VILLAVICIOSA',
    }

    def _norm(s):
        """Normaliza para comparación: sin tildes, mayúsculas, sin espacios extra."""
        return ''.join(
            c for c in unicodedata.normalize('NFD', (s or '').strip())
            if unicodedata.category(c) != 'Mn'
        ).upper().strip()

    ORGANOS_NORM = {_norm(x) for x in ORGANOS_ASTURIAS}

    def is_asturian(item):
        return (_norm(item.get('nivel2') or '') in ORGANOS_NORM or
                _norm(item.get('nivel3') or '') in ORGANOS_NORM)

    # ── Parámetros de búsqueda ────────────────────────────────────────────────
    BDNS_URL = 'https://www.infosubvenciones.es/bdnstrans/api/convocatorias/busqueda'
    HEADERS  = {'User-Agent': 'Mozilla/5.0'}

    # ── Fechas: la API BDNS exige DD/MM/YYYY (YYYY-MM-DD devuelve 0 resultados) ──
    def to_bdns_date(iso_or_slash):
        """Convierte YYYY-MM-DD a DD/MM/YYYY; deja otros formatos intactos."""
        if iso_or_slash and '-' in iso_or_slash and len(iso_or_slash) == 10:
            y, m, d = iso_or_slash.split('-')
            return f"{d}/{m}/{y}"
        return iso_or_slash

    fecha_desde_raw = request.args.get('fechaDesde')
    if fecha_desde_raw:
        fecha_desde = to_bdns_date(fecha_desde_raw)
    else:
        # Ventana por defecto: últimos 6 meses
        fecha_desde = (_dt.now() - _td(days=180)).strftime('%d/%m/%Y')

    base = {
        'vpd':        'GE',
        'order':      'fechaRecepcion',
        'direccion':  'desc',
        'pageSize':   100,
        'fechaDesde': fecha_desde,
    }
    for arg in ('fechaHasta', 'descripcion', 'numeroConvocatoria'):
        val = request.args.get(arg)
        if val:
            base[arg] = to_bdns_date(val) if arg == 'fechaHasta' else val

    page_req  = int(request.args.get('page', 0))
    page_size = int(request.args.get('pageSize', 20))

    # ── Estrategia ───────────────────────────────────────────────────────────
    # Los municipios asturianos publican en GE (no en A03).
    # nivel1="LOCAL",  nivel2="AVILÉS"/"GIJÓN"/…,  nivel3="AYUNTAMIENTO DE …"
    # Las cámaras:     nivel1="OTROS",  nivel2="CÁMARA DE COMERCIO DE GIJÓN"
    #
    # El parámetro nivel2 en la URL no filtra por órgano → debemos traer
    # páginas de GE y filtrar server-side.
    #
    # Con ~100 convocatorias/día en GE y Asturias con ~1-2% del total,
    # 50 páginas × 100 items = 5 000 items ≈ 50 días de cobertura.
    # ─────────────────────────────────────────────────────────────────────────

    N_PAGES = 50   # cubre ~50 días de publicaciones GE

    base_ge = {k: v for k, v in base.items()}
    base_ge['vpd']      = 'GE'
    base_ge['pageSize'] = 100

    def fetch_page(n):
        try:
            r = req_lib.get(BDNS_URL, params={**base_ge, 'page': n},
                            timeout=20, headers=HEADERS)
            if r.ok:
                return r.json().get('content', [])
        except Exception as exc:
            logger.warning(f"BDNS extendida pág {n}: {exc}")
        return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=25) as pool:
        all_items = list(itertools.chain.from_iterable(
            pool.map(fetch_page, range(N_PAGES))
        ))

    logger.info(
        f"BDNS extendida: {len(all_items)} items GE descargados "
        f"(ventana desde {fecha_desde})"
    )

    # Filtrar por órgano asturiano y deduplicar
    seen, unique = set(), []
    for item in all_items:
        if not is_asturian(item):
            continue
        key = item.get('codigoBDNS') or item.get('numeroConvocatoria')
        if key and key not in seen:
            seen.add(key)
            unique.append(item)

    unique.sort(key=lambda x: x.get('fechaRecepcion', ''), reverse=True)

    total = len(unique)
    pages = max(1, (total + page_size - 1) // page_size)
    start = page_req * page_size

    logger.info(
        f"BDNS extendida Asturias: {total} asturianos de {len(all_items)} items GE"
    )

    return jsonify({
        'content':       unique[start: start + page_size],
        'totalElements': total,
        'totalPages':    pages,
        'number':        page_req,
        'size':          page_size,
    })


# ============================================================================
# PANEL DE CONTROL DEL SERVIDOR (ADMIN)
# ============================================================================

def _leer_sistema():
    """Lee métricas del sistema desde /proc (sin dependencias externas)."""
    import shutil
    stats = {}
    try:
        with open('/proc/meminfo') as f:
            mem = {line.split(':')[0].strip(): int(line.split(':')[1].strip().split()[0])
                   for line in f if ':' in line}
        total = mem.get('MemTotal', 0)
        avail = mem.get('MemAvailable', 0)
        stats['mem_total_mb']  = total  // 1024
        stats['mem_used_mb']   = (total - avail) // 1024
        stats['mem_free_mb']   = avail  // 1024
        stats['mem_percent']   = round((total - avail) / total * 100, 1) if total else 0
    except Exception:
        stats.update({'mem_total_mb': 0, 'mem_used_mb': 0, 'mem_free_mb': 0, 'mem_percent': 0})

    try:
        with open('/proc/uptime') as f:
            secs = int(float(f.read().split()[0]))
        stats['uptime_days']    = secs // 86400
        stats['uptime_hours']   = (secs % 86400) // 3600
        stats['uptime_minutes'] = (secs % 3600) // 60
        stats['uptime_seconds'] = secs
    except Exception:
        stats.update({'uptime_days': 0, 'uptime_hours': 0, 'uptime_minutes': 0, 'uptime_seconds': 0})

    try:
        with open('/proc/loadavg') as f:
            parts = f.read().split()
        stats['load_1'], stats['load_5'], stats['load_15'] = parts[0], parts[1], parts[2]
    except Exception:
        stats.update({'load_1': '—', 'load_5': '—', 'load_15': '—'})

    try:
        disk = shutil.disk_usage('/')
        stats['disk_total_gb']  = round(disk.total  / 1024**3, 1)
        stats['disk_used_gb']   = round(disk.used   / 1024**3, 1)
        stats['disk_free_gb']   = round(disk.free   / 1024**3, 1)
        stats['disk_percent']   = round(disk.used / disk.total * 100, 1)
    except Exception:
        stats.update({'disk_total_gb': 0, 'disk_used_gb': 0, 'disk_free_gb': 0, 'disk_percent': 0})

    return stats


def _leer_logs(n=200, nivel='ALL'):
    """Lee las últimas N líneas del log de la aplicación."""
    log_path = os.path.join(app.config.get('LOG_DIR', 'logs'), 'app.log')
    lineas = []
    try:
        with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
            todas = f.readlines()
        for raw in todas[-n:]:
            raw = raw.rstrip()
            if not raw:
                continue
            lvl = 'INFO'
            for l in ('ERROR', 'WARNING', 'CRITICAL', 'DEBUG'):
                if f' - {l} - ' in raw:
                    lvl = l
                    break
            lineas.append({'text': raw, 'level': lvl})
        lineas.reverse()   # más recientes primero
        if nivel != 'ALL':
            lineas = [l for l in lineas if l['level'] == nivel]
    except Exception as e:
        lineas = [{'text': f'No se pudo leer el log: {e}', 'level': 'ERROR'}]
    return lineas


def _stats_db():
    """Estadísticas de la base de datos de programas."""
    try:
        programas = financing_dashboard.load_all_financing_programs()
        hoy = datetime.now().date()
        abiertos = cerrados = proximos = 0
        for p in programas:
            conv = p.get('convocatoria') or {}
            estado = (conv.get('estado') or '').lower()
            fc_raw = conv.get('fecha_cierre')
            if fc_raw and fc_raw not in ('null', None):
                try:
                    from datetime import date
                    fc = datetime.fromisoformat(str(fc_raw).split('T')[0]).date()
                    if fc >= hoy:
                        abiertos += 1
                    else:
                        cerrados += 1
                    continue
                except Exception:
                    pass
            if 'cerrada' in estado:
                cerrados += 1
            elif 'abierta' in estado or 'cierre' in estado:
                abiertos += 1
            else:
                proximos += 1
        return {'total': len(programas), 'abiertos': abiertos,
                'cerrados': cerrados, 'proximos': proximos}
    except Exception as e:
        return {'total': 0, 'abiertos': 0, 'cerrados': 0, 'proximos': 0, 'error': str(e)}


@app.route('/admin/panel-servidor')
@login_required
def panel_servidor():
    return render_template('admin_panel.html')


@app.route('/api/admin/ejecutar-monitor-concesiones', methods=['POST'])
@login_required
def ejecutar_monitor_concesiones():
    """
    Lanza manualmente una pasada del monitor de concesiones BDNS.

    La pasada se ejecuta en segundo plano: con ~57 convocatorias y 2 s de
    pausa entre llamadas dura más de 2 minutos, más de lo que Gunicorn
    (timeout 120 s) deja vivir a una petición. Se responde enseguida con lo
    que se va a hacer; el resultado queda en el panel de registros y, si hay
    convocatorias resueltas, llega por Telegram.
    """
    try:
        import threading
        from utils import concesiones_monitor as monitor

        body = request.get_json(silent=True) or {}
        forzar = bool(body.get('forzar'))

        plan = monitor.planificar(forzar)
        if 'error' in plan:
            return jsonify({'success': False, 'error': plan['error']}), 500

        horas = monitor.INTERVALO_MIN_HORAS
        if plan['ocupado']:
            mensaje = "Ya hay una comprobación en curso. Mira el panel de registros para ver cuándo termina."
        elif plan['a_comprobar'] == 0:
            ultima = plan['ultima_comprobacion']
            cuando = ultima.strftime('%d/%m a las %H:%M') + ' UTC' if ultima else 'nunca'
            mensaje = (f"Nada que comprobar ahora: las {plan['omitidas']} convocatorias sin resolver "
                       f"ya se comprobaron hace menos de {horas} h (última comprobación: {cuando}). "
                       f"La comprobación automática diaria se ejecuta a las 08:00 UTC. "
                       f"Marca «Ignorar el límite» para forzar una comprobación completa.")
        else:
            segundos = plan['a_comprobar'] * (monitor.PAUSA_ENTRE_LLAMADAS + 0.3)
            mensaje = (f"Comprobación iniciada en segundo plano: {plan['a_comprobar']} convocatorias "
                       f"(unos {int(segundos)} s). "
                       + (f"{plan['omitidas']} omitidas por haberse comprobado hace menos de {horas} h. "
                          if plan['omitidas'] else "")
                       + "El resultado aparecerá en el panel de registros y, si hay novedades, por Telegram.")
            threading.Thread(target=monitor.ejecutar_monitor, kwargs={'forzar': forzar},
                             daemon=True).start()

        return jsonify({
            'success': True,
            'iniciada': plan['a_comprobar'] > 0 and not plan['ocupado'],
            'a_comprobar': plan['a_comprobar'],
            'omitidas': plan['omitidas'],
            'mensaje': mensaje,
        })
    except Exception as e:
        logger.error(f"Error en monitor de concesiones: {e}")
        logger.error(traceback.format_exc())
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/admin/panel-stats')
@login_required
def panel_stats_api():
    nivel = request.args.get('nivel', 'ALL')
    n_logs = int(request.args.get('n', 200))
    return jsonify({
        'sistema':  _leer_sistema(),
        'db':       _stats_db(),
        'logs':     _leer_logs(n_logs, nivel),
        'timestamp': datetime.now().strftime('%H:%M:%S'),
    })


# ============================================================================
# RUTAS DE SALUD Y MONITORIZACIÓN
# ============================================================================

@app.route('/health')
def health_check():
    """Endpoint de health check para monitorización"""
    try:
        # Verificar que la base de datos esté accesible
        programas = financing_dashboard.get_total_programas()
        
        return jsonify({
            'status': 'healthy',
            'timestamp': datetime.now().isoformat(),
            'total_programas': programas,
            'version': '1.0.0'
        })
    except Exception as e:
        logger.error(f"Health check failed: {str(e)}")
        return jsonify({
            'status': 'unhealthy',
            'error': str(e)
        }), 500


# ============================================================================
# MANEJO DE ERRORES
# ============================================================================

@app.errorhandler(404)
def not_found(error):
    return render_template('404.html'), 404


@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Error 500: {str(error)}")
    return render_template('500.html'), 500


# ============================================================================
# PUNTO DE ENTRADA
# ============================================================================

if __name__ == '__main__':
    # Solo para desarrollo local
    app.run(debug=False, host='0.0.0.0', port=5000)
