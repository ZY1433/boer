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
FACTOR = rf"{ATOM}(?:\^?[+-]?\d+)?"
UNIT = rf"{FACTOR}(?:(?:\s*[/·]\s*|\s+per\s+|\s+){FACTOR})*"
NUMBER = r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
TOKEN = re.compile(rf"(?<![A-Za-z0-9_.])(?<![A-Za-z]-)({NUMBER})(?:\s*({UNIT})(?![A-Za-z]))?")
SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
SCALES = {unit: (dimension, Decimal(factor))
          for dimension, pairs in {
              "length": {"m":"1","cm":"1e-2","mm":"1e-3","µm":"1e-6","nm":"1e-9","pm":"1e-12"},
              "time": {"s":"1","ms":"1e-3","µs":"1e-6","ns":"1e-9","min":"60","h":"3600"},
              "mass": {"g":"1","kg":"1e3","mg":"1e-3","µg":"1e-6","ng":"1e-9","pg":"1e-12"},
              "volume": {"L":"1","mL":"1e-3","µL":"1e-6","nL":"1e-9"},
              "molarity": {"M":"1","mM":"1e-3","µM":"1e-6","nM":"1e-9","pM":"1e-12"}
          }.items() for unit, factor in pairs.items()}


def normalize(text):
    text = re.sub(r"(?<=\d)\s*[×·x]\s*10\s*([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)",
                  lambda m: "e" + m[1].translate(SUPER), text)
    text = unicodedata.normalize("NFKC", text).replace("μ", "µ").replace("−", "-")
    return re.sub(r"(?<=\d)\s*[×x·]\s*10\s*\^\s*([+-]?\d+)", r"e\1", text)


def quantities(text):
    for match in TOKEN.finditer(normalize(text)):
        unit = re.sub(r"\s*([/·])\s*", r"\1", match[2] or "")
        unit = re.sub(r"\s+per\s+", "/", unit)
        unit = re.sub(r"\s+", "·", unit).replace("^", "")
        yield Decimal(match[1].replace(",", "")), unit, match[0].strip()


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
        elif col in {"low","high"} and all(row.get(k) for k in ("low","high","value","interval","unit")):
            # Use the same interval schema as the chart reader, and respect
            # a separately specified end-point unit instead of assuming one.
            yield value+" "+(row.get(col+"_unit",row["unit"]) or "")


def equivalent_value(number, unit, available):
    if unit in SCALES:
        dimension, factor = SCALES[unit]
        for (value, other_unit), refs in available.items():
            other_dim, other_factor = SCALES.get(other_unit, (None, None))
            if other_dim == dimension and value * other_factor == number * factor:
                return {"cited": f"{value} {other_unit}", "refs": sorted(refs)}
    return None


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
        if not matches:
            equivalent = equivalent_value(number, unit, available)
            if equivalent:
                records.append(dict(target=target, quantity=literal, status="equivalent", **equivalent))
                continue
        # A unitless printed number can be an identifier/count; do not use it
        # to strip a material's unit without review.
        if matches:
            records.append(dict(target=target, quantity=literal, status="matched", refs=sorted(matches)))
        elif visual or not refs:
            records.append(dict(target=target, quantity=literal, status="review", refs=visual,
                                reason="no machine-readable supporting passage"))
        else:
            raise ValueError(f"{target}: {literal!r} unsupported by cited evidence {refs}")
