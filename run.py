"""启动脚本：uv run python run.py

为什么不能直接 uvicorn app.main:app：
Windows 默认的 ProactorEventLoop 与 psycopg 异步驱动不兼容
（报错：Psycopg cannot use the 'ProactorEventLoop'）。
新版 uvicorn 自建事件循环会绕过全局 policy，所以这里用
asyncio.run(loop_factory=...) 显式指定 SelectorEventLoop，
把 uvicorn 的 serve 跑在我们自己的循环里。
"""
import asyncio
import logging

import uvicorn

# 让自定义 logger（smart-canteen-ai 等）能输出到控制台——
# uvicorn 只给 uvicorn.* 配 handler，不配 root，否则业务日志会被吞掉
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)


async def serve():
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=8001)
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    # psycopg 官方建议的写法：Windows 下显式用 SelectorEventLoop
    asyncio.run(serve(), loop_factory=asyncio.SelectorEventLoop)
