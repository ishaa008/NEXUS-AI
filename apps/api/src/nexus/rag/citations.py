"""Keep answers honest about their sources: only citation numbers that exist get through."""

import re
from collections.abc import Iterable, Iterator

# A complete marker: [3] or [1, 4]. A possible start of one: "[", "[1", "[1, ".
_MARKER = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")
_PARTIAL = re.compile(r"\[[\d,\s]{0,24}")


class CitationFilter:
    """Streaming filter that drops citation numbers that match no source.

    Text arrives in arbitrary pieces, so a marker can be split ("... [1" then "2] ..."). The
    filter holds back anything that could still become a marker and releases it once it is
    known to be one (validated) or not (passed through as plain text).
    """

    def __init__(self, source_count: int):
        self.source_count = source_count
        self.cited: set[int] = set()
        self.removed: list[int] = []
        self._held = ""

    def _check(self, marker: re.Match) -> str:
        valid = []
        for n in (int(x) for x in marker.group(1).split(",")):
            if 1 <= n <= self.source_count:
                valid.append(n)
                self.cited.add(n)
            else:
                self.removed.append(n)
        return f"[{', '.join(map(str, valid))}]" if valid else ""

    def feed(self, text: str) -> str:
        buf, out = self._held + text, []
        self._held = ""
        while buf:
            start = buf.find("[")
            if start < 0:
                out.append(buf)
                break
            out.append(buf[:start])
            rest = buf[start:]
            if m := _MARKER.match(rest):
                out.append(self._check(m))
                buf = rest[m.end() :]
            elif _PARTIAL.fullmatch(rest):
                self._held = rest  # may still become a marker: wait for more text
                break
            else:
                out.append("[")  # a bracket that is not a citation
                buf = rest[1:]
        return "".join(out)

    def flush(self) -> str:
        held, self._held = self._held, ""
        return held


def filter_citations(chunks: Iterable[str], f: CitationFilter) -> Iterator[str]:
    for chunk in chunks:
        if out := f.feed(chunk):
            yield out
    if tail := f.flush():
        yield tail
