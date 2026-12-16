"""渡されたファイルの、形式の見分けと本文の取り出し（docs/research_agent_v2_spec.md 6 章）。

- 形式は中身の先頭で見分ける（拡張子と Content-Type は信じない）。対応しない形式は FileError
- 取り出しは別のプロセスで動かし、時間の上限で止める（壊れた PDF で止まらない・落ちても巻き込まれないように）
- ZIP の形（docx・xlsx）は、開く前に項目の数と展開後の大きさを確かめる（膨らむファイルを開かない）
- 取り出した本文は、引用の場所になる単位（PDF のページ・Word の見出し・表の行の範囲など）に分ける

    python -m research_agent.tools.files <ファイル> <種類> <結果の JSON>     （extract が別のプロセスとして呼ぶ）
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

MAX_BYTES = 20 * 1024 * 1024          # 1 ファイル
MAX_FILES = 10                        # 1 つの依頼のファイル数
MAX_TOTAL_BYTES = 50 * 1024 * 1024    # 1 つの依頼の合計
MAX_PDF_PAGES = 300
MAX_ROWS = 5000
ZIP_MAX_BYTES = 100 * 1024 * 1024     # 展開後の合計
ZIP_MAX_ITEMS = 5000
EXTRACT_SECONDS = 60
CHUNK_CHARS = 3000                    # テキスト・HTML の 1 単位の文字数
UNIT_CHARS = 7500                     # 1 単位の上限（長い節はここで分ける。読み取りの LLM に送るのは 8,000 字まで）
ROWS_PER_UNIT = 40                    # 表の 1 単位の行数
SUMMARY_CHARS = 2000

SCHEME = "upload://"
USER_TIER = 0                         # 利用者が渡した資料。Web の Tier（1〜5）とは別のもの

MEDIA = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv", "text": "text/plain", "html": "text/html",
    "png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp",
}
ACCEPT = [*MEDIA.values(), "text/markdown", "text/tab-separated-values"]
IMAGES = ("png", "jpeg", "webp")
TABLES = ("csv", "xlsx")


class FileError(ValueError):
    """このファイルは使えない（理由を画面に出す）。"""


@dataclass
class FileUnit:
    ref: str          # "p3" / "s2" / "Sheet1!r2-41" / "c2" / "img"
    title: str        # 「論文.pdf p.3」
    text: str


@dataclass
class FileDoc:
    file_id: str
    name: str
    kind: str                                   # document / table / image
    units: list[FileUnit] = field(default_factory=list)
    table: dict | None = None                   # {"sheet", "columns": [...], "rows": [[...], ...], "first_row": 2}
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    pages: int = 0

    def chars(self) -> int:
        return sum(len(u.text) for u in self.units)

    def info(self) -> dict:
        """画面・ゲートウェイに返す要約（本文は入れない）。"""
        return {"file_id": self.file_id, "kind": self.kind, "units": len(self.units), "chars": self.chars(),
                "pages": self.pages, "summary": self.summary, "warnings": self.warnings}

    @classmethod
    def from_dict(cls, d: dict) -> "FileDoc":
        return cls(**{**d, "units": [FileUnit(**u) for u in d.get("units", [])]})


# ---- 出典の URL ----

def is_upload(url: str) -> bool:
    return (url or "").startswith(SCHEME)


def upload_url(file_id: str, ref: str) -> str:
    return f"{SCHEME}{file_id}/{ref}"


def split_upload(url: str) -> tuple[str, str]:
    """upload://<file_id>/<ref> → (file_id, ref)。"""
    file_id, _, ref = url.removeprefix(SCHEME).partition("/")
    return file_id, ref


# ---- 形式の見分け ----

def sniff(data: bytes) -> str:
    """中身から形式を見分ける。対応しなければ FileError。"""
    if not data:
        raise FileError("ファイルが空です")
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"PK\x03\x04"):
        names = set(check_zip(data))
        if "word/document.xml" in names:
            return "docx"
        if "xl/workbook.xml" in names:
            return "xlsx"
        raise FileError("この ZIP の形式には対応していません（Word は .docx、Excel は .xlsx にしてください）")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise FileError("古い形式の Office ファイルには対応していません（.docx・.xlsx で保存し直してください）")
    text = decode(data)
    head = text[:4096].lower()
    if "<html" in head or "<!doctype html" in head:
        return "html"
    return "csv" if _delimiter(text) else "text"


def check_zip(data: bytes) -> list[str]:
    """ZIP の項目の名前。項目が多すぎる・展開すると大きすぎるものは開かない。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            items = z.infolist()
    except (zipfile.BadZipFile, NotImplementedError, OSError):
        raise FileError("ファイルが壊れているため開けません") from None
    if len(items) > ZIP_MAX_ITEMS or sum(i.file_size for i in items) > ZIP_MAX_BYTES:
        raise FileError("展開すると大きすぎるファイルは使えません")
    return [i.filename for i in items]


def decode(data: bytes) -> str:
    """文字にする（BOM → UTF-8 → CP932 の順）。文字として読めなければ FileError。"""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp932")
    for enc in encodings:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise FileError("この形式には対応していません")


def _delimiter(text: str) -> str:
    """表（CSV・TSV）なら区切りの文字、そうでなければ空。見出しの行と、次の数行の列の数がそろうものだけを表とみなす。"""
    lines = [line for line in text.splitlines() if line.strip()][:12]
    if len(lines) < 2:
        return ""
    for d in ("\t", ","):
        widths = [len(r) for r in csv.reader(lines, delimiter=d)]
        if widths[0] >= 2 and len(set(widths)) == 1:
            return d
    return ""


# ---- 取り出し（別のプロセスの中で動く） ----

def _cut(ref: str, title: str, text: str) -> list[FileUnit]:
    """長い単位を UNIT_CHARS で分ける（読み取りの LLM に送る長さに収める）。"""
    text = text.strip()
    if not text:
        return []
    if len(text) <= UNIT_CHARS:
        return [FileUnit(ref, title, text)]
    parts = [text[i:i + UNIT_CHARS] for i in range(0, len(text), UNIT_CHARS)]
    return [FileUnit(f"{ref}.{i}", f"{title}（{i}/{len(parts)}）", p) for i, p in enumerate(parts, 1)]


def _chunks(name: str, text: str) -> list[FileUnit]:
    """3,000 字ごとの区切り。なるべく行の終わりで切る。"""
    units, rest = [], text.strip()
    while rest:
        cut = len(rest) if len(rest) <= CHUNK_CHARS else (rest.rfind("\n", CHUNK_CHARS // 2, CHUNK_CHARS) + 1 or CHUNK_CHARS)
        if part := rest[:cut].strip():
            units.append(FileUnit(f"c{len(units) + 1}", f"{name} {len(units) + 1}", part))
        rest = rest[cut:]
    return units


def _pdf(path: Path, name: str, doc: FileDoc) -> None:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(path)
    try:
        doc.pages = len(pdf)
        empty = 0
        for i in range(min(len(pdf), MAX_PDF_PAGES)):
            page = pdf[i]
            textpage = page.get_textpage()
            text = textpage.get_text_bounded().replace("\r\n", "\n").replace("\x00", "")
            textpage.close()
            page.close()
            if units := _cut(f"p{i + 1}", f"{name} p.{i + 1}", text):
                doc.units += units
            else:
                empty += 1
    finally:
        pdf.close()
    if doc.pages > MAX_PDF_PAGES:
        doc.warnings.append(f"{doc.pages} ページのうち、先頭の {MAX_PDF_PAGES} ページだけを読みました")
    if not doc.units:
        raise FileError("この PDF からは文字を取り出せません（スキャンした画像の PDF は読めません）")
    if empty:
        doc.warnings.append(f"{empty} ページは文字を取り出せませんでした")


def _docx(path: Path, name: str, doc: FileDoc) -> None:
    from docx import Document                       # lxml の resolve_entities=False で開く（python-docx の既定）
    from docx.table import Table

    sections: list[tuple[str, list[str]]] = [("", [])]
    for block in Document(str(path)).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                sections[-1][1].append(" | ".join(dict.fromkeys(c for c in cells if c)))
        elif (block.style is not None and (block.style.name or "").startswith(("Heading", "Title", "見出し"))) and block.text.strip():
            sections.append((block.text.strip(), [block.text.strip()]))
        elif block.text.strip():
            sections[-1][1].append(block.text.strip())
    n = 0
    for heading, lines in sections:
        if not (text := "\n".join(x for x in lines if x)):
            continue
        n += 1
        doc.units += _cut(f"s{n}", f"{name} {heading[:30] or n}", text)


def _rows_to_units(name: str, sheet: str, columns: list[str], rows: list[list[str]]) -> list[FileUnit]:
    """表の行を「列名: 値」の文にして、ROWS_PER_UNIT 行ずつの単位にする。行番号は元のファイルの番号（見出しが 1 行目）。"""
    prefix, label = (f"{safe_sheet(sheet)}!", f"{name} {sheet}") if sheet else ("", name)
    units = []
    for i in range(0, len(rows), ROWS_PER_UNIT):
        part = rows[i:i + ROWS_PER_UNIT]
        text = "\n".join(row_text(columns, r) for r in part)
        units += _cut(f"{prefix}r{i + 2}-{i + 1 + len(part)}", f"{label} {i + 2}〜{i + 1 + len(part)} 行", text)
    return units


def safe_sheet(sheet: str) -> str:
    """出典の URL に入れるシートの名前（URL の区切りになる文字を除く）。"""
    return re.sub(r"[\s#?%/;&()（）<>]", "_", sheet)


def row_text(columns: list[str], row: list[str]) -> str:
    return "、".join(f"{c}: {v}" for c, v in zip(columns, row) if v)


def _table(raw: list[list[str]], sheet: str, name: str, doc: FileDoc) -> None:
    rows = [[str(v).strip() for v in r] for r in raw if any(str(v).strip() for v in r)]
    if len(rows) < 2:
        return
    head, body = rows[0], rows[1:]
    width = max(i + 1 for r in rows for i, v in enumerate(r) if v)
    columns = [(head[i] if i < len(head) else "") or f"列{i + 1}" for i in range(width)]
    if len(body) > MAX_ROWS:
        doc.warnings.append(f"{sheet or name}: {len(body)} 行のうち、先頭の {MAX_ROWS} 行だけを読みました")
        body = body[:MAX_ROWS]
    body = [(r + [""] * width)[:width] for r in body]
    doc.units += _rows_to_units(name, sheet, columns, body)
    if doc.table is None:
        doc.table = {"sheet": sheet, "columns": columns, "rows": body, "first_row": 2}


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return str(v).replace("\n", " ")


def _xlsx(path: Path, name: str, doc: FileDoc) -> None:
    from openpyxl import load_workbook              # defusedxml が入っていれば、それで XML を読む

    stream = path.open("rb")                        # 名前で渡すと、拡張子が .xlsx でないだけで断られる
    book = load_workbook(stream, read_only=True, data_only=True)
    try:
        for sheet in book.worksheets:
            raw = []
            for row in sheet.iter_rows(values_only=True):
                raw.append([_cell(v) for v in row])
                if len(raw) > MAX_ROWS + 1:
                    break
            _table(raw, sheet.title, name, doc)
    finally:
        book.close()
        stream.close()


def extract_now(path: Path, kind: str, name: str, file_id: str) -> FileDoc:
    """取り出しの本体（extract が別のプロセスで呼ぶ）。"""
    doc = FileDoc(file_id, name, "image" if kind in IMAGES else "table" if kind in TABLES else "document")
    if kind == "pdf":
        _pdf(path, name, doc)
    elif kind == "docx":
        _docx(path, name, doc)
    elif kind == "xlsx":
        _xlsx(path, name, doc)
    elif kind in IMAGES:
        from PIL import Image

        with Image.open(path) as im:                # 壊れた画像はここで断る。中身は調べるときに vision のモデルで読む
            im.verify()
            doc.summary = f"画像 {im.width}×{im.height}"
        return doc
    else:
        text = decode(path.read_bytes())
        if kind == "csv":
            rows = csv.reader(io.StringIO(text), delimiter=_delimiter(text) or ",")
            _table([r for _, r in zip(range(MAX_ROWS + 2), rows)], "", name, doc)
        elif kind == "html":
            import trafilatura

            doc.units = _chunks(name, trafilatura.extract(text, include_comments=False, include_tables=True) or "")
        else:
            doc.units = _chunks(name, re.sub(r"\n{3,}", "\n\n", text))
    if not doc.units:
        raise FileError("このファイルからは文字を取り出せません")
    doc.summary = summary_of(doc)
    return doc


def summary_of(doc: FileDoc) -> str:
    """計画に渡す要約。表は列名と先頭の行、ほかは先頭の文字。"""
    if doc.table:
        t = doc.table
        lines = ["列: " + "、".join(t["columns"]), f"行の数: {len(t['rows'])}"]
        lines += [f"{i}. {row_text(t['columns'], r)}" for i, r in enumerate(t["rows"][:20], 1)]
        return "\n".join(lines)[:SUMMARY_CHARS]
    return "\n".join(u.text for u in doc.units[:5])[:SUMMARY_CHARS]


def extract(path: Path, kind: str, name: str, file_id: str, timeout: float = EXTRACT_SECONDS) -> FileDoc:
    """別のプロセスで取り出す。時間を超えたら止める。失敗は FileError（理由つき）。"""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.json"
        try:
            r = subprocess.run([sys.executable, "-m", "research_agent.tools.files", str(path), kind, str(out)],
                               input=json.dumps({"name": name, "file_id": file_id}).encode(), timeout=timeout,
                               capture_output=True)
        except subprocess.TimeoutExpired:
            raise FileError(f"取り出しが {timeout:.0f} 秒で終わらなかったため、このファイルは読めませんでした") from None
        if r.returncode != 0 or not out.exists():
            log.warning("file extraction failed (%s): %s", kind, r.stderr.decode(errors="replace")[-500:])
            raise FileError("ファイルが壊れているか、対応していない内容のため読めませんでした")
        data = json.loads(out.read_text(encoding="utf-8"))
    if "error" in data:
        raise FileError(data["error"])
    return FileDoc.from_dict(data)


def _main(argv: list[str]) -> int:
    path, kind, out = Path(argv[0]), argv[1], Path(argv[2])
    meta = json.loads(sys.stdin.buffer.read() or b"{}")
    try:
        data = asdict(extract_now(path, kind, meta.get("name", ""), meta.get("file_id", "")))
    except FileError as e:
        data = {"error": str(e)}
    out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return 0


# ---- エージェントの置き場 ----

def safe_file_id(file_id: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{32}", file_id or ""))


class FileStore:
    """エージェントが受け取ったファイルと取り出しの結果（<dir>/<file_id>.bin・.json）。"""

    def __init__(self, dir_: Path) -> None:
        self.dir = dir_

    def add(self, file_id: str, name: str, data: bytes) -> FileDoc:
        if not safe_file_id(file_id):
            raise FileError("ファイルの id が正しくありません")
        if len(data) > MAX_BYTES:
            raise FileError(f"1 ファイルは {MAX_BYTES // 1024 // 1024} MB までです")
        kind = sniff(data)
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{file_id}.bin"
        path.write_bytes(data)
        try:
            doc = extract(path, kind, name, file_id)
        except FileError:
            path.unlink(missing_ok=True)
            raise
        self.save(doc, MEDIA[kind])
        return doc

    def save(self, doc: FileDoc, media_type: str = "") -> None:
        meta = {"media_type": media_type or self.media_type(doc.file_id), "doc": asdict(doc)}
        (self.dir / f"{doc.file_id}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def _meta(self, file_id: str) -> dict | None:
        if not safe_file_id(file_id):
            return None
        try:
            return json.loads((self.dir / f"{file_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def media_type(self, file_id: str) -> str:
        return (self._meta(file_id) or {}).get("media_type", "")

    def get(self, file_id: str) -> FileDoc | None:
        meta = self._meta(file_id)
        return FileDoc.from_dict(meta["doc"]) if meta else None

    def bytes(self, file_id: str) -> bytes:
        return (self.dir / f"{file_id}.bin").read_bytes()

    def delete(self, file_id: str) -> None:
        if safe_file_id(file_id):
            for suffix in (".bin", ".json"):
                (self.dir / f"{file_id}{suffix}").unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
