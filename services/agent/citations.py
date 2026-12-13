"""Citation labels: how a retrieved fragment is cited, e.g. [CR-RET-01] or [RCF 2.1.5.4, p. 112].

The same label is shown to the model next to each fragment (prompts.py), checked in its answer (guardrails.py)
and listed under «Fuentes citadas» in the UI.
"""

from __future__ import annotations

import re

CRITERION = re.compile(r"\bCR-[A-Z]{3}-\d{2}\b", re.I)  # surveillance criteria ids: CR-RET-01, CR-INC-01…

# Short names for the bundled documents, matched by file-name prefix.
SOURCE_LABELS = {"rcf": "RCF", "rd_929_2020": "RD 929/2020", "ley_38_2015": "Ley 38/2015", "aesf_rec4": "AESF Rec. 4/2019"}


def _source_label(source: str) -> str:
    return next((v for k, v in SOURCE_LABELS.items() if source.startswith(k)), source.rsplit(".", 1)[0])


def _section_ref(section: str) -> str:
    """'Artículo 22.  Título' -> 'art. 22'; 'ANEXO VII' -> 'anexo VII'; '2.1.5.4. Título' -> '2.1.5.4'."""
    m = re.match(r"Artículo (\d+(?: bis| ter)?)|ANEXO ([IVXLC]+)|(\S+)", section)
    if m.group(1):
        return f"art. {m.group(1)}"
    if m.group(2):
        return f"anexo {m.group(2)}"
    return m.group(3).rstrip(".") if re.match(r"\d", m.group(3)) else ""


def label(h: dict) -> str:
    if h.get("criterion"):
        return h["criterion"]
    if not h.get("page"):  # local markdown guide without criterion id
        return h["section"][:40]
    ref = _section_ref(h["section"])
    return f"{_source_label(h['source'])}{' ' + ref if ref else ''}, p. {h['page']}"


def collect(results) -> list[dict]:
    seen, out = set(), []
    for name, _, res in results:
        for h in res.get("results", []) if name == "search_manuals" else []:
            key = (h["source"], h["section"])
            if key not in seen:
                seen.add(key)
                out.append({**{k: h.get(k) for k in ("source", "section", "page", "criterion", "score")},
                            "label": label(h)})
    return out


def norm(text: str) -> str:
    """Compare labels ignoring spaces, dots, commas and case."""
    return re.sub(r"[\s.,]", "", text).lower()
