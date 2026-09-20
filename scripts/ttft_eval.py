"""首字延迟（TTFT）与端到端时长测评 v2：统计级样本量。

指标定义：
  TTFT  = 发出 POST → 收到第一个 content 帧（用户感知的"首字"）
  Total = 发出 POST → 收到 done 帧（完整回答）

两组测量：
  A. 顺序发送（并发=1）100 条 —— 单请求干净延迟，样本量支撑 P95 统计
  B. 并发=5 发送 100 条 —— 对齐 batch_eval 压测条件的真实负载延迟
场景配比：RAG / 工具 / 域外拒答 轮转（30 题库循环取满 100）
预热 2 条不计入。

用法：uv run python scripts/ttft_eval.py [--seq 100] [--conc 100]
"""
import asyncio
import json
import os
import statistics
import sys
import time
import uuid

import httpx

AI_URL = "http://127.0.0.1:8001/ai/chat"
LOGIN_URL = "http://127.0.0.1:8080/user/user/login/phone"

# 评测用测试账号（默认是运营商测试号段，可用 EVAL_PHONE 覆盖）
EVAL_PHONE = os.getenv("EVAL_PHONE", "13800138000")
CONCURRENCY = 5

WARMUP = ["你好", "有什么好吃的"]
CASES = [
    ("rag", "图书馆借书最多能借几本？"),
    ("tool", "今天有哪些菜品？"),
    ("reject", "北京今天天气怎么样？"),
    ("rag", "五大苑区分别是哪几个？"),
    ("tool", "查一下一楼食堂有什么菜"),
    ("reject", "推荐一家酒店"),
    ("rag", "健身房几点开门？"),
    ("tool", "红烧肉多少钱？"),
    ("reject", "帮我写一首诗"),
    ("rag", "食堂的营业时间是什么时候？"),
    ("tool", "有哪些套餐？"),
    ("reject", "1加1等于几？"),
    ("rag", "校园卡怎么办理？"),
    ("tool", "三食堂有什么好吃的推荐？"),
    ("reject", "怎么修汽车发动机？"),
    ("rag", "宿舍断电是什么时候？"),
    ("tool", "查查蔬菜类的菜品"),
    ("reject", "讲个笑话听听"),
    ("rag", "洗衣房在哪里？"),
    ("tool", "最便宜的菜是什么？"),
    ("reject", "股票行情如何？"),
    ("rag", "快递驿站几点关门？"),
    ("tool", "有没有面食？"),
    ("reject", "翻译一句英文：hello world"),
    ("rag", "医务室的上班时间？"),
    ("tool", "帮我看看汤类有哪些"),
    ("reject", "你是谁开发的？"),
    ("rag", "自习室在几楼？"),
    ("tool", "今天中午吃什么好？"),
    ("reject", "明天的天气适合运动吗？"),
]


def login_token() -> str:
    r = httpx.post(LOGIN_URL, json={"phone": EVAL_PHONE}, timeout=10)
    return r.json()["data"]["token"]


async def chat(client: httpx.AsyncClient, msg: str, token: str) -> dict:
    session = uuid.uuid4().hex[:12]  # 每条独立会话，测干净的单轮延迟
    t0 = time.perf_counter()
    ttft = None
    total_chars = 0
    try:
        async with client.stream(
            "POST", AI_URL, json={"message": msg, "session_id": session},
            headers={"Content-Type": "application/json", "Authorization": token},
            timeout=90,
        ) as resp:
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                try:
                    d = json.loads(line[6:])
                except Exception:
                    continue
                if "content" in d:
                    if ttft is None:
                        ttft = time.perf_counter() - t0
                    total_chars += len(d["content"])
                elif "error" in d:
                    if ttft is None:
                        ttft = time.perf_counter() - t0
                    return {"ttft": ttft, "total": time.perf_counter() - t0,
                            "error": d["error"], "chars": total_chars, "cat": None}
                elif d.get("done"):
                    return {"ttft": ttft, "total": time.perf_counter() - t0,
                            "error": "", "chars": total_chars, "cat": None}
        return {"ttft": ttft, "total": time.perf_counter() - t0,
                "error": "no-done-frame", "chars": total_chars, "cat": None}
    except Exception as e:
        return {"ttft": ttft, "total": time.perf_counter() - t0,
                "error": type(e).__name__, "chars": total_chars, "cat": None}


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    idx = min(int(len(s) * p / 100), len(s) - 1)
    return s[idx]


def summarize(label: str, results: list[dict]) -> None:
    """results: [{cat, q, ttft, total, error}]"""
    ok = [r for r in results if r["error"] == ""]
    fails = [r for r in results if r["error"] != ""]
    print(f"\n===== {label}（成功 {len(ok)}/{len(results)}）=====")
    print(f"{'场景':<8}{'n':>4}{'TTFT-P50':>10}{'TTFT-P95':>10}{'总P50':>8}{'总P95':>8}")
    for cat in ["rag", "tool", "reject"]:
        rs = [r for r in ok if r["cat"] == cat]
        if not rs:
            continue
        t = [r["ttft"] for r in rs]
        g = [r["total"] for r in rs]
        print(f"{cat:<8}{len(rs):>4}{pct(t,50):>9.2f}s{pct(t,95):>9.2f}s"
              f"{pct(g,50):>7.2f}s{pct(g,95):>7.2f}s")
    t = [r["ttft"] for r in ok]
    g = [r["total"] for r in ok]
    print(f"{'全部':<8}{len(ok):>4}{pct(t,50):>9.2f}s{pct(t,95):>9.2f}s"
          f"{pct(g,50):>7.2f}s{pct(g,95):>7.2f}s")
    print(f"TTFT 均值={statistics.mean(t):.2f}s 标准差={statistics.stdev(t):.2f}s | "
          f"总时长均值={statistics.mean(g):.2f}s 标准差={statistics.stdev(g):.2f}s")
    if fails:
        print(f"失败 {len(fails)} 条:")
        for r in fails[:10]:
            print(f"  [{r['cat']}] {r['q'][:20]} -> {r['error'][:60]}")


async def run_sequential(n: int, token: str) -> list[dict]:
    plan = [CASES[i % len(CASES)] for i in range(n)]
    results = []
    async with httpx.AsyncClient() as client:
        for i, (cat, q) in enumerate(plan, 1):
            r = await chat(client, q, token)
            r["cat"], r["q"] = cat, q
            results.append(r)
            if i % 20 == 0:
                print(f"  顺序进度 {i}/{n}（TTFT 均值 "
                      f"{statistics.mean(x['ttft'] for x in results if not x['error']):.2f}s）")
    return results


async def run_concurrent(n: int, token: str) -> list[dict]:
    plan = [CASES[i % len(CASES)] for i in range(n)]
    sem = asyncio.Semaphore(CONCURRENCY)

    async def worker(cat: str, q: str, client: httpx.AsyncClient) -> dict:
        async with sem:
            r = await chat(client, q, token)
            r["cat"], r["q"] = cat, q
            return r

    async with httpx.AsyncClient() as client:
        t0 = time.perf_counter()
        results = await asyncio.gather(*(worker(c, q, client) for c, q in plan))
        wall = time.perf_counter() - t0
    print(f"  并发组墙钟耗时 {wall:.1f}s（{n} 条 / 并发 {CONCURRENCY}）"
          f"→ 吞吐 ≈ {n / wall:.2f} 条/秒")
    return list(results)


async def main():
    n_seq = int(sys.argv[sys.argv.index("--seq") + 1]) if "--seq" in sys.argv else 100
    n_conc = int(sys.argv[sys.argv.index("--conc") + 1]) if "--conc" in sys.argv else 100

    token = login_token()
    print(f"登录 OK。预热 {len(WARMUP)} 条（不计入统计）...")
    async with httpx.AsyncClient() as client:
        for msg in WARMUP:
            await chat(client, msg, token)
    print("预热完成。\n")

    print(f"== 组 A：顺序发送 {n_seq} 条（并发=1，统计级 P95）==")
    seq = await run_sequential(n_seq, token)
    summarize(f"组A 顺序（并发=1）", seq)

    print(f"\n== 组 B：并发 {CONCURRENCY} 发送 {n_conc} 条（对齐 batch_eval 压测条件）==")
    conc = await run_concurrent(n_conc, token)
    summarize(f"组B 并发={CONCURRENCY}", conc)


if __name__ == "__main__":
    asyncio.run(main())
