## 🚀 Bot-hosting 自动续期（GitHub Actions）

这是一个基于 GitHub Actions 的自动化脚本，用于定时登录自动续期 [Bot-hosting](https://bot-hosting.net) 服务。

⚠️ 有cf盾,太垃圾的机房节点可能过不了，建议用稍微干净点的节点,[B2proxy住宅代理](https://www.b2proxy.com/signup?code=0F5133)

━━━━━━━━━━━━━━━━━━━━━━

### 之前用Discord Token登录的方式仍然可用，Discord token有时会变化，用账号密码更稳定。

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
1：fork 本项目，在actions菜单允许工作流

2：在`setting`➡`secrets and variables`➡`Actions` 里添加上方必填的secrets

3：去actions菜单手动试运行工作流,根据自己的服务到期日期自行在[main.yml](.github/workflows/main.yml)里调整触发方式


## 注意事项
* 必填变量必须要填写
* NODE_LINK支持的代理协议有：vmess,vless,hysteria2,tuic,anytls,socks5等
* 工作流会自动探测本地 sing-box 代理（`127.0.0.1:1080`）；如果代理未启动，脚本会自动回退直连，不会直接报错退出
* 依赖版本已在 `requirements.txt` 中锁定（seleniumbase 4.60.5），避免上游更新导致脚本失效
* 自动续期不代表可以无底线的薅羊毛,不建议多账号
* cron运行时间不一定准确,得根据实际到期时间修改,可在设置里暂停actions功能再开启

## ⚡ 优化说明
* 用「轮询等待元素/URL 变化」替代大段固定 `sleep`，单次运行时间明显缩短，同时避免网络慢时等待不足
* 登录后、弹窗出现、续期按钮可点击、续期结果刷新均改为条件等待，弱网环境更稳
* Turnstile token 轮询间隔缩短为 1s，通过后立即继续；点击后不再阻塞等待
* 代理端口不可达时自动回退直连；出口 IP 查询支持多接口兜底
* Telegram 通知增加返回状态校验与一次重试；脚本未捕获异常也会推送通知
* 工作流增加 `concurrency` 防重复并发、`timeout-minutes` 防卡死、pip 缓存加速依赖安装

## ⚠️ 免责声明
* 本程序仅供学习了解, 非盈利目的，如转载须注明来源。
* 使用本程序必循遵守部署服务器所在地、所在国家和用户所在国家的法律法规, 程序作者不对使用者任何不当行为负责。
