"""Render docs/report/report.md to docs/report/report.pdf (reportlab only; no network).

Supports titles, headings, bullets, pipe tables, bold, code spans, images, {{ARCH_FIGURE}} and {{PAGE_BREAK}}.
"""

from __future__ import annotations

import re
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "report" / "report.md"
OUT = ROOT / "docs" / "report" / "report.pdf"

styles = getSampleStyleSheet()
BODY = ParagraphStyle("body", parent=styles["BodyText"], fontSize=9, leading=11.5, spaceAfter=3)
BULLET = ParagraphStyle("bullet", parent=BODY, leftIndent=10, bulletIndent=2)
H1 = ParagraphStyle("h1", parent=styles["Title"], fontSize=16, leading=19, spaceAfter=4)
H2 = ParagraphStyle(
    "h2",
    parent=styles["Heading2"],
    fontSize=11.5,
    leading=14,
    spaceBefore=7,
    spaceAfter=3,
    textColor=colors.HexColor("#3730a3"),
)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=8, leading=9.5, spaceAfter=0)


def inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`(.+?)`", r'<font face="Courier" size="8">\1</font>', text)
    return re.sub(r"(?<![\w*])_(.+?)_(?![\w*])", r"<i>\1</i>", text)


def architecture() -> Drawing:
    d = Drawing(180 * mm, 62 * mm)
    boxes = {
        "UI": (2, 48, 22),
        "Gateway": (30, 48, 30),
        "Orchestrator": (68, 48, 36),
        "Agents": (112, 48, 30),
        "Scorer": (148, 48, 26),
        "Scouts": (2, 26, 22),
        "Tool layer": (30, 26, 30),
        "Knowledge base": (68, 26, 36),
        "Verdict": (112, 26, 30),
        "AgentOps": (148, 26, 26),
        "Internet": (30, 4, 30),
        "Postgres / Redis / Qdrant": (68, 4, 50),
    }
    pos = {n: ((x + w / 2) * mm, (y + 5.5) * mm) for n, (x, y, w) in boxes.items()}
    links = [
        ("UI", "Gateway"),
        ("Gateway", "Orchestrator"),
        ("Orchestrator", "Agents"),
        ("Agents", "Scorer"),
        ("Orchestrator", "Knowledge base"),
        ("Orchestrator", "Verdict"),
        ("Orchestrator", "AgentOps"),
        ("Scouts", "Tool layer"),
        ("Tool layer", "Internet"),
        ("Knowledge base", "Postgres / Redis / Qdrant"),
    ]
    for a, b in links:  # lines first, so the boxes sit on top of them
        d.add(Line(*pos[a], *pos[b], strokeColor=colors.HexColor("#64748b"), strokeWidth=0.8))
    for name, (x, y, w) in boxes.items():
        d.add(
            Rect(
                x * mm,
                y * mm,
                w * mm,
                11 * mm,
                rx=2,
                ry=2,
                fillColor=colors.HexColor("#eef2ff"),
                strokeColor=colors.HexColor("#4f46e5"),
            )
        )
        d.add(String((x + w / 2) * mm, (y + 4) * mm, name, textAnchor="middle", fontSize=7.5))
    d.add(
        String(
            2 * mm,
            1 * mm,
            "Figure 1. Main calls (scouts write to the KB); only the tool layer reaches the internet.",
            fontSize=7,
            fillColor=colors.HexColor("#475569"),
        )
    )
    return d


def table(rows: list[list[str]]) -> Table:
    data = [[Paragraph(inline(c), CELL) for c in r] for r in rows]
    cols = len(rows[0])
    t = Table(data, colWidths=[(180 * mm) / cols] * cols, repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return t


def figure(caption: str, rel: str) -> object:
    path = ROOT / rel
    if not path.exists():
        print(f"warning: missing image {rel}")
        return Paragraph(inline(f"[missing screenshot: {caption}]"), BODY)
    w, h = ImageReader(str(path)).getSize()
    width = min(150 * mm, 180 * mm)
    height = min(width * h / w, 95 * mm)
    width = height * w / h
    cap = ParagraphStyle("cap", parent=BODY, fontSize=8, textColor=colors.HexColor("#475569"), spaceAfter=6)
    return KeepTogether([Image(str(path), width=width, height=height), Paragraph(inline(caption), cap)])


def cover_page() -> list:
    title_s = ParagraphStyle(
        "cover_title", parent=H1, fontSize=22, leading=27, alignment=1, textColor=colors.HexColor("#1e1b4b")
    )
    sub_s = ParagraphStyle(
        "cover_sub", parent=BODY, fontSize=12, leading=16, alignment=1, textColor=colors.HexColor("#4338ca")
    )
    meta_s = ParagraphStyle("cover_meta", parent=BODY, fontSize=10.5, leading=15, alignment=1)
    box_s = ParagraphStyle("cover_box", parent=BODY, fontSize=10, leading=14, alignment=1)
    members_table = Table(
        [
            [
                Paragraph("<b>Team Member</b>", box_s),
                Paragraph("<b>Roll Number</b>", box_s),
                Paragraph("<b>GitHub Account</b>", box_s),
            ],
            [
                Paragraph("Abdul Mannan", box_s),
                Paragraph("i24-3038", box_s),
                Paragraph("MannanJaffery", box_s),
            ],
            [
                Paragraph("Zain Sheraz", box_s),
                Paragraph("i24-3115", box_s),
                Paragraph("zain10sheraz", box_s),
            ],
        ],
        colWidths=[60 * mm, 45 * mm, 55 * mm],
    )
    members_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return [
        Spacer(1, 38 * mm),
        Paragraph("CS4032 Software Construction and Development", sub_s),
        Spacer(1, 6 * mm),
        Paragraph("<b>Ideon: Multi-Agent Go / No-Go Validator for Student Project Ideas</b>", title_s),
        Spacer(1, 14 * mm),
        Paragraph("<b>Project Team Members</b>", meta_s),
        Spacer(1, 4 * mm),
        members_table,
        Spacer(1, 16 * mm),
        Paragraph("Department of Computer Science", meta_s),
        Paragraph("December 2026", meta_s),
        Spacer(1, 6 * mm),
        Paragraph(
            "Repository: <font face='Courier' size='9'>https://github.com/MannanJaffery/Ideon</font>",
            meta_s,
        ),
        PageBreak(),
    ]


def build() -> None:
    story: list = []
    pending: list[list[str]] = []

    def flush() -> None:
        if pending:
            story.extend([table(list(pending)), Spacer(1, 4)])
            pending.clear()

    for raw in SRC.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not all(set(c) <= {"-", " "} for c in cells):
                pending.append(cells)
            continue
        flush()
        if not line:
            continue
        img = re.match(r"!\[(.*)\]\((.+)\)$", line)
        if line == "{{COVER_PAGE}}":
            story.extend(cover_page())
        elif line == "{{PAGE_BREAK}}":
            story.append(PageBreak())
        elif img:
            story.append(figure(img.group(1), img.group(2)))
        elif line == "{{ARCH_FIGURE}}":
            story.append(architecture())
        elif line.startswith("### "):
            h3 = ParagraphStyle(
                "h3",
                parent=BODY,
                fontSize=9.8,
                leading=12.5,
                spaceBefore=4,
                spaceAfter=2,
                textColor=colors.HexColor("#1e293b"),
            )
            story.append(Paragraph(f"<b>{inline(line[4:])}</b>", h3))
        elif line.startswith("## "):
            story.append(Paragraph(inline(line[3:]), H2))
        elif line.startswith("# "):
            story.append(Paragraph(inline(line[2:]), H1))
        elif line.startswith("- "):
            story.append(Paragraph(inline(line[2:]), BULLET, bulletText="\u2022"))
        else:
            story.append(Paragraph(inline(line), BODY))
    flush()

    def draw_page_chrome(canvas, doc_obj) -> None:
        canvas.saveState()
        w, h = A4
        margin = 8 * mm
        # Crisp outer border + subtle inner accent border
        canvas.setStrokeColor(colors.HexColor("#3730a3"))
        canvas.setLineWidth(1.0)
        canvas.rect(margin, margin, w - 2 * margin, h - 2 * margin)
        canvas.setStrokeColor(colors.HexColor("#c7d2fe"))
        canvas.setLineWidth(0.4)
        inner = margin + 1.2 * mm
        canvas.rect(inner, inner, w - 2 * inner, h - 2 * inner)
        # Header
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawString(15 * mm, h - 11.5 * mm, "Ideon — CS4032 Semester Project Report")
        canvas.drawRightString(
            w - 15 * mm, h - 11.5 * mm, "Abdul Mannan (i24-3038)  |  Zain Sheraz (i24-3115)"
        )
        # Footer
        canvas.drawString(15 * mm, 10.5 * mm, "GitHub: MannanJaffery/Ideon")
        canvas.drawRightString(w - 15 * mm, 10.5 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(OUT),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=16 * mm,
        bottomMargin=15 * mm,
        title="Ideon — CS4032 Semester Project Report",
    )
    doc.build(story, onFirstPage=draw_page_chrome, onLaterPages=draw_page_chrome)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    build()
