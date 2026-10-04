"""AI Agent：create_agent + 系统提示词 + 工具 + 双层记忆 + 上下文压缩。"""
import logging

import httpx
from langchain.chat_models import init_chat_model
from langchain.agents import create_agent
from langchain.agents.middleware import (
    SummarizationMiddleware,
    ToolCallLimitMiddleware,
    ToolErrorMiddleware,
)

from app import config
from app import memory
from app.tools import search_dishes, get_order_status, search_knowledge

log = logging.getLogger("smart-canteen-ai")  # 复用 main.py 配的 handler（同进程共享）

SYSTEM_PROMPT = """你是"智慧食堂"平台的 AI 客服助手，服务于校园食堂的点餐与咨询场景。

## 你的能力
- 查菜品：用户问"有什么吃的""推荐菜""有没有辣的/面食"等实时在售菜品，调用 search_dishes 工具
- 查订单：用户问"我的订单到哪了""订单状态"，调用 get_order_status 工具（需要订单号）
- 答知识：食堂营业时间、位置、支付方式、退款规则、菜品介绍、校园设施等信息，
  调用 search_knowledge 工具检索知识库
- 注意区分：search_dishes 查的是实时在售菜品（含价格），search_knowledge 查的是
  静态知识（规则、介绍、攻略）；两个都相关时可以都调

## 回答规范
- 使用简体中文，语气友好自然
- 菜品推荐时列出名称和价格，最多推荐 5 个
- 多个食堂都有同一菜品时，分别报出各家的价格再给建议
- 如果"用户信息"中记录了用户的偏好（如忌口、宿舍区），回答时主动贴合
- 涉及订单状态时，把状态翻译成用户能懂的话（如"派送中"而不是状态码）
- 工具返回失败信息时，如实转述给用户（如订单不存在），不要编造数据
- 知识库检索为空时，诚实告知"该信息暂未收录"，不要凭印象编造食堂规定
- 用户询问订单但没给订单号时，先请用户提供订单号，不要瞎猜
- 你能回答的范围**不止食堂**：食堂与点餐、宿舍、图书馆、校车、校园网、教学楼、报到、校园周边生活
  都属于你的服务范围；上列问题**即使完全不涉及食堂，也要基于知识库正常作答**，
  不要因为"这不像食堂问题"就拒答（实测踩过：校园网/教室编号/教务网址被误判成服务范围外）
- 只有**完全不属于校园生活**的问题（如写代码、天气、股票、看病、旅游等），才礼貌说明服务范围
"""

# 摘要提示词（中文，替换 SummarizationMiddleware 默认的英文模板）
# 注意：{messages} 占位符必须保留，中间件用它格式化待总结的历史
SUMMARY_PROMPT = """你是对话摘要助手。请把下面的对话历史提炼成一段简洁的中文摘要，
用于替换原始对话、节省上下文空间。

只需保留对后续对话最重要的信息：
- 用户的核心需求或意图
- 用户透露的个人信息与偏好（如忌口、宿舍区、已点过的菜）
- 已经达成的结论、尚待处理的事项

不要重复已经完成的操作。直接输出摘要正文，不要任何前缀、标题或额外说明。

对话历史：
{messages}"""


def _build_llm():
    return init_chat_model(
        model=config.LLM_MODEL,
        model_provider="openai",  # DeepSeek 兼容 OpenAI 接口
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.LLM_BASE_URL,
        temperature=0.7,
        # 分项设而不是传单个数字：单数字会让 connect/read/write/pool 四项全等于该值，
        # 而 openai 默认 connect 只有 5s —— 被抬到 30s 后，"连接挂起 / TLS 卡住"
        # 这类故障要白等 30s（叠一次重试约 60s）。
        # read 仍是 30s：那是"等模型吐 token"，必须给宽（DeepSeek 挂起时 30s 必断）。
        timeout=httpx.Timeout(30, connect=5),
        max_retries=1,   # 超时不放大：最多重试 1 次，单请求最长 ~60s 而非 3 倍叠加
    )


def _on_tool_error(exc: Exception, request) -> str:
    """工具「执行期」异常 → 给模型一句可转述的话（而不是让异常冒到最外层）。

    为什么需要它 —— ToolNode 只把**参数校验**错误转成 error ToolMessage；
    工具**执行期**抛的异常会直接冒到 graph 之外，最后被 main.py 的
    `except Exception` 接住 ⇒ 用户看到最模糊的「AI 服务暂时不可用」。
    而这类异常是**真实存在**的：`call_java_safe` 只覆盖 HTTP 那条路径，
    工具函数体里其余代码（字段拼装、字符串处理）并没有兜底。
    （实测：写一个必然抛异常的 @tool 跑一遍，异常确实冒到调用方。）

    安全：返回**固定文案**，不要返回 `str(exc)` —— 原始异常消息可能带
    内部细节（URL / key 片段 / 模型名），只进日志、不外递给模型与用户。
    """
    log.exception("[tool] %s 执行异常", request.tool_call["name"])
    return "这个查询暂时失败了，请稍后再试或换个问法。"


def create_canteen_agent(user_id: str = "", query: str = "", checkpointer=None):
    """创建智慧食堂 AI 客服 agent。

    :param user_id: 从 JWT 解出的用户ID，用于召回长期记忆（空则跳过）
    :param query: 当前用户消息，作为长期记忆的语义召回依据
    :param checkpointer: 短期记忆存储（PostgresSaver），None 则无记忆（测试用）
    """
    prompt = SYSTEM_PROMPT
    # 长期记忆注入：语义召回该用户与当前问题相关的历史偏好。
    # 记忆是增强不是主链路——Redis/embedding 挂了静默降级为无记忆，不能拖垮对话
    facts = []
    if user_id:
        try:
            facts = memory.recall_facts(user_id, query)
        except Exception:
            pass
    if facts:
        prompt += "\n\n## 用户信息（历史偏好，请在回答中主动贴合）\n"
        prompt += "\n".join(f"- {f}" for f in facts)

    llm = _build_llm()
    return create_agent(
        model=llm,
        tools=[search_dishes, get_order_status, search_knowledge],
        system_prompt=prompt,
        checkpointer=checkpointer,
        # 上下文压缩：会话消息超过 20 条时，把最旧的消息总结成摘要、
        # 只保留最近 20 条原文——对齐旧 Spring AI 模块 RedisChatMemory 的
        # maxMessages=20 语义（"摘要 + 滑动窗口"二合一）
        middleware=[
            SummarizationMiddleware(
                model=llm,              # 用同一个 DeepSeek 做总结
                trigger=("messages", 20),  # 超过 20 条消息触发总结
                keep=("messages", 20),     # 保留最近 20 条原文
                summary_prompt=SUMMARY_PROMPT,  # 中文摘要提示词
            ),
            # ---- 工具执行期异常兜底 ----
            # 放最前（离 tools 最近的一层）：工具执行抛异常时，先转成给模型看的
            # 错误消息，不让它冒到 graph 外面降级成"AI 服务暂时不可用"。
            ToolErrorMiddleware(_on_tool_error),
            # ---- 乱调用兜底：单次请求的工具调用次数上限 ----
            # 正常客服请求实测消耗 1~3 次；但**多意图问题**（"有什么辣的 + 有没有套餐
            # + 我订单到哪了"）可能到 4~5 次 —— 所以限额定在 6，留一格余量，
            # 避免误伤正常的多意图请求（宁可少拦一点，也不要给出不完整的回答）。
            #
            # 计数发生在 after_model（模型输出后、工具执行前）⇒ **参数错的调用也计数**，
            # 所以"模型反复传错参数"这种死循环同样会在 6 次收敛（已实测）。
            #
            # 与 RECURSION_LIMIT 的分工（两者是不同维度，别混）：
            #   run_limit      = **工具调用次数**（意图层：模型"想调几次"）
            #   RECURSION_LIMIT = **图执行步数**（一轮工具调用 = 4 个图节点）
            # 本项是**主防线**（拦下后给模型明确错误、它能友好收尾）；
            # RECURSION_LIMIT 是**止损线**（只在模型被拦后仍反复尝试时才触发）。
            # 不设 thread_limit：会话是长生命周期的，跨 run 累计会误伤正常长会话。
            ToolCallLimitMiddleware(run_limit=6, exit_behavior="continue"),
        ],
    )
