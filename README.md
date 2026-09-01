# smart-canteen-ai

智慧食堂平台的 AI 模块：LangChain Agent + RAG 知识库 + FastAPI SSE 流式输出。

调用的业务数据（菜品、订单）来自 Java 后端 `smart-canteen-platform`（默认 http://localhost:8080），
需先启动 Java 服务。

## 结构

```
app/
├── main.py      # FastAPI 入口：POST /ai/chat（SSE）
├── config.py    # 配置加载（.env）
├── agent.py     # create_agent + 系统提示词 + 记忆
├── tools.py     # 3 个工具：查菜品 / 查订单 / 知识库检索
├── rag.py       # 语料切片 + embedding + FAISS
└── schemas.py   # 请求/响应模型
knowledge/       # RAG 语料（4 个 txt）
scripts/
└── build_kb.py  # 重建向量库脚本
```

## 启动

```bash
uv sync
cp .env.example .env   # 填入 DASHSCOPE_API_KEY
uv run python scripts/build_kb.py   # 首次建向量库
uv run uvicorn app.main:app --port 8001
```
