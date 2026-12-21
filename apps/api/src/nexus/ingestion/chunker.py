import re


def chunk_text(text: str, size: int = 800, overlap: int = 120) -> list[str]:
    """Split text into ~`size`-character chunks on paragraph, then sentence, boundaries.

    Consecutive chunks share up to `overlap` trailing characters so a fact that straddles
    a boundary is still retrievable from one chunk.
    """
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    units: list[str] = []
    for para in (p.strip() for p in text.split("\n\n")):
        if not para:
            continue
        if len(para) <= size:
            units.append(para)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", para)
        for sent in sentences:
            while len(sent) > size:  # a single huge "sentence": hard split
                units.append(sent[:size])
                sent = sent[size - overlap :]
            if sent:
                units.append(sent)

    chunks: list[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}\n\n{unit}" if current else unit
        if len(candidate) <= size:
            current = candidate
            continue
        if current:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            # start the tail at a word boundary
            tail = tail[tail.find(" ") + 1 :] if " " in tail else tail
            current = f"{tail} {unit}".strip() if len(tail) + len(unit) < size else unit
        else:
            current = unit
    if current:
        chunks.append(current)
    return chunks
