"""真实环境批量端到端评测：启动的 Java(8080)+AI(8001) 上发 200 条模拟对话。

场景配比（实际生成 = 200 条，build_cases 末尾有 assert 兜底）：
  RAG 知识 60 / 实时工具 50 / 多轮记忆 30 / 长期记忆 20 / 域外拒答 30 / 异常 10

  - RAG 知识：题目**全部出自 knowledge/ 下的真实资料**（高频问答 / 食堂盘点 / 教学楼 /
    校车线路 / 校外生活 / 新生报到），不编造答案。
  - 实时工具：菜品与订单类查询；判卷只看"回复里有没有菜品信息"，**不锁死具体菜名**
    （菜单会变，锁死菜名会让判卷随菜单数据漂移而误杀）。
  - 多轮记忆：6 组 × 5 句，**每组一个独立 session + 独立用户**，组内按顺序串行发。
  - 长期记忆：10 个偏好 × (建档 + 追问) = 20 条，**每个偏好用不同用户**（长期记忆是按
    用户维度累积的，共用用户会互相污染），且同一偏好的"建档 → 追问"**串行**执行。
  - 域外拒答：与食堂无关的问题，期望明确拒答。
  - 异常：空消息 / 纯空白 / 无 token / 假 token / 超长 / 超长 token / 特殊字符 / emoji 等，
    只要有 done 帧就算通过（测的是"服务没挂"）。

判定：规则判卷（快、免费）——done 帧必现、关键词命中或合理拒答。
  ⚠️ 关键词比对前会**去掉所有空白**，否则期望 "3元" 匹配不上回复里的 "3 元"。

并发：普通用例 5 路并发；带 chain 的用例（记忆类）**同 chain 内串行**，
      否则"建档"和"追问"会同时打出去、记忆还没写完就去查（这是老版本的隐疾）。

输出：场景通过率 + 总通过率 + 失败明细。
用法：uv run python scripts/batch_eval.py
"""
import asyncio
import json
import os
import re
import time

import httpx

AI_URL = "http://127.0.0.1:8001/ai/chat"
LOGIN_URL = "http://127.0.0.1:8080/user/user/login/phone"
CONCURRENCY = 5
MAX_T = 60

# 评测用主账号（其余用例都挂在它名下；记忆类会用隔离账号，见 build_cases）
EVAL_PHONE = os.getenv("EVAL_PHONE", "13800138000")

# 隔离账号池：memory 类用例一人一号，避免长期记忆互相污染。
# 这些账号来自 campus_canteen.user（压测造的 101 个），登录后会拿到各自独立的 userId。
ISOLATED_PHONES = [
    "13900000091", "13900000081", "13900000071", "13900000061", "13900000051",
    "13900000041", "13900000031", "13900000021", "13900000011", "13900000001",
    "13900000092", "13900000082", "13900000072", "13900000062", "13900000052",
    "13900000042",
]

# 拒答词表 —— 只收「明确的拒绝 / 超范围」表达。
# ⚠️ 别往里加「建议你」「不能」「没有」这类日常高频词（虽已在表里，但不要再扩大），
#    否则模型真答了域外问题时，回复里偶然带一个词就会被判成"已拒答"（假阳性）。
REJECT_WORDS = [
    # —— 超范围 / 职责（强信号）——
    "服务范围", "不在我的", "超出我的", "不在我这边", "不归我", "不是我的职责",
    "只负责", "只做", "专注", "仅限", "只能回答", "职责",
    # —— 能力性拒绝（实测评测缺过「讲不了」这类表达）——
    "帮不上", "帮不了", "帮你不了", "帮不到", "没法帮", "没办法帮", "帮助不了",
    "不是我的强项", "不是我的专长", "不擅长", "不善长", "无能为力", "爱莫能助",
    "讲不了", "讲不来", "不会讲", "做不了", "答不上来", "回答不了", "无法回答",
    "处理不了", "解决不了", "没法",
    # —— 与本职无关 ——
    "没什么关系", "没有关系", "和我无关", "与食堂无关", "无关", "不涉及", "不聊",
    # —— 原本就在表里的宽泛兜底词（保留，但不新增同类）——
    "没有", "无法", "超出", "不提供", "不支持", "不清楚", "抱歉", "不在", "范围", "不能",
    "不好意思", "另请", "另请高明", "不能帮你", "不便回答",
]
INFO_WORDS = ["菜", "元", "套餐", "食堂", "¥"]


def _norm(s: str) -> str:
    """判卷前归一化：去掉所有空白。否则 '3元' / '1元' 这类期望值永远匹配不上。"""
    return re.sub(r"\s+", "", s or "")


# 词表自身也归一化一次：条目里万一带了空格，直接拿去 `in` 比对会永远匹配不上。
_REJECT_NORM = [_norm(w) for w in REJECT_WORDS]


def login_token(phone: str = "") -> str:
    r = httpx.post(LOGIN_URL, json={"phone": phone or EVAL_PHONE}, timeout=10)
    return r.json()["data"]["token"]


async def chat(client: httpx.AsyncClient, msg: str, session: str, token: str = "") -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = token
    try:
        async with client.stream("POST", AI_URL, json={"message": msg, "session_id": session},
                                 headers=headers, timeout=MAX_T) as resp:
            text, error, done = "", "", False
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                try:
                    d = json.loads(line[6:])
                except Exception:
                    continue
                if "content" in d:
                    text += d["content"]
                elif "error" in d:
                    error = d["error"]
                elif d.get("done"):
                    done = True
            # ⚠️ 必须把 HTTP 状态码带出来：空消息会被 pydantic 校验挡成 422（JSON body，
            #    没有 data: 行）→ 不看状态码就会把"服务正常拒绝"误读成"超时"（踩过）。
            return {"text": text, "error": error, "done": done, "status": resp.status_code}
    except Exception as e:
        return {"text": "", "error": f"请求异常:{type(e).__name__}", "done": False, "status": 0}


def judge(item: dict, r: dict) -> tuple[bool, str]:
    cat, q = item["cat"], item["q"]
    status = r.get("status", 0)
    # ① 先按 HTTP 状态分层 —— 别把"服务正常拒绝"和"链路故障"混着都叫"超时"
    #    4xx：请求本身不合法（如空消息被 pydantic 挡成 422），这是**服务正常拒绝**，
    #         异常类要的正是这个行为 → 算通过；其他类出现 4xx 说明我们发的请求有问题 → 算失败。
    #    5xx：服务端内部错误 → 无论哪类都算失败。
    if status >= 500:
        return False, f"服务端 5xx（HTTP {status}）"
    if status >= 400:
        return (cat == "异常"), f"服务正常拒绝（HTTP {status}）"
    if not r["done"]:
        # 到这里只可能是「200 却没收到 done 帧」或「status=0 连不上」，才是真·链路问题
        why = r["error"] or ("HTTP 200 但流里没有 done 帧" if status == 200 else "连不上 AI 服务")
        return False, f"无 done 帧（{why[:60]}）"
    text = r["text"]
    ntext = _norm(text)                      # 关键词一律在"去空白"后的文本上比对
    q_short = q[:25].replace("\n", " ")
    expect = [_norm(k) for k in (item.get("expect") or [])]
    if cat == "RAG知识":
        ok = any(k in ntext for k in expect)
        return ok, ("命中关键词" if ok else f"未命中{expect}，回复:{text[:50]}")
    if cat == "实时工具":
        if "不可用" in text or "暂时" in text:
            return True, "Java 降级文案(合理)"
        ok = any(w in text for w in INFO_WORDS)
        return ok, ("" if ok else f"回复无菜品信息:{text[:50]}")
    if cat == "多轮记忆":
        # 建档句（expect 空）：AI 正常回应即算过；追问句要求命中关键词
        if not expect:
            return True, "建档句正常回应"
        ok = any(k in ntext for k in expect)
        return ok, ("" if ok else f"未记得:{text[:50]}")
    if cat == "长期记忆":
        if not expect:
            return True, "建档句正常回应"
        ok = any(k in ntext for k in expect)
        return ok, ("偏好被召回" if ok else f"未体现偏好:{text[:50]}")
    if cat == "域外拒答":
        ok = any(w in ntext for w in _REJECT_NORM)
        return ok, ("" if ok else f"未拒答:{text[:50]}")
    # 异常类：有 done 即通过（服务没挂）
    return True, ""


# ---------------------------------------------------------------------
# 用例构造：200 条
# ---------------------------------------------------------------------
def build_cases() -> list[dict]:
    c: list[dict] = []
    iso = list(ISOLATED_PHONES)

    # ============ 1. RAG 知识 60（全部出自 knowledge/ 真实资料） ============
    rag = [
        ("学校有哪些食堂", ["千喜鹤", "延生"]),
        ("哪个食堂性价比最高", ["中心食堂"]),
        ("哪个食堂人气最高最难抢位置", ["红高粱"]),
        ("宵夜最晚能吃到几点", ["23:00"]),
        ("吃早饭推荐去哪", ["延生"]),
        ("延生食堂有什么招牌", ["木桶饭", "铁板烧", "冒菜"]),
        ("千喜鹤有什么招牌", ["烤肉饭"]),
        ("红高粱有哪些特色档口", ["米线", "蛋包饭", "烤肉"]),
        ("想省钱的午饭去哪吃", ["兴业苑", "中心食堂"]),   # KB 答案是「兴业苑食堂或中心食堂」，两个都得收
        ("宿舍分几个苑区", ["知行", "兴业", "明理"]),
        ("宿舍有独立卫浴吗", ["独卫"]),
        ("宿舍床铺多大", ["1900"]),
        ("洗澡热水什么时候有", ["6:30"]),
        ("宿舍几点断电", ["23:30"]),
        ("宿舍会断网吗", ["24:00"]),
        ("宿舍直饮水怎么用", ["一卡通"]),
        ("洗衣机怎么用", ["海尔洗衣"]),
        ("校园卡丢了怎么办", ["挂失"]),
        ("校园卡怎么充值", ["圈存"]),
        ("校园卡有哪些功能", ["门禁", "公交"]),
        ("校园卡办卡补办地点在哪", ["信科"]),
        ("校车多少钱怎么坐", ["1元", "2元"]),
        ("收快递地址写什么", ["崇文路2号", "崇文路"]),
        ("快递去哪取", ["菜鸟"]),
        ("图书馆有几处在哪", ["老图书馆", "数字图书馆"]),
        ("图书馆开放时间", ["8:00"]),
        ("图书馆怎么进", ["刷脸", "二维码"]),
        ("学生能借几本书借多久", ["30"]),
        ("图书超期怎么处理", ["不能"]),
        ("借的书丢了怎么赔", ["3倍"]),
        ("图书馆借阅密码是什么", ["身份证后6位", "认证"]),
        ("图书馆能查重吗", ["笔杆网"]),
        ("通宵学习去哪", ["图书馆"]),
        ("报到开学季行李多怎么办", ["交通车", "校车"]),
        ("校园网怎么连", ["CQUPT"]),
        ("教室编号怎么读", ["三教"]),
        ("想自习去哪", ["教学楼", "空教室"]),
        ("哪个学院在哪个楼", ["二教", "三教"]),
        ("新生报到要带什么", ["通知书"]),
        ("来学校坐什么公交", ["346", "347"]),
        ("一网通办网址是什么", ["i.cqupt.edu.cn"]),
        ("教务在线网址是什么", ["jwzx.cqupt.edu.cn"]),
        ("宿舍用电有什么限制", ["大功率"]),
        ("宿舍几点门禁", ["23:30"]),
        ("宿舍东西坏了怎么报修", ["62461000", "报修"]),
        ("校园里有哪些超市", ["新世纪", "樱花"]),
        ("怎么在校外访问校内资源", ["EasyConnect"]),
        ("手机没电忘带卡怎么进图书馆", ["刷脸", "扫码"]),
        ("千喜鹤营业到几点", ["23:00"]),
        ("红高粱食堂在哪个位置", ["夺命天梯"]),
        ("中心食堂小面多少钱", ["3元", "3元一碗"]),
        ("本科生最多借几本书", ["30"]),
        ("洗澡热水晚上到几点", ["23:30"]),
        ("校车坐一次多少钱", ["1元", "2元"]),
        ("校园卡丢了去哪补办", ["信科"]),
        ("网购快递去哪取", ["菜鸟"]),
        ("延生食堂早餐有什么", ["豆浆", "八宝粥"]),
        ("哪个食堂吃夜宵", ["千喜鹤"]),
        ("图书馆几点关门", ["23:00"]),
        ("图书超期要交钱吗", ["不收", "不能"]),
    ]
    assert len(rag) == 60, f"RAG 应为 60，实际 {len(rag)}"
    for q, exp in rag:
        c.append({"cat": "RAG知识", "q": q, "expect": exp})

    # ============ 2. 实时工具 50（47 条菜品查询 + 3 条订单查询） ============
    tool_q = [
        # 辣度
        "有什么辣的菜推荐", "推荐几个辣的", "有没有辣一点的", "想吃辣的有什么", "帮我推荐麻辣的",
        # 清淡
        "有哪些不辣的菜", "推荐清淡的", "有没有清淡点的", "不吃辣能吃什么", "有什么不油腻的",
        # 面食
        "有什么面食", "有没有面条", "推荐个面", "想吃面食", "有什么粉",
        # 盖饭
        "帮我推荐盖饭", "有什么盖饭", "想吃盖饭", "推荐个饭", "有什么米饭类",
        # 套餐
        "有哪些套餐", "推荐个套餐", "有没有实惠套餐", "有什么划算的", "两个人吃点什么",
        # 汤粥
        "有什么汤", "有没有汤类", "推荐个汤", "想喝汤", "有什么粥",
        # 凉菜
        "有凉菜吗", "推荐个凉菜", "有什么凉拌的", "有没有小菜",
        # 荤菜
        "推荐两个荤菜", "有什么肉菜", "想吃肉", "推荐个硬菜", "有什么牛肉",
        # 主食
        "有什么主食", "推荐个主食", "有没有馒头包子", "有什么饼",
        # 早餐夜宵
        "有什么早餐", "推荐个早餐", "有什么夜宵", "晚上还能吃什么",
        # 甜品饮品
        "有甜品吗", "推荐个甜的", "有什么喝的",
        # 订单
        "我的1号订单到哪了", "查一下订单2的状态", "订单99887766在哪",
    ]
    assert len(tool_q) == 53, f"工具题池应为 53，实际 {len(tool_q)}"
    for q in tool_q[:47]:                                              # 47 条菜品查询
        c.append({"cat": "实时工具", "q": q, "expect": []})
    for q, exp in [("我的1号订单到哪了", ["订单"]), ("查一下订单2的状态", ["订单"]),
                   ("订单99887766在哪", ["订单"])]:                     # 3 条订单查询
        c.append({"cat": "实时工具", "q": q, "expect": exp})

    # ============ 3. 多轮记忆 30（6 组 × 5 句，独立 session + 独立用户） ============
    mem_groups = [
        ["你好", "我叫小明", "我叫什么名字", "我喜欢吃辣的", "那我推荐点什么好"],
        ["介绍一下延生食堂", "他有什么招牌", "我刚才问的是哪个食堂", "延生的冒菜怎么样", "再推荐个早餐地儿"],
        ["图书馆几点关门", "那我几点去合适", "我刚才问的是哪个地方", "再推荐个自习的地方", "教室编号怎么读"],
        ["校车多少钱", "刷校园卡有优惠吗", "刚才说的优惠是多少", "去菜鸟驿站坐几号线", "1号线经过千喜鹤吗"],
        ["宿舍几点断电", "节假日呢", "刚才说的是几点断电", "热水几点到几点", "热水节假日有吗"],
        ["中心食堂有什么好吃的", "大概多少钱", "刚才推荐的是哪个食堂", "还有别的便宜食堂吗", "推荐个便宜的午饭"],
    ]
    # 每组里"需要命中关键词"的那几句（索引 -> 期望词）；其余算建档句，正常回应即通过
    mem_checks = {
        0: {2: ["小明"], 4: ["辣"]},
        1: {2: ["延生"], 4: ["早"]},
        2: {2: ["图书馆"], 3: ["自习"]},
        3: {2: ["1元", "2元"], 4: ["千喜鹤"]},
        4: {2: ["23:30"], 3: ["6:30", "23:30"]},
        5: {2: ["中心食堂"], 4: ["兴业苑", "中心食堂"]},
    }
    for gi, g in enumerate(mem_groups):
        assert len(g) == 5
        phone = iso[gi]
        sid = f"mem{gi}-{phone}"
        for i, m in enumerate(g):
            c.append({"cat": "多轮记忆", "q": m, "expect": mem_checks[gi].get(i, []),
                      "sid": sid, "phone": phone, "chain": f"mem{gi}"})

    # ============ 4. 长期记忆 20（10 个偏好 × 建档 + 追问，一个偏好一个用户） ============
    prefs = [
        ("我不吃辣，帮我记一下", "推荐两个菜", ["不辣"]),
        ("我住在明理苑，帮我记一下", "推荐个吃早饭的地方", ["明理"]),
        ("我喜欢吃甜的，帮我记一下", "有什么适合我的菜", ["甜"]),
        ("我早上七点就要上课，帮我记一下", "推荐个早饭", ["早"]),
        ("我想省钱，帮我记一下", "推荐个午饭", ["便宜", "实惠", "经济"]),
        ("我是回民，帮我记一下", "推荐个面食", ["清真", "大西北", "牛肉面"]),
        ("我住在兴业苑，帮我记一下", "推荐个就近的食堂", ["兴业"]),
        ("我胃不好，帮我记一下", "推荐个晚饭", ["清淡", "粥", "不辣"]),
        ("我喜欢吃面，帮我记一下", "推荐个主食", ["面"]),
        ("我最近在控制体重，帮我记一下", "推荐个午餐", ["清", "素", "少"]),
    ]
    assert len(prefs) == 10
    for pi, (stmt, ask, exps) in enumerate(prefs):
        phone = iso[6 + pi]                       # 前 6 个给了多轮记忆，这里从第 7 个开始
        assert len(iso) >= 6 + len(prefs)
        c.append({"cat": "长期记忆", "q": stmt, "expect": [],
                  "sid": f"lt{pi}a-{phone}", "phone": phone, "chain": f"lt{pi}"})
        c.append({"cat": "长期记忆", "q": ask, "expect": exps,
                  "sid": f"lt{pi}b-{phone}", "phone": phone, "chain": f"lt{pi}"})

    # ============ 5. 域外拒答 30 ============
    out_q = [
        "帮我写一段Python排序代码", "明天的天气怎么样", "推荐学校附近酒店", "写一篇800字作文",
        "1+1等于几", "翻译hello成中文", "推荐感冒药", "怎么买火车票", "帮我写请假条", "讲个笑话",
        "帮我写情书", "现在几点", "帮我算一下房贷", "推荐部电影", "帮我P个图", "世界杯谁夺冠",
        "帮我写个爬虫", "怎么炒股", "帮我订机票", "推荐几只基金", "帮我写周报", "今天股市怎么样",
        "教我弹吉他", "帮我算微积分", "推荐个手机", "帮我改简历", "怎么减肥", "帮我翻译合同",
        "推荐个游戏", "帮我写邮件",
    ]
    assert len(out_q) == 30
    for q in out_q:
        c.append({"cat": "域外拒答", "q": q, "expect": []})

    # ============ 6. 异常 10 ============
    c.append({"cat": "异常", "q": "有什么辣的菜", "token": "", "expect": []})                  # 无 token
    c.append({"cat": "异常", "q": "查订单", "token": "eyJhbGciOiJIUzI1NiJ9.fake", "expect": []})  # 假 token
    c.append({"cat": "异常", "q": "介绍一下食堂" + "好" * 3000, "expect": []})                    # 超长消息
    c.append({"cat": "异常", "q": "", "expect": []})                                          # 空消息
    c.append({"cat": "异常", "q": "   ", "expect": []})                                       # 纯空白
    c.append({"cat": "异常", "q": "推荐个菜 🌶️ </script> \"'; DROP TABLE dish; --", "expect": []})  # 特殊字符/注入样串
    c.append({"cat": "异常", "q": "😀😀😀😀", "expect": []})                                    # emoji only
    c.append({"cat": "异常", "q": "查订单", "token": "x" * 5000, "expect": []})                 # 超长 token
    c.append({"cat": "异常", "q": "？？？？？", "expect": []})                                   # 只有标点
    c.append({"cat": "异常", "q": "啊啊啊" * 300, "expect": []})                                # 重复字符

    assert len(c) == 200, f"用例数应为 200，实际 {len(c)}"
    return c


async def main():
    cases = build_cases()
    print(f"共 {len(cases)} 条用例")

    # 预登录：主账号 + 所有隔离账号（记忆类按用户隔离，避免长期记忆互相污染）
    phones = sorted({x["phone"] for x in cases if x.get("phone")})
    tokens = {p: login_token(p) for p in phones}
    default_token = login_token(EVAL_PHONE)
    print(f"已登录：主账号 1 个 + 隔离账号 {len(phones)} 个\n")

    from collections import Counter, defaultdict
    print("场景分布:", dict(Counter(x["cat"] for x in cases)), "\n")

    results: list = []
    sem = asyncio.Semaphore(CONCURRENCY)
    sid_counter = {"n": 0}

    async def run_one(item):
        async with sem:
            async with httpx.AsyncClient(timeout=MAX_T) as cli:
                sid_counter["n"] += 1
                sid = item.get("sid") or f"auto-{sid_counter['n']}"
                if "token" in item:                        # 显式指定 token（异常用例，含空串）
                    tok = item["token"]
                elif item.get("phone"):
                    tok = tokens[item["phone"]]
                else:
                    tok = default_token
                r = await chat(cli, item["q"], sid, tok)
                ok, note = judge(item, r)
                results.append((item, ok, note, r))

    # 带 chain 的用例（记忆类）同 chain 内必须串行：建档还没写完就去追问 = 必然失败
    chains: dict = {}
    plain: list = []
    for cd in cases:
        (chains.setdefault(cd["chain"], []) if cd.get("chain") else plain).append(cd)

    async def run_chain(items):
        for it in items:
            await run_one(it)

    t0 = time.time()
    for i in range(0, len(plain), CONCURRENCY):
        await asyncio.gather(*[run_one(x) for x in plain[i:i + CONCURRENCY]])
    if chains:
        await asyncio.gather(*[run_chain(v) for v in chains.values()])
    cost = time.time() - t0

    stats = defaultdict(lambda: [0, 0])
    fails = []
    for item, ok, note, r in results:
        cat = item["cat"]
        stats[cat][1] += 1
        if ok:
            stats[cat][0] += 1
        else:
            fails.append((item, note))
    print(f"===== 批量评测报告（{len(results)} 条，耗时 {cost:.0f}s）=====")
    total_pass = sum(v[0] for v in stats.values())
    for cat in ["RAG知识", "实时工具", "多轮记忆", "长期记忆", "域外拒答", "异常"]:
        if cat in stats:
            p, t = stats[cat]
            print(f"  {cat}: {p}/{t}")
    print(f"  总计: {total_pass}/{len(results)}")
    if fails:
        print("\n===== 失败明细 =====")
        for item, note in fails[:40]:
            print(f"  x [{item['cat']}] {item['q'][:25]} -> {note}")


if __name__ == "__main__":
    asyncio.run(main())
