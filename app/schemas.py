"""请求/响应模型（Pydantic）。"""


from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """POST /ai/chat 请求体"""

    message: str = Field(..., min_length=1, description="用户消息")
    session_id: str = Field(..., min_length=1, description="会话ID，同一会话传同一个值")
