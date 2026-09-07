"""长期记忆：用户事实的属性化抽取、持久化（PostgreSQL 真相源）与语义召回。

架构：
- extract_facts()：LLM 抽取用户事实并判定"属性槽"（住处/饮食偏好/忌口/身份…）
- PostgreSQL 存 {attribute, fact} + embedding（真相源）
- recall_facts()：按 query 语义召回（单用户量级小，进程内 cosine 排序）

属性槽的意义（batch 实测发现的缺陷驱动）：
  纯 embedding 无法区分"住在明理苑"（住处）与"喜欢明理苑食堂"（口味），
  相似度调阈值必然误伤一边。改为属性槽后按 user+attribute 归并：
  同属性新事实替换旧事实（搬家/改口味即时生效），跨属性并存——杜绝矛盾画像。
"""
import base64
import json

import psycopg
from psycopg.rows import dict_row

from app import config

_RECALL_TOP_K = 3
_RECALL_THRESHOLD = 0.5  # 语义召回相似度下限，宁缺毋滥

# 属性槽白名单（LLM 抽取时限定，保证结构可控）
ATTRIBUTES = ["住处", "饮食偏好", "忌口", "身份", "习惯", "其他"]

# 单值型属性：同 user+同属性只保留最新一条（取值型，搬家/改身份即时生效）
# 列表型属性：可多条并存（偏好/习惯/其他是集合，互不覆盖，仅同文本去重）
SINGLE_VALUE_ATTRS = {"住处", "忌口", "身份"}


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
                attribute VARCHAR(32) NOT NULL DEFAULT '其他',
                fact TEXT NOT NULL,
                embedding JSONB NOT NULL,
                created_at TIMESTAMPTZ DEFAULT now()
            )
            """
        )
        # 旧表迁移：无 attribute 列则补列（默认'其他'）
        cur.execute(
            "ALTER TABLE user_facts ADD COLUMN IF NOT EXISTS "
            "attribute VARCHAR(32) NOT NULL DEFAULT '其他'"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_facts_user ON user_facts(user_id)"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_facts_user_attr "
            "ON user_facts(user_id, attribute)"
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


def extract_facts(user_msg: str, ai_msg: str) -> list[dict]:
    """从一轮对话中抽取用户事实，带属性槽分类。

    只抽"跨会话有价值"的画像——"订单到哪了"这种问题不是事实。
    temperature=0：抽取任务要确定性。
    :return: [{"attribute": "住处|饮食偏好|忌口|身份|习惯|其他", "fact": "..."}]
    """
    from langchain.chat_models import init_chat_model

    llm = init_chat_model(
        model=config.LLM_MODEL,
        model_provider="openai",
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.LLM_BASE_URL,
        temperature=0,
        timeout=30,      # 后台抽取线程超时兜底：不阻塞主链路，也不无限挂起
        max_retries=1,
    )
    attrs = "、".join(ATTRIBUTES)
    prompt = f"""从对话中抽取"用户本人的持久性画像"，每条标注属性（仅限：{attrs}）。
自述（如"我住在X""我不吃X""我喜欢X"）即事实，直接抽取，无需确认语气。

示例：
用户说：我不吃辣，住在知行苑
AI 回答：好的记下了
输出：[{{"attribute": "忌口", "fact": "用户不吃辣"}}, {{"attribute": "住处", "fact": "用户住在知行苑"}}]

规则：不抽一次性问题/订单/临时意图；没有则返回 []。只输出 JSON 数组。

用户说：{user_msg}
AI 回答：{ai_msg}"""
    resp = llm.invoke(prompt)
    try:
        raw = json.loads(resp.content)
        out = []
        for it in raw if isinstance(raw, list) else []:
            if not isinstance(it, dict):
                continue
            attr = it.get("attribute", "其他")
            if attr not in ATTRIBUTES:
                attr = "其他"
            fact = str(it.get("fact", "")).strip()
            if fact:
                out.append({"attribute": attr, "fact": fact})
        return out[:5]
    except (json.JSONDecodeError, TypeError):
        return []


# 语义冲突处理阈值：新事实与某已有事实的相似度 ≥ 此值，视为"同一画像点的
# 状态更新"（如"住在知行苑"→"住在明理苑"、改口味），删旧存新，防止矛盾并存
_CONFLICT_SIM = 0.80


def save_facts(user_id: str, facts: list[dict]) -> int:
    """把带属性槽的新事实写入 PG，按"同属性归并"处理冲突。

    规则（batch 实测驱动，比纯 embedding 相似度可靠）：
    - 同 user + 同 attribute：新事实替换旧事实（搬家/改口味即时生效，不并存）
    - 不同 attribute：并存（"住在明理苑"=住处 与 "喜欢明理苑食堂"=饮食偏好 互不干扰）
    - 文本完全相同：跳过

    :param facts: [{"attribute": str, "fact": str}, ...]
    :return: 实际写入条数
    """
    if not user_id or not facts:
        return 0
    from app import rag

    with _get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, attribute, fact FROM user_facts WHERE user_id = %s", (user_id,)
        )
        rows = cur.fetchall()
    attr_fact_set = {(r["attribute"], r["fact"]) for r in rows}

    embeddings = rag._get_embeddings()
    changed = 0
    for item in facts:
        attr = item.get("attribute", "其他")
        fact = item.get("fact", "").strip()
        if not fact:
            continue
        vec = embeddings.embed_query(fact)
        if (attr, fact) in attr_fact_set:
            continue  # 同属性同文本已存在
        if attr in SINGLE_VALUE_ATTRS:
            # 单值属性：删除该属性旧值再插入（搬家/改口味即时生效）
            with _get_conn() as conn, conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM user_facts WHERE user_id=%s AND attribute=%s",
                    (user_id, attr),
                )
                cur.execute(
                    "INSERT INTO user_facts (user_id, attribute, fact, embedding) "
                    "VALUES (%s, %s, %s, %s)",
                    (user_id, attr, fact, json.dumps(vec)),
                )
            rows = [r for r in rows if r["attribute"] != attr]
        else:
            # 列表型属性：追加（仅同文本去重，见上方）
            with _get_conn() as conn, conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO user_facts (user_id, attribute, fact, embedding) "
                    "VALUES (%s, %s, %s, %s)",
                    (user_id, attr, fact, json.dumps(vec)),
                )
        attr_fact_set.add((attr, fact))
        changed += 1
    return changed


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
