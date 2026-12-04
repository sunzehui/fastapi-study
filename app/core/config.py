from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache

class Config(BaseSettings):
    api_key: str
    base_url: str
    model: str
    database_url: str

    # RAG 骨架：Qdrant 本地库与切分/检索参数
    rag_qdrant_path: str = ".qdrant"
    rag_collection: str = "knowledge"
    rag_embed_model: str = "BAAI/bge-small-zh-v1.5"
    rag_chunk_size: int = 800
    rag_chunk_overlap: int = 100
    rag_top_k: int = 5

    # 指定读取 .env 文件
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

# lru_cache：只加载一次.env，不会每次请求都读文件
@lru_cache()
def get_config():
    return Config()

config = get_config()
