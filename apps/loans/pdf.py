"""PDF loan statement (ReportLab). Uses bundled DejaVu so Azerbaijani letters render."""
from io import BytesIO
from pathlib import Path

from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import services

FONT_DIR = Path(__file__).parent / "fonts"
ORANGE, PURPLE, GREY = colors.HexColor("#A04100"), colors.HexColor("#6F30DC"), colors.HexColor("#5A4136")


def _register_fonts():
    if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVu", str(FONT_DIR / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))


def money(value) -> str:
    return f"{value:,.2f} AZN"


def fmt_date(d) -> str:
    return date_format(d, "d.m.Y") if d else "–"


def build_statement(loan) -> bytes:
    _register_fonts()
    health = services.loan_health(loan)
    status_labels = {
        "paid": _("Paid on time"), "paid_late": _("Paid late"), "overdue": _("Overdue"),
        "due_soon": _("Due soon"), "upcoming": _("Upcoming"),
        "active": _("Active"), "delayed": _("Delayed"), "completed": _("Completed"), "cancelled": _("Cancelled"),
    }
    h1 = ParagraphStyle("h1", fontName="DejaVu-Bold", fontSize=18, textColor=ORANGE, spaceAfter=2)
    h2 = ParagraphStyle("h2", fontName="DejaVu-Bold", fontSize=11, spaceBefore=12, spaceAfter=4)
    body = ParagraphStyle("body", fontName="DejaVu", fontSize=9, leading=12, textColor=GREY)

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"{_('Loan statement')} {loan.code}")
    story = [
        Paragraph(f"{_('Loan statement')} · {loan.code}", h1),
        Paragraph(f"{loan.customer.full_name} · {status_labels[health]} · {_('Issued')} {fmt_date(timezone.localdate())}", body),
        Paragraph(_("Summary"), h2),
    ]
    facts = [
        [_("Principal"), money(loan.principal), _("Start date"), fmt_date(loan.start_date)],
        [_("Monthly payment"), money(loan.monthly_payment), _("Maturity"), fmt_date(loan.maturity_date)],
        [_("Total repayable"), money(loan.total_repayable), _("Term (months)"), str(loan.term_months)],
        [_("Paid"), money(loan.paid_amount), _("Installments paid"), f"{loan.paid_count} / {loan.term_months}"],
        [_("Remaining"), money(loan.remaining), _("Revenue"), f"{money(loan.revenue)} ({loan.markup_pct:.1f}%)"],
    ]
    t = Table(facts, colWidths=[38 * mm, 42 * mm, 38 * mm, 52 * mm])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "DejaVu", 9), ("FONT", (1, 0), (1, -1), "DejaVu-Bold", 9), ("FONT", (3, 0), (3, -1), "DejaVu-Bold", 9),
        ("TEXTCOLOR", (0, 0), (0, -1), GREY), ("TEXTCOLOR", (2, 0), (2, -1), GREY),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
    ]))
    story.append(t)
    if loan.purpose:
        story += [Paragraph(_("Collateral & purpose"), h2), Paragraph(loan.purpose, body)]

    story.append(Paragraph(_("Payment schedule"), h2))
    schedule = services.build_schedule(loan)
    rows = [[_("No."), _("Due date"), _("Status"), _("Paid on"), _("Amount")]]
    for i in schedule:
        p = i.payment
        rows.append([str(i.no), fmt_date(i.due_date), status_labels[i.status], fmt_date(p.paid_on) if p else "–",
                     money(p.amount) if p else money(loan.monthly_payment)])
    sched = Table(rows, colWidths=[14 * mm, 32 * mm, 42 * mm, 32 * mm, 50 * mm], repeatRows=1)
    style = [
        ("FONT", (0, 0), (-1, -1), "DejaVu", 8.5), ("FONT", (0, 0), (-1, 0), "DejaVu-Bold", 8.5),
        ("BACKGROUND", (0, 0), (-1, 0), PURPLE), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (-1, 0), (-1, -1), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F2FB")]),
    ]
    for n, i in enumerate(schedule, start=1):
        if i.status in ("overdue", "paid_late"):
            style.append(("TEXTCOLOR", (2, n), (2, n), colors.HexColor("#BA1A1A")))
        elif i.status == "paid":
            style.append(("TEXTCOLOR", (2, n), (2, n), colors.HexColor("#047857")))
    sched.setStyle(TableStyle(style))
    story += [sched, Spacer(1, 6)]
    doc.build(story)
    return buffer.getvalue()
