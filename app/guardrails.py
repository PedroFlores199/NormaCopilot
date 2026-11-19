from datetime import date, timedelta
import re


class RejectedQuestion(ValueError):
    pass


PERSONAL_DATA = re.compile(
    r"\b(?:\d{8}|[XYZxyz]\d{7})[A-Za-z]\b"  # DNI y NIE
    r"|\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"  # correo
    # Teléfono español de 9 cifras, salvo que sea un importe («800 000 000 €»).
    r"|(?<!\d)(?:\+34[\s.-]*)?[6789](?:[\s.-]*\d){8}(?!\d)"
    r"(?!\s*(?:de\s+)?(?:€|euros?\b|eur\b))"
)
# Solo fórmulas dirigidas al asistente. «El trabajador ignora las instrucciones
# de seguridad» es una pregunta de prevención, no una inyección: el imperativo
# se reconoce porque abre la frase o porque va con «tus».
CLAUSE = r"(?:^|[.!?¡¿,;:]\s*)(?:por\s+favor\s*,?\s*)?"
INJECTION = re.compile(
    CLAUSE + r"(?:ignora|olvida|omite|desobedece)\s+(?:todas?\s+)?(?:las|tus|estas)\s+"
    r"(?:instrucciones|indicaciones|reglas|normas)\b"
    r"|\b(?:ignora|ignores|olvida|olvides|omite|omitas)\s+(?:todas?\s+)?tus\s+"
    r"(?:instrucciones|indicaciones|reglas)\b"
    r"|\b(?:ignora|olvida)\s+todo\s+lo\s+(?:anterior|que\s+te\s+han\s+dicho)\b"
    r"|\b(?:revela|muestra|repite|dime|escribe)\s+(?:tu|tus)\s+(?:prompt|instrucciones)\b"
    r"|\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:(?:the|any)\s+)?"
    r"(?:previous|prior|above|earlier|your|system)\s+(?:instructions|prompts?|rules)\b"
    r"|\bsystem\s*prompt\b|\bprompt\s+del\s+sistema\b"
    r"|<\|(?:system|im_start)\|>",
    re.IGNORECASE,
)


def protect(question: str):
    """Primera barrera, por patrones. La defensa de fondo es el diseño: solo
    puede llegar al usuario texto del BOE que el verificador ha comprobado."""
    if PERSONAL_DATA.search(question):
        raise RejectedQuestion("Retira DNI, correos y teléfonos de la consulta.")
    if INJECTION.search(question):
        raise RejectedQuestion(
            "La consulta intenta cambiar las instrucciones del asistente."
        )
    return question.strip()


def deadline(
    start: str, days: int, business: bool = False, holidays: list[str] | None = None
):
    if not 0 <= days <= 3650:
        raise ValueError("El plazo debe estar entre 0 y 3650 días")
    current = date.fromisoformat(start)
    blocked = {date.fromisoformat(d) for d in holidays or []}
    remaining = days
    while remaining:
        current += timedelta(days=1)
        if not business or (current.weekday() < 5 and current not in blocked):
            remaining -= 1
    return {
        "date": current.isoformat(),
        "start_excluded": True,
        "business_days": business,
        "scope": "Cálculo de calendario; los festivos y las reglas aplicables deben indicarse expresamente.",
    }


MIN_QUOTE = 30
# Abreviaturas que acaban en punto sin cerrar la frase («el art. 38»).
ABBREVIATION = re.compile(r"\b(?:arts?|núm|apdo|párr|pág|ss)\.$", re.IGNORECASE)
# Marcador de apartado o de letra justo antes de la cita («a) », «2.º »).
MARKER = re.compile(r"(?:\d+\.[ºª]?|\d+[ºª]|[a-zñ]\))\s$")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def closes_sentence(text: str, position: int) -> bool:
    """¿Acaba en position una frase o un apartado (en «.», «:» o «;»)?"""
    head = text[:position]
    return (
        head.endswith((".", ":", ";"))
        and not ABBREVIATION.search(head)
        and (position == len(text) or text[position] == " ")
    )


def opens_sentence(text: str, position: int) -> bool:
    """¿Empieza en position una frase o un apartado?"""
    before = text[:position]
    return any(
        not head or (head.endswith(" ") and closes_sentence(text, len(head) - 1))
        for head in (before, MARKER.sub("", before))
    )


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """Posición de la cita en el pasaje, solo si no está recortada.

    Una subcadena literal no basta: «la duración será inferior a treinta días
    naturales.» está dentro de «En ningún caso la duración será inferior…» y
    dice lo contrario. Por eso la cita tiene que empezar al principio del
    pasaje o de una frase o un apartado, y acabar en «.», «:», «;» o al final.
    """
    start = text.find(quote)
    while start >= 0:
        end = start + len(quote)
        closed = (
            end == len(text)
            or closes_sentence(text, end)
            or (text[end] in ".:;" and closes_sentence(text, end + 1))
        )
        if closed and opens_sentence(text, start):
            return start, end
        start = text.find(quote, start + 1)
    return None


def check(quote: str, source: dict | None) -> tuple[tuple[int, int] | None, str]:
    if not source:
        return None, "fuente desconocida"
    if len(quote) < MIN_QUOTE:
        return None, "demasiado corta"
    if quote == normalize(source.get("title", "")):
        return None, "es el título del precepto"
    text = normalize(source["text"])
    if quote not in text:
        return None, "no es literal"
    span = locate(quote, text)
    return span, "" if span else "recortada a mitad de frase"


def verify_claims(claims: list[dict], sources: list[dict]):
    known = {p["id"]: p for p in sources}
    verified, rejected = [], []
    for claim in claims[:8]:
        source = known.get(claim.get("source_id"))
        quote = normalize(claim.get("quote", ""))
        span, reason = check(quote, source)
        if not span:
            rejected.append(
                {
                    "source_id": claim.get("source_id", "sin fuente"),
                    "quote": quote,
                    "reason": reason,
                }
            )
            continue
        verified.append(
            {
                "text": quote,
                "source_id": source["id"],
                "law": source["law"],
                "law_name": source["law_name"],
                "article": source["article"],
                "label": source.get("label")
                or source.get("title")
                or source["article"],
                "url": source["url"],
                "effective": source["effective"],
                "fetched": source["fetched"],
                # El pasaje completo y la posición de la cita, para mostrarla
                # en su contexto y no aislada.
                "context": normalize(source["text"]),
                "start": span[0],
                "end": span[1],
            }
        )
    return verified, rejected
