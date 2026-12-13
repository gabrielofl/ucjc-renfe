"""Chunking of the knowledge base: every criterion is retrievable by its id."""
from pathlib import Path

from services.common import config
from services.rag.chunking import chunk_file, chunk_markdown

MANUALS = Path(config.SEED_DIR) / "manuals"


def test_markdown_sections_keep_title_and_criterion():
    chunks = chunk_markdown("# Guía\nIntro.\n\n## CR-RET-01: Retraso\nTexto.\n\n## Notas\nSin criterio.", "g.md")
    assert [(c["section"], c["criterion"]) for c in chunks] == [
        ("Guía", ""), ("CR-RET-01: Retraso", "CR-RET-01"), ("Notas", "")]  # the intro before the first ## is kept
    assert chunks[1]["text"].startswith("Guía › CR-RET-01")


def test_every_criterion_in_the_guides_is_indexed():
    chunks = [c for p in sorted(MANUALS.glob("*.md")) for c in chunk_file(p)]
    criteria = {c["criterion"] for c in chunks if c["criterion"]}
    assert {"CR-RET-01", "CR-RET-02", "CR-RET-03", "CR-INC-01", "CR-PRX-01", "CR-DAT-01"} <= criteria
    assert len({c["id"] for c in chunks}) == len(chunks)  # ids are unique: re-indexing does not duplicate
