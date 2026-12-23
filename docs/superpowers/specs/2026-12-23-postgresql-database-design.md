# PostgreSQL 数据库切换设计

日期：2026-12-23
状态：已确认（用户批准）
关联文档：`docs/rag-environment.md`

## 背景

应用当前用同步 SQLModel 访问关系数据库，连接串来自 `.env` 的 `DATABASE_URL`（现有部署为 `mysql+pymysql`），启动时通过 `SQLModel.metadata.create_all` 建表；日志模型带有 MySQL 专用的 `LONGTEXT` 类型适配。后端测试使用进程内 SQLite，无法覆盖 PostgreSQL 的行为。

本次将关系数据库彻底切换为 PostgreSQL，同时保持会话、消息、知识助手、账本和调用日志的业务行为不变。RAG 的向量数据仍在 Qdrant 中，不属于本次切换范围。

## 已确认的决策

1. 彻底替换 MySQL：移除 MySQL 驱动和专用适配，不保留双数据库兼容层。
2. 不迁移旧数据：在新 PostgreSQL 实例上创建空库，由启动流程建表。
3. 保留同步 SQLModel 和现有服务调用方式，使用同步驱动 `psycopg` 连接 PostgreSQL。
4. 自动化后端测试也连接真实 PostgreSQL，不再使用 SQLite 替代。

## 目标

- 应用的 `DATABASE_URL` 只接受 PostgreSQL 连接串。
- 依赖中移除 `pymysql`，增加带二进制依赖的 `psycopg`，并更新锁文件。
- 模型继续使用现有 SQLModel 定义和表名、字段、索引、外键及关系约束；移除 MySQL 专用的长文本适配，使用 PostgreSQL 原生类型。
- 启动时仍通过 `init_db()` 建表；数据库本身和空库需要预先创建，应用不自动创建或删除数据库。
- 测试使用独立 PostgreSQL 数据库，完整覆盖现有后端行为并能反复执行。
- 更新当前配置说明和测试运行说明，使文档不再把 MySQL/SQLite 描述为运行选项。

## 非目标

- 不迁移 MySQL、SQLite 中的会话、消息、账本或调用日志。
- 不引入 Alembic 等数据库迁移框架，不改变启动建表方式。
- 不重设计表结构、接口字段、前端交互、Qdrant 知识库或业务事务语义。
- 不增加数据库登录鉴权、多用户隔离或部署编排。
- 不提供测试并发隔离；同一测试库在同一时间只供一组顺序执行的测试使用。

## 连接与表结构

- 连接仍由 `DATABASE_URL` 注入，格式为 `postgresql+psycopg://user:password@host:port/database`；应用配置不内置账号密码或默认连接串。
- `app/core/database.py` 继续用同步 `create_engine(..., pool_pre_ping=True)` 创建引擎，同步会话、依赖注入和 `session_scope` 的接口保持不变。
- 创建表前继续导入所有模型，确保 `SQLModel.metadata` 注册完整。启动时 `create_all` 只创建缺失表，不修改已有表结构。
- 逻辑表结构不变：字符串长度、数值精度、JSON 字段、长文本字段和索引继续由现有模型表达。PostgreSQL 下使用原生 `TEXT`、`NUMERIC`、`JSON` 等类型，不再导入 MySQL 方言类型。
- 时间字段继续按 UTC 写入并保持现有接口的序列化格式，针对日志时间筛选和账本时间字段运行真实 PostgreSQL 测试。
- 字符串比较、排序和唯一性遵循 PostgreSQL 默认规则，不额外模拟 MySQL 的大小写不敏感排序规则；接口字段和查询条件不变。

## 测试数据库设计

- 测试连接串来自测试专用环境变量 `TEST_DATABASE_URL`，不读取应用的 `DATABASE_URL` 作为测试目标，也不为测试代码增加数据库创建逻辑。
- 测试启动时必须是独立于应用运行库的 PostgreSQL 数据库；测试辅助层在清理任何数据前检查目标不是应用连接串指向的同一个数据库，缺少配置或配置不是 PostgreSQL 时直接报错并指出所需变量。
- 测试引擎继续替换 `app.core.database.engine`，使接口依赖、服务层和测试中的 `Session(test_engine)` 指向同一个测试库。
- 每个测试前的清理改为对元数据中所有应用表执行 `TRUNCATE ... RESTART IDENTITY CASCADE`。这会清除全部表并重置自增序列，使依赖外键顺序和固定自增 ID 的现有断言在 PostgreSQL 下保持确定。
- 保留现有测试用例的请求、响应和业务断言；只有数据库初始化、清理和运行方式因 PostgreSQL 而调整。前端纯函数测试不改动，但验收时一并执行。
- 测试文档给出创建空应用库和空测试库、设置 `DATABASE_URL` / `TEST_DATABASE_URL` 以及运行命令。测试会清空测试库，禁止指向需要保留数据的数据库。

## 文档与本地配置

- README 去掉 SQLite/MySQL 运行说明，补充 PostgreSQL 前提、连接串示例、空库准备和真实 PostgreSQL 测试命令。
- README 的配置表只展示 PostgreSQL 的 `DATABASE_URL` 示例，并说明自动化测试使用 `TEST_DATABASE_URL`。
- 仓库内 `.env` 不入库，已有本地 `.env` 需要使用者改为 PostgreSQL 连接串；不会迁移旧库数据。历史设计文档保留原样，作为既往决策记录。
- 不使用容器或脚本自动安装 PostgreSQL；使用者提供可连接的 PostgreSQL 服务及两个空库即可。

## 验收方式

1. 依赖同步和锁文件更新后，代码和测试中不再依赖 `pymysql`、SQLite 或 MySQL 方言类型。
2. 对空 PostgreSQL 应用库执行启动初始化，能创建全部表且重复启动不报错。
3. 在独立测试 PostgreSQL 库上执行完整后端测试，验证建表、清理、序列重置和所有业务接口；测试结束后重复运行结果一致。
4. 跑前端测试作为回归检查；检查真实运行库中的表与一次会话/消息写入，确认连接和持久化正常。
5. 检查配置与文档示例能直接指向 PostgreSQL，且没有把旧 MySQL/SQLite 连接串当作支持选项。
