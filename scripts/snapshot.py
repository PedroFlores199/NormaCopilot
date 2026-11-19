"""Regenera la captura incluida (data/corpus.json y data/manifests).

Parte de los XML del BOE guardados en data/raw y elige en cada precepto la
versión vigente en la fecha de corte, de modo que la captura se reconstruye
con el mismo texto legal aunque el BOE publique cambios después.

    PYTHONPATH=. python scripts/snapshot.py --download --as-of 2026-11-15
"""

import argparse
import asyncio
from collections import Counter
from datetime import date
from pathlib import Path
from app.corpus import LAWS, build_snapshot, download_law


async def run():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--download", action="store_true", help="descargar del BOE")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.download:
        for law in LAWS:
            await download_law(law, args.data / "raw")
    passages = build_snapshot(args.data, args.as_of)
    for law, count in Counter(p.law for p in passages).items():
        print(f"{law}: {count} pasajes")
    print("Total:", len(passages))


if __name__ == "__main__":
    asyncio.run(run())
