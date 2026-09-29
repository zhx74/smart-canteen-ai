"""AI Agent：create_agent + 系统提示词 + 工具 + 双层记忆 + 上下文压缩。"""
import httpx
from langchain.chat_models import init_chat_model
from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware

from app import config
from app import memory
from app.tools import search_dishes, get_order_status, search_knowledge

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
            )
        ],
    )
