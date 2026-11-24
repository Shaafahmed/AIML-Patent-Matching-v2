# MSRIT Patent Matching

Finds every patent in the official IP India Patent Journal where **M S Ramaiah Institute of
Technology is the applicant**, links each one to the MSRIT faculty who are its inventors, and
exports an Excel workbook for the other team.

## Setup (once)

Python 3.12 or newer.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## Run

```powershell
python -m msrit_patent_intelligence all
```

That runs the three steps below in order. Each can also run on its own.

| Command | What it does | Time |
|---|---|---|
| `faculty` | Scrapes the live faculty list from msrit.edu (24 departments) into `data/faculty.json` | ~1 min |
| `scan` | Downloads IPO journals **newest first**, extracts text, keeps MSRIT-applicant and MSRIT-address patents in `data/patents.db` | First full run: 3-5 h. Later runs: only new journals, ~1 min |
| `export` | Writes `data/processed/msrit_patents.xlsx` | < 5 s |

### Look up one faculty member

```powershell
python -m msrit_patent_intelligence search Rajarajeswari
python -m msrit_patent_intelligence search "shilpa chaudhari"
```

Prints the faculty member's designation, department and email, then every patent they are an
inventor on (newest first): title, application number, dates, inventor position, match
confidence and why the patent is included. Spelling mistakes and titles are tolerated
("Dr. S. Rajarajeshwari" finds "Dr. S. Rajarajeswari"); similar names are listed too, closest
first. It reads the same data as the workbook, so run `scan` and `export` first.

### List patents, optionally by department

```powershell
python -m msrit_patent_intelligence patents                    # all MSRIT patents
python -m msrit_patent_intelligence patents --department cse   # only patents with CSE faculty
python -m msrit_patent_intelligence patents --dept chem        # chemistry + chemical-engineering
```

One block per patent, newest first: title, application number, filing date, journal, why it is
included, and every current MSRIT faculty member on it (name, department, inventor position,
match confidence). With `--department`, a patent is listed if any of its MSRIT inventors is in
that department, and all of its MSRIT inventors are shown. An exact department code wins
(`cse` is not `cse_ai_ml`); otherwise every code containing the text matches. An unknown
department prints the list of departments with patents.

Useful options:

```powershell
python -m msrit_patent_intelligence scan --limit 10        # only the 10 newest journals
python -m msrit_patent_intelligence scan --journal 46/2026  # one specific issue
python -m msrit_patent_intelligence scan --workers 8        # more parallel downloads (max 8)
python -m msrit_patent_intelligence scan --reprocess        # re-parse cached text offline, no downloads
```

### Why the first scan takes hours, and why it is safe to stop

The IPO server limits every download connection to about 0.2 MB/s, and the archive is roughly
1,576 PDFs (957 journals, 2005 onwards). The old code downloaded one file at a time (~30 h).
The scanner now downloads 6 at once (`--workers 8` for 8).

Press **Ctrl+C any time**. Finished journals are saved; the next `scan` skips them and carries
on. Failed downloads are retried automatically on the next run.

Each PDF is deleted after its text is extracted. The text is kept gzipped in `data/cache`
(~1 GB for the whole archive), so `--reprocess` can rebuild everything in minutes after a
parser or rule change, without downloading anything again.

## The workbook

| Sheet | Contents |
|---|---|
| Summary | Coverage (journals scanned, oldest/newest), counts, patents per department, column notes |
| Faculty | One row per current faculty member |
| Patents | One row per included patent application (see rule 1) |
| Faculty_Patent | One row per faculty member who is an inventor on that patent |

### Matching rules

1. **Patent is included** if either
   - the journal's *Applicant* field names MSRIT (`Verified: MSRIT named as applicant`), or
   - a faculty member filed in their own name with an MSRIT applicant address **and** at least
     one inventor matches a current MSRIT faculty member (`Verified: Faculty-filed ...`).

   The Summary sheet counts both kinds. An MSRIT address alone is not enough. Ramaiah
   University of Applied Sciences, Ramaiah College of Arts and the other Ramaiah entities are
   excluded, and so is the shared campus postal address "MSRIT Post".
2. **Faculty is linked** to a patent when an inventor name matches a faculty name: exactly, in
   a different order, or with initials expanded ("Sridhar B S" = "SRIDHAR BANGARPET SHANKAR").
   If two faculty could match the same inventor, the row is marked `REVIEW` in the notes.
3. **Loose fallback** (`LOOSE_NAME_MATCH` in the notes), used only when rule 2 finds nothing:
   joined/split names ("Anil Kumar" = "Anilkumar"), a dropped Setty/Shetty suffix, one side
   carrying an extra initial, or the faculty name carrying an extra middle name. Never `HIGH`.
   Near-identical spellings ("Christiyian" / "Christiyan") and single-name inventors are
   `REVIEW`, as is one extra middle name between two matching words ("Basappa Chanabasappa
   Yallur" = "Basappa Yallur"). Any other unexplained word in the journal name means no match.
4. Patents with no faculty match (students, former staff) stay on the Patents sheet; the
   Summary counts them.

### Columns that are blank on purpose

ORCID_or_Scholar_ID, Patent_Number and Grant_Date are not printed in the journal. The
journal lists published applications, so Patent_Status is `Published`.

## Other commands

The older `msrit-patent-intelligence` command (`python -m msrit_patent_intelligence.cli --help`)
still offers local search and deterministic question answering over the JSON corpus.

## Tests

```powershell
python -m pytest
ruff check src tests
```
