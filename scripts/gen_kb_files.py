"""生成正式知识库的多格式文件（输出到 knowledge/）。

内容基于公开的重邮校园资料整理（教学用途，与 demo 样例不重复主题）：
  dorm_library.docx        宿舍设施 + 图书馆攻略（Word，含床铺/借阅表）
  life_handbook.pdf        生活服务手册（热水/供电/一卡通/快递/失物）
  freshman_survival.pptx   新生时间速查（PPT，含断电/热水/食堂时段）
  schedules.xlsx           多工作表数据表（营业时间/宿舍设施/床铺尺寸/学院电话）

运行：uv run python scripts/gen_kb_files.py
"""
import os
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "knowledge"
FONT_SIMHEI = "C:/Windows/Fonts/simhei.ttf"
FONT_MSYH = "C:/Windows/Fonts/msyh.ttc"


def make_dorm_library_docx():
    """宿舍设施与图书馆（两主题合一个 Word，各带表格）。"""
    from docx import Document
    doc = Document()
    doc.add_heading("重邮宿舍设施与图书馆指南", level=0)
    doc.add_paragraph("宿舍园区：知行苑、明理苑、兴业苑、宁静苑、明志苑。多为上桌下床，有四人间与六人间。")

    doc.add_heading("宿舍设施速查表", level=1)
    t1 = doc.add_table(rows=1, cols=5)
    t1.style = "Light Grid Accent 1"
    for i, h in enumerate(["苑区", "典型入住", "独立卫浴", "独立洗衣机", "公共烘干机"]):
        t1.rows[0].cells[i].text = h
    for row in [("明理苑", "6人间", "有", "有", "无→公共有"),
                ("兴业苑", "4/6人间", "有", "有", "无→公共有"),
                ("知行苑", "4/6人间", "多数无", "无", "有"),
                ("宁静苑", "4/6人间", "多数有", "多数无", "有")]:
        cells = t1.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = v

    doc.add_heading("床铺尺寸（长x宽 mm）", level=1)
    t2 = doc.add_table(rows=1, cols=4)
    t2.style = "Light Grid Accent 1"
    for i, h in enumerate(["苑区", "常见尺寸", "苑区", "常见尺寸"]):
        t2.rows[0].cells[i].text = h
    for row in [("知行苑1-6舍", "1920x830", "兴业苑1舍", "1960x760"),
                ("明理苑", "1920x740~790", "宁静苑", "1900x742~840"),
                ("明志苑", "1930x910", "部分楼栋", "1950x740")]:
        cells = t2.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = v

    doc.add_heading("图书馆", level=1)
    doc.add_paragraph(
        "老图书馆周一至周日 8:00-23:00，可刷脸、扫码或刷一卡通入馆；数字图书馆工作日 8:00-23:00，"
        "周末 8:00-11:30 与 14:00-23:00（报刊阅览室另有晚间时段）。")
    doc.add_heading("借阅规则", level=1)
    t3 = doc.add_table(rows=1, cols=4)
    t3.style = "Light Grid Accent 1"
    for i, h in enumerate(["读者类型", "借阅册数", "借期", "续借"]):
        t3.rows[0].cells[i].text = h
    for row in [("本专科生", "30 册", "60 天", "3 次，每次 30 天"),
                ("研究生", "30 册", "90 天", "3 次，每次 30 天"),
                ("教师", "30 册", "90 天", "3 次，每次 30 天")]:
        cells = t3.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = v
    doc.add_paragraph(
        "注意：借期不叠加（续借后到期日顺延 30 天而非翻倍）；工具书阅览室、报刊阅览室不外借，"
        "外文图书最多借 5 本、借期 1 个月；寒暑假到期图书在开馆第一周内归还不计超期。"
        "丢书赔偿：按图书定价 3 倍赔款，或购买同书赔偿并另付材料费 2 元 + 加工费 2 元。")
    doc.add_paragraph(
        "楼层分布：老图书馆一层有科技图书借阅处、经济图书借阅处等，二层社科图书借阅处、"
        "样本图书阅览室，三层外文与工具书阅览室。数字图书馆一、二层设科技/社科图书阅览室与报刊阅览室。"
        "借阅初始密码为统一身份认证密码（初始为身份证后 6 位，留学生为护照号后 6 位）。")
    doc.save(OUT_DIR / "dorm_library.docx")


def make_life_handbook_pdf():
    """生活服务手册（PDF）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    pdfmetrics.registerFont(TTFont("SimHei", FONT_SIMHEI))
    st = ParagraphStyle("cn", fontName="SimHei", fontSize=10.5, leading=16)
    h1 = ParagraphStyle("h1", parent=st, fontSize=16, spaceAfter=10)
    text = """重邮校园生活服务手册（摘录）

宿舍热水与供电
洗澡热水供应：早上 6:30-7:30，中午 11:30-14:00，晚上 16:30-23:30，使用校园一卡通刷卡取水。
照明供电：工作日 23:30 断电，周末 24:00 断电，每天早上 6:00 恢复供电。

校园一卡通
一卡聚合饭卡、水卡（饮用水与洗澡热水）、门禁卡、公交卡（重庆公交与轻轨）四种功能。
充值：支付宝校园生活小程序的一卡通界面，或重邮一卡通APP；充值后需到圈存机"领取补贴"才能到账。
挂失补办：丢失后在圈存机挂失冻结，到信科大楼二楼补办新卡。

快递收发
收件地址：重庆市南岸区南山街道崇文路2号重庆邮电大学。
菜鸟驿站：兴业苑 2 舍、3 舍之间，圆通、申通、中通、百世、极兔、京东、顺丰及部分邮政快递。
邮政快递点：香樟园 4 号（近老校门），自动取货柜 + 收发室自取（9:00-11:00、14:00-17:00）。

失物与安全
失物招领通过校园App线上查询，也可到食堂服务台或保卫处登记；贵重物品丢失第一时间到保卫处报案。
保卫处 24 小时值班，校园设有多个报警点与 AED 急救设备。

就餐小贴士
宿舍区与食堂之间坡道台阶多（校园建在山上），赶时间建议坐校车（1 元/次）。
考试周部分食堂会延长营业，具体以食堂公告为准。"""
    doc = SimpleDocTemplate(str(OUT_DIR / "life_handbook.pdf"), pagesize=A4)
    flow = [Paragraph("重邮校园生活服务手册", h1)]
    for para in text.strip().split("\n\n"):
        flow.append(Paragraph(para.replace("\n", "<br/>"), st))
        flow.append(Spacer(1, 8))
    doc.build(flow)


def make_freshman_pptx():
    """新生速查（PPT）。"""
    from pptx import Presentation
    from pptx.util import Pt
    prs = Presentation()
    slides_data = [
        ("重邮·时间速查", [
            "断电：工作日 23:30 / 周末 24:00，早 6:00 来电",
            "洗澡热水：6:30-7:30 / 11:30-14:00 / 16:30-23:30",
            "校车：7:30-22:30，1 元/次，四条线路",
        ]),
        ("重邮·食堂速查", [
            "八个食堂：中心/莘莘美食城/千喜鹤/大西北/红高粱/延生/樱花/兴业苑",
            "夜宵：千喜鹤开到 23:00",
            "早餐：延生（豆浆/河南饼/八宝粥）",
            "性价比：中心小面 3 元 / 兴业苑 7~13 元档",
        ]),
        ("重邮·办事速查", [
            "校园卡丢 → 圈存机挂失 → 信科大楼二楼补办",
            "充值 → 支付宝小程序 / 一卡通APP → 圈存机领补贴",
            "快递 → 菜鸟驿站（兴业苑 2、3 舍间）",
            "上网 → CQUPT-2.4G/5G → 统一认证登录",
        ]),
    ]
    for title, bullets in slides_data:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        for i, b in enumerate(bullets):
            p = body.paragraphs[0] if i == 0 else body.add_paragraph()
            p.text = b
            p.font.size = Pt(18)
    prs.save(OUT_DIR / "freshman_survival.pptx")


def make_schedules_xlsx():
    """多工作表数据（Excel）：营业时间 / 宿舍设施 / 学院电话。"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()

    ws = wb.active
    ws.title = "食堂营业时间"
    ws.append(["食堂", "上午/全天", "下午/晚间", "备注"])
    for row in [("中心食堂一楼", "6:30-13:30", "16:30-19:30", ""),
                ("中心食堂二楼", "10:30-13:30", "16:30-19:30", ""),
                ("兴业苑食堂二楼", "6:30-13:30", "16:30-19:30", ""),
                ("樱花食堂", "6:30-13:30", "16:30-21:00", "延生楼下"),
                ("千喜鹤", "6:30-23:00", "——", "夜宵首选"),
                ("延生食堂", "6:30-21:00", "——", "早餐丰富"),
                ("红高粱食堂", "6:30-22:30", "——", "夺命天梯顶"),
                ("大西北食堂", "6:30-20:30", "——", "清真")]:
        ws.append(row)

    ws2 = wb.create_sheet("宿舍设施")
    ws2.append(["宿舍区", "入住人数", "独立卫浴", "独立洗衣机", "公共洗衣机/烘干机"])
    for row in [("知行苑", "4/6人", "多数无", "无", "有/有"),
                ("明理苑", "6人", "有", "有", "无/有"),
                ("兴业苑", "4/6人", "有", "有", "无/有"),
                ("宁静苑", "4/6人", "多数有", "多数无", "有/有"),
                ("明志苑", "6人", "有", "无", "有/有")]:
        ws2.append(row)

    ws3 = wb.create_sheet("学院电话")
    ws3.append(["学院", "学院办公室电话", "辅导员办公室电话"])
    for row in [("通信与信息工程学院", "62461410 / 62461193", "62461088 / 62461089"),
                ("计算机科学与技术学院/人工智能学院", "62460503 / 62471429", "62461425 / 62468349"),
                ("自动化学院/工业互联网学院", "62461770 / 62471304", "62461896 / 62461544"),
                ("先进制造工程学院", "62480054", "62480057")]:
        ws3.append(row)

    for s in wb.worksheets:
        for cell in s[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="C00000")
        for col in s.columns:
            w = max(len(str(c.value or "")) * 2 + 2 for c in col) if s.max_row else 10
            s.column_dimensions[col[0].column_letter].width = min(w, 46)
    wb.save(OUT_DIR / "schedules.xlsx")


if __name__ == "__main__":
    make_dorm_library_docx()
    make_life_handbook_pdf()
    make_freshman_pptx()
    make_schedules_xlsx()
    print("正式多格式文件生成 →", OUT_DIR)
    for f in sorted(OUT_DIR.iterdir()):
        if f.suffix != ".txt":
            print(" ", f.name, f"({f.stat().st_size // 1024}KB)")
