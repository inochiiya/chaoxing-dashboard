# 超星学习通 作业/考试看板

自动抓取超星学习通「正在学」课程中发布的作业与考试，并在本地 Web 页面中集中展示、筛选、直达。

> ⚠️ 本项目仅供个人**查看**作业/考试信息使用，只读抓取、不自动答题、不自动提交。请遵守超星学习通服务协议，低频使用，避免账号风险。

## 功能特性

- 抓取已登录账号「正在学」课程的作业与考试
- 展示剩余时间、具体截止时间、课程、状态（待交/已交/已过期）
- 按课程、状态筛选；按剩余时间/截止时间排序；截止时间范围过滤
- 每条任务带超链接，点击直达学习通原任务页
- 前端内置首次引导、配置向导、安全提示、常见问题 FAQ

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置登录态

**方式一（推荐）：网页配置向导**

在主站仓库初始化看板的 Basic Auth 后，通过主站入口登录，再按页面引导完成 Cookie 配置。直接访问 Flask 端口时，可查看缓存，更新 Cookie 和刷新数据须经登录的 Nginx 入口。作业和考试所需的 enc 参数会自动提取。

**方式二：手动配置文件**

```bash
Copy-Item config/config.example.json config/account.json
# 编辑 account.json，填入 cookie
```

`config/account.json` 包含完整登录凭证，只应保存在本机，不要分享或提交到版本库。

### 3. 启动

Windows 推荐运行：

```powershell
.\start.bat
```

也可以直接运行：

```powershell
python app.py
```

应用直连入口：<http://127.0.0.1:18100/>

接入 `inochi-web-stack` 后的主站入口：<http://127.0.0.1/apps/chaoxing/>

应用后端只监听 `127.0.0.1:18100`，由本机 Nginx 反向代理。写接口校验 Nginx 在通过 Basic Auth 后附加的代理凭据。主站的初始化脚本将凭据保存至本机 `data/chaoxing-proxy-token`。

如使用 `inochi-web-stack`，可在主站目录运行 `Quick-Start-All.bat`。它会验证并启动 Nginx、按本机注册表启动项目，然后打开主站。主站仓库与本项目保持独立，不要求使用固定磁盘路径。

## 隐私与版本控制

- `config/account.json` 保存完整登录 Cookie，只能保留在本机。
- `data/` 保存课程、作业和考试缓存，以及本机代理凭据，可能包含个人及课程信息。
- `logs/` 保存应用和访问日志。
- 上述内容以及 `.env`、本机接入备份、虚拟环境和编辑器配置均已被 `.gitignore` 排除。
- 分享日志、截图或故障信息前仍应检查是否包含账号、课程或请求信息。
- 如果凭据曾被提交到 Git 历史或发送给他人，应立即退出登录、重新登录并更新 Cookie；仅删除文件不足以撤销泄露。

## 目录结构

```
├── app.py                 # Flask 入口 + API 路由
├── config/
│   ├── account.json       # 账号/Cookie/enc 配置（.gitignore）
│   └── config.example.json
├── crawler/
│   ├── auth.py            # Cookie 读取/验证
│   ├── common.py          # 课程上下文与公共解析逻辑
│   ├── courses.py         # 课程列表抓取
│   ├── homework.py        # 作业抓取
│   └── exam.py            # 考试抓取
├── static/
│   ├── index.html
│   ├── css/style.css
│   └── js/app.js
├── data/                  # 缓存数据（.gitignore）
├── logs/                  # 应用/访问日志（.gitignore）
├── start.bat              # Windows 启动脚本
├── tests/                 # 单元测试
└── requirements.txt
```

## 关键说明：自动提取 enc 参数

作业/考试列表接口需要 `workEnc`/`examEnc` 参数。这些值藏在课程中间页（`stucoursemiddle` 跳转后的 HTML）里，本工具会**自动请求中间页并提取**，无需手动配置。用户只需提供登录 Cookie 即可。

作业列表只返回相对剩余时间，界面中的作业截止时间因此标记为“预计截止”；考试截止时间使用页面提供的绝对时间。

## 免责声明

本项目仅供学习交流，使用者需自行承担因使用本工具产生的一切后果。
