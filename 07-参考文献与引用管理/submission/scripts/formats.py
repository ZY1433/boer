"""Loss-aware reference import/export. Python 3.10+, standard library only."""
import copy
import json
import re
from pathlib import Path


class InputError(ValueError):
    pass


TEX_ESCAPES = {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
               **{char: "\\" + char for char in "%&_{}#$"}}
TEX_DECODE = {encoded: plain for plain, encoded in TEX_ESCAPES.items()}
TEX_TOKEN = re.compile("|".join(re.escape(token) for token in sorted(TEX_DECODE, key=len, reverse=True)))


def tex_encode(value):
    """Treat CSL text as literal text, never as executable TeX markup."""
    return "".join(TEX_ESCAPES.get(char, char) for char in str(value).replace("\n", " "))


def tex_decode(value):
    # Unknown TeX commands are retained and reported, not guessed or dropped.
    return TEX_TOKEN.sub(lambda match: TEX_DECODE[match.group()], value)


def title_content(value):
    """Remove one whole-field case-protection group, not escaped literal braces."""
    if not (value.startswith("{") and value.endswith("}")):
        return value
    depth, escaped = 0, False
    for index, char in enumerate(value):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        else:
            depth += (char == "{") - (char == "}")
            if depth == 0:
                return value[1:-1] if index == len(value) - 1 else value
    return value


def parse_name(name, tex=False):
    name = name.strip()
    decode = tex_decode if tex else str
    if tex and name.startswith("{") and name.endswith("}"):
        return {"literal": decode(name[1:-1])}
    if not tex and name.endswith(","):
        return {"literal": name[:-1].rstrip()}
    if "," in name:
        parts = [decode(p.strip()) for p in name.split(",")]
        result = {"family": parts[0], "given": parts[-1]}
        if len(parts) == 3:
            result["suffix"] = parts[1]
        return result
    parts = name.rsplit(" ", 1)
    return {"family": decode(parts[-1]), "given": decode(parts[0]) if len(parts) > 1 else ""}


def names(value):
    result, start, depth, escaped = [], 0, 0, False
    for i, char in enumerate(value):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif depth == 0:
            separator = re.match(r"\s+and\s+", value[i:])
            if separator and i >= start:
                result.append(parse_name(value[start:i], tex=True))
                start = i + separator.end()
    if depth:
        raise InputError("Unbalanced braces in BibTeX author field")
    result.append(parse_name(value[start:], tex=True))
    return result


def author_text(record):
    return " and ".join(n.get("literal") or ", ".join(filter(None, (n.get("family"), n.get("given"))))
                        for n in record.get("author", []))


def year(record):
    try:
        return str(record["issued"]["date-parts"][0][0])
    except (KeyError, IndexError, TypeError):
        return ""


def from_fields(key, kind, fields, tex=False):
    r = {"id": key, "type": {"article": "article-journal", "inproceedings": "paper-conference",
                              "book": "book", "incollection": "chapter"}.get(kind, "document")}
    mapping = {"title": "title", "journal": "container-title", "booktitle": "container-title",
               "doi": "DOI", "url": "URL", "volume": "volume", "number": "issue", "pages": "page",
               "publisher": "publisher", "abstract": "abstract", "isbn": "ISBN", "issn": "ISSN"}
    for src, dst in mapping.items():
        if src in fields:
            raw = title_content(fields[src]) if tex and src == "title" else fields[src]
            r[dst] = tex_decode(raw) if tex else raw
            if tex and re.search(r"\\[A-Za-z]+|(?<!\\)[{}]", TEX_TOKEN.sub("", raw)):
                r.setdefault("_format_warnings", []).append({"field": dst, "code": "unconverted_tex_markup",
                                                              "original": fields[src]})
    if fields.get("author"):
        r["author"] = names(fields["author"])
        if tex and ("\\" in TEX_TOKEN.sub("", fields["author"]) or
                    any("{" in value or "}" in value for person in r["author"] for value in person.values())):
            r.setdefault("_format_warnings", []).append({"field": "author", "code": "unconverted_tex_markup",
                                                          "original": fields["author"]})
    if fields.get("year"):
        if not re.fullmatch(r"\d{4}", fields["year"]):
            raise InputError(f"Invalid year in {key}: {fields['year']}")
        r["issued"] = {"date-parts": [[int(fields["year"])]]}
    r["_import"] = {"type": kind, "fields": fields, "format": "bibtex" if tex else "ris"}
    return r


def split_top(text, delimiter=","):
    parts, start, depth, quoted, escaped = [], 0, 0, False, False
    for i, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
        elif char == '"' and depth == 0:
            quoted = not quoted
        elif not quoted:
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif char == delimiter and depth == 0:
                parts.append(text[start:i])
                start = i + 1
    if depth or quoted:
        raise InputError("Unbalanced BibTeX braces/quotes")
    return parts + [text[start:]]


def read_bib(text):
    # Deliberately fail on macros/concatenation rather than silently losing meaning.
    out, pos = [], 0
    pattern = re.compile(r"@([A-Za-z]+)\s*\{")
    while pos < len(text):
        match = pattern.search(text, pos)
        prefix = text[pos:match.start() if match else len(text)]
        if any(line.strip() and not line.lstrip().startswith("%") for line in prefix.splitlines()):
            raise InputError("Unsupported BibTeX content outside entry")
        if not match:
            break
        depth, end, escaped, quoted = 1, match.end(), False, False
        while end < len(text) and depth:
            char = text[end]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"' and depth == 1:
                quoted = not quoted
            elif not quoted:
                depth += (char == "{") - (char == "}")
            end += 1
        if depth:
            raise InputError("Unclosed BibTeX entry")
        kind = match.group(1).lower()
        if kind in {"string", "preamble", "comment"}:
            raise InputError("BibTeX macros/comments require external conversion; original retained")
        pieces = split_top(text[match.end():end - 1])
        key, fields = pieces[0].strip(), {}
        for piece in pieces[1:]:
            if not piece.strip():
                continue
            if "=" not in piece:
                raise InputError(f"Invalid BibTeX field in {key}")
            field, value = (v.strip() for v in piece.split("=", 1))
            if value.startswith("{") and value.endswith("}"):
                value = value[1:-1]
            elif value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            elif not value.isdigit():
                raise InputError(f"Unsupported BibTeX macro/concatenation in {key}.{field}")
            if field.lower() in fields:
                raise InputError(f"Repeated BibTeX field: {key}.{field}")
            fields[field.lower()] = value
        out.append(from_fields(key, kind, fields, tex=True))
        pos = end
    return out


def read_ris(text):
    out, fields, current = [], None, None
    for line in text.splitlines():
        if not line.strip():
            continue
        match = re.match(r"^([A-Z0-9]{2})  - ?(.*)$", line)
        if not match:
            if fields is not None and current and line.startswith(" "):
                fields[current][-1] += " " + line.strip()
                continue
            raise InputError("Malformed RIS line")
        tag, value = match.groups()
        if tag == "TY":
            if fields is not None:
                raise InputError("RIS record missing ER")
            fields = {"TY": [value]}
        elif tag == "ER":
            if fields is None:
                raise InputError("RIS ER without TY")
            one = lambda *tags: next((fields[t][0] for t in tags if fields.get(t)), "")
            f = {"title": one("TI", "T1"), "journal": one("JO", "JF", "T2"), "doi": one("DO"),
                 "url": one("UR"), "volume": one("VL"), "number": one("IS"), "abstract": one("AB"),
                 "publisher": one("PB"), "year": one("PY", "Y1")[:4],
                 "pages": "--".join(filter(None, (one("SP"), one("EP"))))}
            for serial in fields.get("SN", []):
                digits = re.sub(r"[^0-9Xx]", "", serial)
                field = ("isbn" if len(digits) in {10, 13} else "issn" if len(digits) == 8 else
                         "issn" if one("TY") in {"JOUR", "MGZN", "NEWS"} else "isbn")
                f[field] = serial
            r = from_fields(one("ID") or f"ris-{len(out)+1}",
                            {"JOUR": "article", "BOOK": "book", "CHAP": "incollection",
                             "CONF": "inproceedings"}.get(one("TY"), "misc"),
                            {k: v for k, v in f.items() if v})
            r["_import"]["ris_fields"] = fields
            if fields.get("AU") or fields.get("A1"):
                # Each RIS AU tag is one creator; never split its internal 'and'.
                r["author"] = [parse_name(value) for value in fields.get("AU", fields.get("A1", []))]
            out.append(r)
            fields = None
        elif fields is None:
            raise InputError("RIS content outside TY/ER")
        else:
            fields.setdefault(tag, []).append(value)
        current = tag
    if fields is not None:
        raise InputError("RIS record missing ER")
    return out


def load_library(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    ext = Path(path).suffix.lower()
    if ext == ".json":
        data = json.loads(text)
        data = data.get("references") if isinstance(data, dict) else data
    elif ext == ".bib":
        data = read_bib(text)
    elif ext == ".ris":
        data = read_ris(text)
    else:
        raise InputError("Supported libraries: CSL-JSON, .bib (literal fields), .ris")
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise InputError("Library must be a JSON list of reference objects")
    seen = set()
    for record in data:
        key = record.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[\w:.+/-]+", key):
            raise InputError("Each reference needs a nonempty citation-safe string id")
        if key in seen:
            raise InputError(f"Duplicate library id: {key}")
        seen.add(key)
        if not isinstance(record.get("author", []), list):
            raise InputError(f"author must be CSL name list: {key}")
        for person in record.get("author", []):
            if not isinstance(person, dict) or not (person.get("literal") or person.get("family")):
                raise InputError(f"Invalid CSL author object: {key}")
            if any(not isinstance(value, str) for name, value in person.items()
                   if name in {"family", "given", "literal"}):
                raise InputError(f"CSL name values must be strings: {key}")
        for field in ("title", "DOI", "URL", "type"):
            if field in record and not isinstance(record[field], str):
                raise InputError(f"{field} must be a string: {key}")
    return copy.deepcopy(data)


def export_bib(records):
    result = []
    for r in records:
        kind = {"article-journal": "article", "book": "book", "chapter": "incollection",
                "paper-conference": "inproceedings"}.get(r.get("type"), "misc")
        f = {"title": r.get("title"), "year": year(r),
             "journal": r.get("container-title"), "volume": r.get("volume"), "number": r.get("issue"),
             "pages": r.get("page"), "doi": r.get("DOI"), "url": r.get("URL"), "publisher": r.get("publisher"),
             "isbn": r.get("ISBN"), "issn": r.get("ISSN"), "abstract": r.get("abstract")}
        if kind in {"incollection", "inproceedings"}:
            f["booktitle"] = f.pop("journal")
        # Original/raw fields remain in library.json; interchange exports contain mapped fields only.
        encoded = {key: tex_encode(value) for key, value in f.items() if value}
        if "title" in encoded:
            encoded["title"] = "{" + encoded["title"] + "}"  # Preserve scientific capitalization.
        imported = r.get("_import", {})
        if imported.get("format") == "bibtex":
            for key, value in f.items():
                raw = imported.get("fields", {}).get(key)
                if raw is not None and tex_decode(title_content(raw) if key == "title" else raw) == value:
                    encoded[key] = raw  # Preserve genuine TeX markup if the imported value was not edited.
        creators = []
        for name in r.get("author", []):
            if name.get("literal"):
                creators.append("{" + tex_encode(name["literal"]) + "}")
            else:
                creators.append(", ".join(tex_encode(name[field]) for field in ("family", "suffix", "given") if name.get(field)))
        if creators:
            encoded["author"] = " and ".join(creators)
        raw_author = imported.get("fields", {}).get("author")
        if imported.get("format") == "bibtex" and raw_author and names(raw_author) == r.get("author"):
            encoded["author"] = raw_author
        fields = ",\n".join("  " + k + " = {" + v + "}" for k, v in encoded.items())
        result.append("@" + kind + "{" + r["id"] + ",\n" + fields + "\n}")
    return "\n\n".join(result) + "\n"


def export_ris(records):
    result = []
    for r in records:
        kind = {"article-journal": "JOUR", "book": "BOOK", "chapter": "CHAP",
                "paper-conference": "CONF"}.get(r.get("type"), "GEN")
        pairs = [("TY", kind), ("ID", r["id"]), ("TI", r.get("title")), ("PY", year(r))]
        pairs += [("AU", (n["literal"] + ",") if n.get("literal") else ", ".join(filter(None, (n.get("family"), n.get("given")))))
                  for n in r.get("author", [])]
        pairs += [(tag, r.get(field)) for tag, field in [("DO", "DOI"), ("UR", "URL"),
                  ("JO", "container-title"), ("VL", "volume"), ("IS", "issue"), ("PB", "publisher"), ("AB", "abstract")]]
        for identifier in (r.get("ISBN"), r.get("ISSN")):
            if identifier:
                pairs.append(("SN", identifier))
        page = str(r.get("page", ""))
        page_range = re.fullmatch(r"([A-Za-z]*\d+)\s*(?:--?|–)\s*([A-Za-z]*\d+)", page)
        if page_range:
            pairs.extend(zip(("SP", "EP"), page_range.groups()))
        elif page:
            pairs.append(("SP", page))
        result.append("\n".join(tag + "  - " + str(value).replace("\n", " ") for tag, value in pairs if value) + "\nER  -")
    return "\n\n".join(result) + "\n"
