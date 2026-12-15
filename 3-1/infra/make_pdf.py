#!/usr/bin/env python3
"""문서 3개(.md)를 pdf/ 폴더의 PDF로 바꾼다. 문서를 고친 뒤 다시 실행한다: python3 infra/make_pdf.py
문서에서 쓰는 문법(제목·표·목록·코드·인용·이미지·링크·굵게)만 처리한다. 필요: macOS의 Google Chrome"""
import html, pathlib, re, subprocess, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CSS = """body{font-family:-apple-system,"Apple SD Gothic Neo",sans-serif;font-size:10.5pt;line-height:1.5;color:#222}
h1{font-size:18pt}h2{font-size:14pt;border-bottom:1px solid #ccc;margin-top:20px}h3{font-size:12pt}
table{border-collapse:collapse;width:100%;font-size:9pt}th,td{border:1px solid #bbb;padding:3px 6px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
th{background:#f2f2f2}pre{background:#f6f6f6;padding:8px;font-size:8.5pt;white-space:pre-wrap}code{background:#f6f6f6;font-size:.92em}
img{max-width:100%;border:1px solid #ddd;page-break-inside:avoid}blockquote{border-left:3px solid #ccc;margin:6px 0;padding-left:10px}
@page{size:A4;margin:14mm}"""


def inline(text):
    codes = []
    def keep(m):
        codes.append("<code>" + html.escape(m.group(1)) + "</code>")
        return "\x00%d\x00" % (len(codes) - 1)
    text = re.sub(r"`([^`]*)`", keep, text)
    text = html.escape(text, quote=False).replace("&lt;br&gt;", "<br>")
    text = re.sub(r"!\[([^\]]*)\]\(([^)]*)\)", lambda m: '<img alt="%s" src="%s">' % (m[1], (ROOT / m[2]).as_uri()), text)
    text = re.sub(r"\[((?:[^\[\]]|\x00\d+\x00)*)\]\(([^)]*)\)", r"\1", text)  # PDF에서는 링크 글자(파일 경로)만 남긴다
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m[1])], text)


def convert(md):
    out, lines, i = [], md.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            body = []
            i += 1
            while not lines[i].startswith("```"):
                body.append(lines[i]); i += 1
            out.append("<pre>" + html.escape("\n".join(body)) + "</pre>")
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in re.split(r"(?<!\\)\|", lines[i].strip())[1:-1]]); i += 1
            i -= 1
            head, body = rows[0], rows[2:]
            out.append("<table><tr>" + "".join("<th>%s</th>" % inline(c) for c in head) + "</tr>"
                       + "".join("<tr>" + "".join("<td>%s</td>" % inline(c) for c in r) + "</tr>" for r in body) + "</table>")
        elif re.match(r"#{1,4} ", line):
            n = len(line) - len(line.lstrip("#"))
            out.append("<h%d>%s</h%d>" % (n, inline(line[n + 1:]), n))
        elif re.match(r"\s*(-|\d+\.) ", line):
            tag = "ol" if re.match(r"\s*\d+\.", line) else "ul"
            items = []
            while i < len(lines) and re.match(r"\s*(-|\d+\.) ", lines[i]):
                items.append("<li>" + inline(re.sub(r"^\s*(-|\d+\.) ", "", lines[i])) + "</li>"); i += 1
            i -= 1
            out.append("<%s>%s</%s>" % (tag, "".join(items), tag))
        elif line.startswith(">"):
            out.append("<blockquote>" + inline(line.lstrip("> ")) + "</blockquote>")
        elif line.strip() and line.strip() != "---":
            out.append("<p>" + inline(line) + "</p>")
        i += 1
    return "\n".join(out)


(ROOT / "pdf").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    for name in ("비교분석보고서", "설계문서", "한계기록서"):
        page = pathlib.Path(tmp) / (name + ".html")
        page.write_text('<!doctype html><html lang="ko"><meta charset="utf-8"><title>%s</title><style>%s</style><body>%s</body></html>'
                        % (name, CSS, convert((ROOT / (name + ".md")).read_text())), encoding="utf-8")
        target = ROOT / "pdf" / (name + ".pdf")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        "--user-data-dir=" + tmp + "/profile", "--print-to-pdf=" + str(target), page.as_uri()],
                       check=True, capture_output=True, timeout=120)
        print("wrote", target.relative_to(ROOT), target.stat().st_size // 1024, "KB")
