# Student Homework System application

This directory contains the Flask Web app, CLI, application services, SQLAlchemy repositories, workers, templates, and Alembic migrations. The repository root is the product/documentation entry point; this file is the developer runbook.

## Composition boundary

```
web_app.py / main.py / workers/*
        -> application services (commands and queries)
        -> SqlAlchemyUnitOfWork + RepositoryBundle
        -> PostgreSQL (Alembic head 0009)
```

Entrypoints do not import ORM models, sessions, engines, or legacy persistence stores. Repository modules own SQL and queue locking. A UoW owns one transaction; application commands never call `session.commit()`.

## Run

```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
python web_app.py
```

For a local smoke run, `DATABASE_URL=memory://` uses an in-process SQLAlchemy SQLite test bootstrap; this custom URL is not an Alembic target. PostgreSQL deployments must run `alembic upgrade head` before enabling feature groups; startup only reports readiness and never creates tables. See `../docs/DEPLOYMENT.md` and `../docs/OPERATIONS.md`.

The three process commands are:

```text
gunicorn 'web_app:create_app()' --bind 0.0.0.0:$PORT
python -m workers.mastery_worker
python -m services.wrong_notebook_worker
```

The last command is a compatibility process adapter; business claim/process/fail operations are application services and UoW repositories.

CLI **不登录**，直接读写本机路径上的 JSON。菜单 **11** 可在配置了 `DATABASE_URL` 时与数据库双向同步（开发者用）：

1. 导出：数据库 → 本机 JSON 路径  
2. 导入：本机 JSON → 数据库（替换业务表，不影响账号）

**Web「数据同步」** 只做浏览器 ↔ 数据库：下载当前业务数据为 JSON 到本机，或从本机上传 JSON 整表恢复；**不会**在页面上读写/展示服务器容器内的 `data.json` 路径。

本地开发时，Web 业务变更仍可能 **双写** 导出同构 JSON，便于 CLI 读取；云上勿依赖该文件持久化。

## 菜单说明（命令行）

1. 新增学生  
2. 查询/列出学生  
3. 录入作业记录（内容/范围可空；知识点/模块名必填，可搜索目录或新建；正确率支持 `0.8` 或 `3/4`）  
4. 记录知识缺漏（可搜索层级目录）  
5. 查询学生历史  
6. 学习情况总结（含正确率趋势）  
7. 导出学习总结（TXT/CSV）  
8. 批量导入学生  
9. 作业正确率趋势（同菜单 6，仅打印趋势；网页统一在「学习总结」）  
10. 管理知识点/模块目录  
11. 与数据库同步（JSON ↔ PostgreSQL）  
12. 退出  

### 知识点层级

- 父层示例：`小学(加减)`  
- 子层示例：`加减(G1)`、`加减(G2)`  
- 搜索同时匹配节点名与父层名  

## 网页功能

未登录打开首页可了解产品并登录或教师注册（需通行 Key）。登录后按权限显示导航：学生、记作业、拍照判卷、知识缺漏、学习情况、学习总结、用户与权限、拍照判卷设置、数据同步。学习总结页含正确率趋势（窗口 n、方向、逐次变化与示意柱图）；旧链接 `/trend` 会 302 到 `/summary`。家长看不到录入与用户管理入口。

### 拍照判卷（红笔计数）

面向教师：上传**已用红笔批改**的试卷照片 → 按所选功能调用管理员配置的视觉 API → 预览分张/汇总结果 → **「填入记作业」** 预填表单 → 教师核对后点保存才入库（不自动写作业、不自动写知识缺漏）。

| 项 | 说明 |
|----|------|
| 入口 | `/photo-grade`（需 `homework.write`） |
| 设置 | `/settings/photo-grade`（需 `users.manage`）：`api_base_url` / `api_model` / `api_key` |
| 功能模式 | `统计正确率`（默认）/ `分析错题` / `错题思路提示`；非法值回退默认 |
| 年级（可选） | 表单字段 `school_grade`，白名单短标签；用于约束分析表述难度，非法则视为不指定 |
| 分张 / 汇总 | 默认分张；有成功项时可切换汇总（仅服务端对成功项求和，失败项只在分张视图） |
| Key 展示 | 脱敏；提交时 Key 留空则**保留**已有 Key |
| 环境变量回退 | `PHOTO_GRADE_API_BASE_URL` / `PHOTO_GRADE_API_MODEL` / `PHOTO_GRADE_API_KEY`（库无值时使用） |
| 模型要求 | 须使用支持图像输入的 **vision** 模型；纯文本模型通常返回 400 |
| 预填字段 | `accuracy`（`n/d`）、表现备注中的计数摘要及截断后的分析文本；**不预填**学号与知识点 |
| 前提 | 卷面需有清晰红笔勾/叉；本轮不做「无红笔自动判题」 |
| 上传限制 | 单张 5 MB、一次最多 10 张；多图串行识别，耗时与 API 费用随张数增加 |
| 隐私 | 试卷图片与提示发往**用户配置的**第三方视觉 API，仅用于当次识别，系统不存图；请仅由可信管理员配置 API 地址与 Key |
| 备份 | API 设置与 Key **不在**业务 JSON 备份中 |

流程：识别结果页点「填入记作业」（分张或汇总）→ 会话一次性草稿 `photo_grade_draft` → 记作业页回显并提示「来自拍照判卷，请核对后保存」→ 选学号/知识点后保存。预览页数字可由教师修正后再填入，属于人工核对路径。

## 错题本（Wrong Notebook）

异步错题本：浏览器压缩图片后直传 Cloudflare R2，PostgreSQL 行级队列 + 独立 Worker 做视觉识别，页面保留原图与可编辑 Markdown 双源。

### 功能开关

| 变量 | 说明 |
|------|------|
| `WRONG_NOTEBOOK_ENABLED` | 设为 `1`/`true` 才启用路由与导航入口；关闭时 `/wrong-notebook*` 返回 404，且首页/导航不显示入口 |

### 对象存储（Cloudflare R2）

| 变量 | 说明 |
|------|------|
| `R2_ENDPOINT_URL` | S3 兼容 endpoint（含账户 ID） |
| `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY` | API Token 密钥 |
| `R2_BUCKET` | 私有桶名 |
| `R2_REGION` | 可选，默认 `auto` |

**CORS（桶必须允许浏览器直传 PUT）：** 在 R2 桶 CORS 中允许站点 Origin，方法含 `PUT`/`HEAD`/`GET`，暴露 `ETag`，允许请求头 `Content-Type`、`If-None-Match`。本地开发 Origin 形如 `http://127.0.0.1:5000`。

图片正文不经过 Flask；服务端仅做预签名、HEAD + 32 字节魔数校验。

### 识别模型

复用拍照判卷设置（`app_settings` / `PHOTO_GRADE_API_*`）。Worker 以短时预签名 URL 调用 vision 模型（URL 模式，不走 base64）。

### 存量权限迁移

角色默认值包含 `wrong_notebook.read` / `wrong_notebook.write`（家长仅 read）。**已有账号不会因改默认值自动获得新权限**。PostgreSQL 启动 `ensure_schema()` 会一次性、可审计地为现有 `admin`/`teacher`/`parent` 补齐 `wrong_notebook.read`，并为 `admin`/`teacher` 补齐 `wrong_notebook.write`（`INSERT … ON CONFLICT DO NOTHING`，日志 `wrong_notebook.perm_migration`）。也可调用 `backend.migrate_wrong_notebook_permissions()`。

### 独立 Worker 服务（Railway）

`Procfile` 含 `worker:` 条目，但 **Railway 的 Web `startCommand`（`railway.toml`）不会启动 Procfile 的 worker**。必须另建一个服务：

1. 新建 Railway Service，与 Web **共享同一** PostgreSQL（`DATABASE_URL`）与 R2 / 功能开关 / 拍照判卷 API 环境变量。
2. 启动命令（仓库根为 Root Directory 时）：
   ```bash
   sh -c "cd student_homework_system && python -m services.wrong_notebook_worker"
   ```
   若 Root Directory 已是 `student_homework_system`：
   ```bash
   python -m services.wrong_notebook_worker
   ```
3. Worker 无 HTTP 端口；负责认领队列、AI、租约恢复与对象清理。

本地调试：

```powershell
cd student_homework_system
$env:DATABASE_URL = "postgresql://..."
$env:WRONG_NOTEBOOK_ENABLED = "1"
# …R2 与 PHOTO_GRADE_* …
python -m services.wrong_notebook_worker
```

## 数据说明

- JSON 键：`students` / `homeworks` / `defects` / `knowledge_points`（不含账号、不含 `app_settings`）
- 作业记录字段含 `module_name`（知识点/模块名，与缺漏侧一致）；旧数据无该字段时按空字符串兼容
- PostgreSQL 另含 `users`（含可选 `email` / `display_name`）/ `user_permissions` / `parent_students` / `app_settings`
- 启动 Web 时若库业务表为空且 JSON 有数据，会自动导入一次

## 运行测试

```bash
cd student_homework_system
py -3.12 -m pytest -q
```

测试默认使用 `memory://`，无需真实 PostgreSQL。

## 部署到 Railway

权威数据使用 Railway PostgreSQL；云上磁盘为临时存储，**不要依赖** 容器内的 `data.json` 持久化。备份请用 Web「数据同步」下载到本机，恢复时再上传。

GitHub 仓库根目录是 `software/`，应用在子目录 `student_homework_system/`。仓库**根目录**已提供 `requirements.txt` / `Procfile` / `railway.toml`，Railway 从根构建即可（会 `cd` 进子目录再启动）。

1. 连接本仓库到 Railway。**Root Directory 留空（仓库根）** 即可；若你改成 `student_homework_system` 也可以（该子目录内同样有部署文件）。
2. 添加 **PostgreSQL** 插件；平台会自动注入 `DATABASE_URL`（若为 `postgres://` 开头，应用会规范为 `postgresql://`）。
3. Variables：
   - `FLASK_SECRET_KEY`：**必填**，随机长字符串（勿用默认值）
   - `TEACHER_ACCESS_SECRET`：建议设置，用于教师通行 Key（未设则从 `FLASK_SECRET_KEY` 派生）
   - `DATABASE_URL`：一般由插件自动提供
4. 部署后打开公网 URL；首次管理员 `admin` / `Admin123!`，请立即改密；在「用户与权限」查看教师通行 Key。
5. 根目录启动命令（与 `Procfile` 一致）：`gunicorn 'web_app:create_app()' --chdir student_homework_system --bind 0.0.0.0:$PORT --workers 1 --threads 2 --worker-class gthread --timeout 180`

本地在子目录内用 gunicorn：
## Tests and checks

```powershell
pytest -q --basetemp .pytest-tmp
python -m compileall application domain infrastructure web workers services
lint-imports
```

The AST guard covers Web, CLI, workers, and worker-like compatibility adapters. Numeric assessment facts are exact `NUMERIC(12,6)` values; migrations `0008` and `0009` are additive to the published `0002` schema (`0009` seeds the `legacy-v1` curriculum used by classic entrypoints).
