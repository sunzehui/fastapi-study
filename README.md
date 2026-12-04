完成接口：POST /api/chat 普通对话；POST /api/chat/stream 流式对话；GET /api/health 健康检查。

验收标准：使用 FastAPI 封装一个 LLM API，支持
- 参数校验、
- 异常处理、
- 流式输出，
- 并能连接 MySQL。

RAG 环境骨架（解析/切分/Embedding/Qdrant，完整流程待实现）：[docs/rag-environment.md](docs/rag-environment.md)
