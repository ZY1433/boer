"""Match printed quantities to the specific evidence cited by their SVG element."""
import re
import unicodedata
from decimal import Decimal

# Units are case-sensitive: mM and mm convey different physical quantities.
UNITS = """% ‰ °C °F K nm pm µm mm cm dm m km Å ns µs ms s sec min h hr d Hz kHz MHz GHz
    mol mmol µmol nmol M mM µM nM pM g kg mg µg ng pg L l dL mL ml µL µl nL Pa kPa MPa GPa
    bar atm Torr N mN W mW kW J kJ eV keV MeV V mV A mA µA T mT Ω dB Da kDa rpm
    bp kb kbp Mb kDa m² cm² mm² m³ cm³ mm³ 天 小时 分钟 秒 纳米 微米 毫米 厘米 毫升 微升 克 毫克""".split()
ATOM = "(?:" + "|".join(re.escape(s) for s in sorted(set(UNITS), key=len, reverse=True)) + ")"
UNIT = rf"{ATOM}(?:\^?[+-]?\d+)?(?:\s*[/·]\s*{ATOM}(?:\^?[+-]?\d+)?)*"
NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
TOKEN = re.compile(rf"(?<![A-Za-z0-9_.])(?<![A-Za-z]-)({NUMBER})(?:\s*({UNIT})(?![A-Za-z]))?")
SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")


def normalize(text):
    text = re.sub(r"(?<=\d)\s*[×·x]\s*10\s*([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)",
                  lambda m: "e" + m[1].translate(SUPER), text)
    text = unicodedata.normalize("NFKC", text).replace("μ", "µ").replace("−", "-")
    return re.sub(r"(?<=\d)\s*[×x·]\s*10\s*\^\s*([+-]?\d+)", r"e\1", text)


def quantities(text):
    for match in TOKEN.finditer(normalize(text)):
        unit = re.sub(r"\s+", "", match[2] or "").replace("^", "")
        yield Decimal(match[1]), unit, match[0].strip()


def evidence_fragments(entry):
    if "row" not in entry:
        if "excerpt" in entry:
            yield entry.get("quote") or entry["excerpt"]
        return
    row = entry["row"]
    for col, value in row.items():
        if not isinstance(value, str):
            continue
        yield value
        # Match a numeric cell to the unit declared by its own column header.
        head = re.search(r"(?:[\[(]([^)\]]+)[)\]]|_([^_]+))$", col)
        if head:
            yield value + " " + (head[1] or head[2])
        elif col.casefold() in {"value", "measurement", "数值"}:
            yield value + " " + (row.get("unit") or row.get("单位") or "")


def audit_label(target, text, refs, sources, records):
    claims = list(quantities(text))
    if not claims:
        return
    available = {}
    visual = []
    for ref in refs:
        entry = sources[ref]
        if "row" not in entry and "excerpt" not in entry:
            visual.append(ref)
        for fragment in evidence_fragments(entry):
            for number, unit, _ in quantities(fragment):
                available.setdefault((number, unit), set()).add(ref)
    for number, unit, literal in claims:
        matches = available.get((number, unit), set())
        # A unitless printed number can be an identifier/count; do not use it
        # to strip a material's unit without review.
        if matches:
            records.append(dict(target=target, quantity=literal, status="matched", refs=sorted(matches)))
        elif visual or not refs:
            records.append(dict(target=target, quantity=literal, status="review", refs=visual,
                                reason="no machine-readable supporting passage"))
        else:
            raise ValueError(f"{target}: {literal!r} unsupported by cited evidence {refs}")
