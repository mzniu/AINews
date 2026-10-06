# 内置便携 PostgreSQL（桌面端）

AINews 桌面版可在 **随程序启动/退出** 时管理一份本机 PostgreSQL，避免 SQLite 多 worker 写锁。

## 行为

1. 安装目录存在 `bundle-resources/pgsql/bin/pg_ctl.exe` 时启用（需先执行打包脚本）。
2. 若 `data_dir/.env` 或环境变量已配置 `INGESTION_DATABASE_URL`，**不**启动内置 PG（沿用外部库）。
3. 设置 `AINEWS_EMBEDDED_POSTGRES=0` 可关闭内置 PG，回退 SQLite。
4. 数据目录：`{AINEWS_DATA_DIR}/pgsql/data`；默认端口 **55432**（见 `pgsql/meta.ini`）。
5. 首次启动自动 `initdb`、建库 `ainews`、写入 `.env` 的 `INGESTION_DATABASE_URL`。
6. 退出桌面壳时，若本次由壳启动 PG，则 `pg_ctl stop`。

后端 `web_server` 启动时会 `init_db()` 建表。从 SQLite 迁数据（先退出 AINews，保持内置 PG 在跑或下次启动前迁移）：

```powershell
.\scripts\migrate_sqlite_to_postgres.ps1 `
  -SqlitePath "$env:APPDATA\AINews\ainews.db" `
  -PostgresUrl "postgresql+psycopg://ainews@127.0.0.1:55432/ainews"
```

无 `pgloader` 时脚本会自动用 `scripts/migrate_sqlite_to_postgres.py`。原 `ainews.db` 建议保留作备份。

## 打包 PG 二进制（开发/发版前）

```powershell
.\desktop\scripts\stage-embedded-postgres.ps1
```

将下载约 200MB 的 PostgreSQL 16 Windows x64 二进制到 `desktop/src-tauri/bundle-resources/pgsql`。  
正式发版需在 `build-release-fast.ps1` 之后该目录会打进 NSIS（安装包体积显著增加）。

## 验证

启动 AINews 后访问 `GET /api/health`，`database_backend` 应为 `postgresql`。  
配图语义检索另看：`pgvector_enabled`、`image_search_capability`、`image_embeddings`（pending/embedded）。

日志：`{data_dir}/logs/pgsql.log`。

## pgvector（配图语义检索）

发版前在 `stage-embedded-postgres.ps1` 之后执行：

```powershell
.\desktop\scripts\stage-pgvector.ps1
```

将 `desktop\scripts\tools\pgvector-v0.8.0-pg16-windows-amd64.zip`（含 `vector.dll` 与 `share/extension/*`）放入 tools 目录（可从 [andreiramani/pgvector_pgsql_windows](https://github.com/andreiramani/pgvector_pgsql_windows/releases) 下载 PG16 包后重命名）。  
`build-release-fast.ps1 -IncludeEmbeddedPostgres` 会自动调用 stage-pgvector。  
已安装桌面版：需把 staged 的 `lib/vector.dll` 与 `share/extension/vector.*` 同步到安装目录下的 `bundle-resources/pgsql`（`Program Files` 需管理员权限），然后**完全退出并重启 AINews**，再执行 `CREATE EXTENSION vector` / 应用启动时的 `initialize_image_search`。

升级后首次启动会 `CREATE EXTENSION vector` 并迁移 `image_relevance_evaluations` 搜索列；回填：

```powershell
python scripts/backfill_image_search_embeddings.py
```
