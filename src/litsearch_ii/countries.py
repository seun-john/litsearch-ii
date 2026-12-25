"""Country names for the `country` filter on sources that have no affiliation data.

OpenAlex filters by author affiliation. Europe PMC, PubMed, Crossref and arXiv cannot, so a
record from them is kept only when its title, abstract or journal names the country. The
table covers the African Union members, where this filter is used most.
"""

from __future__ import annotations

import re

from .models import Paper

NAMES: dict[str, tuple[str, ...]] = {
    "DZ": ("Algeria", "Algerian"),
    "AO": ("Angola", "Angolan"),
    "BJ": ("Benin", "Beninese"),
    "BW": ("Botswana", "Batswana", "Motswana"),
    "BF": ("Burkina Faso", "Burkinabe"),
    "BI": ("Burundi", "Burundian"),
    "CV": ("Cabo Verde", "Cape Verde", "Cape Verdean"),
    "CM": ("Cameroon", "Cameroonian"),
    "CF": ("Central African Republic",),
    "TD": ("Chad", "Chadian"),
    "KM": ("Comoros", "Comorian"),
    "CG": ("Republic of the Congo", "Congo-Brazzaville", "Congolese"),
    "CD": ("Democratic Republic of the Congo", "DR Congo", "DRC", "Congolese"),
    "CI": ("Côte d'Ivoire", "Cote d'Ivoire", "Ivory Coast", "Ivorian"),
    "DJ": ("Djibouti", "Djiboutian"),
    "EG": ("Egypt", "Egyptian"),
    "GQ": ("Equatorial Guinea",),
    "ER": ("Eritrea", "Eritrean"),
    "SZ": ("Eswatini", "Swaziland", "Swazi"),
    "ET": ("Ethiopia", "Ethiopian"),
    "GA": ("Gabon", "Gabonese"),
    "GM": ("Gambia", "Gambian"),
    "GH": ("Ghana", "Ghanaian"),
    "GN": ("Republic of Guinea", "Guinea-Conakry", "Guinean"),
    "GW": ("Guinea-Bissau", "Bissau-Guinean"),
    "KE": ("Kenya", "Kenyan"),
    "LS": ("Lesotho", "Basotho"),
    "LR": ("Liberia", "Liberian"),
    "LY": ("Libya", "Libyan"),
    "MG": ("Madagascar", "Malagasy"),
    "MW": ("Malawi", "Malawian"),
    "ML": ("Mali", "Malian"),
    "MR": ("Mauritania", "Mauritanian"),
    "MU": ("Mauritius", "Mauritian"),
    "MA": ("Morocco", "Moroccan"),
    "MZ": ("Mozambique", "Mozambican"),
    "NA": ("Namibia", "Namibian"),
    "NE": ("Niger Republic", "Republic of Niger", "Nigerien"),
    "NG": ("Nigeria", "Nigerian", "Lagos", "Ibadan", "Abuja", "Kano", "Enugu", "Yoruba", "Igbo"),
    "RW": ("Rwanda", "Rwandan"),
    "ST": ("Sao Tome", "São Tomé"),
    "SN": ("Senegal", "Senegalese"),
    "SC": ("Seychelles", "Seychellois"),
    "SL": ("Sierra Leone", "Sierra Leonean"),
    "SO": ("Somalia", "Somali"),
    "ZA": ("South Africa", "South African"),
    "SS": ("South Sudan", "South Sudanese"),
    "SD": ("Republic of the Sudan", "Sudanese"),
    "TZ": ("Tanzania", "Tanzanian", "Zanzibar"),
    "TG": ("Togo", "Togolese"),
    "TN": ("Tunisia", "Tunisian"),
    "UG": ("Uganda", "Ugandan"),
    "EH": ("Western Sahara", "Sahrawi"),
    "ZM": ("Zambia", "Zambian"),
    "ZW": ("Zimbabwe", "Zimbabwean"),
}


def _pattern(code: str) -> re.Pattern[str] | None:
    names = NAMES.get(code.upper())
    if not names:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(n) for n in names) + r")\b", re.I)


def is_known(code: str) -> bool:
    return code.upper() in NAMES


def mentions(paper: Paper, code: str) -> bool:
    """True when the title, abstract or journal names the country (or a main city or people)."""
    pattern = _pattern(code)
    if pattern is None:
        return False
    text = " ".join(x for x in (paper.title, paper.abstract or "", paper.venue or "") if x)
    return bool(pattern.search(text))
