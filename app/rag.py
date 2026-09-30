"""RAG 知识库：分层切片 + DashScope embedding + Milvus 向量检索。

设计要点（与实施方案一致）：
- 分层切片：FAQ 按"问："切、菜单按食堂章节切、其余按 200 字/50 重叠切
- 章节名加权：每片文本前缀 [章节名]，给 LLM 上下文带坐标
- top_k=5，相似度阈值定稿为 0.55（实测依据见下方 SIMILARITY_THRESHOLD 注释）
- 向量库用 Milvus（Lite 嵌入式模式，无需 Docker；切换 standalone 只改 URI）
"""
from datetime import datetime
from pathlib import Path

import json
import logging

import httpx

from app import config

log = logging.getLogger("smart-canteen-ai")

# 检索参数（经回归集调优定稿：域内最低 0.620，域外两题 0.46 以下可拦；
# "酒店"类语义近邻 0.625 阈值拦不住，由系统提示词在 LLM 层拒答）
TOP_K = 5
# 阈值 0.55 的实测依据（2026-09-29 用回归集 27 题全量重测，取 search_rich 的 score）：
#   域内 24 题 top1 = 0.618 ~ 0.862；域外 3 题 top1 = 0.000 / 0.000 / 0.610。
#   ⇒ 域内最低(0.618) 与 域外最高(0.610) 只差 0.008，两个分布就在 0.61 附近重叠，
#     **不存在能把两者分开的阈值**：调 0.61 域内只剩 0.008 余量（embedding 抖一下就误杀），
#     调 0.62 直接把域内那两题也杀掉。
#   ⇒ 所以"域外拒答"不能靠检索阈值兜住 —— 阈值只做粗筛，**最终把关在 LLM 层**（系统提示词）。
SIMILARITY_THRESHOLD = 0.55

_embeddings = None
_client = None


def _get_embeddings():
    """DashScope embedding（text-embedding-v3，1024 维），走 OpenAI 兼容模式。

    DeepSeek 没有 embedding 服务，所以这一环走 DashScope（key 在 .env 现成）。
    用兼容模式而非 langchain_community 的 DashScopeEmbeddings：后者是 pydantic
    extra="forbid"，传不进 timeout，且 max_retries 默认 5，而 dashscope SDK 默认
    request_timeout=300s —— 挂起上界不可控。兼容模式能直接配 timeout / max_retries。
    """
    global _embeddings
    if _embeddings is None:
        from langchain_openai import OpenAIEmbeddings

        _embeddings = OpenAIEmbeddings(
            model=config.EMBEDDING_MODEL,
            api_key=config.DASHSCOPE_API_KEY,
            base_url=config.EMBEDDING_BASE_URL,
            # 分项设：read 走 config（默认 10s），connect 收回 3s。单值 10 会把
            # connect 一起拉到 10s —— DNS/建连挂起时白等满额。与工具层（connect=3）同口径。
            timeout=httpx.Timeout(config.EMBEDDING_TIMEOUT, connect=3),
            max_retries=1,  # 与 LLM 层同口径：超时不放大
            # 必须关掉：开启时 langchain 会把文本 tokenize 成 token 数组发给服务端，
            # DashScope 兼容模式不认（实测 400: contents is neither str nor list of str）
            check_embedding_ctx_length=False,
            # 必须显式设：默认 chunk_size=1000，而 DashScope 兼容模式单批上限 10，
            # 超了直接 400（batch size is invalid）。只影响 embed_documents（建库）。
            chunk_size=config.EMBEDDING_BATCH_SIZE,
        )
    return _embeddings


def _get_client():
    """Milvus 客户端（Lite 嵌入式，URI 指向本地 .db 文件）。"""
    global _client
    if _client is None:
        from pymilvus import MilvusClient
        _client = MilvusClient(uri=config.MILVUS_URI)
    return _client


def _embedding_dim() -> int:
    """取 embedding 维度（建 collection 需要，运行时探测一次）。"""
    return len(_get_embeddings().embed_query("维度探测"))


# ---------------------------------------------------------------------------
# 分层切片
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 多格式文档解析（Loader 分派层）
# ---------------------------------------------------------------------------

def _extract_docx(path: Path) -> str:
    """Word：段落空行分块；每个表格整体一个块（表头+全部行≈200字，
    是完整语义单元，不宜再拆成单行——单行 embedding 太弱）。"""
    from docx import Document
    doc = Document(path)
    blocks = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        rows = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            rows.append(" | ".join(cells))
        blocks.append("\n".join(rows))  # 表内不空行 → 整表一块
    return "\n\n".join(blocks)


def _extract_pdf(path: Path) -> str:
    """PDF：逐页抽文本（叙述型 PDF，走滑窗切片）。"""
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_pptx(path: Path) -> str:
    """PPT：每页标题 + 文本框内容，页与页空行分隔。"""
    from pptx import Presentation
    prs = Presentation(str(path))
    pages = []
    for i, slide in enumerate(prs.slides, 1):
        lines = [f"第{i}页"]
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    lines.append(t)
        pages.append("\n".join(lines))
    return "\n\n".join(pages)  # 每页独立成块


def _extract_xlsx(path: Path) -> str:
    """Excel：每个 sheet 的「表名 + 表头」随**每一行数据**一起成块。

    行即语义单元（一个食堂一行），但一行脱离表头就读不懂（"6:30-13:30" 是什么？），
    所以每行都带上前缀——与 md 表超长时"每片复制表头"是同一条原则。
    代价：每片多 ~40 字前缀，换来每片自包含（原先表名/表头是两个孤儿片）。
    """
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    blocks = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if vals:
                rows.append(" | ".join(vals))
        if not rows:
            continue
        title = f"【表格：{ws.title}】"
        header, body = rows[0], rows[1:]  # 首行约定为表头
        if body:
            for r in body:
                blocks.append(f"{title}\n{header}\n{r}")
        else:  # 只有表头没有数据的 sheet：整块保留
            blocks.append(f"{title}\n{header}")
    return "\n\n".join(blocks)


def _extract_image(path: Path) -> str:
    """图片：qwen-vl 多模态描述转文字（替代 OCR，语义更完整）。

    只支持本地文件（base64 内联），图片文字/图表/菜单均可识别。
    """
    import base64
    from langchain.chat_models import init_chat_model

    b64 = base64.b64encode(path.read_bytes()).decode()
    llm = init_chat_model(
        model="qwen-vl-max",  # DashScope 多模态（api key 现成）
        model_provider="openai",
        api_key=config.DASHSCOPE_API_KEY,
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        temperature=0,
    )
    resp = llm.invoke([
        {"role": "user", "content": [
            {"type": "image_url",
             "image_url": {"url": f"data:image/png;base64,{b64}"}},
            {"type": "text", "text": "请完整识别这张图片中的文字与表格内容，按原文输出，保留数字与条目。"},
        ]},
    ])
    return resp.content


# 解析超时/图片成本的保护：单次请求只处理 ≤3 张图片（建库是低频全量操作）
IMAGE_FORMATS = {".png", ".jpg", ".jpeg"}

# 支持解析的文件格式 → 处理器
SUFFIX_HANDLERS = {
    ".txt": lambda p: p.read_text(encoding="utf-8"),
    ".md": lambda p: p.read_text(encoding="utf-8"),
    ".docx": _extract_docx,
    ".pdf": _extract_pdf,
    ".pptx": _extract_pptx,
    ".xlsx": _extract_xlsx,
    ".png": _extract_image,
    ".jpg": _extract_image,
    ".jpeg": _extract_image,
}


def _parse_doc(path: Path) -> str:
    """按后缀分派解析器，统一返回文本。"""
    return SUFFIX_HANDLERS[path.suffix.lower()](path)


def load_documents() -> list[tuple[str, str]]:
    """读取 knowledge/ 下全部语料（多格式：txt/md/docx/pdf/pptx/xlsx/图片）。
    :return: [(文件名, 文本内容), ...]；解析失败的文档跳过并计数。"""
    docs, skipped = [], []
    for f in sorted(config.KNOWLEDGE_DIR.iterdir()):
        if not f.is_file():
            continue
        if f.suffix.lower() not in SUFFIX_HANDLERS:
            continue
        try:
            text = _parse_doc(f)
            if text.strip():
                docs.append((f.name, text.strip()))
        except Exception as e:
            skipped.append((f.name, str(e)))
    if skipped:
        log.warning("[rag] %s 个文档解析失败: %s", len(skipped), skipped)
    return docs


def _split_by_char(text: str, chunk_size: int = 200, overlap: int = 50) -> list[str]:
    """按字符数切片（叙述性文本通用）。"""
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start = end - overlap
    return chunks


def _split_faq(text: str) -> list[tuple[str, str]]:
    """FAQ 文件：按"问："切分，一问一片（问题+答案是完整语义单元）。"""
    parts = text.split("问：")
    chunks = []
    for part in parts[1:]:  # 第 0 段是文件标题，跳过
        chunk = "问：" + part.strip()
        title = chunk.split("\n")[0][:30]
        chunks.append((chunk, f"FAQ·{title}"))
    return chunks


def _split_menu_by_section(text: str) -> list[tuple[str, str]]:
    """菜单明细文件：按"一、二、三..."章节切，每个食堂一片，绝不串台。"""
    import re
    sections = re.split(r"(?=^[一二三四五六七八九十]+、)", text, flags=re.MULTILINE)
    chunks = []
    for sec in sections:
        sec = sec.strip()
        if not sec or len(sec) < 20:
            continue
        title = sec.split("\n")[0][:30]
        chunks.append((sec, title))
    return chunks


def _split_marked(text: str) -> list[tuple[str, str]]:
    """按 '## ' 标题行切块（多主题叙述文件用）：每个主题独立成片，绝不串台。
    标题行成为该片的 section 名（也即 [文件名·主题] 前缀，参与 embedding）。"""
    chunks, cur_title, buf = [], None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if buf and cur_title:
                block = "\n".join(buf).strip()
                if len(block) <= _BLOCK_MAX:
                    chunks.append((block, cur_title))
                else:  # 单主题超长：块内滑窗
                    for j, sub in enumerate(_split_by_char(block), 1):
                        chunks.append((sub, f"{cur_title}-{j}"))
            cur_title, buf = line[3:].strip(), []
        elif line.strip():
            buf.append(line)
    if buf and cur_title:
        block = "\n".join(buf).strip()
        if len(block) <= _BLOCK_MAX:
            chunks.append((block, cur_title))
        else:
            for j, sub in enumerate(_split_by_char(block), 1):
                chunks.append((sub, f"{cur_title}-{j}"))
    return chunks


# 特殊切分器：按文件名选（FAQ 按"问："切、多主题叙述按 '## ' 标题切）
_SPECIAL_SPLITTERS = {
    "cqupt_faq_real.txt": _split_faq,
    "cqupt_real_food_guide.txt": _split_marked,
    "campus_surroundings.txt": _split_marked,
    "campus_bus_network.txt": _split_marked,
    "campus_buildings.txt": _split_marked,
    "freshman_report.txt": _split_marked,
}

# 形态感知切片：结构化解析产物（docx/xlsx/pptx/png）按逻辑块切——
# 解析器已把每段/每表行/每页用空行分隔成"自包含语义块"，
# 小块直接独立成片（表格一行就是完整事实），超长块才退回滑窗
_BLOCK_SPLIT_EXTS = {".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".md"}
_BLOCK_MAX = 450  # 超过此长度的块（叙述长段）内部再做 200/50 滑窗

# 标题并入：docx 里"小标题"与正文被空行隔开，若让标题独立成片，
# 27~45 字的标题 embedding 信息量近乎为零（白占 top_k 名额）。
# 只在 docx 启用：xlsx 的行、pptx 的页本身就是自包含语义单元，
# 合并会破坏"行即事实 / 页即单元"的已验证设计（切片教训见实现记录）。
_MERGE_HEADING_EXTS = {".docx"}
_HEADING_MAX = 50  # 短于 50 字的块视为标题候选


def _split_by_block(text: str, merge_heading: bool = False) -> list[tuple[str, str]]:
    """按空行分隔的逻辑块切：块 ≤450 字独立成片，超长块内滑窗。

    merge_heading=True（docx）：把连续的"标题候选块"（<50 字）并入紧随其后的正文块，
    并以标题作为 section 名——消除标题孤儿片，同时让 [文件名·section] 前缀有语义。
    """
    blocks = [b.strip() for b in text.split("\n\n") if b.strip()]

    if merge_heading:
        merged, buf = [], []
        for b in blocks:
            if len(b) < _HEADING_MAX:
                buf.append(b)  # 攒标题（可能连续多个）
                continue
            merged.append("\n".join(buf + [b]) if buf else b)
            buf = []
        if buf:  # 结尾残留的标题：并入上一块
            if merged:
                merged[-1] = merged[-1] + "\n" + "\n".join(buf)
            else:
                merged = buf
        blocks = merged

    chunks = []
    for i, block in enumerate(blocks, 1):
        head = block.split("\n")[0]
        # 合并后的块（首行是标题）用标题当 section；单行块沿用 块N
        title = head[:30] if merge_heading and head != block else f"块{i}"
        if len(block) <= _BLOCK_MAX:
            chunks.append((block, title))
        else:
            for j, sub in enumerate(_split_by_char(block), 1):
                chunks.append((sub, f"{title}-{j}"))
    return chunks


def split_documents() -> tuple[list[str], list[dict]]:
    """全库切片入口：形态感知分派——FAQ 按问切、结构化格式按块切、叙述文本滑窗。"""
    texts, metadatas = [], []
    for filename, content in load_documents():
        ext = Path(filename).suffix.lower()
        if filename in _SPECIAL_SPLITTERS:
            paired = _SPECIAL_SPLITTERS[filename](content)
        elif ext in _BLOCK_SPLIT_EXTS:
            paired = _split_by_block(content, merge_heading=ext in _MERGE_HEADING_EXTS)
        else:  # 叙述文本：txt / pdf
            paired = [(c, f"段{i + 1}") for i, c in enumerate(_split_by_char(content))]
        for chunk, title in paired:
            texts.append(f"[{filename}·{title}] {chunk}")
            metadatas.append({"source": filename, "section": title})
    return texts, metadatas


def split_chunks(text: str, chunk_size: int = 200, overlap: int = 50) -> list[str]:
    return _split_by_char(text, chunk_size, overlap)


# ---------------------------------------------------------------------------
# 建库与检索
# ---------------------------------------------------------------------------

def has_index() -> bool:
    """向量库是否已**完整**建好（启动预热判断用）。

    为什么不只看 collection 存在：build_index() 是「先 create_collection 再逐批
    insert」，collection 元数据建库一开始就落盘，所以任一批抛错（embedding 超时/
    限流）或进程被强杀，都会留下"collection 在、数据缺"的残骸。只看 collection
    存在 → 误判成已建库 → 跳过预热 → 静默用残缺索引回答（召回少一半且不报错）。
    所以以 build_index() 收尾才写的完成标记为准。
    """
    if not _get_client().has_collection(config.MILVUS_COLLECTION):
        return False
    return config.MILVUS_READY_MARKER.exists()


def build_index() -> int:
    """语料 -> embedding -> 写入 Milvus collection。:return: 切片数"""
    texts, metadatas = split_documents()
    if not texts:
        raise RuntimeError("knowledge/ 目录下没有找到语料文件")

    client = _get_client()
    dim = _embedding_dim()

    # 动旧索引之前先把完成标记删掉：这样中途抛错 / 进程被强杀，都不会留下
    # "collection 在、标记也在"的假象。位置放在这里（而不是函数开头）是为了
    # 让 _embedding_dim() 失败时旧索引连同标记一起原样保留 —— 能回滚就回滚。
    config.MILVUS_READY_MARKER.unlink(missing_ok=True)

    # 重建：先删旧 collection 再建（语料更新后重跑本脚本即可）
    if client.has_collection(config.MILVUS_COLLECTION):
        client.drop_collection(config.MILVUS_COLLECTION)
    client.create_collection(
        config.MILVUS_COLLECTION,
        dimension=dim,
        metric_type="COSINE",  # 余弦相似度，score 即相似度（越大越相关）
    )

    embeddings = _get_embeddings()
    # 分批插入：与 embedding 单批上限同源（config.EMBEDDING_BATCH_SIZE=10），
    # 再叠加一层是为了控制单次 insert 的数据量、避免 Milvus 侧一次吃太多
    BATCH = config.EMBEDDING_BATCH_SIZE
    for start in range(0, len(texts), BATCH):
        batch_texts = texts[start:start + BATCH]
        batch_meta = metadatas[start:start + BATCH]
        vecs = embeddings.embed_documents(batch_texts)
        data = [
            {
                "id": start + i,
                "vector": vecs[i],
                "text": batch_texts[i],
                "source": batch_meta[i]["source"],
                "section": batch_meta[i]["section"],
            }
            for i in range(len(batch_texts))
        ]
        client.insert(config.MILVUS_COLLECTION, data=data)

    # 全部批次插完才落完成标记 —— has_index() 认的就是它。
    # 内容带上片数与时间，是为了事后能核对"这份索引是哪次建的、建了多少片"。
    config.MILVUS_READY_MARKER.write_text(
        json.dumps(
            {
                "collection": config.MILVUS_COLLECTION,
                "slices": len(texts),
                "built_at": datetime.now().isoformat(timespec="seconds"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return len(texts)


def _search(query: str, top_k: int = TOP_K) -> list[dict]:
    """检索与 query 最相关的 top_k 个知识片段（Milvus COSINE 检索），返回结构化记录。"""
    from pymilvus import MilvusClient

    client = _get_client()
    if not client.has_collection(config.MILVUS_COLLECTION):
        # 不在请求路径上建库：建库要 embed 全库（当前 136 片 = 14 批 embedding 请求
        # + 一次识图，实测约 18s），会把单个 SSE 请求的超时预算直接撑爆。建库改由两处触发：
        # ① 服务启动预热（main.lifespan）② 手动 uv run python scripts/build_kb.py
        raise RuntimeError(
            f"知识库未建库（collection={config.MILVUS_COLLECTION}），"
            "请先运行 scripts/build_kb.py"
        )

    qvec = _get_embeddings().embed_query(query)
    # 检索前确保 collection 已加载到内存（Milvus 要求 load 后才能 search）
    try:
        client.load_collection(config.MILVUS_COLLECTION)
    except Exception:
        pass  # 已加载时重复 load 会报错，忽略
    results = client.search(
        config.MILVUS_COLLECTION,
        data=[qvec],
        limit=top_k,
        output_fields=["text", "source", "section"],
    )

    rich = []
    seen: set[str] = set()
    for hit in results[0]:  # 单个 query，取第 0 个结果列表
        score = hit["distance"]  # COSINE 度量下 distance = 余弦相似度
        if score >= SIMILARITY_THRESHOLD:
            text = hit["entity"]["text"]
            if text in seen:
                continue  # Milvus Lite 偶发重复返回同一条：去重防污染上下文
            seen.add(text)
            rich.append({
                "text": text,
                "source": hit["entity"].get("source", ""),
                "section": hit["entity"].get("section", ""),
                "score": round(score, 4),
            })
    log.info("[rag] 检索「%s」命中 %s 片", query[:30], len(rich))
    return rich


def search_rich(query: str, top_k: int = TOP_K) -> list[dict]:
    """结构化检索：返回 [{"text","source","section","score"}]，可溯源/按来源过滤。"""
    return _search(query, top_k)


def search(query: str, top_k: int = TOP_K) -> list[str]:
    """兼容旧接口的检索：只返回文本片段列表（自带 [文件名·标题] 前缀）。"""
    return [r["text"] for r in _search(query, top_k)]
