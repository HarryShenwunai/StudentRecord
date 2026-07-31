# 学生作业与知识缺漏管理系统

面向教师（及管理员、家长）的本地工具：管理学生信息、作业记录与知识缺漏，并支持历史查询与学习情况总结。

- **业务数据**：**PostgreSQL** 为权威库；本机可有同构 `data.json`（CLI / 双写快照）
- **账号与权限**：仅存 PostgreSQL（或测试用内存库）；**不写入 JSON 备份**
- **拍照判卷 API 设置**：存 `app_settings` 表；**不写入业务 JSON 备份**
- **交互**：命令行（CLI）与网页（Flask）；Web 需登录
- **Web 数据同步**：浏览器下载/上传 JSON 备份（不依赖服务器上的 `data.json` 路径）

## 环境要求

- Python 3.8+
- Web：`flask`、`psycopg[binary]`、`httpx`；测试：`pytest`
- 生产 / 联调：PostgreSQL 实例，并设置 `DATABASE_URL`

## 安装

```bash
cd student_homework_system
pip install -r requirements.txt
```

## 数据库与登录（Web）

设置连接串（请换成你本机真实用户名/密码；`user:pass` 只是占位符，不能直接用）：

```powershell
# Windows PowerShell — 常见默认超级用户是 postgres
$env:DATABASE_URL = "postgresql://postgres:你的密码@localhost:5432/homework"
$env:FLASK_SECRET_KEY = "请换成随机长字符串"
```

若库不存在，可先用 `psql` 执行：`CREATE DATABASE homework;`

测试可不装 PostgreSQL，使用进程内存储：

```powershell
$env:DATABASE_URL = "memory://"
```

首次启动 Web 且用户表为空时，自动创建管理员：

| 用户名 | 密码 |
|--------|------|
| `admin` | `Admin123!` |

请登录后立即修改密码。教师可用邮箱自助注册，但须填写管理员展示的 **通行 Key**（约每 60 秒轮换）；**家长**账号仍由管理员创建并绑定子女。

### 注册与登录

- **教师通行 Key**：基于服务端密钥的 6 位动态码（60 秒一步，校验接受相邻 ±1 窗口）。管理员在「用户与权限」页查看当前 Key 与剩余秒数；也可 `GET /api/teacher-key`（需 `users.manage`）。
- **环境变量**：优先 `TEACHER_ACCESS_SECRET`；未设置时由 `FLASK_SECRET_KEY`（或开发默认值）派生。生产请显式配置。
- **注册**：`/register`，填写邮箱、称呼、通行 Key、密码；成功后自动登录并进入问候首页。无 Key / 错误 Key 会拒绝。
- **登录**：可用 **邮箱** 或 **用户名** 与密码；各角色登录均不需要通行 Key（Key 仅用于教师注册）。
- **未登录访问 `/`**：产品介绍落地页（登录 / 教师注册）。
- **已登录访问 `/`**：问候首页（如「你好，张老师」）与按权限的功能入口。

### 角色与权限

| 角色 | 默认能力 |
|------|----------|
| 管理员 | 全部权限，可管理用户与数据备份上传/下载 |
| 教师 | 默认可新增/导入学生与作业等（无用户管理）；编辑/删除学生档案需管理员确认授予 `students.edit` |
| 家长 | 仅查看已绑定子女的历史 / 总结 / 趋势 |

管理员可在「用户与权限」页微调勾选权限；家长即使被误勾写权限，服务端也会拒绝写操作。SQL 一律参数化，用户名/密码/角色/权限码均做格式校验。

### 运行网页

```bash
python web_app.py
```

浏览器打开 [http://127.0.0.1:5000](http://127.0.0.1:5000)

未配置 `DATABASE_URL` 时，页面会提示如何配置（登录不可用）。

## 运行（命令行）

```bash
python main.py
```

可选数据文件：`python main.py D:\temp\my_data.json`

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

```powershell
cd student_homework_system
$env:DATABASE_URL = "memory://"
$env:PORT = "5000"
gunicorn 'web_app:create_app()' --bind 0.0.0.0:$env:PORT --workers 1 --threads 2 --worker-class gthread --timeout 180
```

## 目录结构

```
student_homework_system/
├── main.py / web_app.py
├── auth/                 # 登录、权限、校验
├── db/                   # PostgreSQL / memory 后端与 JSON 桥
├── models.py / storage.py / utils.py
├── services/
├── templates/ / static/
├── tests/
├── Procfile / runtime.txt / railway.toml
└── requirements.txt
```
