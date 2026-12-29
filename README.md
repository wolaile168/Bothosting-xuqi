## 🚀 Bot-hosting 自动续期（GitHub Actions）

这是一个基于 GitHub Actions 的自动化脚本，用于定时登录自动续期 [Bot-hosting](https://bot-hosting.net) 服务。

⚠️ 有cf盾,太垃圾的机房节点可能过不了，建议用稍微干净点的节点,[B2proxy住宅代理](https://www.b2proxy.com/signup?code=0F5133)

━━━━━━━━━━━━━━━━━━━━━━

### 登录方式：仅邮箱 + 密码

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

## 注意事项
* 必填变量必须要填写
* NODE_LINK支持的代理协议有：vmess,vless,hysteria2,tuic,anytls,socks5等
* 不要把 `setup_proxy.ps1` 拆成单独的 step，否则 sing-box 会在步骤结束时被回收
* 运行结果看 Telegram 通知或 Actions 日志；失败时截图会作为 `screenshots-<run_id>` artifact 保留 3 天
* 自动续期不代表可以无底线的薅羊毛,不建议多账号

## ⚠️ 免责声明
* 本程序仅供学习了解, 非盈利目的，如转载须注明来源。
* 使用本程序必循遵守部署服务器所在地、所在国家和用户所在国家的法律法规, 程序作者不对使用者任何不当行为负责。
