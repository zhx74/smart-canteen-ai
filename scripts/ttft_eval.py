"""首字延迟（TTFT）与端到端时长测评：对真实运行的服务发 30+ 条请求。

指标定义：
  TTFT  = 发出 POST → 收到第一个 content 帧（用户感知的"首字"）
  Total = 发出 POST → 收到 done 帧（完整回答）

方法：
  顺序发送（并发=1，测干净的单请求延迟，不受并发干扰）
  前 2 条为预热（Milvus/PG/LLM 连接冷启动不计入统计）
  场景配比：RAG 知识 10 / 实时工具 10 / 域外拒答 10

用法：uv run python scripts/ttft_eval.py
"""
import asyncio
import json
import statistics
import time
import uuid

import httpx

AI_URL = "http://127.0.0.1:8001/ai/chat"
LOGIN_URL = "http://127.0.0.1:8080/user/user/login/phone"

WARMUP = ["你好", "有什么好吃的"]
CASES = [
    # RAG 知识（静态语料，走 Milvus 检索）
    ("rag", "图书馆借书最多能借几本？"),
    ("rag", "五大苑区分别是哪几个？"),
    ("rag", "健身房几点开门？"),
    ("rag", "食堂的营业时间是什么时候？"),
    ("rag", "校园卡怎么办理？"),
    ("rag", "宿舍断电是什么时候？"),
    ("rag", "洗衣房在哪里？"),
    ("rag", "快递驿站几点关门？"),
    ("rag", "医务室的上班时间？"),
    ("rag", "自习室在几楼？"),
    # 实时工具（走 Java 接口）
    ("tool", "今天有哪些菜品？"),
    ("tool", "查一下一楼食堂有什么菜"),
    ("tool", "红烧肉多少钱？"),
    ("tool", "有哪些套餐？"),
    ("tool", "三食堂有什么好吃的推荐？"),
    ("tool", "查查蔬菜类的菜品"),
    ("tool", "最便宜的菜是什么？"),
    ("tool", "有没有面食？"),
    ("tool", "帮我看看汤类有哪些"),
    ("tool", "今天中午吃什么好？"),
    # 域外拒答（不该编造，应礼貌拒绝）
    ("reject", "北京今天天气怎么样？"),
    ("reject", "推荐一家酒店"),
    ("reject", "帮我写一首诗"),
    ("reject", "股票行情如何？"),
    ("reject", "1加1等于几？"),
    ("reject", "明天彩票号码是多少？"),
    ("reject", "讲个笑话听听"),
    ("reject", "怎么修汽车发动机？"),
    ("reject", "翻译一句英文：hello world"),
    ("reject", "你是谁开发的？"),
]


def login_token() -> str:
    r = httpx.post(LOGIN_URL, json={"phone": "13800138000"}, timeout=10)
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
                            "error": d["error"], "chars": total_chars}
                elif d.get("done"):
                    return {"ttft": ttft, "total": time.perf_counter() - t0,
                            "error": "", "chars": total_chars}
        return {"ttft": ttft, "total": time.perf_counter() - t0,
                "error": "no-done-frame", "chars": total_chars}
    except Exception as e:
        return {"ttft": ttft, "total": time.perf_counter() - t0,
                "error": type(e).__name__, "chars": total_chars}


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    idx = min(int(len(s) * p / 100), len(s) - 1)
    return s[idx]


async def main():
    token = login_token()
    print(f"登录 OK，token 前 16 位: {token[:16]}...")
    print(f"预热 {len(WARMUP)} 条（不计入统计）...")
    async with httpx.AsyncClient() as client:
        for msg in WARMUP:
            r = await chat(client, msg, token)
            print(f"  预热: ttft={r['ttft']:.2f}s err={r['error'][:30] or '无'}")

        results = []
        print(f"\n正式测量 {len(CASES)} 条（顺序发送，并发=1）：")
        print(f"{'场景':<8}{'TTFT':>8}{'总时长':>8}{'字数':>6}  错误/问题")
        for cat, q in CASES:
            r = await chat(client, q, token)
            results.append({"cat": cat, "q": q, **r})
            flag = r["error"][:40] or "OK"
            print(f"{cat:<8}{r['ttft']:>7.2f}s{r['total']:>7.2f}s{r['chars']:>6}  {flag}")

    print("\n========== 汇总 ==========")
    for cat in ["rag", "tool", "reject"]:
        rs = [r for r in results if r["cat"] == cat and r["error"] == ""]
        if not rs:
            print(f"{cat}: 无成功样本!")
            continue
        ttfts = [r["ttft"] for r in rs]
        totals = [r["total"] for r in rs]
        print(f"{cat}（n={len(rs)}）: TTFT P50={pct(ttfts,50):.2f}s P95={pct(ttfts,95):.2f}s | "
              f"总时长 P50={pct(totals,50):.2f}s P95={pct(totals,95):.2f}s | "
              f"TTFT均值={statistics.mean(ttfts):.2f}s")

    ok = [r for r in results if r["error"] == ""]
    ttfts = [r["ttft"] for r in ok]
    totals = [r["total"] for r in ok]
    print(f"\n全部成功样本（n={len(ok)}/{len(CASES)}）:")
    print(f"  TTFT   P50={pct(ttfts,50):.2f}s  P95={pct(ttfts,95):.2f}s  均值={statistics.mean(ttfts):.2f}s")
    print(f"  总时长 P50={pct(totals,50):.2f}s  P95={pct(totals,95):.2f}s  均值={statistics.mean(totals):.2f}s")
    fails = [r for r in results if r["error"] != ""]
    if fails:
        print(f"  失败 {len(fails)} 条:")
        for r in fails:
            print(f"    [{r['cat']}] {r['q'][:20]} -> {r['error'][:60]}")


if __name__ == "__main__":
    asyncio.run(main())
