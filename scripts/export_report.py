"""Trusted static-evaluation report exporter. Python standard library only.

Reads assessment/organizer metadata as JSON; never imports or executes submission code.
The workbook is a dated assessment snapshot. Regenerate after changing judgments.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path, PurePosixPath
import re
import zipfile
from xml.etree import ElementTree as ET

VERSION = "2026-12-02-e2-github-only"
CRITERIA = {
    "C1": "Problem fit and business value (core)",
    "C2": "GAIK component use (core)",
    "C3": "Solution clarity (core)",
    "C4": "Submission completeness and transparency",
    "C5": "Adoption considerations",
    "C6": "Code or instructions quality",
    "C7": "Responsible AI",
}
RESULTS = {"pass", "fail", "unresolved"}
SOURCE_LABELS = {"github": "GitHub", "local": "Local folder", "google_drive": "Google Drive", "sharepoint": "SharePoint"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value, label):
    require(isinstance(value, str) and bool(value.strip()), f"{label}: text required")
    require(len(value) <= 4000, f"{label}: keep text within 4000 characters")
    require(not any(ord(c) < 32 and c not in "\t\n\r" for c in value), f"{label}: control character")
    return value


def e2_result(entry, mode):
    if entry.get("source_type", "github") in {"local", "google_drive", "sharepoint"}:
        return "not_applicable"
    if entry.get("repository_accessible") is not True:
        return "unresolved"
    if mode == "production" and entry.get("metadata_verified") is not True:
        return "unresolved"
    if not re.fullmatch(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})", entry.get("commit_sha", "")):
        return "unresolved"
    try:
        stamp = datetime.fromisoformat(entry["project_specific_commit_at"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            return "unresolved"
        # The approved date is in Finnish winter time, UTC+02:00.
        date = stamp.astimezone(timezone(timedelta(hours=2))).date().isoformat()
    except (ValueError, KeyError, TypeError, AttributeError):
        return "unresolved"
    return "pass" if date == "2026-12-03" else "fail"


def decision(eligibility, scores, confidence):
    if confidence == "low":
        return "Human review"
    if "fail" in eligibility:
        return "Not shortlisted"
    if "unresolved" in eligibility:
        return "Human review"
    if 0 in scores:
        return "Not shortlisted"
    core = min(scores[:3]) >= 3
    breadth = sum(s >= 3 for s in scores) >= 5
    if core and breadth:
        return "Shortlist"
    return "Borderline" if 5 in scores else "Not shortlisted"


def validate_evidence(items, root, label):
    require(isinstance(items, list) and bool(items), f"{label}: evidence required")
    for ev in items:
        require(isinstance(ev, dict) and set(ev) == {"path", "location"}, f"{label}: invalid evidence")
        name = text(ev["path"], label)
        text(ev["location"], label)
        if name in {"@metadata", "@inventory"}:
            continue
        path = PurePosixPath(name)
        require(not path.is_absolute() and ".." not in path.parts and ":" not in name and "\\" not in name,
                f"{label}: unsafe evidence path {name}")
        target = (root / name).resolve()
        require(root in target.parents and target.is_file(), f"{label}: evidence file absent/outside snapshot: {name}")
        location = ev["location"]
        if re.match(r"^lines?\s", location, re.IGNORECASE):
            line_numbers = [int(n) for n in re.findall(r"\d+", location)]
            try:
                count = len(target.read_text(encoding="utf-8-sig").splitlines())
            except UnicodeError:
                raise ValueError(f"{label}: use a section/page reference for non-text file {name}")
            require(bool(line_numbers) and all(1 <= n <= count for n in line_numbers),
                    f"{label}: line reference outside {name} (1–{count}): {location}")


def prepare(assessment, metadata, metadata_dir):
    require(isinstance(assessment, dict) and set(assessment) == {"rubric_version", "submissions"}, "Invalid assessment root")
    require(assessment["rubric_version"] == VERSION, "Wrong rubric version")
    require(metadata.get("mode") in {"production", "rehearsal"}, "Metadata mode must be production or rehearsal")
    mode = metadata["mode"]
    entries = metadata.get("submissions")
    require(isinstance(entries, list) and bool(entries), "No metadata submissions")
    if any(e.get("source_type", "github") == "github" for e in entries):
        require(metadata.get("timezone") == "Europe/Helsinki" and metadata.get("target_date") == "2026-12-03", "Wrong GitHub eligibility date/timezone")
    ids = [e.get("submission_id") for e in entries]
    require(all(isinstance(x, str) and x for x in ids) and len(ids) == len(set(ids)), "Invalid/duplicate metadata IDs")
    supplied = assessment["submissions"]
    require(isinstance(supplied, list) and bool(supplied), "No assessed submissions")
    require(all(isinstance(s, dict) for s in supplied), "Invalid assessment item")
    got = [s.get("submission_id") for s in supplied]
    require(len(got) == len(set(got)) and set(got) == set(ids), "Missing, extra or duplicate assessed submissions")
    by_id = {s["submission_id"]: s for s in supplied}
    records = []
    keys = {"submission_id", "project_name", "project_summary", "eligibility", "scores", "strength", "limitations", "confidence", "review_notes"}
    for meta in entries:
        sid = meta["submission_id"]
        s = by_id[sid]
        source_type = meta.get("source_type", "github")
        require(source_type in {"github", "local", "google_drive", "sharepoint"}, f"{sid}: unknown source_type")
        require(type(meta.get("inventory_complete", True)) is bool, f"{sid}: inventory_complete must be boolean")
        provenance = {"source_type": source_type,
                      "source_location": meta.get("source_location") or meta.get("repository_url", ""),
                      "source_version": meta.get("source_version", ""),
                      "retrieved_at": meta.get("retrieved_at", ""),
                      "inventory_complete": meta.get("inventory_complete", True)}
        for field in ["source_location", "source_version", "retrieved_at"]:
            text(provenance[field] or "Not provided", f"{sid}.{field}")
        require(set(s) == keys, f"{sid}: unexpected/missing fields")
        for key in ["project_name", "project_summary", "strength", "limitations"]:
            text(s[key], f"{sid}.{key}")
        require(isinstance(s["review_notes"], str), f"{sid}: invalid review notes")
        text(s["review_notes"] or "None", f"{sid}.review_notes")
        root = (metadata_dir / meta["snapshot_path"]).resolve()
        require(root.is_dir(), f"{sid}: snapshot missing")
        eligibility = s["eligibility"]
        require(isinstance(eligibility, dict) and set(eligibility) == {"E1", "E2"}, f"{sid}: only E1–E2 allowed")
        for check in ["E1", "E2"]:
            item = eligibility[check]
            require(isinstance(item, dict) and set(item) == {"result", "reason", "evidence"}, f"{sid}.{check}: invalid")
            allowed = RESULTS | {"not_applicable"} if check == "E2" else RESULTS
            require(item["result"] in allowed, f"{sid}.{check}: unknown result")
            text(item["reason"], f"{sid}.{check}")
            validate_evidence(item["evidence"], root, f"{sid}.{check}")
        require(eligibility["E2"]["result"] == e2_result(meta, mode), f"{sid}: E2 conflicts with trusted metadata")
        conf = s["confidence"]
        require(isinstance(conf, dict) and set(conf) == {"level", "reason"}, f"{sid}: invalid confidence")
        require(conf["level"] in {"high", "medium", "low"}, f"{sid}: unknown confidence")
        text(conf["reason"], f"{sid}.confidence")
        if not provenance["inventory_complete"]:
            require(conf["level"] == "low", f"{sid}: incomplete collection requires low confidence and human review")
        eligible = eligibility["E1"]["result"] == "pass" and eligibility["E2"]["result"] in {"pass", "not_applicable"}
        scores = s["scores"]
        if eligible:
            require(isinstance(scores, dict) and set(scores) == set(CRITERIA), f"{sid}: all C1–C7 scores required")
            for c, item in scores.items():
                require(isinstance(item, dict) and set(item) == {"score", "reason", "evidence"}, f"{sid}.{c}: invalid score")
                require(type(item["score"]) is int and 0 <= item["score"] <= 5, f"{sid}.{c}: score must be integer 0–5")
                text(item["reason"], f"{sid}.{c}")
                validate_evidence(item["evidence"], root, f"{sid}.{c}")
            numbers = [scores[c]["score"] for c in CRITERIA]
        else:
            require(scores is None, f"{sid}: ineligible/unresolved submissions must not be scored")
            numbers = None
        outcome = decision([eligibility[e]["result"] for e in ["E1", "E2"]], numbers, conf["level"])
        basis = (f"Not applicable ({SOURCE_LABELS[source_type]} submission)" if source_type != "github" else
                 "Simulated metadata" if mode == "rehearsal" else
                 "Verified Git metadata" if e2_result(meta, mode) != "unresolved" else "Unverified or unavailable Git evidence")
        records.append({**s, **provenance, "repository_url": meta.get("repository_url", ""), "commit_sha": meta.get("commit_sha", ""),
                        "commit_at": meta.get("project_specific_commit_at", ""), "e2_basis": basis,
                        "total": sum(numbers) if numbers is not None else None, "decision": outcome, "rank": None,
                        "inventory": sorted(str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*") if p.is_file())})
    shortlisted = sorted((s for s in records if s["decision"] == "Shortlist"), key=lambda s: (-s["total"], -s["scores"]["C2"]["score"], -s["scores"]["C1"]["score"], -s["scores"]["C3"]["score"]))
    previous = None
    rank = None
    for position, s in enumerate(shortlisted, 1):
        key = (s["total"], *(s["scores"][c]["score"] for c in ["C2", "C1", "C3"]))
        if key != previous:
            rank = position
        s["rank"] = rank
        previous = key
    return {"rubric_version": VERSION, "mode": mode, "scope": "Static package review only; submissions not executed", "submissions": records}


def eligibility_display(submission, check):
    result = submission["eligibility"][check]["result"]
    if check == "E2" and result == "not_applicable":
        return f'Not applicable ({SOURCE_LABELS[submission["source_type"]]})'
    return result


def report_sheets(prepared):
    summary = [["ID", "Project", "E1", "E2", *CRITERIA, "Total / 35", "Decision", "Rank", "Confidence"]]
    details = [["Submission", "Field", "Assessment"]]
    evidence = [["ID", "Criterion", "Result / score", "Reason", "Evidence"]]
    for s in prepared["submissions"]:
        values = [s["scores"][c]["score"] if s["scores"] else None for c in CRITERIA]
        summary.append([s["submission_id"], s["project_name"], *(eligibility_display(s,e) for e in ["E1", "E2"]), *values, s["total"], s["decision"], s["rank"], s["confidence"]["level"]])
        for field, value in [("Project summary", s["project_summary"]), ("Strongest contribution", s["strength"]),
                             ("Consequential limitations", s["limitations"]), ("Confidence reason", s["confidence"]["reason"]),
                             ("Review notes", s["review_notes"]), ("Source type", s.get("source_type", "github")),
                             ("Source location", s.get("source_location") or s["repository_url"] or "Not provided"),
                             ("Source version", s.get("source_version") or s["commit_sha"] or "Not provided"),
                             ("Retrieved at", s.get("retrieved_at") or "Not recorded"),
                             ("Collection complete", "Yes" if s.get("inventory_complete", True) else "No; human review required"),
                             ("Repository / commit", f'{s["repository_url"]}\n{s["commit_sha"]}'.strip() or "Not provided"),
                             ("E2 basis", s["e2_basis"])]:
            details.append([s["submission_id"]+": "+s["project_name"], field, value or "None"])
        for c, item in [*s["eligibility"].items(), *((s["scores"] or {}).items())]:
            refs = "; ".join(f'{e["path"]}: {e["location"]}' for e in item["evidence"])
            result = eligibility_display(s,c) if c in {"E1", "E2"} else item["score"]
            reason = f'{SOURCE_LABELS[s["source_type"]]} submission; E2 does not apply. {item["reason"]}' if c == "E2" and item["result"] == "not_applicable" else item["reason"]
            evidence.append([s["submission_id"], c, result, reason, refs])
    rubric = [["Rule", "Meaning"], ["Version", VERSION], ["Scope", prepared["scope"]], ["E2", "GitHub only: 3 December 2026, Europe/Helsinki. Other sources: Not applicable, with source named."],
              ["Eligibility", "E1 passes for all sources; E2 passes for GitHub or is not applicable for other sources. Fail: not shortlisted. Unresolved: human review. No E3."], ["Confidence", "Low confidence always means human review, whatever scores."],
              ["No fatal weakness", "Any zero prevents shortlisting or borderline status."], ["Core", "C1, C2 and C3 each at least 3."], ["Breadth", "At least five of seven criteria at least 3."],
              ["Borderline", "Eligible, no zeros, fails core/breadth, and any criterion is 5."], ["Ranking", "Shortlisted only: total, C2, C1, C3 descending; exact ties share rank."],
              ["Unassessed", "Blank scores and totals mean not assessed, never a zero score."], ["Snapshot", "Static report; change assessment JSON and regenerate to revise."],
              *[[k, v] for k, v in CRITERIA.items()]]
    return [("Summary", "GAIK Hackathon Round 1", summary, [20, 33, 14, 14, *([7]*7), 12, 21, 8, 14]),
            ("Assessments", "Submission assessments", details, [36, 27, 115]),
            ("Evidence", "Assessment evidence", evidence, [20, 12, 16, 65, 65]),
            ("Rubric", "Round 1 decision rules", rubric, [28, 110])]


def column(n):
    out = ""
    while n:
        n, m = divmod(n-1, 26)
        out = chr(65+m) + out
    return out


def write_xlsx(prepared, destination):
    """Portable OOXML writer: all participant strings are literal inline text, never formulas/links."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ET.register_namespace("", ns)
    tag = lambda x: f"{{{ns}}}{x}"
    sheets = report_sheets(prepared)
    workbook = ET.Element(tag("workbook"), {"xmlns:r": rel})
    names = ET.SubElement(workbook, tag("sheets"))
    parts = {}
    for index, (name, title, rows, widths) in enumerate(sheets, 1):
        ET.SubElement(names, tag("sheet"), {"name": name, "sheetId": str(index), f"{{{rel}}}id": f"rId{index}"})
        sheet = ET.Element(tag("worksheet"))
        views = ET.SubElement(sheet, tag("sheetViews"))
        view = ET.SubElement(views, tag("sheetView"), {"workbookViewId":"0", "showGridLines":"0"})
        ET.SubElement(view, tag("pane"), {"xSplit":"2", "ySplit":"6", "topLeftCell":"C7", "activePane":"bottomRight", "state":"frozen"})
        cols = ET.SubElement(sheet, tag("cols"))
        ET.SubElement(cols, tag("col"), {"min":"1", "max":"1", "width":"2.83203125", "customWidth":"1"})
        for j, width in enumerate(widths, 2):
            ET.SubElement(cols, tag("col"), {"min":str(j), "max":str(j), "width":str(width), "customWidth":"1"})
        data = ET.SubElement(sheet, tag("sheetData"))
        all_rows = [(2, [title]+[""]*(len(widths)-1), 1), (3, [name], 0), (5, ["Rehearsal: simulated repository metadata" if prepared["mode"] == "rehearsal" else "Production: verified metadata required"], 0)]
        all_rows += [(i+6, row, 2 if i == 0 else 0) for i, row in enumerate(rows)]
        for n, values, style in all_rows:
            max_lines = max((sum(max(1, (len(line)+int(widths[min(j,len(widths)-1)])-1)//int(widths[min(j,len(widths)-1)])) for line in str(value or "").split("\n")) for j,value in enumerate(values)), default=1)
            height = 22 if n == 2 else max(14, 14*max_lines)
            row = ET.SubElement(data, tag("row"), {"r":str(n), "ht":str(height), "customHeight":"1"})
            for j, value in enumerate(values, 2):
                if value is None:
                    continue
                cell = ET.SubElement(row, tag("c"), {"r":f"{column(j)}{n}", "s":str(style)})
                if type(value) in {int,float}:
                    ET.SubElement(cell, tag("v")).text = str(value)
                else:
                    cell.set("t", "inlineStr")
                    ET.SubElement(ET.SubElement(cell, tag("is")), tag("t"), {"xml:space":"preserve"}).text = str(value)
        if len(rows) > 1:
            ET.SubElement(sheet, tag("autoFilter"), {"ref":f"B6:{column(len(widths)+1)}{len(rows)+5}"})
        ET.SubElement(sheet, tag("pageMargins"), {"left":"0.25", "right":"0.25", "top":"0.25", "bottom":"0.25", "header":"0", "footer":"0"})
        ET.SubElement(sheet, tag("pageSetup"), {"orientation":"landscape", "fitToWidth":"1", "fitToHeight":"0", "paperSize":"8"})
        parts[f"xl/worksheets/sheet{index}.xml"] = ET.tostring(sheet, encoding="utf-8", xml_declaration=True)
    ET.SubElement(workbook, tag("calcPr"), {"calcMode":"autoNoTable", "iterate":"1", "iterateCount":"100", "iterateDelta":"0.001"})
    parts["xl/workbook.xml"] = ET.tostring(workbook, encoding="utf-8", xml_declaration=True)
    parts["xl/styles.xml"] = f'''<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="{ns}"><fonts count="3"><font><sz val="10"/><name val="Helvetica Neue"/></font><font><b/><sz val="14"/><name val="Helvetica Neue"/><color rgb="FF233B50"/></font><font><b/><sz val="10"/><name val="Helvetica Neue"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFF2F2F2"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="2"><border/><border><bottom style="thin"><color rgb="FFCBD5E1"/></bottom></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf><xf numFmtId="0" fontId="1" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="center"/></xf><xf numFmtId="0" fontId="2" fillId="2" borderId="0" xfId="0" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''
    package_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    links = ''.join(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1,len(sheets)+1))
    parts["xl/_rels/workbook.xml.rels"] = f'<Relationships xmlns="{package_ns}">{links}<Relationship Id="styles" Type="{rel}/styles" Target="styles.xml"/></Relationships>'
    parts["_rels/.rels"] = f'<Relationships xmlns="{package_ns}"><Relationship Id="workbook" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    overrides = ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1,len(sheets)+1))
    parts["[Content_Types].xml"] = f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>{overrides}</Types>'
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in parts.items():
            archive.writestr(name, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assessment", required=True, type=Path)
    parser.add_argument("--metadata", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--prepared-only", action="store_true")
    args = parser.parse_args()
    try:
        prepared = prepare(json.loads(args.assessment.read_text(encoding="utf-8")), json.loads(args.metadata.read_text(encoding="utf-8")), args.metadata.resolve().parent)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.with_suffix(".results.json").write_text(json.dumps(prepared, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
        if not args.prepared_only:
            write_xlsx(prepared, args.output)
        print(json.dumps({"submissions":len(prepared["submissions"]), "workbook_written":not args.prepared_only, "decisions":{s["submission_id"]:s["decision"] for s in prepared["submissions"]}}))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, f"Report validation failed: {exc}\n")


if __name__ == "__main__":
    main()
