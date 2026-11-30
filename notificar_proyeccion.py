import asyncio
from datetime import datetime
import json
import os
from zoneinfo import ZoneInfo

import firebase_admin
from firebase_admin import credentials, firestore
from telegram import Bot


def obtener_fecha_vzla() -> str:
    return datetime.now(ZoneInfo("America/Caracas")).strftime("%Y-%m-%d")


def inicializar_firestore() -> firestore.Client:
    if not firebase_admin._apps:
        raw_cred = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
        if not raw_cred:
            raise RuntimeError(
                "Falta la variable de entorno FIREBASE_SERVICE_ACCOUNT."
            )

        if raw_cred.startswith("{"):
            cred = credentials.Certificate(json.loads(raw_cred))
        else:
            cred = credentials.Certificate(raw_cred)

        firebase_admin.initialize_app(cred)

    return firestore.client()


def existe_proyeccion(db: firestore.Client, fecha_vzla: str) -> bool:
    doc_ref = db.collection("proyecciones").document(fecha_vzla)
    snap = doc_ref.get()
    if not snap.exists:
        return False
    data = snap.to_dict() or {}
    return bool(
        data.get("pronostico_html")
        or data.get("analisis_tecnico_html")
        or data.get("dato_auditor_html")
    )


async def enviar_avisos(fecha_vzla: str | None = None) -> None:
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not bot_token:
        raise RuntimeError(
            "Falta la variable de entorno TELEGRAM_BOT_TOKEN."
        )

    fecha = (
        fecha_vzla or os.environ.get("FECHA_JORNADA") or ""
    ).strip() or obtener_fecha_vzla()
    db = inicializar_firestore()

    if not existe_proyeccion(db, fecha):
        print(
            f"Aún no hay proyección publicada en 'proyecciones/{fecha}'. No se envían avisos."
        )
        return

    aviso_ref = db.collection("avisos_proyeccion").document(fecha)
    snap = aviso_ref.get()
    if not snap.exists:
        print(f"No existe documento en 'avisos_proyeccion/{fecha}'.")
        return

    data = snap.to_dict() or {}
    suscriptores = data.get("suscriptores", {})
    if not isinstance(suscriptores, dict) or not suscriptores:
        print(f"No hay suscriptores registrados para {fecha}.")
        return

    bot = Bot(token=bot_token)
    actualizaciones = {}
    enviados = 0

    mensaje = (
        "👑 *El Ojo De Horus* 🔥\n\n"
        f"📊 La proyección de la jornada *{fecha}* ya está disponible.\n"
        "Abre la Mini App desde el menú del bot para ver *Pronóstico de Hoy*, *Análisis Técnico* y *El Dato del Auditor*."
    )

    for uid, info in suscriptores.items():
        if not isinstance(info, dict):
            continue
        if not info.get("activo") or info.get("notificado"):
            continue

        chat_id = info.get("telegram_id")
        if not chat_id:
            continue

        try:
            await bot.send_message(
                chat_id=chat_id,
                text=mensaje,
                parse_mode="Markdown",
            )
            actualizaciones[f"suscriptores.{uid}.notificado"] = True
            actualizaciones[f"suscriptores.{uid}.notificado_en"] = (
                firestore.SERVER_TIMESTAMP
            )
            enviados += 1
        except Exception as err:
            print(f"Error enviando a {chat_id} ({uid}): {err}")

    if actualizaciones:
        aviso_ref.update(actualizaciones)

    print(f"Proceso completado para {fecha}. Avisos enviados: {enviados}")


if __name__ == "__main__":
    asyncio.run(enviar_avisos())
