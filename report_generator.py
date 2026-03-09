import os
import shutil
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.shared import Cm, Pt
from docx.enum.text import WD_PARAGRAPH_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from config import Config


def _set_cell_background(cell, fill):
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def generate_violation_report(violations, image_path, output_dir, object_name="Строительный объект"):
    """
    Генерирует Word документ с предписанием.

    Args:
        violations (list): Список нарушений
        image_path (str): Путь к исходному изображению
        output_dir (str): Директория для сохранения
        object_name (str): Название строительного объекта

    Returns:
        str: Путь к созданному файлу
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    timestamp = Config.get_timestamp()
    filename = f"предписание_{timestamp}.docx"
    out_path = os.path.join(output_dir, filename)

    doc = Document()

    # Set default font
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)

    # Header
    h = doc.add_paragraph()
    run = h.add_run("ПРЕДПИСАНИЕ")
    run.bold = True
    run.font.name = "Times New Roman"
    run.font.size = Pt(14)
    h.alignment = WD_PARAGRAPH_ALIGNMENT.CENTER

    doc.add_paragraph(
        f"в результате проверки в рамках 2й ступени контроля состояния охраны труда, "
        f"промышленной безопасности, охраны окружающей среды на строительном объекте "
        f"\"{object_name}\" выявлены грубые нарушения обязательных требований охраны труда, "
        f"подлежащие устранению:"
    )

    # Insert image
    try:
        pic = doc.add_picture(image_path, width=Cm(15))
        # caption
        doc.add_paragraph(f"Фото нарушений от {datetime.now().strftime('%Y-%m-%d')}")
    except Exception:
        doc.add_paragraph("Не удалось вставить фото (файл может быть повреждён или неподдерживаемого формата).")

    # Table of violations
    table = doc.add_table(rows=1, cols=4)
    hdr_cells = table.rows[0].cells
    hdr_cells[0].text = "№ п/п"
    hdr_cells[1].text = "Замечание (нарушение)"
    hdr_cells[2].text = "Нормативный документ"
    hdr_cells[3].text = "Дата устранения"

    # Fill rows
    for i, v in enumerate(violations, start=1):
        row = table.add_row().cells
        row[0].text = str(i)
        row[1].text = v.get("description", "")
        reg = v.get("regulation", "")
        art = v.get("article", "")
        row[2].text = f"{reg} {art}".strip()
        row[3].text = ""

        # Apply alternating shading
        if i % 2 == 1:
            for cell in row:
                _set_cell_background(cell, "D9D9D9")

    # Save document
    doc.save(out_path)

    # Copy the image into the report folder for backup
    try:
        shutil.copy2(image_path, os.path.join(output_dir, os.path.basename(image_path)))
    except Exception:
        pass

    return out_path

