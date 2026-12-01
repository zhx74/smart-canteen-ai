"""配置加载：集中读取 .env，全项目共用这一个入口。"""
import os
from pathlib import Path

from dotenv import load_dotenv

# 加载项目根目录下的 .env
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# ---------------------------------------------------------------------------
# 摘掉 SOCKS 类型代理：否则 httpx 在「构造客户端」阶段就会 ImportError
#
# 现象：终端里存在 all_proxy=socks5://...（或 ALL_PROXY）时，httpx 会把传输层切成
# SOCKS 并强制 import socksio，没装就抛：
#     ImportError: Using SOCKS proxy, but the 'socksio' package is not installed.
# 而 ChatOpenAI 是在 create_canteen_agent -> _build_llm() 里构造的 —— 于是整个 AI 服务
# 对外表现为「每次请求 0.07s 秒失败」，再被 main.py 的兜底压成「AI 服务暂时不可用」，
# 真正原因完全看不见（实测踩过，排了半天）。
#
# 为什么摘掉而不是装 socksio：
#   1) 本项目的出网依赖（DeepSeek / DashScope）都在国内，不需要走 SOCKS；
#   2) 装了 socksio 只是让「构造」这一步通过 —— Java 是 localhost:8080 的内网接口，
#      请求仍会被交给代理，故障就从「秒挂」变成「工具超时」，更难查；
#   3) http_proxy/https_proxy 若本身是 http:// 的，原样保留，不影响正常用法。
#
# 为什么三个名字都要查：触发的是哪一个是**不确定**的 —— 实测
#   all_proxy=socks5://  → 必炸（生成 all:// 挂载，覆盖所有协议）
#   HTTP_PROXY=socks5:// → 不炸（只影响 http:// 请求，构造期不建 socks 传输）
# 而用户机器上「哪个变量被设过」完全看当时怎么配的代理（有人写 all_proxy，
# 有人直接改 HTTP_PROXY 的值），所以三个都扫一遍，命中就摘。
# Windows 下 os.environ 大小写不敏感，小写名即可摘掉对应的大写项；
# 另外列一遍大写名是为了在 Linux/macOS 上同样生效。
_SOCKS_PROXY_VARS = ("all_proxy", "http_proxy", "https_proxy",
                     "ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY")

for _proxy_var in _SOCKS_PROXY_VARS:
    _proxy_val = os.environ.get(_proxy_var, "")
    if _proxy_val.lower().startswith("socks"):
        os.environ.pop(_proxy_var, None)
        # 这里用 print 而不是 logging：config 在日志配置之前就被 import，
        # 必须保证「即使 handler 还没挂上，这行也能在终端看见」。
        print(f"[config] 忽略 {_proxy_var}={_proxy_val}：SOCKS 代理需 socksio，已改为直连")

# ---- 对话模型（DeepSeek） ----
DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
LLM_MODEL: str = os.getenv("LLM_MODEL", "deepseek-chat")
LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")

# ---- Embedding（RAG 用，走 DashScope 的 OpenAI 兼容模式） ----
# 为什么不用 langchain_community 的 DashScopeEmbeddings：它是 pydantic extra="forbid"，
# 传不进 timeout；其 max_retries 默认 5，而 dashscope SDK 默认 request_timeout=300s，
# 一旦限流/挂起就是"5 分钟 × 6 次"级别的挂起，且没有可配的上界。
# 兼容模式能直接传 timeout/max_retries，且实测与原生 embedding 余弦相似度 = 1.00000（1024 维），
# 不改变检索语义（详见 D:\秋招准备\ 实施记录）。
DASHSCOPE_API_KEY: str = os.getenv("DASHSCOPE_API_KEY", "")
EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "text-embedding-v3")
EMBEDDING_BASE_URL: str = os.getenv(
    "EMBEDDING_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
)
# embedding 调用超时（秒）。一次 embed_query 正常 200~500ms，10s 是 20~50 倍余量；
# 与工具调 Java 的 httpx timeout=10 同档，比 LLM 的 30s 窄——离调用越近给的时间越短。
EMBEDDING_TIMEOUT: int = int(os.getenv("EMBEDDING_TIMEOUT", "10"))

# DashScope 兼容模式 embedding 的单批硬上限：一次请求最多 10 条，超了直接 400
# （InvalidParameter: batch size is invalid, it should not be larger than 10）
# langchain-openai 的 OpenAIEmbeddings.chunk_size 默认 1000，必须显式压到 10，
# 否则建库时第一批就 400 —— 注意 embed_query（检索）是单条，不受影响，
# 所以这个坑只在 build_index 暴露。
EMBEDDING_BATCH_SIZE: int = 10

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

# 建库完成标记：build_index() 把全部批次插完才写，has_index() 以它为准。
# 为什么需要它——build_index() 是「先 create_collection 再逐批 insert」，
# collection 元数据在建库一开始就落盘，所以中途抛错或进程被强杀都会留下
# "collection 在、数据缺"的残骸；只看 collection 存在就会误判成已建库、
# 跳过预热，然后静默用残缺索引回答（召回直接少一半且不报错）。
# 放在 milvus.db 旁边：删 storage/ 会连它一起删掉，语义一致。
MILVUS_READY_MARKER: Path = Path(MILVUS_URI + ".ready.json")

# ReAct 循环熔断：LangGraph 图执行「步数」上限。
# ⚠️ 一轮工具调用 = **4 步**，不是 2 步 —— 因为两个中间件各占一个图节点：
#    SummarizationMiddleware.before_model → model → ToolCallLimitMiddleware.after_model → tools
#    （用 agent.get_graph() 实测确认。早期按 2 步/轮估算，把能跑的轮数算多了一倍。）
# 40 步 ≈ 8 轮工具调用。配 ToolCallLimitMiddleware(run_limit=6) 时，留足
# 「6 次调用用满（约 27 步）+ 被拦后生成收尾回答」的余量。
# 为什么不能再小：实测 rec=15/20/25 时，6 轮工具调用会**直接熔断**（用户看到的是
# 「这个问题有点复杂」而不是正常回答）；rec=30 只能刚好跑完 6 轮、被拦后收尾就不够。
# 注意它和 run_limit 是两个维度：这是「图步数」，run_limit 是「工具调用次数」。
RECURSION_LIMIT: int = int(os.getenv("RECURSION_LIMIT", "40"))
