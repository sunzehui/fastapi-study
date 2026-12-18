"""RAG 环境自检：依赖版本、本地 embedding、Qdrant 本地库写查。

运行：uv run python scripts/rag_env_check.py
首次运行会下载 bge-small-zh-v1.5（约 100MB）；下载慢可先设置
HF_ENDPOINT=https://hf-mirror.com 再运行。
"""

import sys
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qdrant_client.models import PointStruct

from app.core.config import config
from app.rag.embedding import embed_query, embed_texts, get_embedder
from app.rag.store import ensure_collection, get_client, search


def main() -> None:
    for package in ("docling", "python-docx", "qdrant-client", "fastembed", "onnxruntime"):
        print(f"{package:<14} {version(package)}")
    print(f"model          {config.rag_embed_model}")
    print(f"qdrant path    {Path(config.rag_qdrant_path).resolve()}")

    print("\n加载模型（首次需下载）...")
    get_embedder()

    texts = ["FastAPI 是一个 Python Web 框架", "今天天气不错"]
    vectors = embed_texts(texts)
    print(f"向量维度 {len(vectors[0])}，条数 {len(vectors)}")

    client = get_client()
    try:
        ensure_collection(client)
        client.upsert(
            collection_name=config.rag_collection,
            points=[
                PointStruct(id=i + 1, vector=vector, payload={"text": text})
                for i, (text, vector) in enumerate(zip(texts, vectors))
            ],
        )
        hits = search(embed_query("Python 后端框架"), limit=2, client=client)
        print('\n检索 "Python 后端框架"：')
        for hit in hits:
            print(f"  score={hit.score:.4f}  {hit.payload['text']}")
    finally:
        client.close()

    print("\n环境自检通过。")


if __name__ == "__main__":
    main()
