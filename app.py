"""Novel Reader: give it a chapter URL or a .txt/.pdf/.docx file, get a clean reading page.

Every input goes through the same three steps:
  1. EXTRACT  -> (title, chapter, list of paragraph strings)
  2. FORMAT   -> to_html() turns the paragraphs into <p> / <h2> tags
  3. RENDER   -> reader.html shows them
"""
import io
import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from docx import Document
from flask import Flask, render_template, request
from pypdf import PdfReader

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # Flask rejects uploads over 20 MB

# Some sites block the default "python-requests" User-Agent, so we pretend to be a browser.
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120 Safari/537.36"}

# Lines that look like "Chapter 12", "Chương 3", "第十二章"... Add your language's word here.
CHAPTER_RE = re.compile(r"^\s*(chapter|chương|episode|prologue|epilogue)\b|^\s*第.{1,9}章", re.I)

# Finds "Chapter 5: Name" inside longer text, such as "Read Chapter 5: Name | Book | Site".
CHAPTER_IN_TEXT = re.compile(r"(chapter|chương|episode)\s*\d+.*|第.{1,9}章.*", re.I)

# Whole CSS class names / ids that almost always mean "not story text".
JUNK_RE = re.compile(r"^(ads?|ad[-_]\w+|advert\w*|adsbygoogle|sidebar|comments?|share|"
                     r"related|navbar|menu|footer|popup|banner)$", re.I)

# A line ending with one of these finishes a sentence (used to re-join hard-wrapped lines).
SENTENCE_END = ".!?\"'”’…。！？"


# ---------------------------------------------------------------- web pages

def check_public(url):
    """Refuse links to private/local addresses, so the app can't be used to poke your own network."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Enter a full link starting with http:// or https://")
    for info in socket.getaddrinfo(parts.hostname, None):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("That link points to a private address.")


def fetch(url):
    """Download a page. Redirects are followed by hand so every hop gets checked."""
    for _ in range(5):
        check_public(url)
        r = requests.get(url, headers=HEADERS, timeout=10, allow_redirects=False)
        if not r.is_redirect:
            r.raise_for_status()
            return r.content  # shortcut: no response size cap, add one if you host this publicly
        url = urljoin(url, r.headers["Location"])
    raise ValueError("Too many redirects.")


def extract_url(url):
    return parse_html(fetch(url), urlparse(url).hostname)


def parse_html(data, fallback_title):
    """HTML bytes -> (title, chapter, paragraphs). Shared by links and uploaded .html files."""
    # Pass bytes (not text) so BeautifulSoup detects the page's real encoding.
    soup = BeautifulSoup(data, "html.parser")

    # 1) Throw away page furniture: scripts, menus, footers, sidebars, ads.
    for tag in soup(["script", "style", "nav", "footer", "aside", "form", "iframe", "noscript"]):
        tag.extract()
    for tag in soup.find_all(class_=JUNK_RE) + soup.find_all(id=JUNK_RE):
        tag.extract()

    # 2) Titles: prefer a heading that says "Chapter ..."; the next heading is the book title.
    # shortcut: a site-logo <h1> can be mistaken for the book title, add a per-site rule if so
    heads = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])]
    heads = [h for h in heads if h]
    # Many sites keep the chapter name only in <title> ("Read Chapter 5: Name | Book | Site").
    from_title = ""
    for part in re.split(r"\s[|\-–—•·]\s", soup.title.get_text(" ", strip=True) if soup.title else ""):
        m = CHAPTER_IN_TEXT.search(part)
        if m:
            from_title = m.group().strip()
            break
    chapter = next((h for h in heads if CHAPTER_RE.match(h)), from_title or (heads[0] if heads else ""))
    title = next((h for h in heads if h != chapter), "") \
        or (soup.title.get_text(strip=True) if soup.title else fallback_title)

    # 3) Body: the story is the element holding the most <p> text directly inside it.
    # shortcut: sites that separate paragraphs with <br> instead of <p> aren't supported
    box = max(soup.find_all(True), default=None,
              key=lambda t: sum(len(p.get_text()) for p in t.find_all("p", recursive=False)))
    paras = [p.get_text(" ", strip=True) for p in box.find_all("p")] if box else []
    return title, chapter, [p for p in paras if p and p not in (title, chapter)]


# ---------------------------------------------------------------- uploaded files

def is_heading(p):
    return len(p) < 100 and bool(CHAPTER_RE.match(p))


def to_paragraphs(text):
    """Raw text -> list of paragraphs.

    A blank line always starts a new paragraph. Inside a block, lines are glued together
    until one ends a sentence, which repairs the hard-wrapped lines PDFs produce.
    """
    paras = []
    for block in re.split(r"\n\s*\n", text):
        buf = ""
        for line in block.splitlines():
            line = line.strip()
            if not line:
                continue
            if CHAPTER_RE.match(line):  # a chapter heading is never merged into its neighbours
                if buf:
                    paras.append(buf)
                    buf = ""
                paras.append(line)
                continue
            buf = f"{buf} {line}".strip()
            if line[-1] in SENTENCE_END:
                paras.append(buf)
                buf = ""
        if buf:
            paras.append(buf)
    return paras


def extract_file(f):
    ext = Path(f.filename).suffix.lower()
    data = f.read()
    if ext in (".html", ".htm"):  # a saved web page is parsed exactly like a downloaded one
        return parse_html(data, Path(f.filename).stem)
    if ext == ".txt":
        # shortcut: assumes UTF-8; other encodings show as �, use the chardet library if that bites
        text = data.decode("utf-8-sig", errors="replace")
    elif ext == ".pdf":
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    elif ext == ".docx":
        text = "\n\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    else:
        raise ValueError("Please upload a .txt, .pdf, .docx or .html file.")

    paras = to_paragraphs(text)
    title = chapter = ""
    # A short first line that isn't a chapter heading or a sentence is the book title...
    if paras and len(paras[0]) < 100 and not CHAPTER_RE.match(paras[0]) \
            and paras[0][-1] not in SENTENCE_END:
        title = paras.pop(0)
    # ...and a "Chapter ..." line right after it is the chapter name.
    if paras and is_heading(paras[0]):
        chapter = paras.pop(0)
    return title or Path(f.filename).stem, chapter, paras


# ---------------------------------------------------------------- formatting + routes

def build_items(paras):
    """Paragraphs -> [{"tag", "text"}]. The browser inserts this text as plain text, so pasted HTML can't run."""
    return [{"tag": "h2" if is_heading(p) else "p", "text": p} for p in paras]


def chapter_number(*texts):
    """'Chapter 12: Rain' -> 12. Tries each text in turn (chapter name, then file name)."""
    for t in texts:
        m = re.search(r"(?:chapter|chương|episode)\s*(\d+)", t, re.I) or re.search(r"\d+", t)
        if m:
            return int(m.group(m.lastindex or 0))
    return float("inf")


@app.get("/")
def home():
    return render_template("index.html")


@app.post("/read")
def read():
    url = request.form.get("url", "").strip()
    files = [f for f in request.files.getlist("file") if f.filename]  # one or many files
    try:
        chapters = []  # each entry: (label, book title, paragraphs, sort name)
        if files:
            for f in files:
                title, chapter, paras = extract_file(f)
                if not paras:
                    raise ValueError(f"No readable text found in {f.filename}. Scanned PDFs need OCR, "
                                     "and some sites build their pages with JavaScript.")
                chapters.append((chapter or Path(f.filename).stem, title, paras, f.filename))
        elif url:
            title, chapter, paras = extract_url(url)
            if not paras:
                raise ValueError("No readable text found. Some sites build their pages with JavaScript, "
                                 "which this app can't run.")
            chapters.append((chapter or title, title, paras, url))
        else:
            raise ValueError("Paste a link or choose one or more files first.")
    except Exception as e:  # show any failure on the home page instead of a crash page
        return render_template("index.html", error=str(e)), 400

    # Reading order: chapter number first, then file name, whatever order the files were picked in.
    chapters.sort(key=lambda c: (chapter_number(c[0], c[3]), c[3]))
    data = [{"title": t, "chapter": label, "items": build_items(p)} for label, t, p, _ in chapters]
    return render_template("reader.html", chapters=data)


if __name__ == "__main__":
    app.run(debug=True)
