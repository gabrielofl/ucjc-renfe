"""Download the public PDFs listed in the local source manifest."""

import json, re, subprocess
from pathlib import Path

ROOT = Path(__file__).parent
DEST = ROOT / "knowledge"
for doc in json.loads((DEST / "sources.json").read_text()):
    if doc["format"] != "PDF":
        continue
    slug = re.sub(r"[^a-z0-9]+", "_", doc["title"].casefold()).strip("_")
    target = DEST / (slug + ".pdf")
    try:
        data = subprocess.run(
            [
                "curl",
                "--fail",
                "--silent",
                "--show-error",
                "--location",
                "--max-time",
                "120",
                doc["url"],
            ],
            check=True,
            capture_output=True,
        ).stdout
        if not data.startswith(b"%PDF"):
            raise ValueError("No es un PDF válido")
        target.write_bytes(data)
        print(f"Descargado: {target.name} ({len(data)} bytes)")
    except Exception as error:
        print(f"No descargado {doc['title']}: {error}")
