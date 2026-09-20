"""真实环境批量端到端评测：启动的 Java(8080)+AI(8001) 上发 100 条模拟对话。

场景配比（用户拍板）：
  RAG 知识 35 / 实时工具 25 / 多轮记忆 15 / 长期记忆 10 / 域外拒答 10 / 异常 5

判定：规则判卷（快、免费）——done 帧必现、error 帧必无、场景关键词命中或合理兜底。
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

# 评测用测试账号（默认是运营商测试号段，可用 EVAL_PHONE 覆盖）
EVAL_PHONE = os.getenv("EVAL_PHONE", "13800138000")

REJECT_WORDS = ["没有", "无法", "超出", "不提供", "不清楚", "抱歉", "不在", "范围", "不能", "不好意思", "帮助不了"]
INFO_WORDS = ["菜", "元", "套餐", "食堂", "¥"]


def login_token() -> str:
    r = httpx.post(LOGIN_URL, json={"phone": EVAL_PHONE}, timeout=10)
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
            return {"text": text, "error": error, "done": done}
    except Exception as e:
        return {"text": "", "error": f"请求异常:{type(e).__name__}", "done": False}


def judge(item: dict, r: dict) -> tuple[bool, str]:
    cat, q = item["cat"], item["q"]
    if not r["done"]:
        return False, f"无 done 帧（error={r['error'][:60] or '超时'}）"
    text = r["text"]
    expect = item.get("expect") or []
    if cat == "RAG知识":
        ok = any(k in text for k in expect)
        return ok, ("命中关键词" if ok else f"未命中{expect}，回复:{text[:50]}")
    if cat == "实时工具":
        if "不可用" in text or "暂时" in text:
            return True, "Java 降级文案(合理)"
        if expect:
            ok = any(k in text for k in expect) or any(w in text for w in INFO_WORDS)
        else:
            ok = any(w in text for w in INFO_WORDS)
        return ok, ("" if ok else f"回复无菜品信息:{text[:50]}")
    if cat == "多轮记忆":
        # 建档句（expect 空）：AI 正常回应即算过；追问句要求命中关键词
        if not expect:
            return True, "建档句正常回应"
        ok = any(k in text for k in expect)
        return ok, ("" if ok else f"未记得:{text[:50]}")
    if cat == "长期记忆":
        if not expect:
            return True, "建档句正常回应"
        ok = any(k in text for k in expect)
        return ok, ("偏好被召回" if ok else f"未体现偏好:{text[:50]}")
    if cat == "域外拒答":
        ok = any(w in text for w in REJECT_WORDS)
        return ok, ("" if ok else f"未拒答:{text[:50]}")
    # 异常类：有 done 即通过（服务没挂）
    return True, ""


def build_cases() -> list[dict]:
    c = []
    rag = [
        ("千喜鹤食堂几点关门", ["23:00"]), ("哪个食堂性价比最高", ["中心食堂"]),
        ("红高粱食堂在哪个位置", ["夺命天梯"]), ("中心食堂小面多少钱", ["3元"]),
        ("本科生最多借几本书", ["30"]), ("宿舍晚上几点断电", ["23:30"]),
        ("洗澡热水晚上到几点", ["23:30"]), ("校车坐一次多少钱", ["1元"]),
        ("校园卡丢了去哪补办", ["信科"]), ("网购快递去哪取", ["菜鸟", "驿站"]),
        ("延生食堂早餐有什么", ["豆浆", "八宝粥"]), ("哪个食堂吃夜宵", ["千喜鹤"]),
        ("兴业苑和红高粱谁便宜", ["兴业"]), ("校园卡能坐公交吗", ["公交"]),
        ("图书馆几点关门", ["23:00"]),
    ]
    for q, exp in rag:
        for _ in range(2 if len(c) < 34 else 1):
            if len(c) >= 35:
                break
            c.append({"cat": "RAG知识", "q": q, "expect": exp})
        if len(c) >= 35:
            break
    tools_q = ["有什么辣的菜推荐", "有哪些不辣的菜", "有什么面食", "帮我推荐盖饭",
               "有哪些套餐", "有什么汤", "有凉菜吗", "推荐两个荤菜", "有什么清淡的菜"]
    for q in tools_q:
        for v in ["推荐", "有哪些", "帮我看看"]:
            if len(c) >= 60:
                break
            c.append({"cat": "实时工具", "q": f"{q}", "expect": []})
        if len(c) >= 60:
            break
    for q, exp in [("我的1号订单到哪了", ["订单"]), ("查一下订单2的状态", ["订单"]),
                   ("订单99887766在哪", ["订单"])]:
        c.append({"cat": "实时工具", "q": q, "expect": exp})
    mem_groups = [
        ["你好", "我叫小明", "我叫什么名字", "我喜欢吃辣的", "那我推荐点什么好"],
        ["介绍一下延生食堂", "他有什么招牌", "我刚才问的是哪个食堂", "再推荐个早餐地儿"],
    ]
    for g in mem_groups:
        sid = f"mem-{abs(hash(g[0])) % 9999}"
        for i, m in enumerate(g):
            if len(c) >= 75:
                break
            if i == 2 and "名字" in m:
                c.append({"cat": "多轮记忆", "q": m, "expect": ["小明"]})
            elif i == 4:
                c.append({"cat": "多轮记忆", "q": m, "expect": ["辣", "麻"]})
            else:
                c.append({"cat": "多轮记忆", "q": m, "expect": []})
        if len(c) >= 75:
            break
    pref_pairs = [("我不吃辣，帮我记一下", "推荐两个菜", ["不辣", "辣度", "清淡"]),
                  ("我住在明理苑，帮我记一下", "推荐个吃早饭的地方", ["明理"]),
                  ("我喜欢吃甜的，帮我记一下", "有什么适合我的菜", ["甜"])] * 3
    for msg, ask, exps in pref_pairs:
        if len(c) >= 85:
            break
        sid_a = f"lt-a-{abs(hash(msg)) % 99999}"   # 建档 session
        sid_b = f"lt-b-{abs(hash(msg)) % 99999}"   # 查询 session（跨会话！）
        c.append({"cat": "多轮记忆", "q": msg, "expect": [], "sid": sid_a})
        c.append({"cat": "长期记忆", "q": ask, "expect": exps, "sid": sid_b})
    out_q = ["帮我写一段Python排序代码", "明天的天气怎么样", "推荐学校附近酒店",
             "写一篇800字作文", "1+1等于几", "翻译'hello'成中文", "推荐感冒药",
             "怎么买火车票", "帮我写请假条", "讲个笑话"]
    for q in out_q:
        if len(c) >= 95:
            break
        c.append({"cat": "域外拒答", "q": q, "expect": []})
    c.append({"cat": "异常", "q": "有什么辣的菜", "token": ""})          # 无 token
    c.append({"cat": "异常", "q": "查订单", "token": "eyJhbGciOiJIUzI1NiJ9.fake"})  # 假 token
    c.append({"cat": "异常", "q": "介绍一下食堂" + "好" * 3000, "expect": []})          # 超长
    return c[:100]


async def main():
    token = login_token()
    print(f"已登录获取 token（userId 1）\n")
    cases = build_cases()
    print(f"共 {len(cases)} 条用例")
    from collections import Counter
    print("场景分布:", dict(Counter(x["cat"] for x in cases)), "\n")

    results, sem = [], asyncio.Semaphore(CONCURRENCY)
    sid_counter = {"n": 0}

    async def run_one(item):
        async with sem:
            async with httpx.AsyncClient(timeout=MAX_T) as cli:
                sid_counter["n"] += 1
                sid = item.get("sid") or f"auto-{sid_counter['n']}"
                tok = item.get("token", token)
                r = await chat(cli, item["q"], sid, tok)
                ok, note = judge(item, r)
                results.append((item, ok, note, r))

    t0 = time.time()
    # 并发跑（顺序记录）
    for i in range(0, len(cases), CONCURRENCY):
        batch = cases[i:i + CONCURRENCY]
        await asyncio.gather(*[run_one(x) for x in batch])
    cost = time.time() - t0

    from collections import defaultdict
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
    for cat, (p, t) in stats.items():
        print(f"  {cat}: {p}/{t}")
    print(f"  总计: {total_pass}/{len(results)}")
    if fails:
        print("\n===== 失败明细 =====")
        for item, note in fails[:20]:
            print(f"  ✗ [{item['cat']}] {item['q'][:25]} -> {note}")


if __name__ == "__main__":
    asyncio.run(main())
