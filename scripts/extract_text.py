"""Extract text from AC 135-14B and the Subpart L XML, and report what breaks.

A first look for Phase 2 chunking, not the ingestion pipeline. Writes plain
text to data/interim/text/ (gitignored) and prints checks to the console.

    uv run python scripts/extract_text.py
"""

import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
AC_PDF = ROOT / "data/raw/faa/AC_135-14B.pdf"
ECFR_XML = ROOT / "data/raw/ecfr/part135_subpartL_2026-11-30.xml"
OUT_DIR = ROOT / "data/interim/text"

HEADER_DATE = re.compile(r"3/26/15\s+AC\s*135-14B")
HEADER_PAR = re.compile(r"Par\s+\S+\s+Page\s+\d+")
DOT_LEADER = re.compile(r"\.{5,}")
# Body headings are numbered and in capitals ("3-4. PREFLIGHT ..."); table of
# contents entries are in title case ("3-4. Preflight ..."), so they don't match.
HEADING = re.compile(r"^\s*((?:[1-8]|[A-C])-\d+)\.\s*[A-Z]{2}", re.MULTILINE)
LINE_END_HYPHEN = re.compile(r"[a-z]-\n[a-z]")
KNOWN_JOINS = ["regulationcompliant", "flameretardant"]
LOW_TEXT_CHARS = 400
PARAGRAPHS_PER_CHAPTER = {
    "1": 8,
    "2": 8,
    "3": 13,
    "4": 11,
    "5": 5,
    "6": 4,
    "7": 3,
    "8": 4,
    "A": 5,
    "B": 3,
    "C": 4,
}
EXPECTED_HEADINGS = [
    f"{chapter}-{number}"
    for chapter, count in PARAGRAPHS_PER_CHAPTER.items()
    for number in range(1, count + 1)
]


def check_ac(path: Path) -> None:
    reader = PdfReader(path)
    pages = [page.extract_text() or "" for page in reader.pages]
    chars = [len(text.strip()) for text in pages]
    print(f"AC 135-14B: {len(pages)} PDF pages, {sum(chars):,} characters")

    blank = [n for n, c in enumerate(chars, start=1) if c == 0]
    low = [f"{n} ({c})" for n, c in enumerate(chars, start=1) if 0 < c < LOW_TEXT_CHARS]
    print(f"  blank pages: {blank}")
    print(f"  pages under {LOW_TEXT_CHARS} characters: {', '.join(low)}")

    with_date = sum(1 for text in pages if HEADER_DATE.search(text))
    with_par = sum(1 for text in pages if HEADER_PAR.search(text))
    print(f"  pages with the '3/26/15 AC 135-14B' header: {with_date}")
    print(f"  pages with a 'Par X-Y Page N' header: {with_par}")

    toc = [n for n, text in enumerate(pages, start=1) if DOT_LEADER.search(text)]
    print(f"  pages with dot leaders (table of contents): {toc}")

    found = {m.group(1) for text in pages for m in HEADING.finditer(text)}
    missing = [h for h in EXPECTED_HEADINGS if h not in found]
    unexpected = sorted(found - set(EXPECTED_HEADINGS))
    print(f"  numbered headings found: {len(found)} of {len(EXPECTED_HEADINGS)}")
    print(f"    missing: {missing}")
    print(f"    unexpected: {unexpected}")

    hyphen_breaks = sum(len(LINE_END_HYPHEN.findall(text)) for text in pages)
    print(f"  words split by a line-end hyphen: {hyphen_breaks}")
    for word in KNOWN_JOINS:
        count = sum(text.count(word) for text in pages)
        print(f"  '{word}' (joined): {count}")
    print(f"  section signs: {sum(text.count('§') for text in pages)}")

    print("\n  start of PDF page 25 (paragraph 3-4(d)(5) is on it), as extracted:")
    print("  " + pages[24][:500].replace("\n", "\n  "))

    out = OUT_DIR / "ac_135-14b.txt"
    with out.open("w", encoding="utf-8", newline="\n") as f:
        for n, text in enumerate(pages, start=1):
            f.write(f"\n===== PDF page {n} =====\n{text}\n")
    print(f"\n  wrote {out.relative_to(ROOT)}")


def element_text(element: ET.Element) -> str:
    """All text inside an element (including italics etc.), whitespace collapsed."""
    return " ".join("".join(element.itertext()).split())


def check_ecfr(path: Path) -> None:
    # Trusted government source; switch to defusedxml if inputs ever widen.
    root = ET.parse(path).getroot()
    sections = [d for d in root.iter("DIV8") if d.get("TYPE") == "SECTION"]
    tags = Counter(el.tag for section in sections for el in section.iter())
    print(f"\nSubpart L XML: {len(sections)} sections")
    print("  element tags inside sections:", dict(tags.most_common()))

    records = []
    for section in sections:
        head_element = section.find("HEAD")
        head = element_text(head_element) if head_element is not None else ""
        paragraphs = [element_text(p) for p in section.iter("P")]
        lettered = sum(1 for p in paragraphs if re.match(r"\(\w+\)", p))
        chars = sum(len(p) for p in paragraphs)
        number = section.get("N", "?")
        print(
            f"  {number:<9}{len(paragraphs):>4} paragraphs ({lettered:>2} lettered)"
            f"{chars:>8,} chars  {head[:45]}"
        )
        records.append({"section": number, "head": head, "paragraphs": paragraphs})

    out = OUT_DIR / "part135_subpartL.jsonl"
    with out.open("w", encoding="utf-8", newline="\n") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"\n  wrote {out.relative_to(ROOT)}")


def main() -> int:
    missing = [path for path in (AC_PDF, ECFR_XML) if not path.is_file()]
    for path in missing:
        print(
            f"missing: {path.relative_to(ROOT)} (run scripts/manifest.py fetch)",
            file=sys.stderr,
        )
    if missing:
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    check_ac(AC_PDF)
    check_ecfr(ECFR_XML)
    return 0


if __name__ == "__main__":
    sys.exit(main())
