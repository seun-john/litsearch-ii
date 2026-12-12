"""Split author names into family and given parts.

Sources give names in several shapes, and the old rule ("the last word is the surname")
reversed most of them:

- "Ada Lovelace"                     given then family (OpenAlex, Crossref)
- "Turing, Alan" / "OLAYIWOLA, Ade"  family, given
- "Fatiregun AA" / "Adewole IF"      PubMed and Vancouver: family then initials
- "AO Olajide" / "I. F. Adewole"     initials then family
- "Jean-Pierre van der Berg"         surname particles
- "John Smith Jr."                   generational suffix
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

PARTICLES = {"van", "von", "der", "den", "de", "del", "della", "da", "das", "dos", "du", "di"}
PARTICLES |= {"la", "le", "bin", "ibn", "al", "el"}
SUFFIX = re.compile(r"[,\s]+(jr\.?|sr\.?|ii|iii|iv)$", re.I)


def _is_initials(token: str) -> bool:
    """'AA', 'IF', 'A' and 'A.' are initials; 'Ada' and 'IBRAHIM' are names."""
    bare = token.replace(".", "")
    return 1 <= len(bare) <= 3 and bare.isalpha() and bare.isupper()


def _initials(given: str) -> str:
    out = []
    for token in given.split():
        bare = token.replace(".", "")
        if not bare:
            continue
        if "-" in bare:
            out.append("-".join(part[0].upper() + "." for part in bare.split("-") if part))
        elif _is_initials(token) and len(bare) > 1:
            out.append(" ".join(ch + "." for ch in bare))
        else:
            out.append(bare[0].upper() + ".")
    return " ".join(out)


def _title_case(word: str) -> str:
    return re.sub(r"[^\W\d_]+", lambda m: m.group()[0].upper() + m.group()[1:].lower(), word)


@dataclass(frozen=True)
class Name:
    family: str
    given: str = ""
    suffix: str = ""

    @property
    def initials(self) -> str:
        return _initials(self.given)


def split_name(raw: str) -> Name:
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    suffix = ""
    match = SUFFIX.search(text)
    if match and len(text) > len(match.group()):
        word = match.group(1).lower()
        suffix = (
            "Jr." if word.startswith("jr") else "Sr." if word.startswith("sr") else word.upper()
        )
        text = text[: match.start()].strip()
    if not text:
        return Name("", "", suffix)
    if "," in text:
        family, given = (part.strip() for part in text.split(",", 1))
    else:
        tokens = text.split(" ")
        if len(tokens) == 1:
            family, given = tokens[0], ""
        elif _is_initials(tokens[-1]) and not _is_initials(tokens[0]):
            family, given = " ".join(tokens[:-1]), tokens[-1]
        else:
            cut = len(tokens) - 1
            for i in range(1, len(tokens) - 1):
                if tokens[i].lower() in PARTICLES:
                    cut = i
                    break
            family, given = " ".join(tokens[cut:]), " ".join(tokens[:cut])
    # A surname written in capitals ("OLAYIWOLA") is a database habit, not the spelling.
    if len(family) > 3 and family.isupper():
        family = _title_case(family)
    if given and all(_is_initials(t) for t in given.split()):
        given = _initials(given)
    return Name(family, given, suffix)


def ascii_fold(text: str) -> str:
    """'Ọlọ́rùn' -> 'Olorun', for citation keys that must stay ASCII."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
