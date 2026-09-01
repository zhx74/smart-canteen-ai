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

# 短期记忆（checkpointer）：PostgreSQL
# 生产形态：多实例共享会话状态；本机 PG 17 在 5432
PG_DSN: str = os.getenv(
    "PG_DSN", "postgresql://postgres:1234@127.0.0.1:5432/canteen_ai"
)

# 知识库语料目录与向量库存储目录（项目根下）
BASE_DIR: Path = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR: Path = BASE_DIR / "knowledge"
STORAGE_DIR: Path = BASE_DIR / "storage"

# 长期记忆（用户事实真相源）：也存 PostgreSQL（user_facts 表）
# RAG 向量库：Milvus（URI 指向本地文件，用 Milvus Lite 嵌入式模式，无需 Docker）
MILVUS_URI: str = os.getenv("MILVUS_URI", str(BASE_DIR / "storage" / "milvus.db"))
MILVUS_COLLECTION: str = os.getenv("MILVUS_COLLECTION", "canteen_knowledge")
