"""Run a small offline synthetic example in a fresh directory outside the Skill."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

from lxml import etree as ET
from PIL import Image

from audit_svg import inspect_chart
from sources import digest, read_json, write_json

SKILL = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(dest):
    require(not dest.resolve().is_relative_to(SKILL), "place the demonstration outside the Skill")
    dest.mkdir(parents=True,exist_ok=False)
    samples = dest/"input"
    shutil.copytree(SKILL/"examples", samples)
    out = dest/"output"
    report = {"synthetic":True,"revisions":{}}
    for name,expected,conclusion in [("initial","80.0% (24/30)","higher for Matte than for Gloss"),
                                     ("corrected","40.0% (24/60)","higher for Gloss than for Matte")]:
        if name=="corrected":
            table = samples/"inspection.csv"
            original = table.read_text(encoding="utf-8")
            require(original.count("Matte,24,30")==1, "unexpected example table")
            table.write_text(original.replace("Matte,24,30","Matte,24,60"),encoding="utf-8")
        shutil.copyfile(samples/"inspection.csv",dest/(name+".csv"))
        subprocess.run([sys.executable,"-B",str(SKILL/"scripts/run.py"),"make","abstract",
                        samples/"case.json",samples/"abstract.json",samples,samples/"fields.json",
                        out,"--revision",name],check=True,timeout=180)
        folder = out/name
        master = folder/"master"
        ledger = read_json(master/"provenance.json")
        row = ledger["elements"]["result-row-2"]
        require(row["displayed"]==expected and conclusion in ledger["elements"]["conclusion"]["text"],
                "label or comparative conclusion did not follow the edited denominator")
        require(ledger["sources"]["matte"]["sha256"]==digest(dest/(name+".csv")),"source version mismatch")
        audit = read_json(folder/"audit.json")
        require(audit["status"]=="checked" and len(audit["mark_checks"])==2,"unverified chart")
        export = read_json(folder/"print/export-check.json")
        require(export["status"]=="rendered" and export["svg_sha256"]==digest(master/"figure.svg"),
                "export does not match master")
        with Image.open(folder/"print/figure.png") as img:
            img.load()
            require(all(abs(a-b)<=2 for a,b in zip(img.size,(2126,1182))),"unexpected 300 dpi page")
        report["revisions"][name] = dict(display=expected, length=audit["mark_checks"][1]["coordinates"]["length"],
                                         svg_sha256=export["svg_sha256"],backend=export["backend"])
    revisions = report["revisions"]
    require(abs(revisions["initial"]["length"]-2*revisions["corrected"]["length"])<.01,
            "corrected bar must be half its former length")
    damage = dest/"intentional-error"
    shutil.copytree(out/"corrected/master", damage)
    svg = damage/"figure.svg"
    doc = ET.parse(str(svg))
    bar, = doc.xpath("//*[@id='result-row-2']/*[local-name()='rect']")
    bar.set("width",str(revisions["initial"]["length"]))
    doc.write(str(svg),encoding="utf-8",xml_declaration=True)
    issues = inspect_chart(damage,samples)["issues"]
    require(any(i["target"]=="result-row-2" and "length" in i["issue"] for i in issues),
            "stale geometry escaped inspection")
    report["intentional_error_detected"] = issues
    write_json(dest/"self-test.json",report)
    print("Synthetic check passed. Both versions, source snapshots and error report are in",dest)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path)
    args = parser.parse_args()
    try:
        run(args.destination)
    except (KeyError,ValueError,OSError,subprocess.SubprocessError) as exc:
        sys.exit(f"self-test: {exc}")
