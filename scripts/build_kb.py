"""重建知识库向量索引脚本。

用法：uv run python scripts/build_kb.py
"""
import sys
from pathlib import Path

# 让脚本能找到 app 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import rag  # noqa: E402


def main():
    texts, metadatas = rag.split_documents()
    if not texts:
        print("knowledge/ 目录下没有找到 txt 语料文件！")
        return

    # 按文件统计切片分布
    from collections import Counter
    dist = Counter(m["source"] for m in metadatas)
    for name, n in sorted(dist.items()):
        print(f"  {name}: {n} 个切片")
    print(f"共 {len(texts)} 个切片，开始建库（首次会调 embedding 接口）...")

    n = rag.build_index()
    print(f"向量库构建完成，{n} 个切片已写入 Milvus（storage/milvus.db）")
    print("已落建库完成标记（storage/milvus.db.ready.json）—— 下次启动会跳过预热")


if __name__ == "__main__":
    main()
