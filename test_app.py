"""Self-check: run with `python test_app.py`. Prints OK if everything passes."""
import io

import app

# 1) Hard-wrapped (PDF-style) lines are re-joined; chapter headings stay on their own line.
text = 'Chapter 1\nIt was a dark\nand stormy night.\n\n"Hello."\nHe left.'
assert app.to_paragraphs(text) == ["Chapter 1", "It was a dark and stormy night.", '"Hello."', "He left."]

# 2) Web page: menu, sidebar, ads and footer are dropped; titles and story text are found.
PAGE = """<html><head><title>Site</title></head><body>
<nav><h2>Menu</h2></nav><h1>My Novel</h1><h2>Chapter 3: Rain</h2>
<div class="sidebar"><p>Buy stuff now now now now now now now now now now now now now now</p></div>
<div id="content"><p>First paragraph of the story, long enough to win.</p><p>Second paragraph.</p>
<div class="ads"><p>Ad text</p></div></div>
<footer><p>Copyright</p></footer></body></html>"""
app.fetch = lambda url: PAGE.encode()  # no real network in tests
assert app.extract_url("http://x") == ("My Novel", "Chapter 3: Rain",
                                       ["First paragraph of the story, long enough to win.", "Second paragraph."])

# 2b) A saved .html file goes through the same page parser, including non-English text.
class HtmlUpload:
    filename = "saved.html"
    def read(self):
        return ("<html><head><meta charset='utf-8'></head><body><h1>Góc Nhìn</h1><h2>Chương 1: Mở Đầu</h2>"
                "<div><p>Một câu tục ngữ nhiều người chia sẻ.</p></div></body></html>").encode("utf-8")
assert app.extract_file(HtmlUpload()) == ("Góc Nhìn", "Chương 1: Mở Đầu", ["Một câu tục ngữ nhiều người chia sẻ."])

# 2c) Chapter name found only in <title> (no chapter heading): the dropdown label must still be right.
class TitleOnly:
    filename = "Đọc Chương 4_ x.html"
    def read(self):
        return ("<html><head><meta charset='utf-8'><title>Đọc Chương 4: Tôi Chuyển Sinh | Góc Nhìn Của Tác Giả - Asura</title>"
                "</head><body><h1>Góc Nhìn Của Tác Giả</h1><div><p>Nội dung.</p></div></body></html>").encode("utf-8")
assert app.extract_file(TitleOnly())[:2] == ("Góc Nhìn Của Tác Giả", "Chương 4: Tôi Chuyển Sinh")

# 2d) File names sort by chapter number, not alphabetically (10 comes after 2).
names = ["Đọc Chương 10_ Sách [1] _ Góc", "Đọc Chương 2_ Tôi", "Đọc Chương 1_ Mở Đầu"]
assert sorted(names, key=app.chapter_number) == [names[2], names[1], names[0]]

# 3) Text file: first short line = title, next "Chapter" line = chapter name.
class Upload:
    filename = "book.txt"
    def read(self):
        return "My Book\n\nChapter 1: Start\n\nOnce upon a time.".encode()
assert app.extract_file(Upload()) == ("My Book", "Chapter 1: Start", ["Once upon a time."])

# 4) Text is escaped, so pasted "<script>" can't run in the reader.
assert app.build_items(["<script>"]) == [{"tag": "p", "text": "<script>"}]

# 5) Links to local/private addresses are refused.
try:
    app.check_public("http://127.0.0.1/x")
    raise AssertionError("private address was allowed")
except ValueError:
    pass

# 6) Whole routes work: upload gives a reader page, empty form gives an error.
client = app.app.test_client()
r = client.post("/read", data={"file": (io.BytesIO(b"My Book\n\nHello there."), "a.txt")})
assert r.status_code == 200 and b"Hello there." in r.data
assert client.post("/read", data={}).status_code == 400

# 7) Several files, uploaded in the wrong order, come out in chapter order.
multi = client.post("/read", data={"file": [
    (io.BytesIO(b"Chapter 10\n\nTen."), "chapter10.txt"),
    (io.BytesIO(b"Chapter 2\n\nTwo."), "chapter2.txt"),
]})
assert multi.status_code == 200 and multi.data.index(b'"Chapter 2"') < multi.data.index(b'"Chapter 10"')

print("OK")
