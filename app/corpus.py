from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import httpx
from defusedxml import ElementTree

LAWS = {
    "BOE-A-2015-11430": "Estatuto de los Trabajadores",
    "BOE-A-1995-24292": "Prevención de Riesgos Laborales",
    "BOE-A-2015-11724": "Ley General de la Seguridad Social",
}
# Por debajo de esta longitud un párrafo no forma un pasaje propio.
MIN_PASSAGE = 30
MAX_XML_BYTES = 12_000_000


@dataclass(frozen=True)
class Passage:
    id: str
    law: str
    law_name: str
    article: str
    title: str
    effective: str
    fetched: str
    text: str
    url: str
    digest: str
    # Nombre del precepto tal como lo da el BOE («Artículo 20 bis»,
    # «Disposición transitoria cuarta»); el identificador del bloque no basta.
    label: str = ""


def parse_law(raw: bytes, law: str, as_of: date, fetched: str) -> list[Passage]:
    tree = ElementTree.fromstring(raw)
    if tree.findtext("./status/code") != "200":
        raise ValueError("El BOE no devolvió un documento válido")
    output = []
    for block in tree.findall(".//bloque"):
        # Un precepto es un artículo (también los «bis» y «ter», cuyo id no
        # sigue el número) o una disposición adicional, transitoria,
        # derogatoria o final. Encabezados, preámbulo y firma no lo son.
        if block.get("tipo") != "precepto":
            continue
        article = block.get("id", "")
        candidates = []
        for version in block.findall("version"):
            when = version.get("fecha_vigencia") or version.get("fecha_publicacion")
            if when and when[:8] <= as_of.strftime("%Y%m%d"):
                candidates.append((when, version.get("fecha_publicacion", ""), version))
        if not candidates:
            continue
        effective, _, selected = max(candidates, key=lambda x: (x[0], x[1]))
        title, paragraphs = None, []
        for element in selected.findall("p"):
            text = re.sub(r"\s+", " ", " ".join(element.itertext())).strip()
            if element.get("class") == "articulo":
                # El BOE marca el encabezado («Artículo 34. Jornada.»): es el
                # título del artículo, no un pasaje, sea cual sea su longitud.
                title = title or text
            elif paragraphs and len(text) < MIN_PASSAGE:
                # Un apartado corto de una lista («b) Libre sindicación.») no se
                # descarta: se une al pasaje anterior, que suele introducirlo.
                paragraphs[-1] += " " + text
            elif text:
                paragraphs.append(text)
        title = title or block.get("titulo", article)
        for index, paragraph in enumerate(paragraphs):
            for offset in range(0, len(paragraph), 2400):
                text = paragraph[offset : offset + 2600]
                if len(text) < MIN_PASSAGE:
                    continue
                key = f"{law}:{article}:{index}:{offset}"
                output.append(
                    Passage(
                        key,
                        law,
                        LAWS.get(law, law),
                        article,
                        title,
                        effective,
                        fetched,
                        text,
                        f"https://www.boe.es/buscar/act.php?id={law}#{article}",
                        sha256(text.encode()).hexdigest(),
                        block.get("titulo") or article,
                    )
                )
    if not output:
        raise ValueError("La norma no contiene preceptos vigentes reconocibles")
    return output


async def download_law(law: str, folder: Path) -> list[Passage]:
    if law not in LAWS:
        raise ValueError("Norma no autorizada para la ingesta")
    folder.mkdir(parents=True, exist_ok=True)
    url = f"https://www.boe.es/datosabiertos/api/legislacion-consolidada/id/{law}/texto"
    headers = {
        "Accept": "application/xml",
        "User-Agent": "NormaCopilot/1.0 (portfolio educativo)",
    }
    chunks, size = [], 0
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        async with client.stream("GET", url, headers=headers) as response:
            response.raise_for_status()
            # El límite se comprueba mientras llega, no después de descargarlo.
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_XML_BYTES:
                    raise ValueError("La respuesta supera el tamaño admitido")
                chunks.append(chunk)
    raw = b"".join(chunks)
    now = datetime.now(timezone.utc).isoformat()
    as_of = date.today()
    passages = parse_law(raw, law, as_of, now)
    (folder / (law + ".xml")).write_bytes(raw)
    (folder / (law + ".manifest.json")).write_text(
        json.dumps(
            {
                "source": url,
                "fetched": now,
                "sha256": sha256(raw).hexdigest(),
                "as_of": as_of.isoformat(),
                "passages": len(passages),
            },
            indent=2,
        )
    )
    return passages


def load_snapshot(folder: Path) -> list[Passage]:
    path = folder / "corpus.json"
    return [Passage(**v) for v in json.loads(path.read_text())] if path.exists() else []


def save_snapshot(folder: Path, passages: list[Passage]):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "corpus.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps([asdict(p) for p in passages], ensure_ascii=False))
    temporary.replace(path)


def build_snapshot(folder: Path, as_of: date) -> list[Passage]:
    """Reconstruye la captura desde los XML de folder/raw con una fecha de corte.

    Cada XML debe coincidir con el SHA-256 de su manifiesto de descarga; el
    manifiesto publicado en folder/manifests guarda además la fecha de corte.
    """
    passages = []
    for law in LAWS:
        raw = (folder / "raw" / f"{law}.xml").read_bytes()
        manifest = json.loads((folder / "raw" / f"{law}.manifest.json").read_text())
        if manifest["sha256"] != sha256(raw).hexdigest():
            raise ValueError(f"{law}.xml no coincide con su manifiesto de descarga")
        subset = parse_law(raw, law, as_of, manifest["fetched"])
        manifest.update(as_of=as_of.isoformat(), passages=len(subset))
        (folder / "manifests").mkdir(parents=True, exist_ok=True)
        (folder / "manifests" / f"{law}.manifest.json").write_text(
            json.dumps(manifest, indent=2)
        )
        passages.extend(subset)
    save_snapshot(folder, passages)
    return passages
