"""Read a review export and strip personal data before anything else sees it."""
import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime

ALIASES = {
    "rating": ("rating", "star rating", "stars", "score"),
    "title": ("title", "review title", "subject"),
    "text": ("text", "review text", "review", "content", "body", "comment"),
    "date": ("date", "review submit date and time", "review last update date and time",
             "submitted", "created", "at", "updated"),
}
FORMATS = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%d/%m/%Y", "%d-%m-%Y", "%b %d, %Y", "%B %d, %Y")
MAX_ROWS = 20_000

CAP = r"(?!(?:Groww|Team|Google|Play|Store)\b)[A-Z][A-Za-z]+"
NAME = rf"{CAP}(?:\s+{CAP}){{0,2}}"
PII = [
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (re.compile(r"\S+(?:\s+\S+)?\s+(?:at|\(at\)|\[at\])\s+\w+\s+(?:dot|\(dot\)|\[dot\])\s+\w+", re.I), "[email]"),
    (re.compile(r"[\w.-]{2,}@[a-z]{2,}\b", re.I), "[upi]"),
    (re.compile(r"https?://\S+|www\.\S+", re.I), "[link]"),
    (re.compile(r"(?<!\w)@\w{2,}"), "[handle]"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "[ip]"),
    # Any token of 8+ characters mixing letters with 4+ digits: PAN, UTR, device and account IDs.
    (re.compile(r"\b(?=\w*[A-Za-z])(?=(?:\w*\d){4})\w{8,}\b"), "[id]"),
    (re.compile(r"\b(?:ticket|token|account|client|order|folio|ref(?:erence)?)\s*(?:id|no\.?|number)?\s*[:#-]?\s*[A-Z]*\d{4,}\w*", re.I), "[id]"),
    (re.compile(r"(?<![\w.,])\+?\d(?:[\s./-]?\d){5,}(?!\w)"), "[number]"),
    (re.compile(r"\b(my name(?: is|'s)?|myself)\s+(?!and\b|but\b|is\b)[a-z]+(?:\s+(?!and\b|but\b|from\b|i\b|is\b|the\b)[a-z]+){0,2}", re.I), r"\1 [name]"),
    (re.compile(rf"\b([Ii] am|[Ii]'m|I AM)\s+{NAME}"), r"\1 [name]"),
    (re.compile(rf"\b([Tt]his is)\s+{CAP}\s+{CAP}"), r"\1 [name]"),
    (re.compile(r"\b(mr|mrs|ms|miss|dr|shri|smt)\b\.?\s+[a-z]+", re.I), r"\1 [name]"),
    (re.compile(rf"\b((?i:executive|agent|manager|representative|named|spoke (?:to|with)))\s+{NAME}"), r"\1 [name]"),
    (re.compile(rf"((?i:regards|thanks|thank you|sincerely)[\s,.-]*){NAME}\s*\.?\s*$"), r"\1[name]"),
    (re.compile(rf"([-–—~]\s*){NAME}\s*$"), r"\1[name]"),
]


class ExportError(ValueError):
    """The upload cannot be used; the message is safe to show."""


@dataclass(frozen=True)
class Review:
    date: date
    rating: int
    title: str
    text: str

    @property
    def full(self) -> str:
        return f"{self.title}. {self.text}" if self.title else self.text


def scrub(s: str) -> str:
    for rx, sub in PII:
        s = rx.sub(sub, s)
    return re.sub(r"\s+", " ", s).strip()


def _decode(raw: bytes) -> str:
    # Play Console exports are UTF-16; most others are UTF-8.
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig",)
    for enc in encodings:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    raise ExportError("The file is not readable text. Save it as a UTF-8 CSV and try again.")


def _date(s: str) -> date | None:
    s = s.strip()
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for f in FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def parse_csv(raw: bytes) -> tuple[list[Review], int]:
    """Return (reviews, rows skipped). Any column other than the four fields is ignored."""
    try:
        reader = csv.DictReader(io.StringIO(_decode(raw)))
        headers = {(h or "").strip().lower(): h for h in reader.fieldnames or []}
        cols = {k: next((headers[a] for a in names if a in headers), None) for k, names in ALIASES.items()}
        missing = [k for k in ("rating", "text", "date") if not cols[k]]
        if missing:
            raise ExportError(f"Missing column(s): {', '.join(missing)}. Needed: date, rating, text (title is optional).")
        out, skipped, seen = [], 0, set()
        for n, row in enumerate(reader):
            if n >= MAX_ROWS:
                raise ExportError(f"The file has more than {MAX_ROWS:,} rows.")
            text = scrub(row.get(cols["text"]) or "")
            d = _date(row.get(cols["date"]) or "")
            m = re.fullmatch(r"\s*([1-5])(?:\.0+)?\s*", row.get(cols["rating"]) or "")
            title = scrub(row.get(cols["title"]) or "") if cols["title"] else ""
            if not (text and d and m) or (d, m[1], text) in seen:
                skipped += 1
                continue
            seen.add((d, m[1], text))
            out.append(Review(d, int(m[1]), title, text))
    except csv.Error as e:
        raise ExportError("The CSV could not be parsed.") from e
    if not out:
        raise ExportError("No usable reviews found in the file.")
    return out, skipped
