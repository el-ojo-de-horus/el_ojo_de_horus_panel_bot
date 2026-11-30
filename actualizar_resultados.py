import os
import re
import json
import unicodedata
import datetime
from bs4 import BeautifulSoup
import firebase_admin
from firebase_admin import credentials, firestore
import requests

# ─── CONFIGURACIÓN FIREBASE ───
if not firebase_admin._apps:
    cred_env = os.environ.get("FIREBASE_CREDENTIALS") or os.environ.get("FIREBASE_SERVICE_ACCOUNT")
    cred_path = "firebase-credentials.json"
    if cred_env:
        cred = credentials.Certificate(json.loads(cred_env))
    elif os.path.exists(cred_path):
        cred = credentials.Certificate(cred_path)
    else:
        raise RuntimeError("No se encontraron credenciales de Firebase.")
    firebase_admin.initialize_app(cred)

db = firestore.client()

VZLA_TZ = datetime.timezone(datetime.timedelta(hours=-4))
COLECCION_RESULTADOS = "resultados_diarios"

# Fuente principal + respaldo en orden de prioridad (sin TuAzar)
FUENTES_RESULTADOS = [
    {"nombre": "LotoVen", "url": "https://lotoven.com/animalitos/"},
    {"nombre": "LoteriaDeHoy", "url": "https://loteriadehoy.com/animalitos/resultados/"},
]

ANIMALITOS = {
    "0": "Delfín", "00": "Ballena", "1": "Carnero", "2": "Toro", "3": "Ciempiés",
    "4": "Alacrán", "5": "León", "6": "Rana", "7": "Perico", "8": "Ratón",
    "9": "Águila", "10": "Tigre", "11": "Gato", "12": "Caballo", "13": "Mono",
    "14": "Paloma", "15": "Zorro", "16": "Oso", "17": "Pavo", "18": "Burro",
    "19": "Chivo", "20": "Cochino", "21": "Gallo", "22": "Camello", "23": "Cebra",
    "24": "Iguana", "25": "Gallina", "26": "Vaca", "27": "Perro", "28": "Zamuro",
    "29": "Elefante", "30": "Caimán", "31": "Lapa", "32": "Ardilla", "33": "Pescado",
    "34": "Venado", "35": "Jirafa", "36": "Culebra"
}


def normalizar_texto_simple(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto or "")
    sin_acentos = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sin_acentos).strip().lower()


ANIMAL_POR_NOMBRE = {
    normalizar_texto_simple(nombre): clave for clave, nombre in ANIMALITOS.items()
}

MESES = {
    "january": 1, "enero": 1,
    "february": 2, "febrero": 2,
    "march": 3, "marzo": 3,
    "april": 4, "abril": 4,
    "may": 5, "mayo": 5,
    "june": 6, "junio": 6,
    "july": 7, "julio": 7,
    "august": 8, "agosto": 8,
    "september": 9, "septiembre": 9,
    "october": 10, "octubre": 10,
    "november": 11, "noviembre": 11,
    "december": 12, "diciembre": 12,
}

HORAS_SORTEO = [
    "08:00 AM", "09:00 AM", "10:00 AM", "11:00 AM",
    "12:00 PM", "01:00 PM", "02:00 PM", "03:00 PM",
    "04:00 PM", "05:00 PM", "06:00 PM", "07:00 PM"
]

HORA_A_MINUTOS = {
    "08:00 AM": 8 * 60,
    "09:00 AM": 9 * 60,
    "10:00 AM": 10 * 60,
    "11:00 AM": 11 * 60,
    "12:00 PM": 12 * 60,
    "01:00 PM": 13 * 60,
    "02:00 PM": 14 * 60,
    "03:00 PM": 15 * 60,
    "04:00 PM": 16 * 60,
    "05:00 PM": 17 * 60,
    "06:00 PM": 18 * 60,
    "07:00 PM": 19 * 60,
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "es-VE,es;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
}

RE_FECHA_LOTOVEN = re.compile(
    r"\b(\d{1,2})\s+de\s+([A-Za-zÁÉÍÓÚáéíóú]+)\s+de\s+(20\d{2})\b",
    re.IGNORECASE,
)

PATRON_HORA = r"(0?[89]:00\s*[Aa][Mm]|1[01]:00\s*[Aa][Mm]|12:00\s*[Pp][Mm]|0?[1-7]:00\s*[Pp][Mm])"

RE_SORTEO_NUM_ANIMAL_HORA = re.compile(
    rf"(?<!\d)(00|[0-3]?\d)\s+([A-Za-zÁÉÍÓÚáéíóúÑñ\s\-]{{2,25}}?)\s+{PATRON_HORA}\b",
    re.IGNORECASE,
)

RE_SORTEO_HORA_NUM_ANIMAL = re.compile(
    rf"\b{PATRON_HORA}\s+(00|[0-3]?\d)\s+([A-Za-zÁÉÍÓÚáéíóúÑñ\s\-]{{2,25}}?)(?=(?:\s+{PATRON_HORA}\b|\s+(?:00|[0-3]?\d)\s+[A-Za-zÁÉÍÓÚáéíóúÑñ]|$))",
    re.IGNORECASE,
)


def ahora_vzla() -> datetime.datetime:
    return datetime.datetime.now(VZLA_TZ)


def fecha_vzla_str() -> str:
    return ahora_vzla().strftime("%Y-%m-%d")


def hora_ya_ocurrio(hora_norm: str, fecha_destino: str) -> bool:
    hoy_str = fecha_vzla_str()
    if fecha_destino < hoy_str:
        return True
    if fecha_destino > hoy_str:
        return False

    mins_sorteo = HORA_A_MINUTOS.get(hora_norm)
    if mins_sorteo is None:
        return False

    ahora = ahora_vzla()
    mins_actuales = ahora.hour * 60 + ahora.minute
    return mins_actuales >= mins_sorteo


def detectar_fecha_en_bloque(bloque: str) -> str | None:
    m = RE_FECHA_LOTOVEN.search(bloque)
    if not m:
        return None
    dia = int(m.group(1))
    mes_nombre = normalizar_texto_simple(m.group(2))
    anio = int(m.group(3))
    mes = MESES.get(mes_nombre)
    if not mes:
        return None
    try:
        return datetime.date(anio, mes, dia).isoformat()
    except ValueError:
        return None


def normalizar_hora(hora_raw: str) -> str:
    limpia = re.sub(r"\s+", " ", hora_raw.strip().upper())
    if re.match(r"^[89]:00\s*AM$", limpia) or re.match(r"^[1-7]:00\s*PM$", limpia):
        return "0" + limpia
    return limpia


def normalizar_numero(num_raw: str):
    n = (num_raw or "").strip()
    if n == "00":
        return "00"
    if n.isdigit():
        val = int(n)
        if 0 <= val <= 36:
            return str(val)
    return None


def resolver_animalito_estricto(num_raw: str, nombre_raw: str) -> str | None:
    """
    Valida que el nombre del animalito exista y coincida con el número,
    evitando falsos positivos por marcas de agua o dígitos sueltos.
    """
    nombre_limpio = normalizar_texto_simple(nombre_raw)
    num_por_nombre = ANIMAL_POR_NOMBRE.get(nombre_limpio)
    num_por_digito = normalizar_numero(num_raw)

    if num_por_nombre is not None:
        if num_por_digito is not None and num_por_digito != num_por_nombre:
            return None
        return num_por_nombre

    return None


def extraer_bloque_ruleta(texto_colapsado: str, marcadores_inicio: list[str], marcadores_fin: list[str]):
    texto_norm = normalizar_texto_simple(texto_colapsado)
    mejor_resultado = {}
    mejor_fecha = None
    muestra_debug = ""

    for m_ini in marcadores_inicio:
        m_ini_norm = normalizar_texto_simple(m_ini)
        pos_busqueda = 0

        while True:
            idx_inicio = texto_norm.find(m_ini_norm, pos_busqueda)
            if idx_inicio == -1:
                break

            sub_norm = texto_norm[idx_inicio:]
            corte = len(sub_norm)
            for m_fin in marcadores_fin:
                m_fin_norm = normalizar_texto_simple(m_fin)
                pos_fin = sub_norm.find(m_fin_norm, len(m_ini_norm))
                if pos_fin != -1 and pos_fin < corte:
                    corte = pos_fin

            bloque = texto_colapsado[idx_inicio:idx_inicio + corte]
            if not muestra_debug:
                muestra_debug = bloque[:320]

            resultados = {}
            for match in RE_SORTEO_NUM_ANIMAL_HORA.finditer(bloque):
                num = resolver_animalito_estricto(match.group(1), match.group(2))
                hora = normalizar_hora(match.group(3))
                if num is not None and hora in HORAS_SORTEO and hora not in resultados:
                    resultados[hora] = {
                        "numero": num,
                        "animal": ANIMALITOS[num],
                    }

            if len(resultados) < 12:
                for match in RE_SORTEO_HORA_NUM_ANIMAL.finditer(bloque):
                    hora = normalizar_hora(match.group(1))
                    num = resolver_animalito_estricto(match.group(2), match.group(3))
                    if num is not None and hora in HORAS_SORTEO and hora not in resultados:
                        resultados[hora] = {
                            "numero": num,
                            "animal": ANIMALITOS[num],
                        }

            if len(resultados) > len(mejor_resultado):
                mejor_resultado = resultados
                mejor_fecha = detectar_fecha_en_bloque(bloque)

            pos_busqueda = idx_inicio + len(m_ini_norm)

        if mejor_resultado:
            break

    ordenados = {h: mejor_resultado[h] for h in HORAS_SORTEO if h in mejor_resultado}
    return ordenados, mejor_fecha, muestra_debug


def consultar_fuente(nombre: str, url: str):
    headers = dict(HEADERS)
    headers["Referer"] = url
    resp = requests.get(url, headers=headers, timeout=25)
    print(f"[{nombre}] {url} -> HTTP {resp.status_code} ({len(resp.text)} bytes)")
    resp.raise_for_status()

    if not resp.text.strip():
        return {}, {}, None, ""

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    texto_plano = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    lotto_activo, fecha_la, _ = extraer_bloque_ruleta(
        texto_plano,
        ["Resultados Lotto Activo", "Lotto Activo"],
        ["Resultados La Granjita", "La Granjita", "Resultados Lotto Activo 2", "Lotto Activo 2"],
    )
    la_granjita, fecha_lg, _ = extraer_bloque_ruleta(
        texto_plano,
        ["Resultados La Granjita", "La Granjita"],
        ["Resultados Lotto Activo 2", "Lotto Activo 2", "Resultados Guacharo Activo", "Guacharo Activo"],
    )

    fecha_fuente = fecha_la or fecha_lg
    return lotto_activo, la_granjita, fecha_fuente, texto_plano


def fusionar_sorteos(destino: dict, nuevos: dict, fecha_destino: str):
    for hora, dato in (nuevos or {}).items():
        if hora not in destino and hora_ya_ocurrio(hora, fecha_destino):
            destino[hora] = dato


def actualizar_resultados():
    fecha_hoy_vzla = fecha_vzla_str()
    lotto_activo_raw = {}
    la_granjita_raw = {}
    fecha_publicada = None
    ultima_muestra = ""
    fuentes_usadas_la = []
    fuentes_usadas_lg = []

    for fuente in FUENTES_RESULTADOS:
        nombre = fuente["nombre"]
        url = (fuente.get("url") or "").strip()
        if not url:
            continue

        try:
            la_src, lg_src, fecha_src, texto_src = consultar_fuente(nombre, url)
            if texto_src and not ultima_muestra:
                ultima_muestra = texto_src[:350]

            print(
                f"[{nombre}] Lotto Activo: {len(la_src)} | "
                f"La Granjita: {len(lg_src)} | Fecha: {fecha_src or 'N/A'}"
            )

            # Si una fuente secundaria trae fecha distinta a la ya validada, se descarta
            if fecha_publicada and fecha_src and fecha_src != fecha_publicada:
                print(f"[{nombre}] ⚠️ Fecha ({fecha_src}) distinta a {fecha_publicada}. Se omite mezcla.")
                continue

            if fecha_src and not fecha_publicada:
                fecha_publicada = fecha_src

            antes_la = len(lotto_activo_raw)
            for h, d in la_src.items():
                if h not in lotto_activo_raw:
                    lotto_activo_raw[h] = d
            if len(lotto_activo_raw) > antes_la:
                fuentes_usadas_la.append(nombre)

            antes_lg = len(la_granjita_raw)
            for h, d in lg_src.items():
                if h not in la_granjita_raw:
                    la_granjita_raw[h] = d
            if len(la_granjita_raw) > antes_lg:
                fuentes_usadas_lg.append(nombre)

            if len(lotto_activo_raw) == 12 and len(la_granjita_raw) == 12:
                break
        except Exception as exc:
            print(f"[{nombre}] Error consultando {url}: {exc}")

    if not lotto_activo_raw and not la_granjita_raw:
        print("⚠️ No se extrajeron sorteos de Lotto Activo ni de La Granjita en ninguna fuente. No se guarda documento vacío.")
        if ultima_muestra:
            print(f"[Muestra general]: {ultima_muestra}")
        return

    fecha_destino = fecha_publicada or fecha_hoy_vzla

    lotto_activo = {}
    la_granjita = {}
    fusionar_sorteos(lotto_activo, lotto_activo_raw, fecha_destino)
    fusionar_sorteos(la_granjita, la_granjita_raw, fecha_destino)

    lotto_activo = {h: lotto_activo[h] for h in HORAS_SORTEO if h in lotto_activo}
    la_granjita = {h: la_granjita[h] for h in HORAS_SORTEO if h in la_granjita}

    if not lotto_activo and not la_granjita:
        print(f"⚠️ No hay sorteos válidos ya ocurridos a la hora actual en Venezuela ({ahora_vzla().strftime('%I:%M %p')}).")
        return

    doc_ref = db.collection(COLECCION_RESULTADOS).document(fecha_destino)
    payload = {"fecha": fecha_destino}

    if lotto_activo:
        payload["lotto_activo"] = lotto_activo
    if la_granjita:
        payload["la_granjita"] = la_granjita

    doc_ref.set(payload, merge=True)

    print(f"📅 Fecha reloj Venezuela: {fecha_hoy_vzla} | Fecha publicada: {fecha_destino}")
    print(f"🎰 Lotto Activo extraídos ({', '.join(fuentes_usadas_la)}): {len(lotto_activo)} -> {lotto_activo}")
    print(f"🐾 La Granjita extraídos ({', '.join(fuentes_usadas_lg)}): {len(la_granjita)} -> {la_granjita}")


if __name__ == "__main__":
    actualizar_resultados()
