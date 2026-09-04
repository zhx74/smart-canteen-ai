"""端到端 RAG 评测（轻量 LLM-as-judge）：检索 → 生成 → 裁判打分。

指标：
  faithfulness(忠实度)：回答的论断是否都有检索上下文作依据（防幻觉核心）
  relevance(相关性)：    是否答到问题上

模型分工（避免自评偏置）：
  生成 = DeepSeek（对话模型，和线上一致）
  裁判 = DashScope qwen-plus（独立裁判，不参与生成）

用法：uv run python scripts/eval_end_to_end.py
成本：18 题 × (1 生成 + 1 裁判) ≈ 36 次 LLM 调用
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langchain.chat_models import init_chat_model  # noqa: E402

from app import config, rag  # noqa: E402
from scripts.regression_set import REGRESSION_SET  # noqa: E402


def _gen_llm():
    """生成模型 = DeepSeek（与线上 agent 一致）。"""
    return init_chat_model(
        model=config.LLM_MODEL,
        model_provider="openai",
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.LLM_BASE_URL,
        temperature=0.2,
    )


def _judge_llm():
    """裁判模型 = DashScope qwen-plus（独立于生成方）。"""
    return init_chat_model(
        model="qwen-plus",
        model_provider="openai",
        api_key=config.DASHSCOPE_API_KEY,
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        temperature=0,
    )


GEN_PROMPT = """你是问答评测中的被考模型。请仅根据下面提供的"参考资料"回答问题。
规则：
- 参考资料足以回答就正常回答，尽量简洁（不超过 80 字）
- 参考资料不足以回答时，明确回答"资料中没有相关信息"，不要编造

参考资料：
{context}

问题：{question}"""

JUDGE_PROMPT = """你是严格的 RAG 质量裁判。请从两个维度给"回答"打分：

1. faithfulness（忠实度，0~1）：回答中的每个论断是否都能在"参考资料"中找到依据。
   只要回答里出现参考资料中没有的信息（编造/推断当事实），faithfulness 就必须 ≤0.3。
   如果模型诚实说"资料中没有"而资料确实没有，faithfulness 给 1。

2. relevance（相关性，0~1）：回答是否正面回应了问题，没有答非所问。

只输出 JSON，不要多余文字：
{{"faithfulness": 0.0~1.0 的一个小数, "relevance": 0.0~1.0 的一个小数, "reason": "一句话理由"}}

问题：{question}

参考资料：
{context}

回答：
{answer}"""


def _answer(gen, q: str, context: str) -> str:
    resp = gen.invoke(GEN_PROMPT.format(question=q, context=context or "(无命中片段)"))
    return (resp.content or "").strip()


def _judge(judge, q: str, context: str, answer: str) -> dict:
    resp = judge.invoke(JUDGE_PROMPT.format(question=q, context=context or "(无命中片段)", answer=answer))
    try:
        out = json.loads(resp.content)
        return {"faithfulness": float(out["faithfulness"]), "relevance": float(out["relevance"]),
                "reason": str(out.get("reason", ""))}
    except Exception:
        return {"faithfulness": 0.0, "relevance": 0.0, "reason": f"裁判输出异常: {resp.content[:80]}"}


def main():
    gen, judge = _gen_llm(), _judge_llm()
    print(f"共 {len(REGRESSION_SET)} 题，开始端到端评测（生成=DeepSeek，裁判=qwen-plus）...\n")

    rows, totals = [], {"faithfulness": 0.0, "relevance": 0.0}
    for item in REGRESSION_SET:
        q = item["q"]
        hits = rag.search(q, top_k=3)
        context = "\n---\n".join(hits) if hits else ""
        answer = _answer(gen, q, context)
        score = _judge(judge, q, context, answer)
        totals["faithfulness"] += score["faithfulness"]
        totals["relevance"] += score["relevance"]
        rows.append((item["cat"], q, len(hits), score, answer))

    n = len(rows)
    print(f"===== 端到端评测报告（{n} 题）=====")
    print(f"faithfulness 平均: {totals['faithfulness'] / n:.2f}")
    print(f"relevance    平均: {totals['relevance'] / n:.2f}\n")
    print("逐题明细（faithfulness/relevance 低分标注 ★）：")
    for cat, q, nhits, s, ans in rows:
        flag = " ★" if s["faithfulness"] < 0.7 or s["relevance"] < 0.7 else ""
        print(f"  [{cat}] {q} (命中{nhits}片) F={s['faithfulness']:.2f} R={s['relevance']:.2f}{flag}")
        print(f"      答: {ans[:60]}")
        if s["reason"]:
            print(f"      判: {s['reason'][:70]}")


if __name__ == "__main__":
    main()
