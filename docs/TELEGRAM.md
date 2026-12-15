# Telegram: avisos y mini-frontal

La herramienta usa Telegram para avisar al equipo y para consultarla desde el móvil.
El código está en `utils/telegram_bot.py`; el webhook, en `app.py` (`/telegram/<ruta>`).

## Qué hace

**Avisos automáticos** (a todos los chats autorizados de todos los bots)
- Monitor de concesiones: convocatorias resueltas, concesiones nuevas, fallos de la BDNS, resumen semanal.
- Duplicados por BDNS (aviso diario si los hay).
- Actividad del equipo: convocatoria nueva, modificada (con los campos que han cambiado), eliminada,
  ampliación de crédito o resolución anotadas, marca «interesante para FADE».

**Consulta** (escribiendo al bot; solo los chats autorizados)
- Una **palabra** → busca convocatorias (resultados con botones para abrir la ficha).
- Un **código BDNS** (o la dirección de la BDNS) → dice si ya está en la herramienta; si no, enseña qué es en la BDNS.
- `/menu` · `/buscar` · `/ficha <BDNS, id o nombre>` · `/bdns <código>` · `/cierres` (cierran en 30 días) ·
  `/novedades` (actividad de 14 días) · `/resumen` · `/encuentra`.
- `/encuentra`: asistente de 7 preguntas con botones (figura, sector, qué financiar, tipo de financiación,
  presupuesto, dónde, cuándo). Usa el mismo recomendador que «Busca tu convocatoria» y enlaza a la web con la misma búsqueda.

El bot no modifica nada: solo lee. Las fichas llevan un botón que abre la herramienta (hay que entrar con la sesión de fade.es).

## Configuración (`.env` del servidor)

```
TELEGRAM_BOT_TOKEN=...        # primer bot
TELEGRAM_CHAT_ID=123,456      # chats autorizados de ese bot (personas o grupos), separados por comas
TELEGRAM_BOT_TOKEN_2=...      # segundo bot (y así hasta _4)
TELEGRAM_CHAT_ID_2=789
PUBLIC_BASE_URL=https://financiacion.fade.es   # opcional
```

Después de cambiar el `.env`:

```bash
docker compose up -d --force-recreate flask-app
docker compose exec flask-app python scripts/telegram_configurar.py     # registra webhook y menú de comandos
```

Si cambia `SECRET_KEY`, hay que volver a ejecutar `telegram_configurar.py` (la dirección del webhook depende de ella).

## Dar de alta a una persona

1. La persona abre el bot en Telegram y pulsa **Iniciar** (o escribe cualquier cosa).
2. El bot le contesta con su **identificador de chat** (un número).
3. Añade ese número a `TELEGRAM_CHAT_ID` (o `_2`...) separado por comas y reinicia `flask-app`.

Quien no esté en la lista solo recibe su identificador; no puede ver nada de la herramienta.
Un grupo de Telegram también vale: se añade el bot al grupo y se pone el identificador del grupo (negativo).

## Dónde se guarda

- `data/.telegram_estado.sqlite`: estado de las conversaciones (búsquedas y asistente; caduca a las 24 h).
- `data/actividad.jsonl`: registro de la actividad del equipo (alimenta `/novedades`).

## Comprobar que funciona

```bash
docker compose exec flask-app python scripts/telegram_configurar.py   # muestra «último error» de Telegram, si lo hay
docker compose logs flask-app --since 10m | grep -i telegram
```
