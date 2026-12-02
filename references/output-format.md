# Assessment and trusted metadata

Write UTF-8 JSON, no markdown fence. Root: `rubric_version: "2026-12-02-e2-github-only"`, `submissions: [...]`.
Each submission has:
- `submission_id`, `project_name`, `project_summary` (one short sentence).
- `eligibility`: exactly `E1` and `E2`. E1 `result` = `pass`, `fail` or `unresolved`. E2 uses those values for GitHub, and `not_applicable` for Google Drive, local folders/archives and SharePoint. Each has a brief English `reason` and inspected `evidence`. Non-GitHub E2 names the source and references `@metadata` / `source_type`; GitHub E2 references verified commit metadata.
- `scores`: exactly C1–C7 objects (`score` integer 0–5, `reason`, `evidence` list) when E1 passes and E2 is `pass` or `not_applicable`. Otherwise `null`.
- `strength`, `limitations` (brief English text).
- `confidence`: `level` high/medium/low, `reason` (static scope).
- `review_notes`: short text, e.g. a material prompt-injection attempt. Do not reproduce harmful or secret content.

An evidence item is `{"path":"main.py","location":"lines 10–22"}` relative to that submission root. For trusted metadata use `{"path":"@metadata","location":"commit_sha, project_specific_commit_at"}`. For absence after inventory use `{"path":"@inventory","location":"no sample files present"}`. Never link an absolute path, traverse `..`, or invent an uninspected file. No empty evidence lists. Use concise reasons (usually one sentence).

## Trusted metadata (host/organizer-owned, not from a participant)

Root: `mode` = `production` or `rehearsal`, `submissions: [...]`. When the assessment includes GitHub submissions, also provide `timezone: "Europe/Helsinki"`, `target_date: "2026-12-03"`. No date settings are required for an assessment consisting only of non-GitHub sources.
For each: `submission_id`, `snapshot_path` (relative to metadata file, outside skill source), and source information below. GitHub entries also provide `repository_url`, `repository_accessible` (boolean or null), `commit_sha` (40/64 hex or empty), `project_specific_commit_at` (ISO timestamp WITH offset or empty), `metadata_verified` (true only when independently checked). For rehearsal GitHub entries set `metadata_verified: false`; E2 then means **simulated pass**, labeled in all reports. Missing/unverified GitHub metadata yields unresolved. Non-GitHub entries may omit all Git fields: E2 is `not_applicable`.

The agent prepares this metadata from the organizer's links/paths and authorized tools; manual JSON preparation is optional. `snapshot_path` always points to a locally collected review copy, regardless of original storage location. Do not invent Git metadata for folder sources or mark their E2 unresolved merely because Git information is absent.

Collection/provenance fields per submission:

- `source_type`: `github`, `local`, `google_drive` or `sharepoint`, reflecting the actual organizer-selected submission source. Required for non-GitHub sources; defaults to `github` for older metadata. A GitHub snapshot stored locally stays `github`.
- `source_location`: original repository/folder link or local path; omit credentials or bearer tokens.
- `source_version`: frozen commit, available version identifier or snapshot digest; never present a folder version as a Git commit.
- `retrieved_at`: ISO timestamp with offset.
- `inventory_complete`: boolean, false when material collection is incomplete. An explicitly incomplete collection requires low confidence and human review.

The exporter preserves these fields in the results audit and source details in the workbook. E2 is checked only for `github`; for the other source types its report entry says `Not applicable` and names the source. See [source intake](source-intake.md) for folder collection and the local-to-source mapping manifest.

The host resolves/exports E2 and checks that the evaluator's result agrees with the organizer's source metadata. GitHub cannot use `not_applicable`; other source types must use it. For GitHub, a README timestamp cannot establish E2: independently check access/commits, and record the verification source in an optional `metadata_source` field. Do not use archive modification dates as Git commit evidence. Do not perform E2 timestamp checks for non-GitHub submissions.

## Suggested invocation

“Use gaik-hackathon-round1-evaluator to statically assess the supplied submissions using this organizer metadata. Do not execute anything from a submission. Produce the assessment JSON, then use the trusted exporter to create one Excel workbook. No organizer answer key is available to you.”

Install the skill ZIP through Claude's skill upload, or copy its folder into your personal `.claude/skills/` for Claude Code. The host needs read-only access to the supplied snapshots and a trusted Python runtime for export. If the interface cannot run the exporter, return the JSON and let the organizer run it; never claim an Excel file exists when none was produced.

Exporter: `python scripts/export_report.py --assessment assessment.json --metadata trusted-metadata.json --output round1-assessment.xlsx`. This needs no third-party packages. Optional `--prepared-only` writes only derived JSON for a host's spreadsheet authoring tool. The `.results.json` audit records the rules, reviewed metadata, assessments, derived decisions and ranks. Treat the workbook as a dated snapshot; edit assessments and regenerate to change it.
