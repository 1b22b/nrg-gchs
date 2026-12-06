"""Sort and display personal names as 'Surname, Given' for the people filter.

Used by scripts/build.py. Optional overrides:
  - In a catalog people field: {sort_name: Surname, Given}
  - Or catalog/people-sort.json mapping the exact name (no role) to that form.
"""
from __future__ import annotations

import re

TITLES = {
    "capt", "capt.", "captain",
    "col", "col.", "colonel",
    "dr", "dr.", "doctor",
    "gen", "gen.", "general",
    "rev", "rev.", "reverend",
    "lt", "lt.", "lieut", "lieut.", "lieutenant",
    "maj", "maj.", "major",
    "sgt", "sgt.", "sergeant",
    "pvt", "pvt.", "private",
    "cpl", "cpl.", "corporal",
    "ens", "ens.", "ensign",
    "adm", "adm.", "admiral",
    "cmdr", "cmdr.", "commander",
    "gov", "gov.", "governor",
    "hon", "hon.", "honorable",
    "prof", "prof.", "professor",
    "judge", "justice",
    "mr", "mr.", "mrs", "mrs.", "ms", "ms.", "miss",
    "sir", "dame", "lady", "lord",
    "fr", "fr.", "father",
    "bro", "bro.", "brother",
    "sis", "sis.", "sister",
    "adj", "adj.", "adjutant",
}

# Trailing generational / honorific suffixes (not "Sr." used as Sister at the front).
SUFFIXES = {
    "jr", "jr.", "junior",
    "sr", "sr.", "senior",
    "ii", "iii", "iv", "v", "vi",
    "2nd", "3rd", "4th", "5th",
    "esq", "esq.", "esquire",
}

# Particles kept as part of the surname (van Buren, de la Tour).
PARTICLES = {
    "de", "da", "del", "della", "dei", "degli", "des", "di", "du",
    "la", "le", "lo",
    "van", "von", "der", "den", "den", "ten", "ter", "te", "tot",
    "zum", "zur", "bin", "ibn", "al", "ap", "ferch",
    "st", "st.", "ste", "ste.", "saint",
}

SORT_TAG_RE = re.compile(r"\{sort_name:\s*(.+?)\}", re.I)


def extract_sort_override(raw: str) -> tuple[str, str | None]:
    """Pull {sort_name: ...} out of a people-field entry. Returns (rest, override or None)."""
    if not raw:
        return "", None
    m = SORT_TAG_RE.search(raw)
    if not m:
        return raw.strip(), None
    override = m.group(1).strip().strip("\"'")
    rest = (raw[: m.start()] + raw[m.end() :]).strip()
    rest = re.sub(r"\s{2,}", " ", rest).strip()
    return rest, override or None


def _is_title(tok: str) -> bool:
    return tok.lower() in TITLES


def _is_suffix(tok: str) -> bool:
    return tok.lower() in SUFFIXES


def _is_particle(tok: str) -> bool:
    return tok.lower() in PARTICLES


def _mac_sort_key(surname: str) -> str:
    """Treat Mc- / Mac- the same for sorting (McDonald with MacDonald)."""
    s = surname
    m = re.match(r"^(mac|mc)[\s']?(.*)$", s, flags=re.I)
    if m and m.group(2):
        return "mac" + re.sub(r"[^a-z0-9]+", "", m.group(2).lower())
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _norm_sort(*parts: str) -> str:
    bits = []
    for i, p in enumerate(parts):
        if not p:
            continue
        if i == 0:
            bits.append(_mac_sort_key(p))
        else:
            bits.append(re.sub(r"[^a-z0-9]+", "", p.lower()))
    return ",".join(bits)


def format_person_name(name: str, override: str | None = None) -> dict:
    """Return {value, label, sort} for a personal name (no role).

    value is the original catalog name, used as the filter value.
    label is 'Surname, Given' (or the override, or the single name).
    sort is a lowercase key for ordering the drop-down.
    """
    value = (name or "").strip()
    if override:
        label = override.strip()
        # Sort by the override as written (surname first already).
        return {"value": value, "label": label, "sort": _norm_sort(*[p.strip() for p in label.split(",", 1)])}

    if not value:
        return {"value": "", "label": "", "sort": ""}

    # Keep trailing uncertainty marks (?, [?], (?)) out of the surname.
    uncertain = ""
    core = value
    m = re.search(r"((?:\s*(?:\[\?\]|\(\?\)|\?))+)$", core)
    if m:
        uncertain = m.group(1)
        core = core[: m.start()].rstrip()
    # A question mark glued to the last word (Pierce?)
    m2 = re.search(r"\?+$", core)
    if m2:
        uncertain = core[m2.start():] + uncertain
        core = core[: m2.start()].rstrip()
    if not core:
        return {"value": value, "label": value, "sort": _norm_sort(value)}

    tokens = core.replace(",", " ").split()
    tokens = [t for t in tokens if t]

    def _done(label: str, *sort_parts: str) -> dict:
        if uncertain:
            label = label + uncertain
        return {"value": value, "label": label, "sort": _norm_sort(*sort_parts) or _norm_sort(core)}

    if not tokens:
        return {"value": value, "label": value, "sort": _norm_sort(value)}

    # Phrases like "Sheriff of Giles County" are not Given + Surname.
    if any(t.lower() == "of" for t in tokens):
        return _done(core, core)

    titles: list[str] = []
    while tokens and _is_title(tokens[0]):
        titles.append(tokens.pop(0))

    suffixes: list[str] = []
    # "et al." is a trailing phrase, not a surname.
    if (
        len(tokens) >= 2
        and tokens[-1].lower().rstrip(".") == "al"
        and tokens[-2].lower() == "et"
    ):
        suffixes = [tokens[-2], tokens[-1]] + suffixes
        tokens = tokens[:-2]
    while tokens and _is_suffix(tokens[-1]):
        suffixes.insert(0, tokens.pop())

    if not tokens:
        # Title or suffix only, e.g. a bare "Capt."
        return _done(core, core)

    if len(tokens) == 1:
        surname = tokens[0]
        given_parts = titles[:]  # "Gen. Echols" -> "Echols, Gen."
        if given_parts:
            label = surname + ", " + " ".join(given_parts)
            if suffixes:
                label += " " + " ".join(suffixes)
        else:
            label = surname + ((" " + " ".join(suffixes)) if suffixes else "")
        return _done(label, surname, " ".join(given_parts), " ".join(suffixes))

    # Surname is the last token, plus any preceding particles (van der Berg).
    surname_tokens = [tokens.pop()]
    while tokens and _is_particle(tokens[-1]):
        surname_tokens.insert(0, tokens.pop())
    # A title leftover in the middle is unusual; treat remaining as given names.
    given_tokens = titles + tokens
    surname = " ".join(surname_tokens)
    given = " ".join(given_tokens)
    label = surname
    if given:
        label += ", " + given
    if suffixes:
        label += " " + " ".join(suffixes)
    return _done(label, surname, given, " ".join(suffixes))


def unique_people_options(names: list[str], overrides: dict | None = None) -> list[dict]:
    """Deduplicate by original name, apply overrides, sort by surname key."""
    overrides = overrides or {}
    seen = set()
    opts = []
    for n in names:
        n = (n or "").strip()
        if not n or n in seen:
            continue
        seen.add(n)
        ov = overrides.get(n) or overrides.get(n.lower())
        opts.append(format_person_name(n, ov))
    opts.sort(key=lambda o: (o["sort"], o["label"].lower(), o["value"].lower()))
    return opts
