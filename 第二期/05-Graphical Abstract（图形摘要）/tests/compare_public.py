"""Run the pinned 77-point submission's chart helper and this Skill on the same synthetic table."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import fitz

SKILL = Path(__file__).resolve().parents[1]/"submission"
PUBLIC_SHA = "5efaf238d01d059d52378cf5696a39dda18c1ac65b6bc5bd2723c0300af318c0"


def save(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def reference_plan(matte_den, matte_percent):
    def claim(text, ref):
        return dict(text=text, ref=ref)
    return dict(case_id="demo-optics", size_mm=[180,100], dpi=300, font="DejaVu Sans",
                title=claim("Coating finish and inspection pass rate", "q"),
                sources={"q":dict(file="notes.txt",locator="line 1"), "m":dict(file="notes.txt",locator="lines 2-3, 5"),
                         "c":dict(file="notes.txt",locator="line 4"), "gloss":dict(file="inspection.csv",locator="group=Gloss"),
                         "matte":dict(file="inspection.csv",locator="group=Matte")},
                panels={"question":dict(claim=claim("Which finish had the higher pass rate?", "q")),
                        "method":dict(claim=claim("Inspect under fixed illumination with the finish label hidden.", "m")),
                        "result":dict(claim=claim("Compare the share passing inspection.", "m"),
                                      comparison=dict(measure="Inspection pass rate",unit="%",ref="m",values=[
                                          dict(label="Gloss (18/30)",value="60.0",ref="gloss"),
                                          dict(label=f"Matte (24/{matte_den})",value=matte_percent,ref="matte")])),
                        "conclusion":dict(claim=claim("This comparison applies to the inspected batch.", "c"))})


def run(command, cwd, env):
    return subprocess.run(list(map(str,command)), cwd=cwd, env=env, text=True, errors="replace",
                          capture_output=True, timeout=90)


def pdf_text(path):
    with fitz.open(path) as doc:
        if len(doc) != 1:
            raise ValueError(f"expected a single page: {path}")
        return " ".join(doc[0].get_text().split())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference_script",type=Path)
    parser.add_argument("reference_python",type=Path)
    parser.add_argument("new_run",type=Path)
    args = parser.parse_args()
    script, python, work = (p.resolve() for p in (args.reference_script, args.reference_python, args.new_run))
    if hashlib.sha256(script.read_bytes()).hexdigest() != PUBLIC_SHA:
        raise ValueError("supply unmodified q05/abstract.py from release 988f9da")
    work.mkdir(parents=True,exist_ok=False)
    env = {**os.environ, "MPLCONFIGDIR":str(work/"mpl"), "PYTHONUTF8":"1"}
    records = []
    for name, actual_den, entered_den, entered_pct in (
        ("original",30,30,"80.0"), ("source-revised",60,30,"80.0"),
        ("manually-resynced",60,60,"40.0"), ("invalid-denominator",0,30,"80.0")
    ):
        directory = work/name
        shutil.copytree(SKILL/"examples", directory)
        csv = directory/"inspection.csv"
        csv.write_text(csv.read_text().replace("Matte,24,30",f"Matte,24,{actual_den}"),encoding="utf-8")
        save(directory/"public.json", reference_plan(entered_den, entered_pct))
        public = run([python,"-B",script,"public.json","public"],directory,env)
        own = run([sys.executable,"-B",SKILL/"scripts/run.py","make","abstract","case.json","abstract.json",
                   ".","fields.json","ours","--backend","pymupdf"],directory,env)
        if public.returncode or bool(own.returncode) != (actual_den == 0):
            raise ValueError(f"{name}: {public.stderr} {own.stderr}")
        public_page = pdf_text(directory/"public/abstract.pdf")
        own_page = pdf_text(directory/"ours/v1/print/figure.pdf") if not own.returncode else None
        for required in (f"(24/{entered_den})", entered_pct):
            if required not in public_page:
                raise ValueError(f"{name}: public PDF missing {required}")
        if own_page:
            expected = "80.0% (24/30)" if actual_den == 30 else "40.0% (24/60)"
            if expected not in own_page:
                raise ValueError(f"{name}: expected {expected} on actual PDF")
        elif "denominator" not in own.stderr:
            raise ValueError("failed for an unexpected reason")
        records.append(dict(scenario=name, matte_source_counts=[24,actual_den],
                            public_pdf_text=public_page, local_pdf_text=own_page,
                            local_error=own.stderr.strip() if own.returncode else None))
    save(work/"comparison.json",dict(public_sha256=PUBLIC_SHA,scenarios=records))
    print("Verified four paired runs against the actual PDF text.")


if __name__ == "__main__":
    main()
