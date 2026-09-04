"""生成多格式知识样例：验证"多格式知识库"前，先让用户审内容/格式。

产出（输出到桌面 重邮知识样例/ 文件夹）：
  demo_canteen_guide.docx   食堂总览（Word，含表格）
  demo_life_handbook.pdf    校园生活手册（PDF，含表格）
  demo_freshman_guide.pptx  新生饮食攻略（PPT，3 页）
  demo_price_table.png      菜品价格表（图片，PIL 渲染，模拟菜单图）
  demo_hours_schedule.xlsx  营业时间表（Excel）

内容基于公开的学生攻略/校园资料整理（教学用途）。
运行：uv run python scripts/gen_demo_docs.py
"""
import os
from pathlib import Path

OUT_DIR = Path(os.path.expanduser("~")) / "Desktop" / "重邮知识样例"
FONT_SIMHEI = "C:/Windows/Fonts/simhei.ttf"   # PDF/图片用（单 ttf 兼容性最稳）
FONT_MSYH = "C:/Windows/Fonts/msyh.ttc"       # 图片大字用（微软雅黑）

GUIDE_TXT = [
    ("中心食堂", "校园中心，环境朴素，电影取景地", "小面一绝约3元；大众菜+二楼自选", "7~13 元档"),
    ("红高粱食堂", "兴业苑上方『夺命天梯』顶，全校海拔最高", "豆花、肠粉、汤圆、鸡汁小面、蛋包饭", "10~15 元档"),
    ("延生食堂", "宁静苑与明理苑之间，千喜鹤楼下", "豆汤泡饭、宜宾燃面、冒菜、五谷鱼粉", "10~15 元档"),
    ("千喜鹤", "延生食堂上方，装修文艺", "中式套餐+西式糕点，开到23点", "10~15 元档"),
    ("兴业苑食堂", "十五栋与太极操场交汇处", "玉米肉丸、炸鸡腿、小面", "7~13 元档"),
    ("樱花食堂", "延生食堂楼下", "规模小，部分窗口晚间营业", "亲民"),
    ("大西北食堂", "清真风味", "炒拉面、刀削面、米线", "7~13 元档"),
    ("莘莘美食城", "较新的美食集合", "档口种类多", "中等"),
]

LIFE_TEXT = """重邮校园生活手册（摘录）

食堂营业时间
中心食堂一楼 6:30-13:30 / 16:30-19:30，二楼 10:30-13:30 / 16:30-19:30；
兴业苑食堂二楼 6:30-13:30 / 16:30-19:30；
樱花食堂 6:30-13:30 / 16:30-21:00；千喜鹤 6:30-23:00；
延生食堂 6:30-21:00；红高粱食堂 6:30-22:30；大西北食堂 6:30-20:30。

宿舍生活
洗澡热水：早上 6:30-7:30，中午 11:30-14:00，晚上 16:30-23:30。
供电：工作日 23:30 断电，周末 24:00 断电，早 6:00 恢复。

校车
运营 7:30-22:30，票价 1 元/人/次，多线路覆盖崇文门、腾飞门、信科大楼、荷花池等。

校园一卡通
一卡聚合饭卡、水卡、门禁、公交（重庆公交/轻轨）四功能。
支付宝校园生活小程序或重邮一卡通 APP 充值，圈存机领补贴；丢失在圈存机挂失，信科大楼二楼补办。

快递
菜鸟驿站位于兴业苑 2、3 舍之间（圆通/申通/中通/百世/极兔/京东/顺丰/邮政）；
邮政点在香樟园 4 号（9:00-11:00 / 14:00-17:00 收发）。"""

PPT_SLIDES = [
    ("重邮新生·食堂生存攻略", [
        "八个食堂：中心 / 莘莘美食城 / 千喜鹤 / 大西北 / 红高粱 / 延生 / 樱花 / 兴业苑",
        "价格带：千喜鹤·延生·红高粱 10~15 元；大西北·兴业苑·中心 7~13 元",
        "办卡提醒：一卡通 = 饭卡+水卡+门禁+公交，丢了去信科大楼二楼补办",
    ]),
    ("三个别错过", [
        "中心食堂小面：3 元一碗的传承味道，全校性价比之王",
        "延生食堂早餐：现磨豆浆、河南饼、八宝粥、蔬菜粥，早餐打卡地",
        "红高粱食堂：爬完夺命天梯就为那口豆花和肠粉，人气常年第一",
    ]),
    ("时间表速记", [
        "吃夜宵去千喜鹤（开到 23:00）",
        "洗澡热水：早 6:30-7:30 / 中 11:30-14:00 / 晚 16:30-23:30",
        "断电：工作日 23:30，周末 24:00，早 6:00 来电",
        "校车 7:30-22:30，1 元/次",
    ]),
]


def make_docx():
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    doc = Document()
    doc.add_heading("重庆邮电大学食堂指南", level=0)
    doc.add_paragraph("信息整理自公开的学生攻略与校园报道，教学演示用。")
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for i, h in enumerate(["食堂", "位置/特点", "招牌", "价格档"]):
        table.rows[0].cells[i].text = h
    for row in GUIDE_TXT:
        cells = table.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = v
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = p.add_run("—— 重邮美食小助手")
    run.font.size = Pt(9)
    doc.save(OUT_DIR / "demo_canteen_guide.docx")


def make_pdf():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    pdfmetrics.registerFont(TTFont("SimHei", FONT_SIMHEI))
    st = ParagraphStyle("cn", fontName="SimHei", fontSize=10.5, leading=16)
    h1 = ParagraphStyle("h1", parent=st, fontSize=16, spaceAfter=10)
    doc = SimpleDocTemplate(str(OUT_DIR / "demo_life_handbook.pdf"), pagesize=A4)
    flow = [Paragraph("重庆邮电大学校园生活手册", h1)]
    for para in LIFE_TEXT.strip().split("\n\n"):
        flow.append(Paragraph(para.replace("\n", "<br/>"), st))
        flow.append(Spacer(1, 8))
    doc.build(flow)


def make_pptx():
    from pptx import Presentation
    from pptx.util import Inches, Pt
    prs = Presentation()
    for title, bullets in PPT_SLIDES:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        for i, b in enumerate(bullets):
            p = body.paragraphs[0] if i == 0 else body.add_paragraph()
            p.text = b
            p.font.size = Pt(18)
    prs.save(OUT_DIR / "demo_freshman_guide.pptx")


def make_png():
    from PIL import Image, ImageDraw, ImageFont
    rows = [("菜品", "价格(元)", "供应食堂"), ("小面", "3", "中心食堂"),
            ("小面", "4", "兴业苑食堂"), ("豆花", "6", "红高粱食堂"),
            ("肠粉", "8", "红高粱食堂"), ("冒菜", "12", "延生食堂"),
            ("宜宾燃面", "10", "延生食堂"), ("双拼卤肉饭", "13", "延生食堂"),
            ("炒拉面", "11", "大西北食堂"), ("五谷鱼粉", "12", "延生食堂")]
    W, H, cell_h, row0 = 560, 40 + (len(rows) + 1) * 46, 46, 40
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    f_title = ImageFont.truetype(FONT_MSYH, 20, index=0)
    f_head = ImageFont.truetype(FONT_MSYH, 16, index=0)
    f_body = ImageFont.truetype(FONT_MSYH, 14, index=0)
    d.text((W / 2 - 90, 8), "食堂菜品价格一览", font=f_title, fill="black")
    cols = [140, 130, W - 270]
    for c, x in enumerate([20, 20 + cols[0], 20 + cols[0] + cols[1]]):
        d.text((x + 10, row0 + 12), rows[0][c] if c else "菜品", font=f_head, fill="darkred")
    for i, row in enumerate(rows, start=1):
        y = row0 + i * cell_h
        d.line([(20, y), (W - 20, y)], fill="gray")
        for c, x in enumerate([20, 20 + cols[0], 20 + cols[0] + cols[1]]):
            d.text((x + 10, y + 12), row[c], font=f_body, fill="black")
    d.line([(20, row0), (20, H - 30)], fill="gray")
    d.line([(W - 20, row0), (W - 20, H - 30)], fill="gray")
    d.line([(20, row0), (W - 20, row0)], fill="gray")
    d.line([(20, H - 30), (W - 20, H - 30)], fill="gray")
    img.save(OUT_DIR / "demo_price_table.png")


def make_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "食堂营业时间"
    ws.append(["食堂", "早餐/午餐", "晚餐", "备注"])
    for row in [("中心食堂一楼", "6:30-13:30", "16:30-19:30", ""),
                ("中心食堂二楼", "10:30-13:30", "16:30-19:30", ""),
                ("兴业苑食堂二楼", "6:30-13:30", "16:30-19:30", ""),
                ("樱花食堂", "6:30-13:30", "16:30-21:00", "延生楼下"),
                ("千喜鹤", "6:30-23:00", "——", "夜宵首选"),
                ("延生食堂", "6:30-21:00", "——", "早餐丰富"),
                ("红高粱食堂", "6:30-22:30", "——", "海拔最高"),
                ("大西北食堂", "6:30-20:30", "——", "清真")]:
        ws.append(row)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="C00000")
    for col, w in zip("ABCD", [18, 22, 18, 14]):
        ws.column_dimensions[col].width = w
    wb.save(OUT_DIR / "demo_hours_schedule.xlsx")


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    make_docx()
    make_pdf()
    make_pptx()
    make_png()
    make_xlsx()
    print("生成完成 →", OUT_DIR)
    for f in sorted(OUT_DIR.iterdir()):
        print(" ", f.name, f"({f.stat().st_size // 1024}KB)")
