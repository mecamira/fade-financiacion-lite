"""
Tests del bot de Telegram (sin red: la API de Telegram se sustituye por una función que apunta las llamadas).
Se ejecutan con la librería estándar:

    python -m unittest tests.test_telegram_bot -v
"""

import os
import tempfile
import unittest
from html.parser import HTMLParser

os.environ.update({'TELEGRAM_BOT_TOKEN': 'TOK1', 'TELEGRAM_CHAT_ID': '111, 112',
                   'TELEGRAM_BOT_TOKEN_2': 'TOK2', 'TELEGRAM_CHAT_ID_2': '222',
                   'SECRET_KEY': 'clave-de-prueba', 'PUBLIC_BASE_URL': 'https://ejemplo.test'})
# El estado y la actividad se guardan junto a este archivo: se usa una carpeta temporal
_TMP = tempfile.mkdtemp()
os.environ['DATABASE_PATH'] = os.path.join(_TMP, 'programas_financiacion.json')

from utils import telegram_bot as T  # noqa: E402


class _Valida(HTMLParser):
    """Telegram solo admite unas pocas etiquetas HTML y todas deben cerrarse."""

    def __init__(self):
        super().__init__()
        self.pila, self.errores = [], []

    def handle_starttag(self, t, a):
        if t not in ('b', 'i', 'a', 'code'):
            self.errores.append(t)
        self.pila.append(t)

    def handle_endtag(self, t):
        if not self.pila or self.pila[-1] != t:
            self.errores.append('/' + t)
        else:
            self.pila.pop()


class TestConfiguracion(unittest.TestCase):
    def test_bots_y_chats(self):
        b = T.bots()
        self.assertEqual([x['chats'] for x in b], [['111', '112'], ['222']])
        self.assertNotEqual(b[0]['ruta'], b[1]['ruta'])
        self.assertNotIn('TOK1', b[0]['ruta'] + b[0]['secreto'])

    def test_ruta_del_webhook(self):
        b = T.bots()[0]
        self.assertEqual(T.bot_por_ruta(b['ruta'])['nombre'], b['nombre'])
        self.assertIsNone(T.bot_por_ruta('otra-cosa'))
        self.assertTrue(T.url_webhook(b).startswith('https://ejemplo.test/telegram/'))


class TestAuxiliares(unittest.TestCase):
    def test_codigo_bdns(self):
        self.assertEqual(T._codigo_bdns('930250'), '930250')
        self.assertEqual(T._codigo_bdns('BDNS 930250'), '930250')
        self.assertEqual(T._codigo_bdns('https://www.infosubvenciones.es/bdnstrans/GE/es/convocatorias/930250'), '930250')
        self.assertIsNone(T._codigo_bdns('digitalización'))
        self.assertIsNone(T._codigo_bdns('12'))

    def test_diferencias_ignora_formato(self):
        antes = {'organismo': 'A', 'financiacion': {'presupuesto_total': 240000}, 'beneficiarios': ['PYME'],
                 'resumen_breve': None}
        despues = {'organismo': 'A', 'financiacion': {'presupuesto_total': '240000'}, 'beneficiarios': ['PYME'],
                   'resumen_breve': ''}
        self.assertEqual(T.diferencias(antes, despues), [])

    def test_diferencias_detecta_cambios(self):
        antes = {'convocatoria': {'fecha_cierre': '2026-12-01'}, 'sectores': ['I+D+i']}
        despues = {'convocatoria': {'fecha_cierre': '2027-01-15'}, 'sectores': ['I+D+i', 'Comercio']}
        etiquetas = [c[0] for c in T.diferencias(antes, despues)]
        self.assertEqual(sorted(etiquetas), ['Fecha de cierre', 'Sectores'])

    def test_html_escapado(self):
        p = {'id': 'x', 'nombre_coloquial': 'A <b> & "C"', 'organismo': '<script>'}
        v = _Valida()
        v.feed(T.texto_ficha(p))
        self.assertEqual((v.errores, v.pila), ([], []))


class TestConversacion(unittest.TestCase):
    """El bot responde a los chats autorizados y solo a ellos."""

    def setUp(self):
        self.llamadas = []
        self._api = T._api
        T._api = lambda token, metodo, **p: self.llamadas.append((token, metodo, p)) or {'ok': True}
        self.bot = T.bots()[0]

    def tearDown(self):
        T._api = self._api

    def textos(self):
        return [p['text'] for _, m, p in self.llamadas if m == 'sendMessage']

    def test_chat_no_autorizado_solo_recibe_su_identificador(self):
        T.procesar(self.bot, {'message': {'message_id': 1, 'chat': {'id': 999}, 'text': '/buscar digital'}})
        self.assertEqual(len(self.textos()), 1)
        self.assertIn('999', self.textos()[0])
        self.assertNotIn('resultado', self.textos()[0])

    def test_menu_para_chat_autorizado(self):
        T.procesar(self.bot, {'message': {'message_id': 1, 'chat': {'id': 111}, 'text': '/start'}})
        botones = [b for _, m, p in self.llamadas if m == 'sendMessage' for f in p['reply_markup']['inline_keyboard'] for b in f]
        self.assertEqual(len(botones), 6)

    def test_callback_largo_no_supera_el_limite_de_telegram(self):
        T.procesar(self.bot, {'message': {'message_id': 1, 'chat': {'id': 111}, 'text': '/encuentra'}})
        for _, m, p in self.llamadas:
            for f in (p.get('reply_markup') or {}).get('inline_keyboard', []):
                for b in f:
                    self.assertLessEqual(len(b.get('callback_data', '').encode()), 64)


if __name__ == '__main__':
    unittest.main()
