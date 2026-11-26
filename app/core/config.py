from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache

class Config(BaseSettings):
    api_key: str
    base_url: str
    model: str
    database_url: str

    # 指定读取 .env 文件
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

# lru_cache：只加载一次.env，不会每次请求都读文件
@lru_cache()
def get_config():
    return Config()

config = get_config()
