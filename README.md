# 🚀 Bot-hosting 自动续期（GitHub Actions · Windows runner）

定时登录 [Bot-hosting](https://bot-hosting.net) 的账单页：冷却一结束就点续期，把 Free 计划的到期日往后推 4 天，并把结果发到 Telegram。

> ⚠️ 站点有 CF 盾，太脏的机房节点过不去，建议用干净一点的出口（住宅代理更稳）。
> ⚠️ 站点已启用「禁止自动续期」检测（接口会返回 `RENEW_AUTOMATED`），被拒绝时脚本会如实报告并附截图，不会假装成功。

━━━━━━━━━━━━━━━━━━━━━━

## 本次修复 / 加固 / 补漏（2026-12-29，对照日志 141833931986）

| # | 问题（日志中的真实报错） | 修复 |
| --- | --- | --- |
| 1 | `UnboundLocalError: cannot access local variable '_LOGIN_FAIL_REASON'`，脚本一进 `main()` 就崩 | `main()` 内补 `global _LOGIN_FAIL_REASON` 并在开头重置 |
| 2 | `NoSuchElementException: Element {button[type="submit"]} was not present after 7 seconds`（`/login` 改成了两步表单） | 登录改为**两步**：`#email` + 「Continue with email」→ 等密码表单出现（最长 25s 轮询）→ 填 `#ea-email` / `#ea-password` → 等 Turnstile → 提交；DOM 变化时用原生 setter + `input/change` 事件兜底填写 |
| 3 | `SOCKSHTTPSConnectionPool(host='api.ip.sb', port=443) ... [WinError 10061] 目标计算机积极拒绝`（代理步骤启动的 sing-box 被 Actions 在步骤结束时回收，`app.py` 连不上 127.0.0.1:1080） | `setup_proxy.ps1` 与 `app.py` **放进同一个 step** 执行；`setup_proxy.ps1` 同时写 `GITHUB_ENV` 和当前进程环境；`app.py` 启动前先 TCP 探测本地代理，连续 3 次不可达则打印告警并**自动回退直连** |
| 4 | 上传 artifact 报 `No files were found with the provided path: *.png`，排查没有截图 | 所有截图统一走 `shot()` 保存到 `SHOT_DIR`（工作流里是 `screenshots/`），用绝对路径 + 校验文件存在；artifact 同时收集 `screenshots/*.png` 与根目录 `*.png` |
| 5 | 真实鼠标点击坐标受「窗口最大化 / 缩放 / 任务栏」影响，经常点偏 | 进程声明 DPI 感知；Chrome 改为固定 `--window-size=1000,720 --window-position=0,0 --force-device-scale-factor=1`（不再 `--start-maximized`）；点击坐标用 `getBoundingClientRect + scroll + 客户区屏幕原点` 换算 |
| 6 | 点击方式 `uc_gui_click_captcha`（SeleniumBase 内置）会**重新加载页面**，把 SPA 里已填好的表单 / 已打开的续期弹窗冲掉 | 默认点击顺序改为 **系统级真实鼠标（PyAutoGUI → Win32 `mouse_event`）→ CDP 视口点击**；内置点击仅在显式设置 `USE_SB_BUILTIN_CLICK=true` 时作为最后兜底 |
| 7 | 站点文案变了（`It currently expires on 14 Dec 2026`、按钮 `Renew for 4 days`、`Renewal cooldown HH:MM:SS`），旧正则抓不到到期日 / 冷却时间 | 先 `html → text` 再匹配；到期日支持 `14 Dec 2026` / `YYYY-MM-DD` / `MM/DD/YYYY` / `Nov 14, 2026` / `- renew` / 中文「到期」；冷却支持 `Renewal cooldown` / `Renew in` / `Next renewal in` 等，`HH:MM:SS` 与 `MM:SS` 均归一化 |
| 8 | 续期弹窗里同时有「Renew for 4 days」和升级链接 `.rf-link`，按文本模糊匹配会点到升级 | 弹窗按钮选择改为打分制：优先弹窗内、可用、以 renew/续期 开头、`btn-primary`，排除 `rf-link / btn-ghost / btn-icon / btn-link / text-btn / st-link` 与「升级/upgrade」字样 |
| 9 | 打开弹窗后死等 `sleep(15)`；站点拒绝时（`RENEW_AUTOMATED`）看不出原因 | 改为轮询弹窗出现（最长 20s）；读取 toast / alert 并识别 `Automatic renewals are not allowed` 等拒绝文案，明确报「续期被站点拒绝」 |
| 10 | 成功/失败全靠日志里看，Actions 一片绿 | 引入退出码（见下表），工作流把结果写进 Step Summary，失败时本次运行会标红 |
| 11 | 代理链接解析不严：VMess `tls` 布尔值、ws/grpc 传输参数、非法 flow / 指纹 / pbk 直接写进配置导致 sing-box 起不来 | `setup_proxy.ps1` 增加传输方式 / uTLS 指纹 / flow / sni / host / pbk / sid / alpn 校验，统一 `New-Transport`；支持 `SINGBOX_VERSION` 固定版本与 SHA-256 校验；只记录并清理自己启动的进程（`sing-box.pid`） |
| 12 | 旧运行记录清理会删掉**所有**历史运行（含失败日志，无法排查） | 只清理「已完成」且排在最新 10 次之外的记录，不碰进行中的运行 |
| 13 | 依赖没锁版本；`PySocks`（socks5h 必需）和 `pyautogui`（Windows 上 seleniumbase 不默认安装）靠运气 | 新增 `requirements.txt` 固定版本并显式声明这两个包 |
| 14 | Telegram 发送无重试、无长度限制、日志可能泄露 token / 密码 | `send_telegram_message` 返回布尔、文本截断 4096、sendPhoto / sendMessage 带重试与退避；日志输出统一 `_redact()` 脱敏 |

━━━━━━━━━━━━━━━━━━━━━━

## 🔐 Secrets / Variables 配置说明

在仓库 `Settings → Secrets and variables → Actions` 中配置：

| 名称 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `EMAIL` | Secret | ✅ 必填 | Bot-hosting 的登录邮箱（通知里会脱敏显示） |
| `PASSWORD` | Secret | ✅ 必填 | 该邮箱的登录密码 |
| `NODE_LINK` | Secret | ❌ 可选 | 代理链接（`vless://` `vmess://` `trojan://` `hysteria2://` `tuic://` `anytls://` `socks5://`）；不填=直连 |
| `TG_BOT_TOKEN` | Secret | ❌ 可选 | Telegram Bot Token（与 `TG_CHAT_ID` 同时填写才生效） |
| `TG_CHAT_ID` | Secret | ❌ 可选 | Telegram Chat ID |
| `BROWSER_TZ` | Secret | ❌ 可选 | 浏览器时区（如 `Asia/Shanghai`）；不填=按出口 IP 地理位置自动识别 |
| `SINGBOX_VERSION` | Variable | ❌ 可选 | 固定 sing-box 版本（如 `1.14.12`）；不填=取最新 |
| `BROWSER_LANG` | Variable | ❌ 可选 | 浏览器语言，默认 `en-US`；**不建议改**，站点界面文案随语言变化，中文界面会导致英文文案匹配失败 |
| `USE_SB_BUILTIN_CLICK` | Variable | ❌ 可选 | 设为 `true` 才启用 SeleniumBase 内置点击作为最后兜底（会刷新页面，可能冲掉 SPA 状态） |

> 旧的 `SESSION_TOKEN`、`DISCORD_TOKEN`、`GH_TOKEN`、`FORCE_PASSWORD_LOGIN` 已不再使用，可以从 Secrets 里删掉。

━━━━━━━━━━━━━━━━━━━━━━

## 实际逻辑

1. **启动前检查**：声明 DPI 感知 → 探测本地代理（`IS_PROXY=true` 时）→ 取出口 IP / 地理位置 → 按 IP 自动设时区与语言。
2. **登录**（只用邮箱 + 密码）：打开 `/login` → 轮询等 `#email` 出现 → 填写并点「Continue with email」→ 等 `#ea-password` 出现（最长 25s）→ 填邮箱/密码 → 等 Turnstile 控件出现 → 通过后提交。整页最多重试 3 次；遇到密码错误等凭据类提示立即停止；账号开了 2FA 会明确提示无法自动完成。
3. **打开账单页 `/dash/billings`**：轮询等到页面文字里出现 `renew / expires / expiry / renewal / 续期 / 到期` 再读取。
4. **判断状态**：
   - 读出到期日（`It currently expires on 14 Dec 2026` → 统一为 `2026/12/14`）；
   - 按钮是禁用态并显示 `HH:MM:SS` 倒计时（或正文出现 `Renewal cooldown`）→ 还在冷却，发「未到续期时间」并正常退出（exit 0）；
   - 按钮可点 → 点击打开弹窗（`#renew-dialog` / `role="dialog"`）→ 等弹窗出现 → 处理弹窗 Turnstile → 点弹窗里的续期按钮 → 读 toast/alert → 刷新账单页比对到期日 / 冷却倒计时；
   - 到期日没变且没出现冷却 → 重新打开弹窗再试一次 → 仍未变化则按站点提示分类为「被拒绝（RENEW_AUTOMATED）」或「可能未成功」。
5. **Turnstile 处理**：
   - 判定通过的唯一标准：`input[name="cf-turnstile-response"]` 里真的出现了 token；
   - 点击顺序：**系统级真实鼠标 → CDP 视口点击**（可选内置点击兜底），点击后等 25s 再判断，避免打断「正在验证…」；
   - 如果变成交互式问卷/选择题面板（控件明显变大），立刻停止本轮并刷新换新挑战；
   - 失败时把控件截图和具体原因发到 Telegram，并附诊断信息。
6. **通知**：成功、冷却中、被拒绝、失败都会发 Telegram（带截图）；文本里会脱敏邮箱，不输出 token / 密码。
7. **清理**：结束只保留最新 10 条已完成的运行记录。

## 退出码

| 退出码 | 含义 |
| --- | --- |
| `0` | 续期成功，或还在冷却期（未到续期时间） |
| `2` | 登录失败（凭据 / Turnstile / 2FA / 找不到表单） |
| `3` | 续期失败（站点拒绝、按钮点不到、Turnstile 未通过、状态未变化） |
| `4` | 状态未知（没找到续期按钮也没有倒计时） |

工作流里 `python app.py` 的退出码会作为该步骤的退出码：非 0 时本次 Actions 运行标红，并在 Step Summary 写明原因；截图与清理步骤始终执行（`if: always()`）。

## 环境变量（本地调试用）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `EMAIL` / `PASSWORD` | — | 登录凭据（必填） |
| `BROWSER_TZ` | 空 | 浏览器时区；空=按出口 IP 识别 |
| `BROWSER_LANG` | `en-US` | 浏览器语言 / 站点界面语言 |
| `PROFILE_DIR` | 空 | Chrome 用户数据目录（持久化 Cookie / CF 信任）；CI 下为 `chrome-profile` |
| `SHOT_DIR` | 当前目录 | 截图保存目录 |
| `IS_PROXY` / `PROXY_SERVER` | `false` / `socks5://127.0.0.1:1080` | 由 `setup_proxy.ps1` 写入；本地可手动指定 |
| `HEADLESS` | `false` | **必须为 `false`**，无头模式没有真实鼠标坐标，Turnstile 点不中 |
| `USE_SB_BUILTIN_CLICK` | 空 | 设为 `true` 时允许 SeleniumBase 内置点击兜底 |

## 工作流触发方式

- `repository_dispatch`（`active_cron`）：外部 Cloudflare cron 用 API 唤醒，秒级触发。
- `workflow_dispatch`：Actions 页面手动触发。

想加 GitHub 自带定时，可在 `on:` 下自行添加 `schedule`。

## 本地运行（可选）

不需要本地虚拟机，直接在本机 Windows 跑（与 GitHub `windows-latest` 行为一致）：装好 Python 3.12、Chrome，然后

```powershell
pip install -r requirements.txt
seleniumbase install chromedriver
$env:EMAIL="你的邮箱"; $env:PASSWORD="你的密码"
python app.py
```

需要代理时先设置 `$env:NODE_LINK="vless://..."` 并运行 `.\setup_proxy.ps1`，**再在同一个 PowerShell 窗口里**运行 `python app.py`（关掉窗口 / 结束会话，sing-box 也会被回收）。

## 常见问题

- **绿勾不等于续上了**：看日志里的 `📅 续期前 / 续期后`、`⏳ 未到续期时间`、`✅ 续期成功`、`💬 网站最后提示`、`📄 页面可见文字` 这几行，以及 Step Summary 的退出码说明。
- **登录失败**：先看 Telegram 里的失败原因和截图；多为代理节点访问 `challenges.cloudflare.com` 失败，换 `NODE_LINK` 节点或临时直连（不配置 `NODE_LINK`）再试。
- **提示「续期被站点拒绝」**：站点返回 `Automatic renewals are not allowed. Renew from your own browser.`，这是站点侧的限制，脚本无法绕过，只能手动去浏览器里点。
- **代理检测通过但 app.py 报连接被拒**：说明 sing-box 和 app.py 不在同一个 step 里。请保持 `.github/workflows/renew.yml` 中「初始化代理并运行续期脚本」这一步的结构，不要把 `./setup_proxy.ps1` 拆成单独的 step。
- **2FA**：账号开启两步验证时，密码登录后需要验证码，脚本无法自动完成，会明确提示。
- **首次运行没有截图**：确认 `SHOT_DIR` 指向 `screenshots/`，artifact 名称 `screenshots-<run_id>`，保留 3 天。

━━━━━━━━━━━━━━━━━━━━━━

## ⚠️ 免责声明

本程序仅供学习了解，非盈利目的，如转载须注明来源。使用本程序须遵守所在地、所在国家和用户所在国家的法律法规，程序作者不对使用者的任何不当行为负责。自动续期不代表可以无底线薅羊毛，不建议多账号。
