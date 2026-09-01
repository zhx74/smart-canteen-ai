"""长期记忆：用户事实的抽取、持久化（PostgreSQL 真相源）与语义召回。

架构（对齐旧 Spring AI 模块，并修正其"Redis 当真相源易失"的隐患）：
- extract_facts()：LLM 从对话轮次中抽取用户事实（对应旧 MemoryExtractor）
- PostgreSQL 存事实 + embedding（真相源，绝不丢——旧模块 Redis 真相源易失的修正）
- recall_facts()：按 query 语义召回相关事实（单用户量级小，进程内 cosine 排序）

数据流：
    每轮对话结束 -> extract_facts -> 新事实 embedding 后 INSERT 进 PG
    新对话开始   -> recall_facts(query) -> 取该用户全部事实 -> cosine 排序 -> top-3
"""
import base64
import json

import psycopg
from psycopg.rows import dict_row

from app import config

_RECALL_TOP_K = 3
_RECALL_THRESHOLD = 0.5  # 语义召回相似度下限，宁缺毋滥


def _get_conn():
    return psycopg.connect(config.PG_DSN, row_factory=dict_row)


def init_db():
    """建长期记忆表（幂等，服务启动时调用）。"""
    with _get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS user_facts (
                id SERIAL PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                fact TEXT NOT NULL,
                embedding JSONB NOT NULL,
                created_at TIMESTAMPTZ DEFAULT now()
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_facts_user ON user_facts(user_id)"
        )


def decode_user_id(token: str) -> str:
    """从 JWT payload 解出 userId（不验签——签名校验在 Java 拦截器侧，
    这里只读身份用于记忆隔离；伪造 token 也只会读到不存在的空记忆）。"""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        return str(claims.get("userId", ""))
    except Exception:
        return ""


def extract_facts(user_msg: str, ai_msg: str) -> list[str]:
    """从一轮对话中抽取用户事实（饮食偏好、忌口、住址等）。

    只抽"跨会话有价值"的画像——"订单到哪了"这种问题不是事实。
    temperature=0：抽取任务要确定性，不要创造性。
    """
    from langchain.chat_models import init_chat_model

    llm = init_chat_model(
        model=config.LLM_MODEL,
        model_provider="openai",
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.LLM_BASE_URL,
        temperature=0,
    )
    prompt = f"""从下面这轮对话中，抽取关于"用户本人"的持久性事实。
只抽取跨会话有价值的画像信息，如：饮食偏好/忌口/过敏、常住的宿舍区、身份（新生/毕业生）等。
不要抽取：一次性问题、订单状态、临时意图。
没有可抽取的事实就返回空数组 []。以 JSON 数组返回，每条是一句简短中文。

用户说：{user_msg}
AI 回答：{ai_msg}"""
    resp = llm.invoke(prompt)
    try:
        facts = json.loads(resp.content)
        return [f for f in facts if isinstance(f, str) and f.strip()][:5]
    except (json.JSONDecodeError, TypeError):
        return []


def save_facts(user_id: str, facts: list[str]) -> int:
    """新事实 embedding 后 INSERT 进 PG（真相源）。:return: 实际写入条数（去重后）"""
    if not user_id or not facts:
        return 0
    from app import rag

    # 现有事实去重（不重复存）
    with _get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT fact FROM user_facts WHERE user_id = %s", (user_id,))
        existing = {row["fact"] for row in cur.fetchall()}

        embeddings = rag._get_embeddings()
        saved = 0
        for fact in facts:
            if fact in existing:
                continue
            vec = embeddings.embed_query(fact)
            cur.execute(
                "INSERT INTO user_facts (user_id, fact, embedding) VALUES (%s, %s, %s)",
                (user_id, fact, json.dumps(vec)),
            )
            saved += 1
    return saved


def recall_facts(user_id: str, query: str) -> list[str]:
    """按当前 query 语义召回相关用户事实（对应旧模块的 Milvus 语义检索）。

    实现说明：单用户事实量级小（几十条上限），从 PG 取出后进程内 cosine
    排序即可——存储用 PG（持久），检索计算在内存（轻量），两全其美。
    """
    if not user_id:
        return []
    import numpy as np
    from app import rag

    with _get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT fact, embedding FROM user_facts WHERE user_id = %s", (user_id,)
        )
        rows = cur.fetchall()

    if not rows:
        return []

    qvec = np.array(rag._get_embeddings().embed_query(query))

    scored = []
    for row in rows:
        emb = row["embedding"]
        # psycopg 读 JSONB 返回的是 list；若驱动返回 str 再兜底解析
        fvec = np.array(emb if isinstance(emb, list) else json.loads(emb))
        sim = float(qvec @ fvec / (np.linalg.norm(qvec) * np.linalg.norm(fvec)))
        if sim >= _RECALL_THRESHOLD:
            scored.append((sim, row["fact"]))

    scored.sort(reverse=True)
    return [fact for _, fact in scored[:_RECALL_TOP_K]]
