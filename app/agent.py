"""AI Agent：create_agent + 系统提示词 + 工具 + 双层记忆。"""
from langchain.chat_models import init_chat_model
from langchain.agents import create_agent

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
- 与食堂和点餐无关的问题，礼貌说明你的服务范围
"""


def _build_llm():
    return init_chat_model(
        model=config.LLM_MODEL,
        model_provider="openai",  # DeepSeek 兼容 OpenAI 接口
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.LLM_BASE_URL,
        temperature=0.7,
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

    return create_agent(
        model=_build_llm(),
        tools=[search_dishes, get_order_status, search_knowledge],
        system_prompt=prompt,
        checkpointer=checkpointer,
    )
