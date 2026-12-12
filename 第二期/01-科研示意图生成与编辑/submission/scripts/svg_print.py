"""Size external SVGs without changing user coordinates and select a print language."""
import math
import re
import unicodedata
from copy import deepcopy

from lxml import etree as ET

SVG = "{http://www.w3.org/2000/svg}"


def parts_in_points(length):
    match = re.fullmatch(r"\s*(\d+(?:\.\d*)?|\.\d+)\s*(mm|cm|in|pt|pc|px)?\s*", length or "")
    if match:
        return float(match[1]) * {"mm": 72/25.4, "cm": 72/2.54, "in": 72,
                                  "pt": 1, "pc": 12, "px": .75, None: .75}[match[2]]
    return None


def size_page(svg, width_mm):
    """Change only the viewport. Unitless sizes and px use 96 CSS pixels per inch."""
    if not math.isfinite(width_mm) or width_mm <= 0:
        raise ValueError("width_mm must be positive")
    if re.search(r"(?:^|;)\s*(width|height)\s*:", svg.get("style",""), re.I):
        raise ValueError("explicit CSS viewport dimensions need a matching source edit")
    width, height = (parts_in_points(svg.get(k)) for k in ("width","height"))
    box = svg.get("viewBox")
    if box:
        x,y,w,h = map(float,box.replace(",", " ").split())
        if not all(map(math.isfinite,(x,y,w,h))) or min(w,h)<=0:
            raise ValueError("invalid original viewBox")
        if width is None or height is None:
            width,height = w,h
    elif width and height:
        svg.set("viewBox",f"0 0 {width/.75:.12g} {height/.75:.12g}")
    if not width or not height:
        raise ValueError("print size needs an original aspect ratio or viewBox")
    svg.set("width",f"{width_mm:.12g}mm")
    svg.set("height",f"{width_mm*height/width:.12g}mm")


def print_view(svg, language, edits):
    """Resolve switch in a disposable copy. Never prune the editable SVG."""
    view = deepcopy(svg) if svg.find(".//"+SVG+"switch") is not None else svg
    labels = list(view.iter(SVG+"text",SVG+"tspan"))
    switches = list(view.iter(SVG+"switch"))
    language = (language or "").lower().replace("_","-")
    for switch in switches:
        if view not in switch.iterancestors():
            continue
        chosen = None
        for item in switch:
            if not isinstance(item.tag,str):
                continue
            if item.get("requiredExtensions") or item.get("requiredFeatures"):
                raise ValueError("switch requires feature-specific SVG rendering")
            codes = [s.strip().lower() for s in item.get("systemLanguage","").split(",") if s.strip()]
            if not codes or any(language==s or language.startswith(s+"-") for s in codes):
                chosen = item
                break
        if chosen is None:
            raise ValueError("no matching SVG language branch; specify language")
        switch.tag = SVG+"g"
        for item in list(switch):
            if item is not chosen:
                switch.remove(item)
        chosen.attrib.pop("systemLanguage",None)
    targets = []
    for edit in edits:
        if "text_index" not in edit or not edit["after"].strip():
            continue
        node = labels[edit["text_index"]]
        chain = list(node.iterancestors())
        if view not in chain:
            raise ValueError(f"{edit['target']}: edited text is outside the selected language branch")
        if any(ancestor.tag in {SVG+"defs",SVG+"clipPath",SVG+"mask"} for ancestor in chain):
            continue
        targets.append((edit["target"], edit["after"]))
    return view, len(switches), targets


def render_source(view, src, work, backend, selected):
    if backend=="pymupdf":
        # MuPDF treats unitless SVG dimensions as PDF points. Resolve CSS pixels first.
        width,height = (parts_in_points(view.get(k)) for k in ("width","height"))
        if width and height and any(re.search(r"(?:\d|px)$",view.get(k,"").strip()) for k in ("width","height")):
            view = deepcopy(view)
            size_page(view, width*25.4/72)
            selected = True
        gradients = {n.get("id") for n in view.iter(SVG+"linearGradient",SVG+"radialGradient")}
        if gradients and any(ref in gradients for ref in re.findall(
                r"""url\(\s*['"]?#([^'")\s]+)""",ET.tostring(view,encoding="unicode"))):
            raise ValueError("gradient paint may be lost in PyMuPDF; use CairoSVG or Inkscape")
    if not selected:
        return src
    path = work/"print-source.svg"
    path.write_bytes(ET.tostring(view,encoding="utf-8",xml_declaration=True))
    return path


def compact(text):
    return "".join(unicodedata.normalize("NFKC",text).split())
