"""RAG 回归测试执行器。

用法：uv run python scripts/run_regression.py

每题走真实 rag.search() 判卷，输出分类成绩单。
用途：① 调阈值/top_k 的裁判 ② 改切片/换模型/加 Rerank 的回归安全网
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import rag  # noqa: E402
from scripts.regression_set import REGRESSION_SET  # noqa: E402


def judge(item: dict) -> tuple[bool, int]:
    """判一道题。:return: (是否通过, 命中片段数)"""
    hits = rag.search(item["q"], top_k=rag.TOP_K)
    if item["cat"] == "域外拒绝":
        # 期望：没有片段过阈值（诚实拒答的保障）
        return len(hits) == 0, len(hits)
    # 正例：任一期望关键词出现在任一命中片段即通过
    joined = "\n".join(hits)
    ok = any(kw in joined for kw in item["expect"])
    return ok, len(hits)


def main():
    print(f"共 {len(REGRESSION_SET)} 题，开始回归测试...\n")
    stats: dict[str, dict] = {}
    fails = []

    for item in REGRESSION_SET:
        ok, n_hits = judge(item)
        cat = item["cat"]
        stats.setdefault(cat, {"pass": 0, "total": 0})
        stats[cat]["total"] += 1
        if ok:
            stats[cat]["pass"] += 1
        else:
            fails.append((item, n_hits))
        mark = "✓" if ok else "✗"
        print(f"  {mark} [{cat}] {item['q']}  (命中{n_hits}片)")

    print("\n===== 成绩单 =====")
    total_pass = 0
    for cat, s in stats.items():
        note = ""
        if cat == "域外拒绝" and s["pass"] < s["total"]:
            note = "   ← 语义相邻域外题：检索层不保证为空，由 LLM 层兜底（见 regression_set.py 的职责边界）"
        print(f"  {cat}: {s['pass']}/{s['total']}{note}")
        total_pass += s["pass"]
    print(f"  总计: {total_pass}/{len(REGRESSION_SET)}")

    if fails:
        print("\n===== 未通过明细 =====")
        for item, n_hits in fails:
            print(f"  ✗ [{item['cat']}] {item['q']}  期望含 {item['expect']}，命中{n_hits}片")


if __name__ == "__main__":
    main()
