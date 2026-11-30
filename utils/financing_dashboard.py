"""
Utilidades mejoradas para el dashboard de financiación
Incluye mejoras en el buscador y simplificación de filtros
"""
import os
import json
from datetime import datetime

from utils.bloqueo_json import bloqueo_json

# Mapeos para simplificar los filtros
ORGANISMO_GRUPOS = {
    'CDTI': ['CDTI', 'CDTI E.P.E', 'CDTI Innovación', 'CDTI (con fondos FEMPA)', 'CDTI (en colaboración con AEI)'],
    'Administración del Estado': [
        # Ministerios
        'Ministerio de Agricultura, Pesca y Alimentación',
        'Ministerio de Asuntos Exteriores, Unión Europea y Cooperación',
        'Ministerio de Ciencia, Innovación y Universidades',
        'Ministerio de Cultura',
        'Ministerio de Defensa',
        'Ministerio de Derechos Sociales, Consumo y Agenda 2030',
        'Ministerio de Economía, Comercio y Empresa',
        'Ministerio de Educación, Formación Profesional y Deportes',
        'Ministerio de Hacienda',
        'Ministerio de Igualdad',
        'Ministerio de Inclusión, Seguridad Social y Migraciones',
        'Ministerio de Industria y Turismo',
        'Ministerio de Juventud e Infancia',
        'Ministerio de la Presidencia, Justicia y Relaciones con las Cortes',
        'Ministerio de Política Territorial y Memoria Democrática',
        'Ministerio de Sanidad',
        'Ministerio de Trabajo y Economía Social',
        'Ministerio de Transportes y Movilidad Sostenible',
        'Ministerio de Vivienda y Agenda Urbana',
        'Ministerio del Interior',
        'Ministerio para la Transformación Digital y de la Función Pública',
        'Ministerio para la Transición Ecológica y el Reto Demográfico',
        # Otras Entidades Estatales
        'ICO',
        'Instituto de Crédito Oficial',
        'ENISA',
        'Empresa Nacional de Innovación',
        'Fundación EOI',
        'Escuela de Organización Industrial',
        'SEPIDES',
        'Sociedad Mercantil Estatal de Participaciones Industriales',
        'AEI',
        'Agencia Estatal de Investigación',
        'COFIDES',
        'Compañía Española de Financiación del Desarrollo',
        'CERSA',
        'Compañía Española de Reafianzamiento',
        'ICEX',
        'ICEX ESPAÑA',
        'Exportación e Inversiones',
        'OFICINA ESPAÑOLA DE PATENTES Y MARCAS',
        'SEPE',
        'Servicio Público de Empleo Estatal'
    ],
    'CCAA': [
        # Consejerías del Principado de Asturias
        'Conseyería de Presidencia, Retu Demográficu, Igualdá y Turismu',
        'Conseyería de Facienda, Xusticia y Asuntos Europeos',
        'Conseyería d\'Ordenación de Territoriu, Urbanismo, Vivienda y Derechos Ciudadanos',
        'Conseyería de Ciencia, Industria y Empléu',
        'Conseyería de Salú',
        'Conseyería d\'Educación',
        'Conseyería de Movilidá, Mediu Ambiente y Xestión d\'Emerxencias',
        'Conseyería de Mediu Rural y Política Agraria',
        'Conseyería de Derechos Sociales y Bienestar',
        'Conseyería de Cultura, Política Llingüística y Deporte',
        # Otras entidades autonómicas
        'SEPEPA',
        'Servicio Público de Empleo del Principado de Asturias',
        'IAPRL',
        'Instituto Asturiano de Prevención de Riesgos Laborales',
        'SEKUENS',
        'Consejería',
        'Principado de Asturias',
        'IDEPA'
    ],
    'Entidades Locales / Ayuntamientos': [
        'Ayuntamiento de Gijón',
        'Ayuntamiento de Avilés',
        'Ayuntamiento de Llanes',
        'Ayuntamiento de Llanera',
        'Ayuntamiento de Siero',
        'Ayuntamiento de Valdés',
        'Ayuntamiento de Parres',
        'Ayuntamiento de Carreño',
        'Ayuntamiento de Oviedo',
        'Ayuntamiento de Piloña',
        'Sociedad de Desarrollo'
    ],
    'Organismos Europeos': ['EUIPO', 'Europea'],
    'Entidades Financieras': ['Asturgar', 'SRP', 'MicroBank', 'TORSA CAPITAL'],
    'Red.es': ['Red.es'],
    'EOI': ['EOI'],
    'Otros': []
}

TIPO_AYUDA_GRUPOS = {
    'Subvención': ['Subvención', 'Subvención a fondo perdido', 'Subvención (concesión directa)', 
                   'Subvención (Bono Digital)', 'Subvención (Reembolso/Bonos)', 
                   'Entregas dinerarias sin contraprestación'],
    'Préstamo/Crédito': ['Préstamo', 'Préstamo participativo', 'Préstamo (con aval)', 
                         'Ayuda Parcialmente Reembolsable'],
    'Capital Riesgo/Inversión': ['Capital Riesgo', 'Capital Riesgo / Coinversión', 
                                 'Capital Riesgo, Préstamos Participativos', 
                                 'Capital Semilla, Préstamo Participativo, Capital Riesgo'],
    'Aval/Garantía': ['Aval', 'Aval (para anticipo de subvención)', 'Garantía'],
    'Ventaja fiscal': ['Ventaja fiscal', 'Bonificación', 'Deducción'],
    'Ayuda en especie': ['Ayuda en especie', 'Ayuda en especie (Asesoramiento)', 
                        'Ayuda en especie (Plan de Aceleración)']
}

SECTOR_GRUPOS = {
    'General/Multisectorial': ['General', 'Multisectorial', 'General (con exclusiones)', 
                               'Tecnológico / Innovador (Multisectorial)', 
                               'Multisectorial (con exclusiones)', 'Multisectorial (Base Tecnológica)',
                               'General (Propiedad Intelectual)', 'General (Proyectos viables)'],
    'I+D+i / Tecnología': ['Tecnologías prioritarias Cervera', 'Base Tecnológica', 'TIC', 
                           'Biotecnología', 'Biomedicina', 'Nanotecnología', 'Fotónica',
                           'Tecnología avanzada', 'Innovación', 'Industrias culturales',
                           'Servicios avanzados', 'I+D'],
    'Industria/Manufactura': ['Industrial', 'Servicios conexos a la industria', 
                              'Industrias transformadoras', 'Infraestructura Industrial',
                              'Industria Alimentaria', 'Industria Manufacturera'],
    'Salud/Sanidad': ['Salud', 'Salud de Vanguardia', 'Salud Digital', 'Salud Animal'],
    'Agroalimentación/Pesca': ['Pesca', 'Acuicultura', 'Agroecología', 'Mejora genética',
                               'Transformación y Comercialización Pesca/Acuicultura',
                               'Sanidad animal'],
    'Energía/Sostenibilidad': ['Energías renovables', 'Movilidad Sostenible', 'Energía Limpia',
                                'Economía Circular', 'Descontaminación', 'Construcción Sostenible'],
    'Aeroespacial': ['Aeroespacial'],
    'Turismo/Hostelería': ['Turismo', 'Establecimientos turísticos innovadores'],
    'Cultura/Creativo': ['Artesanía', 'Ejes Estratégicos Gijón Transforma (Creativo'],
    'Transporte/Logística': ['Transporte Aéreo', 'Logística Inteligente', 'Electromovilidad',
                             'Vehículos Autónomos'],
    'Otros': []
}

BENEFICIARIO_GRUPOS = {
    'Todas las empresas': ['Empresas', 'Empresas (individualmente)', 'Sociedades', 'Cooperativas'],
    'PYME': ['PYMES', 'PYMES Españolas', 'Pequeñas empresas', 'Medianas Empresas',
             'MIDCAPS', 'Microempresas', 'Micropymes'],
    'Gran Empresa': ['Gran Empresa', 'Grandes Empresas'],
    'Startups/EBT': ['Startups', 'Empresas de Base Tecnológica', 'EBT',
                     'Pequeñas empresas innovadoras', 'Empresas emergentes'],
    'Autónomos': ['Autónomos', 'Personas físicas emprendedoras'],
    'Emprendedores': ['Emprendedores', 'Emprendedores innovadores',
                      'Mujeres emprendedoras y empresarias'],
    'Agrupaciones': ['Agrupaciones de empresas', 'Agrupaciones de 2-6 empresas',
                     'Agrupaciones de 3-8 empresas'],
    'Asociaciones Empresariales': ['Asociaciones Empresariales', 'Asociación Empresarial'],
    'Sociedades Laborales y Cooperativas': ['Sociedades Laborales', 'Cooperativas',
                                             'Sociedad Laboral', 'Cooperativa'],
    'Sector Público': ['Ayuntamientos', 'Entidades Locales', 'Sector Público',
                       'Corporaciones', 'Sociedades públicas'],
    'Otros': ['Particulares', 'Comunidades Propietarios', 'Entidades sin ánimo de lucro',
              'Asociaciones', 'Artesanos']
}

# Valores permitidos para ÁMBITO (sin Internacional)
AMBITO_VALORES = [
    'Europeo',
    'Nacional',
    'Autonómico',
    'Local'
]

# Valores permitidos para TIPO DE PROYECTO (ahora es múltiple)
TIPO_PROYECTO_VALORES = [
    'I+D+i',
    'Digitalización',
    'Inversión productiva',
    'Contratación',
    'Formación y Empleo',  # Cambiado de "Formación"
    'Internacionalización',
    'Sostenibilidad',
    'Propiedad intelectual',
    'Marketing/Comercialización',
    'Creación de empresas',
    'Riesgos Laborales',  # Nuevo
    'General'
]

# Valores permitidos para FONDOS EUROPEOS (ahora es múltiple, sin Mixtos ni Propios)
FONDOS_EUROPEOS_VALORES = [
    'FEDER',
    'FEMPA',
    'FTJ',
    'Next Generation',
    'Otros'
]

def normalizar_organismo(organismo):
    """Normaliza un organismo a su grupo simplificado"""
    if not organismo:
        return 'Otros'
    
    for grupo, valores in ORGANISMO_GRUPOS.items():
        for valor in valores:
            if valor.lower() in organismo.lower():
                return grupo
    return 'Otros'

def normalizar_tipo_ayuda(tipo_ayuda):
    """Normaliza un tipo de ayuda a su grupo simplificado"""
    if not tipo_ayuda:
        return 'Otros'
    if isinstance(tipo_ayuda, list):
        tipo_ayuda = tipo_ayuda[0] if tipo_ayuda else ''
    if not tipo_ayuda:
        return 'Otros'
    for grupo, valores in TIPO_AYUDA_GRUPOS.items():
        for valor in valores:
            if valor.lower() in tipo_ayuda.lower():
                return grupo
    return 'Otros'

def grupos_tipo_ayuda(tipo_ayuda):
    """Grupos de tipo de ayuda de TODOS los valores de una convocatoria (puede tener varios)."""
    valores = tipo_ayuda if isinstance(tipo_ayuda, list) else [tipo_ayuda]
    grupos = []
    for v in valores:
        g = normalizar_tipo_ayuda(v)
        if g not in grupos:
            grupos.append(g)
    return grupos or ['Otros']


def normalizar_sector(sector):
    """Normaliza un sector a su macro-sector"""
    if not sector:
        return 'Otros'
    if isinstance(sector, list):
        sector = sector[0] if sector else ''
    if not sector:
        return 'Otros'
    sector_lower = sector.lower()

    for grupo, valores in SECTOR_GRUPOS.items():
        for valor in valores:
            if valor.lower() in sector_lower or sector_lower in valor.lower():
                return grupo
    return 'Otros'

def normalizar_beneficiario(beneficiario):
    """Normaliza un beneficiario a su grupo simplificado"""
    if not beneficiario:
        return 'Otros'
    if isinstance(beneficiario, list):
        beneficiario = beneficiario[0] if beneficiario else ''
    if not beneficiario:
        return 'Otros'
    beneficiario_lower = beneficiario.lower()

    for grupo, valores in BENEFICIARIO_GRUPOS.items():
        for valor in valores:
            if valor.lower() in beneficiario_lower or beneficiario_lower in valor.lower():
                return grupo
    return 'Otros'

def buscar_en_programa(programa, search_term):
    """
    Busca un término en todos los campos relevantes de un programa
    
    Args:
        programa: Diccionario con los datos del programa
        search_term: Término a buscar (en minúsculas)
    
    Returns:
        True si se encuentra el término, False en caso contrario
    """
    search_term = search_term.lower()
    
    # Buscar en campos de texto principales
    campos_texto = ['nombre_coloquial', 'nombre', 'organismo', 'tipo_proyecto', 'resumen_breve', 'descripcion_detallada']
    for campo in campos_texto:
        if campo in programa and programa[campo] and search_term in str(programa[campo]).lower():
            return True
    
    # Buscar en listas (arrays)
    campos_lista = ['beneficiarios', 'sectores', 'requisitos', 'tags']
    for campo in campos_lista:
        if campo in programa and isinstance(programa[campo], list):
            for item in programa[campo]:
                if search_term in str(item).lower():
                    return True
    
    # Buscar en BDNS si es numérico
    if 'codigo_bdns' in programa and programa['codigo_bdns']:
        bdns_str = str(programa['codigo_bdns']).lower()
        if search_term in bdns_str or bdns_str.startswith(search_term):
            return True
    
    return False

CAMPOS_IMPORTE = ('presupuesto_total', 'importe_maximo', 'presupuesto_minimo', 'presupuesto_maximo',
                  'importe_minimo_subvencionable', 'importe_maximo_subvencionable')


def _importe_a_numero(valor):
    """'240000', '1.250.000' o '150.000,50' -> número. Cualquier otra cosa se deja como está."""
    if not isinstance(valor, str):
        return valor
    t = valor.strip().replace('€', '').replace(' ', '')
    if not t:
        return valor
    try:
        if ',' in t:
            t = t.replace('.', '').replace(',', '.')
        elif t.count('.') > 1 or (t.count('.') == 1 and len(t.split('.')[1]) == 3):
            t = t.replace('.', '')          # 1.250.000 / 150.000 -> miles
        n = float(t)
    except ValueError:
        return valor
    return int(n) if n == int(n) else n


def load_all_financing_programs():
    """Carga todos los programas de financiación desde el archivo JSON"""
    try:
        # Obtener la ruta al archivo JSON
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        json_path = os.path.join(base_dir, 'data', 'programas_financiacion.json')
        
        # Verificar que el archivo existe
        if not os.path.exists(json_path):
            print(f"ERROR: El archivo de programas de financiación no existe en la ruta: {json_path}")
            return []
            
        # Cargar el JSON
        with open(json_path, 'r', encoding='utf-8') as file:
            data = json.load(file)
            
        # Verificar la estructura del JSON
        if 'programas' not in data:
            print("ERROR: El archivo JSON no contiene la clave 'programas'")
            return []
            
        programas = data['programas']
        
        # Procesar fechas para cada programa
        for programa in programas:
            # Los importes escritos a mano pueden venir como texto: comparar y operar exige números
            fin = programa.get('financiacion')
            if isinstance(fin, dict):
                for campo in CAMPOS_IMPORTE:
                    if campo in fin:
                        fin[campo] = _importe_a_numero(fin[campo])
            # Procesar estado de convocatoria
            if 'convocatoria' in programa:
                # Si no hay fechas, establecer estado basado en el campo 'estado'
                if not programa['convocatoria'].get('fecha_apertura') and not programa['convocatoria'].get('fecha_cierre'):
                    # Cambiar "Pendiente" por "Próxima apertura" si existe
                    if programa['convocatoria'].get('estado') == 'Pendiente':
                        programa['convocatoria']['estado'] = 'Próxima apertura'
                else:
                    fecha_apertura = programa['convocatoria'].get('fecha_apertura')
                    fecha_cierre = programa['convocatoria'].get('fecha_cierre')

                    fecha_apertura_dt = None
                    fecha_cierre_dt = None

                    if fecha_apertura:
                        try:
                            fecha_apertura_dt = datetime.strptime(fecha_apertura, '%Y-%m-%d %H:%M:%S')
                        except (ValueError, TypeError):
                            try:
                                fecha_apertura_dt = datetime.strptime(fecha_apertura, '%Y-%m-%d')
                            except (ValueError, TypeError):
                                fecha_apertura_dt = None

                    if fecha_cierre:
                        try:
                            fecha_cierre_dt = datetime.strptime(fecha_cierre, '%Y-%m-%d %H:%M:%S')
                        except (ValueError, TypeError):
                            try:
                                fecha_cierre_dt = datetime.strptime(fecha_cierre, '%Y-%m-%d')
                            except (ValueError, TypeError):
                                fecha_cierre_dt = None

                    now = datetime.now()

                    if fecha_cierre_dt and fecha_cierre_dt < now:
                        programa['convocatoria']['estado'] = 'Cerrada'
                    elif fecha_apertura_dt and fecha_apertura_dt > now:
                        programa['convocatoria']['estado'] = 'Próxima apertura'
                    elif fecha_cierre_dt and fecha_cierre_dt >= now:
                        # Calcular días hasta el cierre
                        dias_hasta_cierre = (fecha_cierre_dt - now).days
                        if dias_hasta_cierre <= 15:
                            programa['convocatoria']['estado'] = 'Cierre próximo'
                        else:
                            programa['convocatoria']['estado'] = 'Abierta'
                    else:
                        programa['convocatoria']['estado'] = 'Abierta'
            
            # Añadir campos normalizados para los filtros
            programa['organismo_grupo'] = normalizar_organismo(programa.get('organismo'))
            programa['tipo_ayuda_grupo'] = normalizar_tipo_ayuda(programa.get('tipo_ayuda'))
            programa['tipo_ayuda_grupos'] = grupos_tipo_ayuda(programa.get('tipo_ayuda'))
            
            if 'sectores' in programa:
                programa['sectores_grupos'] = list(set([normalizar_sector(s) for s in programa['sectores']]))
            else:
                programa['sectores_grupos'] = []
            
            if 'beneficiarios' in programa:
                programa['beneficiarios_grupos'] = list(set([normalizar_beneficiario(b) for b in programa['beneficiarios']]))
            else:
                programa['beneficiarios_grupos'] = []
                    
            for key in ['presupuesto_minimo', 'presupuesto_maximo', 'importe_maximo']:
                if key in programa.get('financiacion', {}) and programa['financiacion'][key] not in [None, '', 'nan', 'No especificado']:
                    try:
                        programa['financiacion'][key] = float(programa['financiacion'][key])
                    except (ValueError, TypeError):
                        programa['financiacion'][key] = None
            
            if 'codigo_bdns' in programa and programa['codigo_bdns'] not in [None, '', 'nan', 'No especificado']:
                try:
                    if isinstance(programa['codigo_bdns'], (int, float)):
                        programa['codigo_bdns'] = int(programa['codigo_bdns'])
                    elif isinstance(programa['codigo_bdns'], str) and '.' in programa['codigo_bdns']:
                        programa['codigo_bdns'] = int(float(programa['codigo_bdns']))
                except (ValueError, TypeError):
                    pass
        
        return programas
    except Exception as e:
        print(f"Error al cargar programas de financiación: {e}")
        import traceback
        print(traceback.format_exc())
        return []

def _valores(filtro):
    """Un filtro puede llegar como texto o como lista de textos: siempre se trata como lista."""
    if filtro is None or filtro == '':
        return []
    if isinstance(filtro, (list, tuple, set)):
        return [str(v) for v in filtro if v not in (None, '')]
    return [str(filtro)]


def _cumple_estado(p, estados):
    """
    «Abierta» incluye también las de cierre próximo (siguen admitiendo solicitudes, y así coincide
    con el contador «Convocatorias abiertas»); «Resuelta» es la marca que pone el monitor de concesiones.
    """
    texto = ((p.get('convocatoria') or {}).get('estado') or '').lower()
    for e in estados:
        e = e.lower()
        if e == 'resuelta':
            if p.get('resuelta'):
                return True
        elif e == 'abierta':
            if 'abierta' in texto or 'cierre próximo' in texto:
                return True
        elif texto and e in texto:
            return True
    return False


def load_financing_programs(organismo=None, tipo_ayuda=None, ambito=None, beneficiario=None,
                           sector=None, tipo_proyecto=None, fondos_europeos=None, origen_fondos=None, estado=None,
                           presupuesto_min=None, presupuesto_max=None, search_term=None, bdns=None):
    """Carga y filtra programas de financiación según los criterios especificados"""
    try:
        programas = load_all_financing_programs()

        # Cada filtro admite varios valores: basta con cumplir uno de ellos (O); entre filtros distintos
        # se tienen que cumplir todos (Y)
        organismos_f, tipos_f, ambitos_f = _valores(organismo), _valores(tipo_ayuda), _valores(ambito)
        beneficiarios_f, sectores_f, proyectos_f = _valores(beneficiario), _valores(sector), _valores(tipo_proyecto)
        fondos_f, estados_f = _valores(fondos_europeos or origen_fondos), _valores(estado)

        if organismos_f:
            programas = [p for p in programas if
                         p.get('organismo') in organismos_f or p.get('organismo_grupo') in organismos_f]

        if tipos_f:
            # Una convocatoria puede tener varios tipos de ayuda: vale cualquiera de ellos o de sus grupos
            def tiene_tipo(p):
                ta = p.get('tipo_ayuda')
                valores = set(ta if isinstance(ta, list) else [ta]) | set(p.get('tipo_ayuda_grupos') or [])
                valores.add(p.get('tipo_ayuda_grupo'))
                return any(t in valores for t in tipos_f)
            programas = [p for p in programas if tiene_tipo(p)]

        if ambitos_f:
            programas = [p for p in programas if p.get('ambito') and
                         any(a.lower() in p['ambito'].lower() for a in ambitos_f)]

        if beneficiarios_f:
            programas = [p for p in programas if
                         (isinstance(p.get('beneficiarios'), list) and any(b in p['beneficiarios'] for b in beneficiarios_f)) or
                         any(b in p.get('beneficiarios_grupos', []) for b in beneficiarios_f)]

        if sectores_f:
            programas = [p for p in programas if
                         (isinstance(p.get('sectores'), list) and any(s in p['sectores'] for s in sectores_f)) or
                         any(s in p.get('sectores_grupos', []) for s in sectores_f)]

        if proyectos_f:
            def tiene_tipo_proyecto(p):
                tp = p.get('tipo_proyecto')
                if isinstance(tp, list):
                    return any(t in tp for t in proyectos_f)
                elif isinstance(tp, str):
                    return any(t.lower() in tp.lower() for t in proyectos_f)
                return False
            programas = [p for p in programas if tiene_tipo_proyecto(p)]

        # Filtrar por fondos europeos (nuevo campo) o origen_fondos (compatibilidad)
        if fondos_f:
            programas = [p for p in programas if
                         (isinstance(p.get('fondos_europeos'), list) and any(f in p['fondos_europeos'] for f in fondos_f)) or
                         p.get('origen_fondos') in fondos_f]

        if estados_f:
            programas = [p for p in programas if _cumple_estado(p, estados_f)]
        
        if presupuesto_min is not None:
            programas = [p for p in programas if 'financiacion' in p and 
                         p['financiacion'].get('presupuesto_minimo') is not None and 
                         p['financiacion']['presupuesto_minimo'] != 'nan' and
                         float(p['financiacion']['presupuesto_minimo']) >= presupuesto_min]
        
        if presupuesto_max is not None:
            programas = [p for p in programas if 'financiacion' in p and 
                         p['financiacion'].get('presupuesto_maximo') is not None and 
                         p['financiacion']['presupuesto_maximo'] != 'nan' and
                         float(p['financiacion']['presupuesto_maximo']) <= presupuesto_max]
        
        if bdns:
            bdns_str = str(bdns).lower()
            programas = [p for p in programas if p.get('codigo_bdns') and 
                        str(p['codigo_bdns']).lower().startswith(bdns_str)]
        
        if search_term:
            programas = [p for p in programas if buscar_en_programa(p, search_term)]
        
        return programas
    except Exception as e:
        print(f"Error al filtrar programas de financiación: {e}")
        import traceback
        print(traceback.format_exc())
        return []

def get_financing_program_by_id(programa_id):
    """Obtiene un programa de financiación por su ID"""
    try:
        programas = load_all_financing_programs()
        for programa in programas:
            if programa.get('id') == programa_id:
                if 'codigo_bdns' in programa and programa['codigo_bdns']:
                    try:
                        if isinstance(programa['codigo_bdns'], (int, float)):
                            programa['codigo_bdns'] = int(programa['codigo_bdns'])
                        elif isinstance(programa['codigo_bdns'], str) and '.' in programa['codigo_bdns']:
                            programa['codigo_bdns'] = int(float(programa['codigo_bdns']))
                    except (ValueError, TypeError):
                        pass
                return programa
        return None
    except Exception as e:
        print(f"Error al buscar programa por ID: {e}")
        return None

def get_financing_stats():
    """Obtiene estadísticas generales sobre los programas de financiación"""
    try:
        programas = load_all_financing_programs()
        
        total_programas = len(programas)
        
        estados = {'Abierta': 0, 'Cerrada': 0, 'Próxima apertura': 0, 'Cierre próximo': 0}
        for p in programas:
            if 'convocatoria' in p and 'estado' in p['convocatoria']:
                estado = p['convocatoria']['estado']
                if estado == 'Cierre próximo':
                    estados['Cierre próximo'] += 1
                elif estado == 'Próxima apertura':
                    estados['Próxima apertura'] += 1
                elif 'Abierta' in estado:
                    estados['Abierta'] += 1
                elif 'Cerrada' in estado:
                    estados['Cerrada'] += 1
        
        tipos_ayuda = {}
        for p in programas:
            grupo = p.get('tipo_ayuda_grupo', 'Otros')
            tipos_ayuda[grupo] = tipos_ayuda.get(grupo, 0) + 1
        
        ambitos = {}
        for p in programas:
            if 'ambito' in p:
                ambito = p['ambito']
                ambitos[ambito] = ambitos.get(ambito, 0) + 1
        
        organismos = {}
        for p in programas:
            grupo = p.get('organismo_grupo', 'Otros')
            organismos[grupo] = organismos.get(grupo, 0) + 1
        
        return {
            'total': total_programas,
            'estados': estados,
            'tipos_ayuda': tipos_ayuda,
            'ambitos': ambitos,
            'organismos': organismos
        }
    except Exception as e:
        print(f"Error al generar estadísticas de financiación: {e}")
        import traceback
        print(traceback.format_exc())
        return {
            'total': 0,
            'estados': {},
            'tipos_ayuda': {},
            'ambitos': {},
            'organismos': {}
        }

def get_financing_filter_options():
    """Obtiene las opciones SIMPLIFICADAS disponibles para los filtros del dashboard"""
    try:
        programas = load_all_financing_programs()

        organismos = set()
        tipos_ayuda = set()
        ambitos = set()
        beneficiarios = set()
        sectores = set()
        tipos_proyecto = set()
        origenes_fondos = set()
        estados = set()

        for p in programas:
            # Usar campos normalizados directamente (con fallback a campos antiguos)
            if 'organismo' in p and p['organismo']:
                organismos.add(p['organismo'])
            elif 'organismo_grupo' in p:
                organismos.add(p['organismo_grupo'])

            # Tipo de ayuda (ahora puede ser array o string)
            if 'tipo_ayuda' in p and p['tipo_ayuda']:
                if isinstance(p['tipo_ayuda'], list):
                    for ta in p['tipo_ayuda']:
                        if ta:
                            tipos_ayuda.add(ta)
                else:
                    tipos_ayuda.add(p['tipo_ayuda'])
            elif 'tipo_ayuda_grupo' in p:
                tipos_ayuda.add(p['tipo_ayuda_grupo'])

            if 'ambito' in p and p['ambito']:
                ambitos.add(p['ambito'])

            # Beneficiarios (ahora ya vienen normalizados desde Gemini)
            if 'beneficiarios' in p and isinstance(p['beneficiarios'], list):
                for b in p['beneficiarios']:
                    if b:
                        beneficiarios.add(b)
            elif 'beneficiarios_grupos' in p:
                for b in p['beneficiarios_grupos']:
                    beneficiarios.add(b)

            # Sectores (ahora ya vienen normalizados desde Gemini)
            if 'sectores' in p and isinstance(p['sectores'], list):
                for s in p['sectores']:
                    if s:
                        sectores.add(s)
            elif 'sectores_grupos' in p:
                for s in p['sectores_grupos']:
                    sectores.add(s)

            # Tipo de proyecto (nuevo campo normalizado)
            if 'tipo_proyecto' in p:
                if isinstance(p['tipo_proyecto'], list):
                    for t in p['tipo_proyecto']:
                        if t:
                            tipos_proyecto.add(t)
                elif p['tipo_proyecto']:  # Si es string (convocatorias antiguas)
                    tipos_proyecto.add(p['tipo_proyecto'])

            # Fondos europeos (nuevo campo array) o origen_fondos (compatibilidad)
            if 'fondos_europeos' in p and isinstance(p['fondos_europeos'], list):
                for f in p['fondos_europeos']:
                    if f:
                        origenes_fondos.add(f)
            elif 'origen_fondos' in p and p['origen_fondos']:
                origenes_fondos.add(p['origen_fondos'])

            if 'convocatoria' in p and 'estado' in p['convocatoria']:
                estados.add(p['convocatoria']['estado'])

        def ordenar_con_otros_al_final(lista):
            lista_ordenada = sorted([x for x in lista if x != 'Otros'])
            if 'Otros' in lista:
                lista_ordenada.append('Otros')
            return lista_ordenada

        return {
            'organismos': ordenar_con_otros_al_final(list(organismos)),
            'tipos_ayuda': ordenar_con_otros_al_final(list(tipos_ayuda)),
            'ambitos': sorted(list(ambitos)),
            'beneficiarios': ordenar_con_otros_al_final(list(beneficiarios)),
            'sectores': ordenar_con_otros_al_final(list(sectores)),
            'tipos_proyecto': ordenar_con_otros_al_final(list(tipos_proyecto)),
            'origenes_fondos': ordenar_con_otros_al_final(list(origenes_fondos)),
            # 'Resuelta' va aparte de los estados por fechas (una resuelta también figura como cerrada)
            'estados': sorted(list(estados)) + ['Resuelta']
        }
    except Exception as e:
        print(f"Error al obtener opciones de filtro: {e}")
        import traceback
        print(traceback.format_exc())
        return {
            'organismos': [],
            'tipos_ayuda': [],
            'ambitos': [],
            'beneficiarios': [],
            'sectores': [],
            'tipos_proyecto': [],
            'origenes_fondos': [],
            'estados': []
        }

class ProgramaDuplicado(Exception):
    """Ya existe otra convocatoria con el mismo código BDNS."""

    def __init__(self, codigo, existente):
        self.codigo = codigo
        self.existente = existente
        nombre = existente.get('nombre_coloquial') or existente.get('nombre') or existente.get('id')
        super().__init__(
            f"Ya existe una convocatoria con el código BDNS {codigo}: «{nombre}». "
            f"No se ha guardado para evitar duplicados. Si quieres modificarla, edítala desde "
            f"Editar convocatorias.")


def _comprobar_bdns_libre(programas, datos, excluir_id=None, permitir_duplicado=False):
    """
    Lanza ProgramaDuplicado si el código BDNS de `datos` ya lo tiene otra convocatoria.
    Con permitir_duplicado (la persona lo ha confirmado: p. ej. una misma BDNS con dos
    programas distintos) se guarda y se marca para que el aviso diario no insista.
    """
    from utils.concesiones_monitor import _normalizar_bdns
    codigo = _normalizar_bdns(datos.get('codigo_bdns'))
    if not codigo:
        return
    for p in programas:
        if p.get('id') != excluir_id and _normalizar_bdns(p.get('codigo_bdns')) == codigo:
            if permitir_duplicado:
                datos['duplicado_confirmado'] = True
                return
            raise ProgramaDuplicado(codigo, p)


def agregar_programa(datos_programa, permitir_duplicado=False):
    """
    Añade un nuevo programa al archivo JSON de programas de financiación
    
    Args:
        datos_programa: Diccionario con los datos del programa
    
    Returns:
        ID del programa añadido o None si hay error
    """
    try:
        # Obtener la ruta al archivo JSON
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        json_path = os.path.join(base_dir, 'data', 'programas_financiacion.json')
        
        with bloqueo_json(json_path):
            # Cargar programas existentes
            with open(json_path, 'r', encoding='utf-8') as file:
                data = json.load(file)
        
            _comprobar_bdns_libre(data['programas'], datos_programa, permitir_duplicado=permitir_duplicado)

            # Generar ID único basado en el nombre (nombre_coloquial tiene prioridad)
            nombre = datos_programa.get('nombre_coloquial') or datos_programa.get('nombre') or 'programa'
            programa_id = nombre.lower().replace(' ', '-').replace('/', '-').replace('(', '').replace(')', '')
            programa_id = programa_id[:50]  # Limitar longitud
        
            # Asegurarse de que el ID es único
            ids_existentes = [p.get('id') for p in data['programas']]
            id_original = programa_id
            contador = 1
            while programa_id in ids_existentes:
                programa_id = f"{id_original}-{contador}"
                contador += 1
        
            # Añadir ID al programa
            datos_programa['id'] = programa_id
        
            # Añadir el programa a la lista
            data['programas'].append(datos_programa)
        
            # Actualizar fecha de última actualización
            data['ultima_actualizacion'] = datetime.now().isoformat()
            data['total_programas'] = len(data['programas'])
        
            # Guardar el archivo JSON actualizado
            with open(json_path, 'w', encoding='utf-8') as file:
                json.dump(data, file, ensure_ascii=False, indent=4)
        
            print(f"Programa añadido exitosamente con ID: {programa_id}")
            return programa_id
        
    except ProgramaDuplicado:
        raise
    except Exception as e:
        print(f"Error al agregar programa: {e}")
        import traceback
        print(traceback.format_exc())
        return None

def get_total_programas():
    """Obtiene el total de programas en la base de datos"""
    try:
        programas = load_all_financing_programs()
        return len(programas)
    except:
        return 0

def get_programa_by_id(programa_id):
    """Obtiene un programa por su ID (alias para compatibilidad)"""
    return get_financing_program_by_id(programa_id)

# Campos que no edita el formulario de convocatorias y que deben sobrevivir a un guardado
CAMPOS_PROTEGIDOS = ('ultima_comprobacion_concesiones', 'resuelta', 'fecha_resolucion_detectada',
                     'ultima_novedad_concesiones',
                     'concesiones', 'total_concesiones',
                     'ampliaciones_credito', 'resoluciones_manuales', 'duplicado_confirmado', 'interes_fade')

# Campos de uso interno: solo los ve la administración, nunca los socios
CAMPOS_INTERNOS = ('interes_fade',)


def quitar_campos_internos(programa):
    """Copia del programa sin los campos internos (para quien no sea administración)."""
    return {k: v for k, v in programa.items() if k not in CAMPOS_INTERNOS}


def marcar_interes_fade(programa_id, valor):
    """Marca o desmarca una convocatoria como interesante para FADE. Devuelve False si no existe."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    json_path = os.path.join(base_dir, 'data', 'programas_financiacion.json')
    with bloqueo_json(json_path):
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        for p in data['programas']:
            if p.get('id') == programa_id:
                p['interes_fade'] = bool(valor)
                data['ultima_actualizacion'] = datetime.now().isoformat()
                tmp = json_path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=4)
                os.replace(tmp, json_path)
                return True
    return False

TIPOS_RESOLUCION = ('provisional', 'definitiva', 'otra')


def _numero(valor, entero=False):
    """Número >= 0 desde texto o número (acepta coma decimal). None si vacío; ValueError si no vale."""
    if valor is None or str(valor).strip() == '':
        return None
    texto = str(valor).strip()
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    try:
        n = float(texto)
    except ValueError:
        raise ValueError(f"'{valor}' no es un número válido")
    if n < 0 or n != n:
        raise ValueError('Los importes no pueden ser negativos')
    return int(n) if entero else round(n, 2)


def _fecha_iso(valor):
    try:
        return datetime.strptime(str(valor or '')[:10], '%Y-%m-%d').strftime('%Y-%m-%d')
    except ValueError:
        raise ValueError('Fecha no válida (se espera AAAA-MM-DD)')


def _enlace(valor):
    v = (valor or '').strip()
    if v and not v.lower().startswith(('http://', 'https://')):
        raise ValueError('El enlace debe empezar por http:// o https://')
    return v[:500]


def _normalizar_ampliacion(r):
    importe = _numero(r.get('importe'))
    if not importe:
        raise ValueError('Cada ampliación necesita un importe mayor que 0')
    return {'id': str(r.get('id') or ''), 'fecha': _fecha_iso(r.get('fecha')), 'importe': importe,
            'nota': (r.get('nota') or '').strip()[:500], 'enlace': _enlace(r.get('enlace'))}


def _normalizar_resolucion(r):
    tipo = (r.get('tipo') or 'definitiva').strip().lower()
    if tipo not in TIPOS_RESOLUCION:
        raise ValueError('Tipo de resolución no válido')
    return {'id': str(r.get('id') or ''), 'tipo': tipo, 'fecha': _fecha_iso(r.get('fecha')),
            'importe_concedido': _numero(r.get('importe_concedido')),
            'num_beneficiarios': _numero(r.get('num_beneficiarios'), entero=True),
            'nota': (r.get('nota') or '').strip()[:1000], 'enlace': _enlace(r.get('enlace'))}


def _sellar(nuevos, previos, usuario):
    """Conserva quién/cuándo registró cada fila sin cambios; sella las nuevas o modificadas."""
    import uuid
    antes = {x.get('id'): x for x in previos or []}
    ahora = datetime.now().isoformat(timespec='seconds')
    salida = []
    for n in nuevos:
        if not n['id'] or n['id'] not in antes:
            n['id'] = uuid.uuid4().hex[:10]
        previo = antes.get(n['id'])
        base = {k: v for k, v in (previo or {}).items() if k not in ('registrado_por', 'registrado_el')}
        if previo and base == n:
            n['registrado_por'], n['registrado_el'] = previo.get('registrado_por'), previo.get('registrado_el')
        else:
            n['registrado_por'], n['registrado_el'] = usuario, ahora
        salida.append(n)
    return salida


def guardar_datos_manuales(programa_id, ampliaciones, resoluciones, usuario):
    """
    Guarda SOLO las ampliaciones de crédito y las resoluciones registradas a mano
    (el resto del programa no se toca). Lanza ValueError si algún dato no es válido.
    Devuelve el programa actualizado o None si no existe.
    """
    ampl = sorted((_normalizar_ampliacion(r) for r in ampliaciones or []), key=lambda x: x['fecha'])
    reso = sorted((_normalizar_resolucion(r) for r in resoluciones or []), key=lambda x: x['fecha'])
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    json_path = os.path.join(base_dir, 'data', 'programas_financiacion.json')
    with bloqueo_json(json_path):
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        for p in data['programas']:
            if p.get('id') == programa_id:
                p['ampliaciones_credito'] = _sellar(ampl, p.get('ampliaciones_credito'), usuario)
                p['resoluciones_manuales'] = _sellar(reso, p.get('resoluciones_manuales'), usuario)
                data['ultima_actualizacion'] = datetime.now().isoformat()
                tmp = json_path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=4)
                os.replace(tmp, json_path)
                return p
    return None


def actualizar_programa(programa_id, datos_actualizados, permitir_duplicado=False):
    """
    Actualiza un programa existente en el archivo JSON
    
    Args:
        programa_id: ID del programa a actualizar
        datos_actualizados: Diccionario con los datos actualizados
    
    Returns:
        True si se actualizó correctamente, False si no se encontró
    """
    try:
        # Obtener la ruta al archivo JSON
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        json_path = os.path.join(base_dir, 'data', 'programas_financiacion.json')
        
        with bloqueo_json(json_path):
            # Cargar programas existentes
            with open(json_path, 'r', encoding='utf-8') as file:
                data = json.load(file)
        
            # Solo se comprueba si el código BDNS cambia: editar otros campos de una convocatoria
            # que ya compartía BDNS (confirmada o heredada) no debe pedir nada
            from utils.concesiones_monitor import _normalizar_bdns
            previo = next((p for p in data['programas'] if p.get('id') == programa_id), {})
            if _normalizar_bdns(datos_actualizados.get('codigo_bdns')) != _normalizar_bdns(previo.get('codigo_bdns')):
                _comprobar_bdns_libre(data['programas'], datos_actualizados, excluir_id=programa_id,
                                      permitir_duplicado=permitir_duplicado)

            # Buscar el programa por ID
            programa_encontrado = False
            for i, programa in enumerate(data['programas']):
                if programa.get('id') == programa_id:
                    # Mantener el ID original
                    datos_actualizados['id'] = programa_id
                    # El editor solo conoce sus campos: lo que gestionan el monitor de
                    # concesiones y el registro manual no puede perderse al guardar
                    for campo in CAMPOS_PROTEGIDOS:
                        if campo in programa and campo not in datos_actualizados:
                            datos_actualizados[campo] = programa[campo]
                    # Reemplazar el programa
                    data['programas'][i] = datos_actualizados
                    programa_encontrado = True
                    break
        
            if not programa_encontrado:
                print(f"Programa con ID {programa_id} no encontrado")
                return False
        
            # Actualizar fecha de última actualización
            data['ultima_actualizacion'] = datetime.now().isoformat()
        
            # Guardar el archivo JSON actualizado
            with open(json_path, 'w', encoding='utf-8') as file:
                json.dump(data, file, ensure_ascii=False, indent=4)
        
            print(f"Programa {programa_id} actualizado exitosamente")
            return True
        
    except ProgramaDuplicado:
        raise
    except Exception as e:
        print(f"Error al actualizar programa: {e}")
        import traceback
        print(traceback.format_exc())
        return False

def eliminar_programa(programa_id):
    """
    Elimina un programa del archivo JSON
    
    Args:
        programa_id: ID del programa a eliminar
    
    Returns:
        True si se eliminó correctamente, False si no se encontró
    """
    try:
        # Obtener la ruta al archivo JSON
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        json_path = os.path.join(base_dir, 'data', 'programas_financiacion.json')
        
        with bloqueo_json(json_path):
            # Cargar programas existentes
            with open(json_path, 'r', encoding='utf-8') as file:
                data = json.load(file)
        
            # Buscar y eliminar el programa por ID
            programas_originales = len(data['programas'])
            data['programas'] = [p for p in data['programas'] if p.get('id') != programa_id]
        
            if len(data['programas']) == programas_originales:
                print(f"Programa con ID {programa_id} no encontrado")
                return False
        
            # Actualizar metadatos
            data['ultima_actualizacion'] = datetime.now().isoformat()
            data['total_programas'] = len(data['programas'])
        
            # Guardar el archivo JSON actualizado
            with open(json_path, 'w', encoding='utf-8') as file:
                json.dump(data, file, ensure_ascii=False, indent=4)
        
            print(f"Programa {programa_id} eliminado exitosamente")
            return True
        
    except Exception as e:
        print(f"Error al eliminar programa: {e}")
        import traceback
        print(traceback.format_exc())
        return False
