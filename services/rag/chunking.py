"""Turn manuals into retrievable chunks with citation metadata.

* Markdown: one chunk per `##` section (our criteria use one `CR-XXX-NN` per section).
* PDF (e.g. RCF): text is cleaned of page boilerplate and split by numbered section headings
  ("2.1.2.11. Paso a Nivel protegido."), so a citation says *which article* and *which page*.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

MAX_CHARS = 1400
OVERLAP = 150
CRITERION = re.compile(r"\bCR-[A-Z]{3}-\d{2}\b")
SECTION = re.compile(r"(?m)^((?:\d[A-Z]{2})?\d{1,2}(?:\.(?:[A-Z]{2})?\d{1,3}){1,6}\.?\s+[A-ZÁÉÍÓÚÑ¿][^\n]{2,140})$")
# Spanish legal texts (BOE): "Artículo 12. Título.", "ANEXO III. ...", "Disposición adicional primera. ..."
ARTICLE = re.compile(r"(?m)^((?:Artículo \d+(?: (?:bis|ter))?\.|ANEXO [IVXLC]+\.?|Disposición (?:adicional|transitoria|"
                     r"derogatoria|final) [a-záéíóú]+\.)[^\n]{0,140})$")
TOC_LINE = re.compile(r"(?m)^.*\.{4,}\s*\d+\s*$\n?")  # table-of-contents lines with dotted leaders
BOILERPLATE = re.compile(r"BOLETÍN OFICIAL DEL ESTADO\s*\nLEGISLACIÓN CONSOLIDADA\s*\nPágina \d+\s*\n?")


def _split(text: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    parts, cur = [], ""
    for para in re.split(r"\n(?=\d+\.\s|[a-z]\)\s)|\n\s*\n", text):
        if cur and len(cur) + len(para) > MAX_CHARS:
            parts.append(cur.strip())
            cur = cur[-OVERLAP:]
        cur += para + "\n"
    if cur.strip():
        parts.append(cur.strip())
    return [p[i:i + MAX_CHARS] for p in parts for i in range(0, len(p), MAX_CHARS - OVERLAP)]


def chunk_markdown(text: str, source: str) -> list[dict]:
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), source)
    out = []
    for section in re.split(r"(?m)^(?=## )", text):
        section = section.strip()
        if not section:
            continue
        heading = section.splitlines()[0].lstrip("# ").strip()
        for piece in _split(section):
            crit = CRITERION.findall(heading) or CRITERION.findall(piece)
            out.append({"text": f"{title} › {heading}\n{piece}", "source": source, "title": title,
                        "section": heading, "page": 0, "criterion": crit[0] if crit else ""})
    return out


def chunk_pdf(path: Path, skip_pages: int = 0) -> list[dict]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    title = path.stem.replace("_", " ")
    # Concatenate pages but remember where each page starts, to cite page numbers.
    text, starts = "", []
    for n, page in enumerate(reader.pages, start=1):
        if n <= skip_pages:
            continue
        starts.append((len(text), n))
        text += BOILERPLATE.sub("", page.extract_text() or "") + "\n"

    def page_at(offset: int) -> int:
        page = starts[0][1] if starts else 1
        for start, n in starts:
            if start > offset:
                break
            page = n
        return page

    # Pick the heading style the document actually uses (RCF numbering vs. BOE articles).
    numbered = [(m.start(), m.group(1).strip()) for m in SECTION.finditer(text)]
    deep = sum(1 for _s, h in numbered if h.split()[0].count(".") >= 3)  # RCF style: 1.1.1.1.
    articles = [(m.start(), m.group(1).strip()) for m in ARTICLE.finditer(text)]
    if len(articles) > deep:  # BOE law: its "1.1" paragraphs are not headings
        text = TOC_LINE.sub(lambda m: " " * len(m.group(0)), text)  # blank, not delete: keeps page offsets
        heads = [(m.start(), m.group(1).strip()) for m in ARTICLE.finditer(text)]
    else:
        heads = numbered
    if not heads:  # short note without headings: one section per page keeps page citations exact
        heads = [(start, title) for start, _n in starts]
    out = []
    for i, (start, heading) in enumerate(heads):
        body = text[start:heads[i + 1][0] if i + 1 < len(heads) else len(text)].strip()
        if len(body) < 60:  # bare headings (e.g. a Título followed directly by its first article)
            continue
        for piece in _split(body):
            out.append({"text": piece if piece.startswith(heading[:20]) else f"{heading}\n{piece}",
                        "source": path.name, "title": title, "section": heading[:120],
                        "page": page_at(start), "criterion": ""})
    return out


def chunk_file(path: Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        # The RCF's first pages are its table of contents: indexing them only adds noise.
        chunks = chunk_pdf(path, skip_pages=7 if path.name.startswith("rcf") else 0)
    elif suffix in (".md", ".txt"):
        chunks = chunk_markdown(path.read_text(encoding="utf-8", errors="ignore"), path.name)
    else:
        return []
    for i, c in enumerate(chunks):
        c["chunk"] = i
        c["id"] = hashlib.sha1(f"{c['source']}|{c['text']}".encode()).hexdigest()
    return chunks
