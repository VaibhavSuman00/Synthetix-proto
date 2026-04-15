from __future__ import annotations

import io
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

try:
    from docx import Document  # type: ignore
    from docx.enum.table import WD_TABLE_ALIGNMENT  # type: ignore
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore
    from docx.oxml import OxmlElement  # type: ignore
    from docx.oxml.ns import qn  # type: ignore
    from docx.shared import Inches, Pt, RGBColor  # type: ignore
except Exception:  # pragma: no cover
    Document = None  # type: ignore
    WD_TABLE_ALIGNMENT = None  # type: ignore
    WD_ALIGN_PARAGRAPH = None  # type: ignore
    OxmlElement = None  # type: ignore
    qn = None  # type: ignore
    Inches = None  # type: ignore
    Pt = None  # type: ignore
    RGBColor = None  # type: ignore

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
except Exception:  # pragma: no cover
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFont = None  # type: ignore


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _slug(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", _clean(value).lower())
    return text.strip("-") or "diagram"


def _hex_rgb(value: str) -> Any:
    text = _clean(value).replace("#", "") or "111111"
    if RGBColor is None:
        return None
    return RGBColor.from_string(text[:6].ljust(6, "0"))


def _resolve_template_path(doc_type: str, template_path: str | None = None) -> str:
    requested = _clean(template_path)
    if requested and Path(requested).exists():
        return requested
    candidates = []
    if _clean(doc_type).lower() == "legacy":
        candidates.append(Path("/Users/vishak/Downloads/Legacy-HLD-Template.docx"))
    else:
        candidates.append(Path("/Users/vishak/Downloads/Target-HLD-Template.docx"))
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return ""


def _clear_document_body(doc: Any) -> None:
    body = getattr(getattr(doc, "_element", None), "body", None)
    if body is None:
        return
    for child in list(body):
        if child.tag.endswith("}sectPr"):
            continue
        body.remove(child)


def _set_run_style(run: Any, *, size: int = 10, bold: bool = False, italic: bool = False, color: str = "111111") -> None:
    font = getattr(run, "font", None)
    if font is None:
        return
    if Pt is not None:
        font.size = Pt(size)
    font.bold = bold
    font.italic = italic
    rgb = _hex_rgb(color)
    if rgb is not None:
        font.color.rgb = rgb


def _set_cell_shading(cell: Any, color: str) -> None:
    if OxmlElement is None or qn is None:
        return
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), _clean(color).replace("#", ""))
    tc_pr.append(shd)


def _set_cell_text(cell: Any, text: str, *, color: str = "111111", bold: bool = False, italic: bool = False, size: int = 9) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run(_clean(text))
    _set_run_style(run, size=size, bold=bold, italic=italic, color=color)


def _build_table(doc: Any, columns: list[str], rows: list[dict[str, Any]], *, brand_color: str) -> Any:
    table = doc.add_table(rows=1, cols=len(columns))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER if WD_TABLE_ALIGNMENT else 1
    table.autofit = False
    for idx, heading in enumerate(columns):
        cell = table.rows[0].cells[idx]
        _set_cell_shading(cell, brand_color)
        _set_cell_text(cell, heading, color="FFFFFF", bold=True, size=9)
    alt = False
    for row in rows:
        cells = table.add_row().cells
        for idx, heading in enumerate(columns):
            normalized_heading = heading.lower().replace(" ", "_").replace("/", "_").replace("-", "_")
            candidate_keys = {
                normalized_heading,
                normalized_heading.replace("mapped_", ""),
                normalized_heading.replace("legacy_", ""),
                normalized_heading.replace("target_", ""),
                normalized_heading.replace("refs", "ref"),
            }
            value = ""
            for key, candidate in row.items():
                if _clean(key).lower().replace(" ", "_").replace("/", "_").replace("-", "_") in candidate_keys:
                    value = _clean(candidate)
                    break
            _set_cell_text(
                cells[idx],
                value,
                color="E8511A" if value.startswith("[") else "111111",
                italic=value.startswith("["),
                size=9,
            )
            if alt:
                _set_cell_shading(cells[idx], "F5F8FB")
        alt = not alt
    return table


def _build_diagram_table(doc: Any, nodes: list[dict[str, Any]], edges: list[dict[str, Any]], *, brand_color: str) -> None:
    if not nodes:
        return
    cols = min(3, max(1, len(nodes)))
    rows_needed = (len(nodes) + cols - 1) // cols
    table = doc.add_table(rows=rows_needed, cols=cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER if WD_TABLE_ALIGNMENT else 1
    table.autofit = False
    idx = 0
    for r in range(rows_needed):
        for c in range(cols):
            cell = table.rows[r].cells[c]
            if idx >= len(nodes):
                _set_cell_text(cell, "")
                continue
            node = nodes[idx]
            _set_cell_shading(cell, "EEF6F1" if _clean(node.get("group")) == "target" else "F5F8FB")
            _set_cell_text(cell, _clean(node.get("label")) or _clean(node.get("id")), bold=True, size=10)
            idx += 1
    if edges:
        try:
            para = doc.add_paragraph(style="List Bullet")
        except Exception:
            para = doc.add_paragraph()
        run = para.add_run("Dependency flow: " + "; ".join(f"{_clean(edge.get('from'))} -> {_clean(edge.get('to'))}" for edge in edges if _clean(edge.get("from")) and _clean(edge.get("to"))))
        _set_run_style(run, size=9, color="374151")


def _add_toc(doc: Any, sections: list[dict[str, Any]]) -> None:
    if OxmlElement is None:
        return
    p = doc.add_paragraph()
    r = p.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-3" \\h \\z \\u'
    fld_separate = OxmlElement("w:fldChar")
    fld_separate.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r._r.append(fld_begin)
    r._r.append(instr)
    r._r.append(fld_separate)
    txt = p.add_run("Update field in Word to render the automatic table of contents.")
    _set_run_style(txt, size=9, italic=True, color="E8511A")
    r._r.append(fld_end)
    for section in sections:
        if not isinstance(section, dict):
            continue
        title = _clean(section.get("title"))
        if title:
            para = doc.add_paragraph()
            run = para.add_run(title)
            _set_run_style(run, size=10, bold=True, color="111111")
        for subsection in _as_list(section.get("subsections")):
            if not isinstance(subsection, dict):
                continue
            subtitle = _clean(subsection.get("title"))
            if subtitle:
                try:
                    para = doc.add_paragraph(style="List Bullet")
                except Exception:
                    para = doc.add_paragraph()
                run = para.add_run(subtitle)
                _set_run_style(run, size=9, color="374151")


def _add_heading(doc: Any, text: str, *, level: int = 1, color: str = "111111") -> None:
    style_name = f"Heading {level}" if level in {1, 2, 3} else None
    try:
        paragraph = doc.add_paragraph(style=style_name)
    except Exception:
        paragraph = doc.add_paragraph()
    run = paragraph.add_run(_clean(text))
    _set_run_style(run, size=14 - level, bold=True, color=color)


def _render_hld_block(
    doc: Any,
    block: dict[str, Any],
    *,
    brand_color: str,
    accent_color: str,
    figure_index: int,
    default_diagram_title: str,
    default_diagram_mermaid: str,
    default_diagram_spec: dict[str, Any] | None,
    heading_level: int,
) -> int:
    if _clean(block.get("title")):
        _add_heading(doc, _clean(block.get("title")), level=heading_level, color=brand_color)
    for paragraph_text in _as_list(block.get("paragraphs")):
        para = doc.add_paragraph()
        text = _clean(paragraph_text)
        run = para.add_run(text)
        _set_run_style(run, size=10, color=accent_color if text.startswith("[") else "111111", italic=text.startswith("["))
    for bullet_text in _as_list(block.get("bullets")):
        try:
            para = doc.add_paragraph(style="List Bullet")
        except Exception:
            para = doc.add_paragraph()
        text = _clean(bullet_text)
        run = para.add_run(text)
        _set_run_style(run, size=9, color=accent_color if text.startswith("[") else "111111", italic=text.startswith("["))
    if bool(block.get("figure")):
        diagram_title = _clean(block.get("diagram_title")) or default_diagram_title
        diagram_spec = _as_dict(block.get("diagram_spec")) or _as_dict(default_diagram_spec)
        diagram_mermaid = _clean(block.get("diagram_mermaid"))
        if not diagram_mermaid and diagram_spec:
            diagram_mermaid = _mermaid_from_spec(diagram_title, diagram_spec)
        if not diagram_mermaid:
            diagram_mermaid = default_diagram_mermaid
        png_bytes = _diagram_png_bytes(diagram_title, diagram_mermaid, brand_color, diagram_spec=diagram_spec)
        if png_bytes is not None:
            picture_stream = io.BytesIO(png_bytes)
            if Inches is not None:
                doc.add_picture(picture_stream, width=Inches(6.7))
            else:
                doc.add_picture(picture_stream)
            caption = doc.add_paragraph()
            caption.alignment = WD_ALIGN_PARAGRAPH.CENTER if WD_ALIGN_PARAGRAPH else 1
            cap_run = caption.add_run(f"Figure {figure_index}: {diagram_title} - Generated by Synthetix Architect Agent")
            _set_run_style(cap_run, size=9, italic=True, color="6B7280")
            figure_index += 1
        else:
            nodes = [row for row in _as_list(diagram_spec.get("nodes")) if isinstance(row, dict)]
            edges = [row for row in _as_list(diagram_spec.get("edges")) if isinstance(row, dict)]
            if nodes:
                _build_diagram_table(doc, nodes, edges, brand_color=brand_color)
                caption = doc.add_paragraph()
                caption.alignment = WD_ALIGN_PARAGRAPH.CENTER if WD_ALIGN_PARAGRAPH else 1
                cap_run = caption.add_run(f"Figure {figure_index}: {diagram_title} - Generated by Synthetix Architect Agent")
                _set_run_style(cap_run, size=9, italic=True, color="6B7280")
                figure_index += 1
            else:
                para = doc.add_paragraph()
                run = para.add_run("[ Populate diagram figure from generated Mermaid output before client distribution. Source: architect diagrams. ]")
                _set_run_style(run, size=9, italic=True, color=accent_color)
    for table_payload in _as_list(block.get("tables")):
        if not isinstance(table_payload, dict):
            continue
        if _clean(table_payload.get("title")):
            _add_heading(doc, _clean(table_payload.get("title")), level=min(heading_level + 1, 3), color=brand_color)
        _build_table(
            doc,
            [str(value) for value in _as_list(table_payload.get("columns"))],
            [row for row in _as_list(table_payload.get("rows")) if isinstance(row, dict)],
            brand_color=brand_color,
        )
    return figure_index


def _draw_arrow(draw: Any, start: tuple[int, int], end: tuple[int, int], color: str) -> None:
    draw.line([start, end], fill=color, width=3)
    ex, ey = end
    sx, sy = start
    if abs(ex - sx) >= abs(ey - sy):
        direction = 1 if ex >= sx else -1
        draw.polygon([(ex, ey), (ex - 12 * direction, ey - 6), (ex - 12 * direction, ey + 6)], fill=color)
    else:
        direction = 1 if ey >= sy else -1
        draw.polygon([(ex, ey), (ex - 6, ey - 12 * direction), (ex + 6, ey - 12 * direction)], fill=color)


def _mermaid_label(text: str) -> str:
    return _clean(text).replace('"', "'")


def _mermaid_from_spec(diagram_title: str, diagram_spec: dict[str, Any] | None = None) -> str:
    spec = _as_dict(diagram_spec)
    nodes = [row for row in _as_list(spec.get("nodes")) if isinstance(row, dict) and _clean(row.get("id"))]
    edges = [row for row in _as_list(spec.get("edges")) if isinstance(row, dict)]
    lines = ["flowchart LR"]
    if not nodes:
        lines.append(f'  root["{_mermaid_label(diagram_title)}"]')
        return "\n".join(lines)
    for row in nodes:
        node_id = _slug(row.get("id"))
        label = _mermaid_label(_clean(row.get("label")) or node_id)
        lines.append(f'  {node_id}["{label}"]')
    for row in edges:
        left = _slug(row.get("from"))
        right = _slug(row.get("to"))
        if left and right:
            lines.append(f"  {left} --> {right}")
    return "\n".join(lines)


def _render_mermaid_cli(mermaid: str, output_format: str) -> bytes | None:
    diagram = _clean(mermaid)
    if not diagram:
        return None
    if output_format not in {"svg", "png"}:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="synthetix-mermaid-") as tmp:
            tmp_path = Path(tmp)
            input_path = tmp_path / "diagram.mmd"
            output_path = tmp_path / f"diagram.{output_format}"
            input_path.write_text(diagram, encoding="utf-8")
            proc = subprocess.run(
                ["npx", "-y", "@mermaid-js/mermaid-cli", "-i", str(input_path), "-o", str(output_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
                check=False,
            )
            if proc.returncode != 0 or not output_path.exists():
                return None
            return output_path.read_bytes()
    except Exception:
        return None


def _diagram_png_bytes(title: str, mermaid: str, brand_color: str, diagram_spec: dict[str, Any] | None = None) -> bytes | None:
    mermaid_source = _clean(mermaid) or _mermaid_from_spec(title, diagram_spec)
    mermaid_png = _render_mermaid_cli(mermaid_source, "png")
    if mermaid_png is not None:
        return mermaid_png
    if Image is None or ImageDraw is None:
        return None
    width = 1400
    height = 900
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default() if ImageFont else None
    brand = f"#{_clean(brand_color).replace('#', '')[:6]}"
    draw.rectangle((40, 40, width - 40, height - 40), outline=brand, width=4)
    draw.text((70, 70), _clean(title), fill=brand, font=font)
    spec = _as_dict(diagram_spec)
    nodes = [row for row in _as_list(spec.get("nodes")) if isinstance(row, dict) and _clean(row.get("id"))]
    edges = [row for row in _as_list(spec.get("edges")) if isinstance(row, dict)]
    if nodes:
        cols = 2 if len(nodes) <= 4 else 3
        row_height = 170
        col_width = 360
        start_x = 110
        start_y = 160
        positions: dict[str, tuple[int, int, int, int]] = {}
        for idx, node in enumerate(nodes):
            row_idx = idx // cols
            col_idx = idx % cols
            x = start_x + col_idx * col_width
            y = start_y + row_idx * row_height
            box = (x, y, x + 240, y + 80)
            positions[_clean(node.get("id"))] = box
            fill = "#F5F8FB" if _clean(node.get("group")) != "target" else "#EEF6F1"
            draw.rounded_rectangle(box, radius=14, outline=brand, fill=fill, width=3)
            label = _clean(node.get("label")) or _clean(node.get("id"))
            draw.text((x + 16, y + 28), label[:26], fill="#111111", font=font)
        for edge in edges:
            source = positions.get(_clean(edge.get("from")))
            target = positions.get(_clean(edge.get("to")))
            if not source or not target:
                continue
            sx = source[2]
            sy = (source[1] + source[3]) // 2
            tx = target[0]
            ty = (target[1] + target[3]) // 2
            if target[1] > source[3]:
                sx = (source[0] + source[2]) // 2
                sy = source[3]
                tx = (target[0] + target[2]) // 2
                ty = target[1]
            _draw_arrow(draw, (sx, sy), (tx, ty), brand)
    else:
        lines = [_clean(line) for line in _clean(mermaid).splitlines() if _clean(line)]
        y = 130
        for line in lines[:24]:
            draw.text((70, y), line[:120], fill="#111111", font=font)
            y += 28
    out = io.BytesIO()
    image.save(out, format="PNG", dpi=(150, 150))
    return out.getvalue()


def build_architect_hld_diagram_assets(payload: dict[str, Any]) -> dict[str, dict[str, bytes]]:
    safe = _as_dict(payload)
    assets: dict[str, dict[str, bytes]] = {}
    figure_index = 1
    for section in _as_list(safe.get("sections")):
        if not isinstance(section, dict):
            continue
        blocks = [section, *[row for row in _as_list(section.get("subsections")) if isinstance(row, dict)]]
        for block in blocks:
            if not bool(block.get("figure")):
                continue
            title = _clean(block.get("diagram_title")) or _clean(safe.get("diagram_title")) or f"Figure {figure_index}"
            spec = _as_dict(block.get("diagram_spec")) or _as_dict(safe.get("diagram_spec"))
            mermaid_source = _clean(block.get("diagram_mermaid"))
            if not mermaid_source and spec:
                mermaid_source = _mermaid_from_spec(title, spec)
            if not mermaid_source:
                mermaid_source = _clean(safe.get("diagram_mermaid")) or _mermaid_from_spec(title, spec)
            slug = f"{figure_index:02d}-{_slug(title)}"
            svg_bytes = _render_mermaid_cli(mermaid_source, "svg")
            png_bytes = _render_mermaid_cli(mermaid_source, "png")
            assets[slug] = {
                "mermaid": mermaid_source.encode("utf-8"),
            }
            if svg_bytes is not None:
                assets[slug]["svg"] = svg_bytes
            if png_bytes is not None:
                assets[slug]["png"] = png_bytes
            figure_index += 1
    return assets


def build_architect_hld_docx_bytes(
    payload: dict[str, Any],
    *,
    template_path: str | None = None,
    strict_template: bool = True,
) -> bytes:
    if Document is None:
        raise RuntimeError("python-docx is not available")
    safe = _as_dict(payload)
    doc_type = _clean(safe.get("document_type")) or "legacy"
    resolved_template = _resolve_template_path(doc_type, template_path) if strict_template else _clean(template_path)
    doc = Document(resolved_template) if resolved_template else Document()
    if resolved_template:
        _clear_document_body(doc)

    section = doc.sections[0]
    if Inches is not None:
        section.left_margin = Inches(0.65)
        section.right_margin = Inches(0.65)
        section.top_margin = Inches(0.65)
        section.bottom_margin = Inches(0.65)

    brand_color = _clean(safe.get("brand_color")).replace("#", "") or "1B3A5C"
    accent_color = _clean(safe.get("accent_color")).replace("#", "") or "E8511A"

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER if WD_ALIGN_PARAGRAPH else 1
    title_run = title.add_run(_clean(safe.get("title")))
    _set_run_style(title_run, size=18, bold=True, color=brand_color)
    for line in _as_list(safe.get("cover_subtitle_lines")):
        subtitle = doc.add_paragraph()
        subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER if WD_ALIGN_PARAGRAPH else 1
        subtitle_run = subtitle.add_run(_clean(line))
        _set_run_style(subtitle_run, size=11, bold=False, color="374151")

    meta_table = _build_table(
        doc,
        ["Field", "Value"],
        [{"field": key, "value": value} for key, value in _as_list(safe.get("metadata_rows"))],
        brand_color=brand_color,
    )
    if meta_table.rows:
        for row in meta_table.rows[1:]:
            _set_cell_text(row.cells[0], _clean(row.cells[0].text), bold=True, size=9)

    warning_table = _build_table(
        doc,
        ["Human Review Warnings"],
        [{"human_review_warnings": value} for value in _as_list(safe.get("cover_warnings"))],
        brand_color=accent_color,
    )
    for row in warning_table.rows[1:]:
        _set_cell_shading(row.cells[0], "FFF4E5")

    doc.add_page_break()
    _add_heading(doc, "Table of Contents", level=1, color=brand_color)
    _add_toc(doc, [row for row in _as_list(safe.get("sections")) if isinstance(row, dict)])
    doc.add_page_break()

    figure_index = 1
    for section_payload in _as_list(safe.get("sections")):
        if not isinstance(section_payload, dict):
            continue
        figure_index = _render_hld_block(
            doc,
            section_payload,
            brand_color=brand_color,
            accent_color=accent_color,
            figure_index=figure_index,
            default_diagram_title=_clean(safe.get("diagram_title")),
            default_diagram_mermaid=_clean(safe.get("diagram_mermaid")),
            default_diagram_spec=_as_dict(safe.get("diagram_spec")),
            heading_level=1,
        )
        for subsection_payload in _as_list(section_payload.get("subsections")):
            if not isinstance(subsection_payload, dict):
                continue
            figure_index = _render_hld_block(
                doc,
                subsection_payload,
                brand_color=brand_color,
                accent_color=accent_color,
                figure_index=figure_index,
                default_diagram_title=_clean(subsection_payload.get("diagram_title")) or _clean(safe.get("diagram_title")),
                default_diagram_mermaid=_clean(subsection_payload.get("diagram_mermaid")) or _clean(safe.get("diagram_mermaid")),
                default_diagram_spec=_as_dict(subsection_payload.get("diagram_spec")) or _as_dict(safe.get("diagram_spec")),
                heading_level=2,
            )

    doc.add_page_break()
    _add_heading(doc, "Appendix - Artefact Reference Hashes", level=1, color=brand_color)
    appendix_rows = [{"artifact": key, "sha256": value} for key, value in sorted(_as_dict(safe.get("appendix_hashes")).items())]
    _build_table(doc, ["Artifact", "SHA256"], appendix_rows, brand_color=brand_color)

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
