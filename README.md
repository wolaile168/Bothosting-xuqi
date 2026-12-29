## 🚀 Bot-hosting 自动续期（GitHub Actions）

这是一个基于 GitHub Actions 的自动化脚本，用于定时登录自动续期 [Bot-hosting](https://bot-hosting.net) 服务。

⚠️ 有cf盾,太垃圾的机房节点可能过不了，建议用稍微干净点的节点,[B2proxy住宅代理](https://www.b2proxy.com/signup?code=0F5133)

━━━━━━━━━━━━━━━━━━━━━━

### 登录方式：仅邮箱 + 密码（Discord Token 登录已移除）

━━━━━━━━━━━━━━━━━━━━━━

### 🔐 Secrets 配置说明

| Secret 名称         | 是否必填 | 说明                                              |
|---------------------|----------|---------------------------------------------------|
| EMAIL              | ✅ 必填  | 登录和通知使用的Email,必须填写                          |
| PASSWORD           | ✅ 必填  | 登录密码,必填,在控制台右上角头像里去设置                 |
| NODE_LINK          | ❌ 可选  | 代理链接（如 vless:// vmess:// trojan:// hysteria2:// tuic:// anytls:// socks5:// )|
| TG_BOT_TOKEN       | ❌ 可选  | Telegram Bot Token（用于发送通知）                      |
| TG_CHAT_ID         | ❌ 可选  | Telegram Chat ID（接收通知的用户或群组 ID）              |

━━━━━━━━━━━━━━━━━━━━━━

## 部署步骤
1：fork 本项目，在 actions 菜单允许工作流

2：在 `setting` ➡ `secrets and variables` ➡ `Actions` 里添加上方必填的 secrets

3：去 actions 菜单手动试运行工作流（`Run workflow`）

## 触发方式：手动 + Cloudflare 外部唤醒（不含 GitHub 定时）

[main.yml](.github/workflows/main.yml) 的 `on:` 只有两个入口，**没有 `schedule`**：

```yaml
on:
  repository_dispatch:
    types: [active_cron]   # Cloudflare Worker 定时调用 GitHub API 唤醒
  workflow_dispatch:       # Actions 页面手动触发
```

- `repository_dispatch` 要求 workflow 文件在**默认分支**上，且 `POST /repos/{owner}/{repo}/dispatches` 的 body 是 `{"event_type":"active_cron"}`。
- 因为 workflow 有 `concurrency: group: renew-bot, cancel-in-progress: false`，Cloudflare 重复唤醒只会排队，不会并发登录。

Cloudflare Worker 示例（每 10 分钟唤醒一次；`GH_OWNER` / `GH_REPO` 配成 Worker 变量，`GH_PAT` 配成 Secret，Fine-grained PAT 只需该仓库 `Actions: Read and write`）：

```js
export default {
  async scheduled(event, env, ctx) {
    const r = await fetch(`https://api.github.com/repos/${env.GH_OWNER}/${env.GH_REPO}/dispatches`, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${env.GH_PAT}`,
        "Accept": "application/vnd.github+json",
        "User-Agent": "bh-renew-cron",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ event_type: "active_cron" }),
    });
    if (!r.ok) console.log("dispatch failed", r.status, await r.text());
  },
};
```

`wrangler.toml`：

```toml
name = "bh-renew-cron"
main = "src/index.js"
compatibility_date = "2026-12-01"

[triggers]
crons = ["*/10 * * * *"]
```

## 本次改动 v2（2026-12-29，`SCRIPT_VERSION = 2026-12-29-login-v4`）

> 说明：仓库里已有的 `main.yml` / `requirements.txt` 保持不变（v1 已验证可正常启动）；v2 只加固 `app.py`，直接覆盖 `app.py` 即可。

1. **登录流程重写为轮询 + 重试（`do_password_login`）**，不再依赖固定 `sleep(5/15/3/6/6)`：
   - 打开 `/login` 后轮询等表单渲染（最长 25s），自动识别两步 SPA 表单（`#email` → `Continue with email` → `#ea-email` / `#ea-password`）和旧版同页表单；
   - **第 1 步先填邮箱再点 Continue**（原代码是空着邮箱直接点按钮），点击用 JS 找表单内 `button[type=submit]`，失败再用选择器兜底；
   - 点击后轮询等密码框出现（最长 25s，原 `sleep(15)`）；输入用 `sb.input`，失败时用原生 `value` setter + `input/change` 事件写入（兼容 Svelte 绑定）；
   - 提交后轮询等 URL 离开 `/login`（最长 30s），识别 `/2fa`（明确报「账号开启两步验证」）、页面 `[role=alert]` 错误提示（凭据类错误立即停止重试，避免触发风控）；
   - 整页最多重试 3 次，每次重载都是新的 Turnstile 挑战；失败时打印原因并保存 `login_failed.png` / `login_*_{n}.png`。
2. **Turnstile 点击顺序改为「不重载页面优先」**：`TIER_ORDER = (2, 1, 3, 0)`，即 OS 级坐标点击 → `cdp.solve_captcha` → `cdp.click_captcha` → 最后才用 `driver.uc_gui_click_captcha`。
   原因：`uc_gui_click_captcha` 内部会 `uc_open_with_reconnect(当前URL)` **重新打开页面**，在两步登录表单 / 已打开的续期弹窗上会把已填邮箱密码、弹窗状态全部冲掉（SeleniumBase 4.60.5 `browser_launcher.py` 源码确认）。
3. **出口 IP 查询多源兜底**：`api.ipify.org → api.ip.sb → ipinfo.io → ifconfig.me`，全部失败返回空串（原来只用 `api.ip.sb` 单源，挂了就抛异常）；`socks5://` 统一成 `socks5h://`，DNS 也走代理。
4. **`PROXY_SERVER` 默认值修正**：`http://127.0.0.1:1080` → `socks5://127.0.0.1:1080`（sing-box 的 1080 是 socks 入口，http 入口是 1081，原默认值在本地调试时连不上）。

## 本次修复（2026-12-29，对照日志 141854023450）

1. **job 6 秒就结束、`app.py` 根本没跑**：`setup-python@v6` 写了 `cache: 'pip'`，但仓库没有 `requirements.txt` / `pyproject.toml`，setup-python 直接 `##[error]` 退出，后续所有 step 被跳过。
   - 修复：`cache` 改为 `${{ hashFiles('requirements.txt', 'pyproject.toml') != '' && 'pip' || '' }}`（有文件才缓存，没有就跳过）；
   - 安装步骤增加兜底：没有 `requirements.txt` 时直接安装 `seleniumbase==4.60.5`、`requests`、`PySocks`、`pyautogui`；
   - 新增 [requirements.txt](requirements.txt)（同时让 pip 缓存生效）。
2. **代理脚本与 `app.py` 分成两个 step**：Actions 在 step 结束时回收该 step 启动的子进程，sing-box 活不到下一步（日志 `WinError 10061`）。已合并为同一个 step。
3. **`setup_proxy.ps1` 只写 `GITHUB_ENV`，同一步骤的 `app.py` 读不到**：`GITHUB_ENV` 只对「后续 step」生效，若不处理，代理会被静默跳过（实际直连出去，CF 风险更高）。workflow 在启动 `app.py` 前把 `IS_PROXY` / `PROXY_SERVER` 同步到当前进程环境，并打印 `[INFO] IS_PROXY=...` 便于核对。
4. **`app.py` 增加退出码**：`main()` 现在返回 `0` 成功/冷却中、`2` 登录失败、`3` 续期失败（按钮点不到 / Turnstile 未通过 / 结果未生效）、`4` 状态未知，末尾 `sys.exit(main() or 0)`；workflow 把退出码写进 Step Summary，失败时本次运行会标红。
5. **清理步骤**补上 `setup_proxy.ps1` 落在仓库工作区的 `sing-box.exe`、`sing-box-config.json`、`sing-box.log/err`、`sing-box-*-windows-amd64`。
6. **旧运行记录清理**只删「已完成」且排在最新 10 次之外的记录，不碰进行中的运行。

## 注意事项
* 必填变量必须要填写
* NODE_LINK支持的代理协议有：vmess,vless,hysteria2,tuic,anytls,socks5等
* 不要把 `setup_proxy.ps1` 拆成单独的 step，否则 sing-box 会在步骤结束时被回收
* 自动续期不代表可以无底线的薅羊毛,不建议多账号

## ⚠️ 免责声明
* 本程序仅供学习了解, 非盈利目的，如转载须注明来源。
* 使用本程序必循遵守部署服务器所在地、所在国家和用户所在国家的法律法规, 程序作者不对使用者任何不当行为负责。
