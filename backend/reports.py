import io
from collections import Counter

from .store import beijing, case_dict


def safe_cell(value):
    value = str(value or '')
    return "'" + value if value[:1] in ('=', '+', '-', '@', '\t', '\r', '\n') else value


def events_workbook(rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    book = Workbook()
    sheet = book.active
    sheet.title = '事件明细'
    headings = ['事件编号', '事件类型', '发现日期', '发现时间', '所属区域', '发生位置', '采集设备', '发现来源', '置信度', '处置状态', '责任部门', '处理说明']
    sheet.append(headings)
    for row in rows:
        item = case_dict(row)
        sheet.append([safe_cell(item.get(k)) for k in ['id', 'type', 'date', 'time', 'district', 'location', 'device', 'source', 'confidence', 'status', 'department', 'note']])
    for cell in sheet[1]:
        cell.fill = PatternFill('solid', fgColor='1E5CA1')
        cell.font = Font(color='FFFFFF', bold=True)
        cell.alignment = Alignment(vertical='center')
    sheet.row_dimensions[1].height = 28
    for i, width in enumerate([32, 18, 15, 14, 14, 35, 28, 18, 12, 14, 28, 50], 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical='top', wrap_text=True)
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    summary = book.create_sheet('统计汇总')
    summary.append(['处置状态', '事件数量'])
    for status, count in Counter(row.status for row in rows).items():
        summary.append([status, count])
    summary.column_dimensions['A'].width = 22
    summary.column_dimensions['B'].width = 18
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def daily_pdf(rows, department):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape
    pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=42)
    title = ParagraphStyle('title', fontName='STSong-Light', fontSize=20, leading=30, alignment=TA_CENTER, textColor=colors.HexColor('#245383'))
    normal = ParagraphStyle('body', fontName='STSong-Light', fontSize=10, leading=18)
    small = ParagraphStyle('small', fontName='STSong-Light', fontSize=8, leading=13)
    today = beijing().strftime('%Y-%m-%d')
    total = Counter(row.status for row in rows)
    daily = [row for row in rows if beijing(row.created_at).strftime('%Y-%m-%d') == today]
    story = [Paragraph('城市运行日报', title), Spacer(1, 15), Paragraph(f'{escape(department)}　日期：{today}', normal), Spacer(1, 15), Paragraph(f'今日发现 {len(daily)} 件；累计登记 {len(rows)} 件。', normal), Spacer(1, 12)]
    metrics = Table([['待审核', '处置中', '待核查', '已结案', '已驳回'], [str(total[s]) for s in ['待审核', '处置中', '待核查', '已结案', '已驳回']]], colWidths=[103] * 5)
    metrics.setStyle(TableStyle([('FONTNAME', (0, 0), (-1, -1), 'STSong-Light'), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#edf3fa')), ('TEXTCOLOR', (0, 0), (-1, -1), colors.HexColor('#385779')), ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('TOPPADDING', (0, 0), (-1, -1), 10), ('BOTTOMPADDING', (0, 0), (-1, -1), 10), ('GRID', (0, 0), (-1, -1), .4, colors.HexColor('#dce6ef'))]))
    story.extend([metrics, Spacer(1, 22), Paragraph('今日事件明细', normal), Spacer(1, 8)])
    data = [['类型', '发生位置', '发现时间', '状态']]
    for row in daily:
        item = case_dict(row)
        data.append([Paragraph(escape(str(item.get(k, ''))), small) for k in ['type', 'location', 'time', 'status']])
    if not daily:
        data.append(['暂无事件', '', '', ''])
    table = Table(data, colWidths=[85, 250, 90, 90], repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([('FONTNAME', (0, 0), (-1, -1), 'STSong-Light'), ('FONTSIZE', (0, 0), (-1, -1), 9), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#edf3fa')), ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#e0e7ef')), ('TOPPADDING', (0, 0), (-1, -1), 9), ('BOTTOMPADDING', (0, 0), (-1, -1), 9)]))
    story.append(table)
    def footer(canvas, doc):
        canvas.setFont('STSong-Light', 8)
        canvas.setFillColor(colors.HexColor('#879ab1'))
        canvas.drawString(40, 22, '智慧城管平台')
        canvas.drawRightString(A4[0] - 40, 22, str(doc.page))
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
