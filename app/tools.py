"""工具集：AI 的"手"，通过 HTTP 调用 Java 后端业务接口。

鉴权约定：前端请求头里的用户 JWT 由 FastAPI 透传到工具，
Java 拦截器从 token 解出 userId（BaseContext），订单归属校验全部在 Java 侧完成。
"""
import asyncio
import contextvars
import logging

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app import config
from app import rag

log = logging.getLogger("smart-canteen-ai")  # 复用 main.py 配置的 logger（同进程共享 handler）

# ---------------------------------------------------------------------------
# token 传递通道：FastAPI 请求头 -> ContextVar -> 工具函数
#
# 为什么用 contextvars：工具是由 agent（LLM）内部调用的，调用参数只包含
# 模型生成的字段（keyword/order_id 等），token 不可能作为参数传进来。
# ContextVar 在同一个请求（协程链）内全局可见、跨请求隔离，天然适合
# 携带"每次请求一份"的上下文数据——等价于 Java 里 ThreadLocal 的异步版。
# ---------------------------------------------------------------------------
user_token: contextvars.ContextVar[str] = contextvars.ContextVar("user_token", default="")


async def call_java(path: str) -> dict:
    """调用 Java 后端接口的统一入口。

    :param path: 接口路径，如 /user/dish/list
    :return: Java 返回的 JSON（Result 结构：code/msg/data）
    :raises httpx.HTTPError: 连接失败、超时等网络异常（由各工具自行降级）
    """
    # 分项设超时：read 给 10s（Java 是内网同步接口，正常毫秒级，10s 已是几十倍余量），
    # connect 收到 3s —— 传单个数字会让四项全等于该值，Java 没起时"连接被拒"要白等 10s。
    #
    # trust_env=False：内网调用绝不交给系统代理。
    # httpx 默认 trust_env=True 会读 all_proxy / http_proxy —— 环境里一旦是 socks5://，
    # localhost:8080 的请求会被丢给代理，表现为"超时/连不上"，而不是明确的连接拒绝。
    # （config.py 已在入口摘掉 socks 变量，这里是第二道保险：别的入口/测试脚本直接用
    #   call_java 时也不会被环境带偏。）
    async with httpx.AsyncClient(
        base_url=config.JAVA_API_BASE,
        timeout=httpx.Timeout(10, connect=3),
        trust_env=False,
    ) as client:
        # 用户端 JWT 的请求头名是 "authentication"（"token" 是管理端专用，别搞混）
        resp = await client.get(path, headers={"authentication": user_token.get()})
        resp.raise_for_status()
        return resp.json()


async def call_java_safe(path: str, action: str) -> str:
    """调用 Java 并把一切异常翻译成"给模型看的文本"。

    agent 的铁律：工具永不抛异常——把降级信息当正常结果返回，
    模型读到后会自己组织人话回复（如"服务暂不可用"），链路不至于崩。
    """
    try:
        return await call_java(path)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 401:
            return {"code": 0, "msg": "用户登录已失效，请重新登录"}
        return {"code": 0, "msg": f"{action}失败（HTTP {e.response.status_code}）"}
    except httpx.HTTPError:
        return {"code": 0, "msg": f"{action}服务暂时不可用，请稍后再试"}


# ---------------------------------------------------------------------------
# 菜品查询：直接调 Java 的关键词搜索接口（/user/dish/search）
# 此前的 60s 进程内缓存已废弃——Java 侧加了搜索接口后，无需再拉全量本地过滤。
# ---------------------------------------------------------------------------


class SearchDishesInput(BaseModel):
    """search_dishes 的参数定义。这个 docstring 和字段描述会被
    转成 JSON Schema 发给 DeepSeek，是它决定'何时调用、怎么传参'的唯一依据。"""

    keyword: str = Field(
        default="",
        description="口味或食材关键词，如'辣'、'面'、'麻辣'；查全部菜品则留空",
    )


@tool("search_dishes", args_schema=SearchDishesInput)
async def search_dishes(keyword: str = "") -> str:
    """搜索食堂在售菜品。当用户询问'有什么吃的''推荐菜品''有没有辣的/面食'等
    与菜品相关的问题时使用。返回菜品的名称、价格和简介。"""

    # 直接调 Java 的关键词搜索接口，留空查全部在售菜品
    kw = keyword.strip()
    path = f"/user/dish/search?keyword={kw}" if kw else "/user/dish/search"
    result = await call_java_safe(path, "菜品查询")
    if result.get("code") != 1:
        return result.get("msg") or "菜品服务暂时不可用，请稍后再试"

    dishes = result.get("data") or []
    if not dishes:
        return f'没有找到与"{keyword}"相关的在售菜品，可以换个关键词试试。'

    # 最多给模型 5 条，防止上下文被撑爆，也逼它回答精炼
    # 字段级兜底：name/description 的空串按"缺失"处理；
    # price 单独用 `is not None` 判 —— **「0 元」是合法价格**，用 `or` 会把它误兜成 '--'。
    lines = [
        f"{i}. {d.get('name') or '未命名菜品'} - "
        f"¥{d.get('price') if d.get('price') is not None else '--'}"
        f"：{d.get('description') or '暂无简介'}"
        for i, d in enumerate(dishes[:5], 1)
    ]
    total = len(dishes)
    more = f"\n（共 {total} 个相关菜品，以上为前 5 个）" if total > 5 else ""
    return "\n".join(lines) + more


class GetOrderStatusInput(BaseModel):
    order_id: int = Field(description="订单ID，纯数字，如 1、25")


@tool("get_order_status", args_schema=GetOrderStatusInput)
async def get_order_status(order_id: int) -> str:
    """查询订单的当前状态。当用户询问'我的订单到哪了''订单几号好了''订单状态'时使用。
    用户没提供订单号时，不要调用本工具，直接请用户提供订单号。"""

    result = await call_java_safe(f"/user/order/orderDetail/{order_id}", "订单查询")

    # Java 的 Result 包装：code==1 成功，code==0 业务失败（msg 里是原因）
    if result.get("code") != 1:
        # 典型场景：订单不存在 / 不是当前用户的订单（Java 从 JWT 解 userId 校验归属）
        # 不再套"查询失败："前缀：call_java_safe 的降级文案（"订单查询服务暂时不可用，请稍后再试"）
        # 与 Java 的 msg 本身都是完整句子，再套前缀会叠成"查询失败：订单查询服务暂时不可用…"
        return result.get("msg") or "订单不存在或无权查看"

    order = result.get("data") or {}
    status_map = {
        1: "待付款", 2: "待接单", 3: "已接单",
        4: "派送中", 5: "已完成", 6: "已取消",
    }
    status = status_map.get(order.get("status"), "未知状态")

    return (
        f"【订单详情】\n"
        f"订单号：{order.get('number') or '未知'}\n"
        f"状态：{status}\n"
        f"收货人：{order.get('consignee') or '未知'}\n"
        f"地址：{order.get('address') or '未知'}\n"
        f"金额：¥{order.get('amount') or '0'}"
    )


class SearchKnowledgeInput(BaseModel):
    # min_length=1：`str` 本身不禁止空串，而空 query 是一种**实际会发生**的输入
    # —— 最常见的原因是「query 必填 + 模型不知道要查什么」：模型面对"必须给参数"
    # 和"没内容可填"的两难时，**填个空串比判断"我不该调工具"容易**（填 "" 是服从
    # schema，不调工具要做一次自我否定）。实测：去掉 min_length 时 query="" 会被
    # pydantic 放行 → 工具真执行 → 空向量检索 → 只能靠工具兜底返回"没找到"。
    # 加上后空串在 schema 层就被拦，由 ToolNode 包成 error ToolMessage 回喂模型自愈
    # —— 与 order_id（必填字段缺失）的处理方式对齐，也与 ChatRequest.message 同款手法。
    # 注意 keyword **不能**加：那个字段空 = 查全部，是合法语义。
    query: str = Field(
        min_length=1,
        description="完整的自然语言查询。应包含食堂名或主题的完整描述，"
                    "例如'大西北食堂的泡馍价格'而不是只传'泡馍'"
    )


@tool("search_knowledge", args_schema=SearchKnowledgeInput)
async def search_knowledge(query: str) -> str:
    """检索食堂与校园知识库。适用场景：食堂名称/位置/营业时间/支付方式/退款规则/
    菜品介绍/校园设施/宿舍/图书馆/交通等一切与学校或食堂相关的咨询。
    注意：查询的是静态知识库；实时的在售菜品和订单请用 search_dishes/get_order_status。"""

    try:
        # 检索链是同步阻塞的（embedding 走外部网络 + Milvus 本地检索），在 async 函数里
        # 直接调会阻塞事件循环、把同进程其它请求一起卡住，所以丢线程池执行。
        rich = await asyncio.to_thread(rag.search_rich, query)
    except Exception as e:
        # 降级而不是让 agent 崩：原因写进日志（含"未建库"这类可预期状态），
        # 只把面向用户的文案交回模型去转述，不把内部细节递给用户。
        log.warning("[rag] 检索异常（降级返回）: %s | %s", query[:30], e)
        return "知识库服务暂时不可用，请稍后再试。"

    if not rich:
        log.info("[rag] 检索「%s」无命中", query[:30])
        return f'知识库中没有找到与"{query}"相关的信息，建议用户换个问法或咨询食堂服务台。'

    # 取值与拼装同样要兜：rag 返回结构的键名一旦漂移（比如 text 被改名），下面就是
    # KeyError —— 而它原本在 try/except 之外，会一路冒到 graph 外面，最后只剩中间件
    # 那句泛化的"这个查询暂时失败了"。在这里兜住能给出更准确的"知识库服务不可用"。
    # 字段一律 .get()，避免日志行本身成为新的崩溃点。
    try:
        # 溯源日志：命中来自哪个文件的哪个区块、相似度多少
        for h in rich:
            log.info(
                "[rag] 命中 %.3f < %s · %s >",
                h.get("score") or 0,
                h.get("source") or "?",
                h.get("section") or "?",
            )
        texts = [t for t in (h.get("text") or "" for h in rich) if t.strip()]
        if not texts:
            log.warning("[rag] 命中 %d 条但 text 均为空（结构漂移？）", len(rich))
            return "知识库中的相关内容暂时无法读取，建议用户换个问法或咨询食堂服务台。"
        return "\n\n---\n\n".join(texts)
    except Exception as e:
        log.exception("[rag] 结果拼装异常（降级返回）: %s", e)
        return "知识库服务暂时不可用，请稍后再试。"
