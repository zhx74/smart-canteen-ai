"""配置加载：集中读取 .env，全项目共用这一个入口。"""
import os
from pathlib import Path

from dotenv import load_dotenv

# 加载项目根目录下的 .env
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# ---- 对话模型（DeepSeek） ----
DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
LLM_MODEL: str = os.getenv("LLM_MODEL", "deepseek-chat")
LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")

# ---- Embedding（RAG 用，仍走 DashScope） ----
DASHSCOPE_API_KEY: str = os.getenv("DASHSCOPE_API_KEY", "")
EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "text-embedding-v3")

# Java 后端地址
JAVA_API_BASE: str = os.getenv("JAVA_API_BASE", "http://localhost:8080")

# AI 服务端口
AI_PORT: int = int(os.getenv("AI_PORT", "8001"))

# 短期记忆（checkpointer）+ 长期记忆（user_facts）：PostgreSQL
# 真实连接串放 .env（含密码，不入 Git）；此处默认值仅作占位提示
PG_DSN: str = os.getenv("PG_DSN", "postgresql://USER:PASSWORD@127.0.0.1:5432/canteen_ai")

# 知识库语料目录与向量库存储目录（项目根下）
BASE_DIR: Path = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR: Path = BASE_DIR / "knowledge"
STORAGE_DIR: Path = BASE_DIR / "storage"

# RAG 向量库：Milvus（Lite 嵌入式模式，URI 指向本地文件，无需 Docker）
# 注意：环境变量加 AI_ 前缀——pymilvus 自己也读同名的 MILVUS_URI（期望
# http://host:port），若同名且值为本地文件路径会污染它 import 时的解析
MILVUS_URI: str = os.getenv("AI_MILVUS_URI", str(STORAGE_DIR / "milvus.db"))
MILVUS_COLLECTION: str = os.getenv("AI_MILVUS_COLLECTION", "canteen_knowledge")

# ReAct 循环熔断：LangGraph 图执行步数上限（1 轮工具调用消耗 2 步 + 最终回答 1 步）
# 15 步 = 最多 7 轮工具调用；正常客服请求实测消耗 3~5 步，余量 3 倍且成本上界收紧
RECURSION_LIMIT: int = int(os.getenv("RECURSION_LIMIT", "15"))
