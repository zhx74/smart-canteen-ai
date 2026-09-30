"""FastAPI 入口：POST /ai/chat（SSE 流式输出）。

启动：uv run python run.py
"""
import asyncio
import json
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.errors import GraphRecursionError

from app import config
from app import memory
from app import rag
from app.agent import create_canteen_agent
from app.schemas import ChatRequest
from app.tools import user_token

log = logging.getLogger("smart-canteen-ai")

# 业务日志输出：uvicorn 只给 uvicorn.* 配了 handler，不配 root，
# 我们的 logger 必须自己挂 StreamHandler，否则 log.info 会被吞掉。
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(
        logging.Formatter("%(asctime)s [%(name)s] %(levelname)s %(message)s")
    )
    log.addHandler(_handler)
log.setLevel(logging.INFO)
log.propagate = False  # 不向上传播，避免和 root/uvicorn 重复

# 短期记忆 checkpointer（PG），lifespan 里初始化
_checkpointer = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """服务生命周期：启动建 PG 连接与 checkpoint 表、预热向量库，关闭时释放。"""
    global _checkpointer
    async with AsyncPostgresSaver.from_conn_string(config.PG_DSN) as saver:
        await saver.setup()  # 首次运行自动建表（checkpoints 等 4 张）
        memory.init_db()     # 建长期记忆表 user_facts

        # 向量库预热：把"首次建库"从请求路径挪到启动阶段。
        # 必须先判 has_index()——build_index() 是无条件 drop + create，
        # 不判的话每次重启都会重新 embed 全部切片（白烧 token、启动多等十几秒）。
        # has_index() 还要求"建库完成标记"在位，所以建库中途失败留下的
        # 残骸（collection 在、数据缺）会被判为未就绪 → 这里重建。
        if not rag.has_index():
            log.info("[rag] 未检测到完整向量库，启动预热建库…")
            n = await asyncio.to_thread(rag.build_index)  # 同步阻塞函数，丢线程池
            log.info("[rag] 预热完成，%s 个切片", n)
        else:
            log.info("[rag] 向量库已就绪，跳过预热")

        _checkpointer = saver
        yield
    _checkpointer = None


app = FastAPI(title="智慧食堂 AI 服务", version="0.1.0", lifespan=lifespan)


@app.get("/ai/health")
async def health():
    """健康检查：AI 服务是否存活。"""
    return {"status": "ok"}


def _extract_and_save_sync(user_id: str, user_msg: str, ai_msg: str):
    """独立线程里同步执行：抽事实 -> 存 PG。"""
    try:
        facts = memory.extract_facts(user_msg, ai_msg)
        if facts:
            n = memory.save_facts(user_id, facts)
            log.info("长期记忆保存 %s 条: %s", n, facts)
    except Exception:
        log.exception("长期记忆处理失败")


async def event_stream(message: str, session_id: str, user_id: str):
    """SSE 事件生成器：把 agent 的事件流转成 SSE 报文。

    报文格式（与前端约定）：
        data: {"content": "..."}   文本片段（LLM 生成的增量 token）
        data: {"tool": "..."}      工具调用状态帧（前端可显示"正在查询..."）
        data: {"done": true}       结束标志（**任何路径都会发，包括 error 之后**）
        data: {"error": "..."}     异常兜底
    """
    full_answer = ""
    try:
        # Agent 创建也放进 try：init_chat_model 在 key 失效 / 模型名写错时会直接抛，
        # 这也属于"LLM 挂了"，必须走降级分支回一帧提示，而不是让 StreamingResponse 裸奔 500。
        agent = create_canteen_agent(
            user_id=user_id, query=message, checkpointer=_checkpointer
        )
        # thread_id = session_id：checkpointer 按它隔离会话，重进会话历史还在
        # recursion_limit：ReAct 循环熔断（见 config.RECURSION_LIMIT）
        run_config = {
            "configurable": {"thread_id": session_id},
            "recursion_limit": config.RECURSION_LIMIT,
        }
        inputs = {"messages": [{"role": "user", "content": message}]}

        log.info("[agent] 收到消息(session=%s): %s", session_id, message)
        async for event in agent.astream_events(inputs, config=run_config, version="v2"):
            kind = event["event"]

            if kind == "on_chat_model_stream":
                # 过滤摘要生成的 token：SummarizationMiddleware 触发摘要时，
                # 会以 metadata.lc_source="summarization" 再调一次模型，
                # 这次调用的 token 不该推给前端，否则会泄露"## 摘要"内容
                if event.get("metadata", {}).get("lc_source") == "summarization":
                    continue
                chunk = event["data"]["chunk"]
                # 只推纯文本 token：工具调用参数走内部通道，不给前端
                if chunk.content and not chunk.tool_call_chunks:
                    full_answer += chunk.content
                    data = json.dumps(
                        {"content": chunk.content}, ensure_ascii=False
                    )
                    yield f"data: {data}\n\n"

            elif kind == "on_tool_start":
                log.info("[tool] 调用 %s(%s)", event["name"], event["data"].get("input"))
                data = json.dumps({"tool": event["name"]}, ensure_ascii=False)
                yield f"data: {data}\n\n"

            elif kind == "on_tool_end":
                log.info("[tool] %s 返回: %s", event["name"], str(event["data"].get("output"))[:120])

        log.info("[agent] 回答完成(%s字): %s", len(full_answer), full_answer)

        # 长期记忆：用独立线程抽取+保存，不依赖事件循环，也不阻塞流式响应
        if user_id and full_answer:
            threading.Thread(
                target=_extract_and_save_sync,
                args=(user_id, message, full_answer),
                daemon=True,
            ).start()

        yield 'data: {"done": true}\n\n'
    except GraphRecursionError:
        # ReAct 熔断：步数耗尽仍未收敛。给用户友好提示而不是报错
        log.warning("[agent] ReAct 循环达到步数上限(%s)，熔断", config.RECURSION_LIMIT)
        data = json.dumps(
            {"content": "这个问题有点复杂，我处理不过来啦 😥 可以拆成几个小问题分开问我试试～"},
            ensure_ascii=False,
        )
        yield f"data: {data}\n\n"
        yield 'data: {"done": true}\n\n'
    except Exception:
        # 固定文案给用户：原始异常里可能带模型名 / URL / key 片段，只进日志不外递。
        # 任何路径都必须以 done 收尾（前端靠它结束 loading），error 分支也不例外。
        log.exception("[agent] 服务异常")
        yield 'data: {"error": "AI 服务暂时不可用，请稍后再试。"}\n\n'
        yield 'data: {"done": true}\n\n'


@app.post("/ai/chat")
async def chat(req: ChatRequest, authorization: str = Header(default="")):
    """AI 对话（SSE 流式）。

    - 请求体：{"message": "...", "session_id": "..."}（同会话传同 id 以恢复记忆）
    - 请求头 authorization：用户 JWT，透传给 Java + 解 userId 用于长期记忆
    """
    user_token.set(authorization)
    user_id = memory.decode_user_id(authorization) if authorization else ""

    return StreamingResponse(
        event_stream(req.message, req.session_id, user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
