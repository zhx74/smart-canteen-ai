"""生成知识库的多格式文件（输出到 knowledge/）。

内容基于重邮宿管会/图书馆官网/学生会攻略等公开资料整理（教学用途）：
  dorm_library.docx        宿舍五大苑详解 + 楼栋配置表 + 图书馆全攻略
  life_handbook.pdf        校园生活服务手册（水电热/一卡通/快递/洗衣/安全）
  freshman_survival.pptx   新生速查（时间/食堂/宿舍/办事）
  schedules.xlsx           多工作表（营业时间/宿舍设施/床铺尺寸/校车线路/学院电话）

运行：uv run python scripts/gen_kb_files.py
"""
import os
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "knowledge"
FONT_SIMHEI = "C:/Windows/Fonts/simhei.ttf"
FONT_MSYH = "C:/Windows/Fonts/msyh.ttc"


def make_dorm_library_docx():
    """宿舍五大苑 + 楼栋配置 + 床铺尺寸 + 图书馆全攻略（Word，多表格）。"""
    from docx import Document
    doc = Document()
    doc.add_heading("重邮宿舍与图书馆全攻略", level=0)
    doc.add_paragraph(
        "本科生宿舍分五大苑区共 32 栋：知行苑、兴业苑、明理苑、宁静苑、明志苑。"
        "四人间与六人间为主，上下铺+书桌配置；每栋楼均配公共洗衣机/烘干机（海尔洗衣APP扫码）"
        "与每层直饮水点（刷一卡通）。热水三时段：6:30-7:30 / 11:30-14:00 / 16:30-23:30。")

    doc.add_heading("五大苑区速览", level=1)
    t0 = doc.add_table(rows=1, cols=4)
    t0.style = "Light Grid Accent 1"
    for i, h in enumerate(["苑区", "位置与特点", "本科生楼栋", "周边设施"]):
        t0.rows[0].cells[i].text = h
    rows0 = [
        ("知行苑", "核心地带、最便捷；1/4/5/6 舍为老楼（被戏称\"豪华皇家\"）",
         "1、4、5、6、7、8 舍", "紧邻中心/大西北/千喜鹤食堂；7、8 舍楼下有新世纪超市与商铺快递点；5 舍近灯光篮球场"),
        ("兴业苑", "地势最高、观景好；1-4 舍上食堂要爬\"夺命天梯\"",
         "1-9 舍", "与莘莘美食城相邻；菜鸟驿站位于 2、3 舍之间；俯瞰太极操场"),
        ("明理苑", "清幽、背靠南山；可俯瞰信科与老图", "1-7 舍",
         "近千喜鹤/延生/樱花食堂；校车必经；商店密集；2、3 舍间是宿管会办公室"),
        ("宁静苑", "\"校园小森林\"，公认宜居；女生最多", "1-6、10 舍",
         "近大西北/中心食堂与老图书馆；楼下桂花篮球场/羽毛球场/网球场；近情人坡与荷塘书吧"),
        ("明志苑", "南部校区，近实验室与学术报告厅", "1-3 舍", "专属明志苑食堂；对科研党友好"),
    ]
    for row in rows0:
        cells = t0.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = v

    doc.add_heading("楼栋配置（独立卫浴 / 洗衣机）", level=1)
    doc.add_paragraph(
        "独立卫浴与独立洗衣机按楼栋配置不同：兴业苑与明理苑基本全部独卫独洗；知行苑仅 7、8 舍独卫独洗，"
        "1/4/5/6 舍为公共盥洗；宁静苑、明志苑多数楼栋有独卫。公共洗衣机/烘干机各栋普遍配备。"
        "完整逐栋配置以宿管会当季公布为准。")

    doc.add_heading("床铺尺寸（长x宽 mm，供买床垫/凉席参考）", level=1)
    t2 = doc.add_table(rows=1, cols=4)
    t2.style = "Light Grid Accent 1"
    for i, h in enumerate(["苑区", "常见尺寸", "苑区", "常见尺寸"]):
        t2.rows[0].cells[i].text = h
    for row in [("知行苑 1-6舍", "1920x830", "知行苑 7舍", "1920x785"),
                ("知行苑 8舍", "1950x740", "兴业苑 1/4舍", "1960x760/800"),
                ("兴业苑 多数", "1920x830", "明理苑", "1900-1950 x 740-840"),
                ("宁静苑", "1900-1950 x 742-840", "明志苑 1-3舍", "1930x910")]:
        cells = t2.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = v

    doc.add_heading("图书馆（两处馆舍）", level=1)
    doc.add_paragraph(
        "老图书馆在二教对面，数字图书馆在风雨操场斜对面（文峰图书馆在建）。"
        "开放：老图书馆周一至周日 8:00-23:00；数字图书馆、科技阅览室平时至 23:00，报刊阅览室分段开放。"
        "入馆：老馆支持刷脸、二维码、一卡通三种方式；人脸采集走企业微信-工作台-人脸数据采集。")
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
        "注意：借期不叠加（第 60 天续借则到期日顺延为第 90 天）；工具书/报刊阅览室不外借；"
        "外文图书最多借 5 本、借期 1 个月。超期不收费但停借；寒暑假到期图书开馆第一周内归还不计超期。"
        "丢书赔偿：按图书定价 3 倍赔款，或购买同一新书并支付材料+加工费共 4 元。")
    doc.add_paragraph(
        "馆藏分布：老馆一层科技图书借阅处（N-Z）、经济图书（F 类）、法学阅览室（D 类），"
        "二层社科图书（A-K 除 I 类）与样本阅览室，三层外文与工具书阅览室；数字图书馆一、二层设科技/社科阅览室。"
        "阅览座位：老馆约 1134 座 + 考研书柜 483 个，数图约 1002 座 + 考研书柜 550 个（书柜每年 3 月随机分给考研同学）。"
        "借阅密码为统一身份认证密码（初始为身份证后 6 位）。笔杆网可查重，每账号每天 2 次免费，首次需校内注册。")
    doc.save(OUT_DIR / "dorm_library.docx")


def make_life_handbook_pdf():
    """生活服务手册（PDF）：水电热/断网/洗衣/一卡通/快递/安全。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    pdfmetrics.registerFont(TTFont("SimHei", FONT_SIMHEI))
    st = ParagraphStyle("cn", fontName="SimHei", fontSize=10.5, leading=16)
    h1 = ParagraphStyle("h1", parent=st, fontSize=16, spaceAfter=10)
    text = """重邮校园生活服务手册（整理自宿管会/后勤公开资料，以当年公布为准）

宿舍水电与作息
洗澡热水供应三个时段：早上 6:30-7:30、中午 11:30-14:00、晚上 16:30-23:30，刷卡取水。
照明电每日 23:30 断电，节假日 24:00，早上 6:00 恢复；插座电源冬季凌晨 2:00 断电、节假日通宵供电。
校园网每日 24:00 至次日 6:00 断网，节假日不断网。

洗衣与饮用水
每栋宿舍楼配有洗衣机与烘干机，下载\"海尔洗衣\"APP 扫码付费使用。
每层楼有直饮水点，提供热水与冷水，刷校园一卡通取水。

校园一卡通
一卡聚合饭卡、水卡、门禁卡、公交卡（重庆公交与轨道交通）四种功能。
充值：支付宝校园生活小程序一卡通界面或重邮一卡通APP；充值后需到圈存机领取补贴才到账。
挂失补办：丢失后在圈存机挂失冻结余额，再到一卡通中心补办新卡（信科大楼片区、千喜鹤食堂附近，可坐校车到达）。

快递收发
收件地址：重庆市南岸区南山街道崇文路2号重庆邮电大学。
菜鸟驿站位于兴业苑 2、3 舍之间，收纳圆通、申通、中通、百世、极兔、京东、顺丰及部分邮政快递。
邮政快递点位于香樟园 4 号（近老校门），设自动取货柜；收发室开放 9:00-11:00、14:00-17:00。

校内出行
校园依山而建、坡多梯多，校园交通车 7:30-22:30 运营，共 4 条线路；
票价现金 2 元/人次，刷一卡通 1 元/人次；开学季可帮运行李（车后有行李平台）。

失物与安全
失物可线上查询（校园App），也可到食堂服务台或保卫处登记；贵重物品丢失第一时间报保卫处。
保卫处 24 小时值班，校园设多个报警点。夜间出行建议走主干道并结伴。

就餐小贴士
食堂分布在各个海拔，赶时间可坐校车；夜宵只有千喜鹤开到 23:00。
考试周部分食堂会延长营业，具体以食堂当日公告为准。"""
    doc = SimpleDocTemplate(str(OUT_DIR / "life_handbook.pdf"), pagesize=A4)
    flow = [Paragraph("重邮校园生活服务手册", h1)]
    for para in text.strip().split("\n\n"):
        flow.append(Paragraph(para.replace("\n", "<br/>"), st))
        flow.append(Spacer(1, 8))
    doc.build(flow)


def make_freshman_pptx():
    """新生速查（PPT 4 页）。"""
    from pptx import Presentation
    from pptx.util import Pt
    prs = Presentation()
    slides_data = [
        ("重邮·时间速查", [
            "宿舍断电：照明 23:30 / 节假日 24:00（插座冬季 2:00）",
            "洗澡热水：6:30-7:30 / 11:30-14:00 / 16:30-23:30",
            "断网：24:00-6:00（节假日不断）",
            "校车：7:30-22:30，一卡通 1 元 / 现金 2 元",
        ]),
        ("重邮·食堂速查", [
            "多食堂：中心/延生/千喜鹤/红高粱/大西北(清真)/兴业苑/樱花/莘莘",
            "夜宵：千喜鹤开到 23:00",
            "早餐打卡：延生（豆浆/河南饼/八宝粥）",
            "性价比：中心小面 3 元；红高粱在天梯顶但人气第一",
        ]),
        ("重邮·宿舍速查", [
            "五大苑区 32 栋：知行/兴业/明理/宁静/明志",
            "独卫看楼栋：兴业苑明理苑基本全独卫；知行苑 7/8 舍独卫",
            "床铺多 1920x830 上下铺，买床垫先看楼栋尺寸表",
            "洗衣机：海尔洗衣 APP 扫码；直饮水刷一卡通",
        ]),
        ("重邮·办事速查", [
            "校园卡丢 → 圈存机挂失 → 一卡通中心补办",
            "充值 → 支付宝/一卡通APP → 圈存机领补贴",
            "快递 → 菜鸟驿站（兴业苑 2、3 舍间）",
            "图书馆 → 老图刷脸/一卡通入馆，8:00-23:00 开放",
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
    """多工作表（Excel）：营业时间 / 宿舍楼栋配置 / 床铺尺寸 / 校车线路 / 学院电话。"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()

    ws = wb.active
    ws.title = "食堂营业时间"
    ws.append(["食堂", "上午/全天", "下午/晚间", "备注"])
    for row in [("中心食堂一楼", "6:30-13:30", "16:30-19:30", "性价比之王"),
                ("中心食堂二楼", "10:30-13:30", "16:30-19:30", ""),
                ("兴业苑食堂", "6:30-13:30", "16:30-19:30", "月末经济食堂"),
                ("樱花食堂", "6:30-13:30", "16:30-21:00", "延生楼下"),
                ("千喜鹤", "6:30-23:00", "——", "夜宵首选"),
                ("延生食堂", "6:30-21:00", "——", "早餐丰富"),
                ("红高粱食堂", "6:30-22:30", "——", "夺命天梯顶"),
                ("大西北食堂", "6:30-20:30", "——", "清真")]:
        ws.append(row)

    ws2 = wb.create_sheet("宿舍楼栋配置")
    ws2.append(["苑区", "楼栋", "典型人数", "独立卫浴", "独立洗衣机", "公共洗衣机/烘干机"])
    for row in [("知行苑", "7舍", "6人", "有", "有", "有/有"),
                ("知行苑", "8舍", "6人", "有", "有", "有/有"),
                ("知行苑", "1/4/5/6舍", "4-6人", "无", "无", "有/有"),
                ("兴业苑", "1-9舍", "4-6人", "有", "有", "部分有/有"),
                ("明理苑", "1-7舍", "6人", "有", "有", "无/有"),
                ("宁静苑", "1-6、10舍", "4-6人", "多数有", "多数无", "有/有"),
                ("明志苑", "1-3舍", "6人", "有", "无", "有/有")]:
        ws2.append(row)

    ws3 = wb.create_sheet("床铺尺寸")
    ws3.append(["苑区", "楼栋", "床铺尺寸(mm)", "备注"])
    for row in [("知行苑", "1-6舍", "1920x830", ""),
                ("知行苑", "7舍", "1920x785", ""),
                ("知行苑", "8舍", "1950x740", ""),
                ("兴业苑", "1舍", "1960x760", ""),
                ("兴业苑", "多数舍", "1920x830", "4舍 1960x800"),
                ("明理苑", "1-7舍", "1900-1950 x 740-840", "各舍略有差异"),
                ("宁静苑", "1-6、10舍", "1900-1950 x 742-840", ""),
                ("明志苑", "1-3舍", "1930x910", "全苑统一")]:
        ws3.append(row)

    ws4 = wb.create_sheet("校车线路")
    ws4.append(["线路", "运营时间", "运行方式", "主要站点"])
    for row in [("1号线", "7:30-22:30", "单向往返", "崇文门→腾飞门→三四教/逸夫楼→留学生楼→经管学院→兴业苑6舍→明理苑1舍路口→千喜鹤食堂→物业管理中心"),
                ("2号线", "7:30-22:30", "单向", "综合实验楼→南部校区→宁静苑6舍→樱花食堂→大西北食堂→荷花池→信科→崇文门→腾飞门→逸夫楼→北校门→国际学院→经管学院→兴业苑6舍→明理苑1舍路口→千喜鹤食堂→物业管理中心"),
                ("3号线", "9:30-12:00 / 13:30-18:00", "双向往返", "三四教→腾飞门→崇文门→信科大楼→荷花池→后勤处→南部校区→综合实验楼"),
                ("4号线", "8:00-10:00", "单向环线", "南部校区80栋→后勤处→荷花池→信科大楼→崇文门→腾飞门（环线）")]:
        ws4.append(row)

    ws5 = wb.create_sheet("学院电话")
    ws5.append(["学院", "学院办公室电话", "辅导员办公室电话"])
    for row in [("通信与信息工程学院", "62461410 / 62461193", "62461088 / 62461089"),
                ("计算机科学与技术学院/人工智能学院", "62460503 / 62471429", "62461425 / 62468349"),
                ("自动化学院/工业互联网学院", "62461770 / 62471304", "62461896 / 62461544"),
                ("先进制造工程学院", "62480054", "62480057")]:
        ws5.append(row)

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
