import asyncio
from datetime import datetime, timedelta
import json
import os
from zoneinfo import ZoneInfo

import firebase_admin
from firebase_admin import credentials, firestore
from telegram import Bot


def obtener_fechas_vzla() -> tuple[str, str]:
    ahora = datetime.now(ZoneInfo("America/Caracas"))
    hoy = ahora.strftime("%Y-%m-%d")
    manana = (ahora + timedelta(days=1)).strftime("%Y-%m-%d")
    return hoy, manana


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


def buscar_proyeccion_disponible(
    db: firestore.Client, fechas_candidatas: list[str]
) -> str | None:
    for fecha in fechas_candidatas:
        snap = db.collection("proyecciones").document(fecha).get()
        if not snap.exists:
            continue
        data = snap.to_dict() or {}
        if (
            data.get("pronostico_html")
            or data.get("analisis_tecnico_html")
            or data.get("dato_auditor_html")
        ):
            return fecha
    return None


async def enviar_avisos(fecha_manual: str | None = None) -> None:
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not bot_token:
        raise RuntimeError(
            "Falta la variable de entorno TELEGRAM_BOT_TOKEN."
        )

    hoy, manana = obtener_fechas_vzla()
    fecha_forzada = (
        fecha_manual or os.environ.get("FECHA_JORNADA") or ""
    ).strip()

    db = inicializar_firestore()

    candidatas = [fecha_forzada] if fecha_forzada else [manana, hoy]
    fecha_proyeccion = buscar_proyeccion_disponible(db, candidatas)

    if not fecha_proyeccion:
        print(
            f"Aún no hay proyección publicada en {candidatas}. No se envían avisos."
        )
        return

    fechas_suscripcion = list(dict.fromkeys([fecha_proyeccion, hoy]))
    bot = Bot(token=bot_token)
    enviados = 0

    mensaje = (
        "👑 *El Ojo De Horus* 🔥\n\n"
        f"📊 La proyección de la jornada *{fecha_proyeccion}* ya está disponible.\n"
        "Abre la Mini App desde el menú del bot para ver *Pronóstico de Hoy*, *Análisis Técnico* y *El Dato del Auditor*."
    )

    for fecha_aviso in fechas_suscripcion:
        aviso_ref = db.collection("avisos_proyeccion").document(fecha_aviso)
        snap = aviso_ref.get()
        if not snap.exists:
            continue

        data = snap.to_dict() or {}
        suscriptores = data.get("suscriptores", {})
        if not isinstance(suscriptores, dict) or not suscriptores:
            continue

        actualizaciones = {}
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

    print(
        f"Proceso completado para proyección {fecha_proyeccion}. Avisos enviados: {enviados}"
    )


if __name__ == "__main__":
    asyncio.run(enviar_avisos())
