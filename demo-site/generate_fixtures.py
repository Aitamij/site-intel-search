"""Генератор тестовых вложений (PDF с текстовым слоем, PDF-скан, DOCX, ODT, RTF) для локальной проверки прототипа."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from docx import Document as DocxDocument
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


def _find_cyrillic_font() -> str | None:
    candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/calibri.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def create_text_pdf(target: Path) -> None:
    """Создаёт двухстраничный PDF с текстовым слоем на русском языке."""
    font_path = _find_cyrillic_font()
    font_name = "Helvetica"
    if font_path:
        pdfmetrics.registerFont(TTFont("CyrSans", font_path))
        font_name = "CyrSans"

    c = canvas.Canvas(str(target), pagesize=A4)
    c.setTitle("Приказ о порядке предоставления мер социальной поддержки семьям с детьми")

    c.setFont(font_name, 14)
    c.drawString(50, 790, "ПРИКАЗ № 142-П от 15.10.2026")
    c.setFont(font_name, 11)
    lines_p1 = [
        "Об утверждении порядка оформления ежемесячных и единовременных выплат",
        "семьям при рождении ребенка на территории региона.",
        "",
        "1. Право на получение единовременного пособия при рождении ребенка имеют",
        "граждане Российской Федерации, постоянно проживающие на территории области.",
        "2. Заявление подается через Единый портал государственных услуг или в МФЦ",
        "не позднее шести месяцев со дня рождения малыша.",
        "3. Срок рассмотрения заявления составляет не более десяти рабочих дней.",
    ]
    y = 755
    for line in lines_p1:
        c.drawString(50, y, line)
        y -= 20
    c.showPage()

    c.setFont(font_name, 12)
    c.drawString(50, 790, "Страница 2. Перечень сведений и порядок обжалования")
    c.setFont(font_name, 11)
    lines_p2 = [
        "4. Сведения о регистрации рождения ребенка запрашиваются органом социальной",
        "защиты в порядке межведомственного электронного взаимодействия (СМЭВ).",
        "5. Гражданин вправе обжаловать решение об отказе в назначении выплаты",
        "в досудебном порядке через электронную приемную Министерства.",
    ]
    y = 755
    for line in lines_p2:
        c.drawString(50, y, line)
        y -= 20
    c.showPage()
    c.save()


def create_scanned_pdf(target: Path) -> None:
    """Создаёт PDF-скан (страница состоит исключительно из растрового изображения без текстового слоя)."""
    img = Image.new("RGB", (1240, 1754), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(60, 60), (1180, 1690)], outline=(30, 30, 30), width=3)
    draw.text((100, 120), "DECREE No. 74-2026 (SCANNED COPY)", fill=(0, 0, 0))
    draw.text((100, 180), "Regional Digital Development Program 2026-2030", fill=(0, 0, 0))
    draw.text((100, 240), "Approved by the Ministry of Digital Development.", fill=(0, 0, 0))
    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")
    img_buf.seek(0)

    from reportlab.lib.utils import ImageReader

    c = canvas.Canvas(str(target), pagesize=A4)
    c.setTitle("Скан постановления № 74-2026 о цифровой трансформации")
    c.drawImage(ImageReader(img_buf), 0, 0, width=A4[0], height=A4[1])
    c.showPage()
    c.save()


def create_docx(target: Path) -> None:
    """Создаёт DOCX-документ с абзацами и таблицей."""
    doc = DocxDocument()
    doc.core_properties.title = "Регламент работы электронной приемной и МФЦ"
    doc.add_heading("Регламент оказания электронных государственных услуг", level=1)
    doc.add_paragraph(
        "Настоящий регламент определяет порядок подачи обращений граждан через портал "
        "государственных услуг и многофункциональные центры (МФЦ)."
    )
    doc.add_paragraph(
        "Для получения выписок, справок о мерах социальной поддержки и регистрации заявлений "
        "используется подтвержденная учетная запись ЕСИА."
    )
    table = doc.add_table(rows=3, cols=2)
    table.rows[0].cells[0].text = "Канал обращения"
    table.rows[0].cells[1].text = "Срок регистрации"
    table.rows[1].cells[0].text = "Единый портал Госуслуг"
    table.rows[1].cells[1].text = "1 рабочий день"
    table.rows[2].cells[0].text = "Отделение МФЦ"
    table.rows[2].cells[1].text = "В день обращения"
    doc.save(str(target))


def create_odt(target: Path) -> None:
    """Создаёт валидный OpenDocument Text (.odt) архив."""
    mimetype = "application/vnd.oasis.opendocument.text"
    meta_xml = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
                      xmlns:dc="http://purl.org/dc/elements/1.1/">
  <office:meta>
    <dc:title>Памятка по противодействию коррупции для госслужащих</dc:title>
  </office:meta>
</office:document-meta>"""
    content_xml = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
                         xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
  <office:body>
    <office:text>
      <text:h text:outline-level="1">Памятка по противодействию коррупции</text:h>
      <text:p>Государственный служащий обязан уведомлять представителя нанимателя обо всех случаях склонения к совершению коррупционных правонарушений и конфликте интересов.</text:p>
      <text:p>Сведения о доходах, расходах и имуществе предоставляются ежегодно в срок до 30 апреля через кадровую службу ведомства.</text:p>
    </office:text>
  </office:body>
</office:document-content>"""
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", mimetype, compress_type=zipfile.ZIP_STORED)
        zf.writestr("meta.xml", meta_xml.encode("utf-8"))
        zf.writestr("content.xml", content_xml.encode("utf-8"))
        zf.writestr("styles.xml", b"<office:document-styles xmlns:office='urn:oasis:names:tc:opendocument:xmlns:office:1.0'/>")


def create_rtf(target: Path) -> None:
    """Создаёт RTF-документ с корректным экранированием кириллицы (cp1251)."""
    text = (
        "Уведомление о графике личного приема граждан.\n"
        "Личный прием граждан руководством Министерства проводится каждый второй вторник месяца "
        "с 14:00 до 17:00 по предварительной записи по телефону горячей линии +7 (351) 200-00-74."
    )
    encoded_chars: list[str] = []
    for ch in text:
        if ch == "\n":
            encoded_chars.append("\\par ")
        elif ord(ch) < 128:
            encoded_chars.append(ch)
        else:
            b = ch.encode("cp1251", errors="replace")
            encoded_chars.append("".join(f"\\'{byte:02x}" for byte in b))
    rtf_content = (
        "{\\rtf1\\ansi\\ansicpg1251\\deff0"
        "{\\fonttbl{\\f0\\fnil\\fcharset204 Arial;}}"
        "\\f0\\fs22 "
        + "".join(encoded_chars)
        + "}"
    )
    target.write_bytes(rtf_content.encode("ascii"))


def create_corrupted_pdf(target: Path) -> None:
    """Создаёт намеренно повреждённый PDF для демонстрации фиксации ошибок в журнале задания (БТ-03)."""
    target.write_bytes(b"%PDF-1.7\nCORRUPTED_BROKEN_STREAM_DATA_FOR_ERROR_REPORTING_TEST")


def generate_all(output_dir: Path | None = None) -> Path:
    docs_dir = output_dir or (Path(__file__).resolve().parent / "docs")
    docs_dir.mkdir(parents=True, exist_ok=True)
    create_text_pdf(docs_dir / "order_benefits.pdf")
    create_scanned_pdf(docs_dir / "scan_decree.pdf")
    create_docx(docs_dir / "regulation_mfc.docx")
    create_odt(docs_dir / "anticorruption_memo.odt")
    create_rtf(docs_dir / "reception_schedule.rtf")
    create_corrupted_pdf(docs_dir / "broken_archive.pdf")
    return docs_dir


if __name__ == "__main__":
    out = generate_all()
    print(f"Тестовые документы сформированы в: {out}")
