#!/usr/bin/env python3
"""
Registra en Telegram el webhook y el menú de comandos de los bots configurados en el .env.

Hay que ejecutarlo una vez al añadir un bot, cambiar un token o cambiar el dominio:

    docker compose exec flask-app python scripts/telegram_configurar.py          # activar
    docker compose exec flask-app python scripts/telegram_configurar.py --quitar # desactivar

Muestra, por bot, si el webhook queda activo y si Telegram ha tenido algún error al llamar a la herramienta.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import telegram_bot  # noqa: E402


def main():
    quitar = '--quitar' in sys.argv
    bots = telegram_bot.bots()
    if not bots:
        sys.exit('No hay ningún bot configurado (TELEGRAM_BOT_TOKEN en el .env)')
    for b in bots:
        print(telegram_bot.configurar_bot(b, quitar=quitar))
        if not quitar:
            print(f"   chats autorizados: {', '.join(b['chats']) or 'ninguno (el bot solo dirá su identificador a quien le escriba)'}")


if __name__ == '__main__':
    main()
