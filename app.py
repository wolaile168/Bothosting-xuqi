#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os, re, sys, json, time, random, shutil, requests, subprocess,ctypes
from seleniumbase import SB

# Windows 控制台默认 cp1252/GBK, 输出中文/emoji 会 UnicodeEncodeError; 强制 UTF-8
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# 环境变量配置(可以直接私库在双引号里填写)
EMAIL         = os.environ.get("EMAIL") or ""           # 邮箱必填，登录和通知使用
PASSWORD      = os.environ.get("PASSWORD") or ""        # 主用密码登录方式, 失败时才使用,必须填写
TG_CHAT_ID    = os.environ.get("TG_CHAT_ID") or ""      # TG chat id,不填写不通知，需和bot token一起填写生效
TG_BOT_TOKEN  = os.environ.get("TG_BOT_TOKEN") or ""    # TG bot token 

BASE_URL = "https://bot-hosting.net"

if not (EMAIL and PASSWORD):
    print("ℹ️ 未配置 EMAIL 和 PASSWORD,脚本终止。")
    sys.exit(1)

# 发送tg通知
def send_telegram_message(message: str):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("⚠️ Telegram 未配置，跳过通知")
        return
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TG_CHAT_ID, "text": message}, timeout=10)
        print("✅ Telegram 通知已发送")
    except Exception as e:
        print(f"❌ Telegram 发送失败: {e}")

def send_telegram_photo(path: str, caption: str = "") -> bool:
    """把截图发到 Telegram (sendPhoto, 图文一条)。未配置/发送失败返回 False, 调用方回退到文本通知。"""
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        return False
    if not path or not os.path.exists(path):
        return False
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto"
    try:
        with open(path, "rb") as f:
            r = requests.post(url, data={"chat_id": TG_CHAT_ID, "caption": (caption or "")[:1000]},
                              files={"photo": (os.path.basename(path), f, "image/png")}, timeout=30)
        if r.ok:
            print(f"✅ Telegram 截图已发送: {path}")
            return True
        print(f"⚠️ Telegram 截图发送失败: HTTP {r.status_code}")
    except Exception as e:
        print(f"⚠️ Telegram 截图发送失败: {str(e)[:120]}")
    return False


def _shot(sb, name: str, label: str = "") -> bool:
    """保存截图到工作目录 (artifact 会自动收集 *.png); 失败不影响主流程。
    先试 SeleniumBase 截图, 失败再回退 CDP Page.captureScreenshot 兜底 (base64 写文件)。"""
    try:
        sb.save_screenshot(name)
        print(f"📸 截图已保存: {name}{(' ' + label) if label else ''}")
        return True
    except Exception as e:
        print(f"⚠️ SeleniumBase 截图失败({name}): {str(e)[:80]}, 尝试 CDP 兜底...")
    # CDP 兜底: 某些弹窗/跨域 iframe 状态下 save_screenshot 会抛异常, 用 CDP 直接抓全页
    try:
        import base64
        data = sb.driver.execute_cdp_cmd("Page.captureScreenshot", {"format": "png"})
        b64 = (data or {}).get("data") or ""
        if b64:
            with open(name, "wb") as f:
                f.write(base64.b64decode(b64))
            print(f"📸 截图已保存(CDP兜底): {name}{(' ' + label) if label else ''}")
            return True
    except Exception as e2:
        print(f"⚠️ CDP 截图也失败({name}): {str(e2)[:80]}")
    return False


def _notify_with_photo(message: str, path: str):
    """优先发带截图的 Telegram 通知, 截图不存在或发送失败时回退到纯文本。"""
    if not send_telegram_photo(path, message):
        send_telegram_message(message)


# 通知格式
def format_notification(status: str, extra: str = "", error: str = "", expiry_date: str = "") -> str:
    local_time = time.gmtime(time.time() + 8 * 3600)
    now = time.strftime("%Y-%m-%d %H:%M:%S", local_time)
    if '@' in EMAIL:
        name, domain = EMAIL.split('@', 1)
        if len(name) > 4:
            masked_email = f"{name[:2]}****{name[-2:]}@{domain}"
        else:
            masked_email = f"{name}@{domain}"
    else:
        masked_email = EMAIL[:2] + '****' 
    
    lines = [
        "🇫🇮 Bot-hosting 续期通知",
        "",
        f"{status}",
        f"👤 登录账户: {masked_email}",
    ]
    if expiry_date:
        lines.append(f"📅 到期时间: {expiry_date}")
    if extra:
        lines.append(extra)
    if error:
        lines.append(f"⚠️ 错误信息: {error}")
    lines.append(f"⏱️ 登录时间: {now}")
    return "\n".join(lines)

# ---------- 基础工具 ----------
def js(sb, script, default=None, errors=None):
    """执行注入 JS; execute_script 失败时退回 sb.cdp.evaluate。"""
    try:
        result = sb.execute_script(script)
        return default if result is None else result
    except Exception as e:
        if errors is not None:
            errors.append(f"execute_script: {type(e).__name__}: {e}")
        try:
            result = sb.cdp.evaluate("(function(){ " + script + " })()")
            return default if result is None else result
        except Exception as e2:
            if errors is not None:
                errors.append(f"cdp.evaluate: {type(e2).__name__}: {e2}")
            return default

# Turnstile 定位失败时的现场诊断快照
def diag_turnstile_dom(sb, errors=None):
    snap = js(sb, """
        var out = [];
        var ifr = document.querySelectorAll('iframe');
        out.push('top-doc iframes: ' + ifr.length);
        for (var i = 0; i < ifr.length; i++) {
            var r = ifr[i].getBoundingClientRect();
            out.push('iframe w=' + Math.round(r.width) + ' h=' + Math.round(r.height) + ' src=' + (ifr[i].src || '').slice(0, 90));
        }
        var ts = document.querySelectorAll('[class*="turnstile"], [id*="turnstile"], input[name="cf-turnstile-response"]');
        out.push('turnstile-ish elements: ' + ts.length);
        for (var j = 0; j < ts.length; j++) {
            var rr = ts[j].getBoundingClientRect();
            var cls = (typeof ts[j].className === 'string') ? ts[j].className : (ts[j].getAttribute('class') || '');
            out.push(' - ' + ts[j].tagName + ' class=' + cls + ' w=' + Math.round(rr.width) + ' h=' + Math.round(rr.height));
        }
        out.push('window.turnstile=' + (typeof window.turnstile) + ' readyState=' + document.readyState);
        return out.join('\\n');
    """, "")
    for line in str(snap).splitlines():
        print("   [diag] " + line)
    if errors:
        for err in errors:
            print("   [diag][exec-error] " + str(err)[:200])

# ---------- Turnstile 逻辑 (移植自 cloudflare-turnstile-skill/scripts/turnstile_solver.py) ----------
# 三级点击: OS级真实点击 > CDP坐标点击 > cdp.click_captcha; 以隐藏域 token 判定是否通过。
# 本机为 Windows + 175% DPI, Tier-1 坐标换算已按 devicePixelRatio 校正。

# Turnstile token（官方 JS 接口 或 表单隐藏域），未通过时为空串
TURNSTILE_TOKEN_JS = """
try { if (window.turnstile && window.turnstile.getResponse) {
        var t = window.turnstile.getResponse(); if (t) return t; } } catch (e) {}
var el = document.querySelector('input[name="cf-turnstile-response"]');
return el ? (el.value || '') : '';
"""

TURNSTILE_EXISTS_JS = """
return document.querySelector(
    'input[name="cf-turnstile-response"], iframe[src*="challenges.cloudflare.com"], .cf-turnstile'
) !== null;
"""

# 定位复选框组件, 返回其左缘 + 复选框中心处的视口坐标
TS_COORDS_JS = """
function findWidget(root) {
    var els = root.querySelectorAll(
        'iframe[src*="challenges.cloudflare.com"], .cf-turnstile, [id*="cf-chl"]');
    for (var i = 0; i < els.length; i++) {
        var r = els[i].getBoundingClientRect();
        if (r.width > 50 && r.height > 20) return els[i];
    }
    var all = root.querySelectorAll('*');
    for (var j = 0; j < all.length; j++) {
        if (all[j].shadowRoot) {
            var f = findWidget(all[j].shadowRoot);
            if (f) return f;
        }
    }
    return null;
}
function boxFromTokenInput() {
    var el = document.querySelector('input[name="cf-turnstile-response"]');
    var cur = el ? el.parentElement : null;
    for (var k = 0; k < 6 && cur; k++) {
        var r = cur.getBoundingClientRect();
        if (r.width > 100 && r.width < 600 && r.height > 30 && r.height < 140) return cur;
        cur = cur.parentElement;
    }
    return null;
}
var hit = findWidget(document) || boxFromTokenInput();
if (!hit) return null;
var hr = hit.getBoundingClientRect();
if (hr.y < 0 || hr.y + hr.height > window.innerHeight) {
    try { hit.scrollIntoView({block: "center"}); } catch (e) {}
    hr = hit.getBoundingClientRect();
}
return {cx: Math.round(hr.x + %d), cy: Math.round(hr.y + hr.height / 2)};
"""

# 现场状态快照: iframe 是否可见/位置、容器尺寸、token 长度、窗口几何
TURNSTILE_STATE_JS = """
function findWidget(root) {
    var els = root.querySelectorAll(
        'iframe[src*="challenges.cloudflare.com"], .cf-turnstile, [id*="cf-chl"]');
    for (var i = 0; i < els.length; i++) {
        var r = els[i].getBoundingClientRect();
        if (r.width > 50 && r.height > 20) return els[i];
    }
    var all = root.querySelectorAll('*');
    for (var j = 0; j < all.length; j++) {
        if (all[j].shadowRoot) {
            var f = findWidget(all[j].shadowRoot);
            if (f) return f;
        }
    }
    return null;
}
var w = findWidget(document);
var ifr = null, ifrSrc = '';
if (w && w.tagName === 'IFRAME') {
    var wr = w.getBoundingClientRect();
    ifr = {x: Math.round(wr.x), y: Math.round(wr.y), w: Math.round(wr.width), h: Math.round(wr.height)};
    ifrSrc = (w.src || '').slice(0, 90);
}
var inp = document.querySelector('input[name="cf-turnstile-response"]');
var box = inp && inp.parentElement ? inp.parentElement.firstElementChild : null;
var allIfr = document.querySelectorAll('iframe').length;
var tok = '';
try { if (window.turnstile && window.turnstile.getResponse) tok = window.turnstile.getResponse() || ''; } catch (e) {}
if (!tok && inp) tok = inp.value || '';
// 组件外壳 (CF 渲染时创建, 300x72 左右); 即使 iframe 在 closed shadow root 里
// 看不到, 这个外壳也一定在, 用它判断组件是否已渲染。
var wrapRect = null;
if (inp && inp.parentElement) {
    var wr = inp.parentElement.getBoundingClientRect();
    wrapRect = {x: Math.round(wr.x), y: Math.round(wr.y), w: Math.round(wr.width), h: Math.round(wr.height)};
}
var env = {};
try {
    env.tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    env.wd = navigator.webdriver;
    env.lang = navigator.language;
    env.focus = document.hasFocus();
    env.vis = document.visibilityState;
    var c = document.createElement('canvas');
    var g = c.getContext('webgl') || c.getContext('experimental-webgl');
    if (g) {
        var d = g.getExtension('WEBGL_debug_renderer_info');
        env.gl = d ? g.getParameter(d.UNMASKED_RENDERER_WEBGL) : 'webgl';
    } else { env.gl = 'none'; }
} catch (e) { env.err = String(e); }
return {iframe: ifr, iframeSrc: ifrSrc, iframes: allIfr,
        box: box ? [box.offsetWidth, box.offsetHeight, box.innerHTML.length] : null,
        present: !!inp, wrapRect: wrapRect,
        token: tok.length, ts: typeof window.turnstile,
        env: env,
        win: [window.screenX, window.screenY, window.outerHeight, window.innerHeight, window.devicePixelRatio]};
"""

def _cdp_turnstile_iframes(sb):
    """用 CDP 穿透 closed shadow root 找 Turnstile iframe (JS 看不到 closed shadow)。
    返回 [{src, box:[x,y,w,h]}] (视口 CSS 坐标); 失败返回 None。"""
    try:
        doc = sb.driver.execute_cdp_cmd("DOM.getDocument", {"depth": -1, "pierce": True})
    except Exception:
        return None
    out = []
    visited = set()

    def walk(n):
        node_id = n.get("nodeId")
        if node_id and node_id in visited:
            return
        if node_id:
            visited.add(node_id)
        if n.get("nodeName") == "IFRAME":
            attrs = n.get("attributes") or []
            src = ""
            for i in range(0, len(attrs) - 1, 2):
                if attrs[i] == "src":
                    src = attrs[i + 1]
            if "cloudflare" in src or "challenge" in src:
                box = None
                try:
                    m = sb.driver.execute_cdp_cmd(
                        "DOM.getBoxModel", {"nodeId": node_id})["model"]["border"]
                    box = [round(m[0]), round(m[1]), round(m[2] - m[0]), round(m[5] - m[1])]
                except Exception:
                    pass
                out.append({"src": src[:110], "box": box,
                            "hasDoc": bool(n.get("contentDocument"))})
        for c in (n.get("children") or []):
            walk(c)
        for c in (n.get("shadowRoots") or []):
            walk(c)

    walk(doc.get("root", {}))
    return out


# ---------------- defaults (skill 调参项) ----------------
FIRST_WAIT = 8.0        # 首次点击前的等待秒数
CLICK_RETRY = 10.0      # 两次点击的基础间隔
CLICK_JITTER = 3.0      # 随机抖动, 避免点击节奏过于规律
XPAD = 30               # 组件左缘到复选框中心的像素偏移

# 点击方式尝试顺序（不重载页面的优先）：
#   2 = OS 级坐标点击（真实鼠标，不碰页面）
#   1 = cdp.solve_captcha（CDP 可信点击，不重载）
#   3 = cdp.click_captcha（同上，兜底）
#   0 = driver.uc_gui_click_captcha（SeleniumBase 内部会重新打开当前 URL 再点，
#       在两步登录表单 / 续期弹窗这种 SPA 状态下会把已填内容冲掉，所以放最后）
TIER_ORDER = (2, 1, 3, 0)


# 浏览器时区：启动时按出口 IP 自动识别（见 detect_timezone），识别失败才回退 Asia/Tokyo
_BROWSER_TZ = ""


def apply_timezone(sb, tz="") -> None:
    """把浏览器时区对齐出口 IP（Turnstile 会参考「时区是否与出口 IP 一致」），每轮点击后重设一次。"""
    tz = tz or _BROWSER_TZ or "Asia/Tokyo"
    try:
        sb.driver.execute_cdp_cmd("Emulation.setTimezoneOverride", {"timezoneId": tz})
    except Exception:
        pass


# ---------- Google 广告弹窗 (点击外部续期按钮后偶发) ----------
# 关闭按钮在跨域广告 iframe 里 (interstitial_ad_frame), 顶层页面查不到, 必须切进 iframe 再点:
#   div#dismiss-button.close-button-outer[role="button"][aria-label="Close ad"]
#     > div#dismiss-button-element.close-button > div.continue-prompt-text "Close"
# 点最内层的 Close 文字 (事件冒泡到 #dismiss-button); 外层是横贯顶部的容器, 点它的中心点不到文字
AD_CLOSE_SELECTORS = ('.continue-prompt-text', '#dismiss-button-element', '#dismiss-button')
AD_CLOSE_XPATHS = ('//*[normalize-space(text())="Close"]', '//*[normalize-space(text())="Done"]')
_RECT_JS = "var r = arguments[0].getBoundingClientRect(); return [r.left, r.top, r.width, r.height];"

# 盖住视口中心 / 占视口一半以上的非 Turnstile iframe => 广告弹窗还在
AD_VIGNETTE_IFRAME_JS = """
var vw = window.innerWidth, vh = window.innerHeight;
var ifr = document.querySelectorAll('iframe');
for (var i = 0; i < ifr.length; i++) {
    var s = (ifr[i].src || '') + '|' + (ifr[i].id || '');
    if (s.indexOf('challenges.cloudflare.com') >= 0) continue;
    var r = ifr[i].getBoundingClientRect();
    var coversCenter = r.left <= vw / 2 && r.right >= vw / 2 && r.top <= vh / 2 && r.bottom >= vh / 2;
    if (coversCenter || (r.width >= vw / 2 && r.height >= vh / 2)) return true;
}
return false;
"""

# 广告专属的节点出现在顶层文档里 (不在 iframe 里的情况)
AD_VIGNETTE_NODE_JS = """
return document.querySelector('#dismiss-button, #dismiss-button-element, .continue-prompt-text') !== null;
"""


def is_ad_vignette(sb) -> bool:
    """页面上是否盖着广告弹窗 (只认可见的广告 iframe / 广告节点, 不看 URL hash -- 关闭后 hash 可能残留)"""
    for script in (AD_VIGNETTE_IFRAME_JS, AD_VIGNETTE_NODE_JS):
        try:
            if js(sb, script, False):
                return True
        except Exception:
            pass
    return False


def _ad_close_el(sb, generic=False):
    """当前文档里的广告 Close 按钮: 优先最内层的文字节点。
    返回 (元素, 视口坐标 [x, y, w, h], 命中的选择器) 或 (None, None, None)"""
    groups = [("css selector", s) for s in AD_CLOSE_SELECTORS]
    if generic:   # 其他样式的插页 (如 "Done" 按钮), 只认文字就是 Close/Done 的叶子节点
        groups += [("xpath", x) for x in AD_CLOSE_XPATHS]
    seen = set()
    cands = []
    for by, sel in groups:
        try:
            els = sb.driver.find_elements(by, sel)
        except Exception:
            continue
        for el in els:
            try:
                if not el.is_displayed():
                    continue
                r = sb.driver.execute_script(_RECT_JS, el)
            except Exception:
                continue
            if r and r[2] > 0 and r[3] > 0 and el.id not in seen:
                seen.add(el.id)
                cands.append((el, r, sel))
    if not cands:
        return None, None, None
    cands.sort(key=lambda t: t[1][2] * t[1][3])   # 面积从小到大: 最内层优先
    return cands[0]


def _click_ad_close(sb):
    """点一下广告的 Close (WebDriver 真实点击), 返回它在顶层视口里的坐标 [x, y]; 找不到返回 None。
    调用前后都在顶层文档里。"""
    pos = None
    # 1) Close 直接在顶层页面里
    try:
        el, r, where = _ad_close_el(sb)
        if el is not None:
            el.click()
            pos = [r[0] + r[2] / 2, r[1] + r[3] / 2, f"{where} (顶层页面)"]
    except Exception:
        pass
    # 2) Close 在广告 iframe 里 (跨域, 只能切进去): 最多看两层嵌套
    if pos is None:
        try:
            pos = _find_ad_close(sb, 0)
        finally:
            try:
                sb.switch_to_default_content()
            except Exception:
                pass
    return pos


def _find_ad_close(sb, depth):
    """在当前文档的各个大尺寸 iframe 里找广告 Close 并点击; 返回 Close 在当前文档视口里的坐标。
    返回时已切回当前文档。"""
    try:
        frames = sb.driver.find_elements("css selector", "iframe")
    except Exception:
        return None
    for f in frames:
        try:
            fr = sb.driver.execute_script(_RECT_JS, f)   # iframe 在当前文档里的位置
            if not fr or fr[2] < 200 or fr[3] < 100:     # 太小的不是广告弹窗
                continue
            sb.driver.switch_to.frame(f)
        except Exception:
            continue
        pos = None
        try:
            el, r, where = _ad_close_el(sb, generic=True)
            if el is not None:
                try:
                    el.click()
                except Exception:
                    pass
                pos = [fr[0] + r[0] + r[2] / 2, fr[1] + r[1] + r[3] / 2,
                       f"{where} (iframe 第 {depth + 1} 层)"]
            elif depth < 2:
                sub = _find_ad_close(sb, depth + 1)
                if sub:
                    pos = [fr[0] + sub[0], fr[1] + sub[1], sub[2]]
        finally:
            try:
                sb.driver.switch_to.parent_frame()
            except Exception:
                try:
                    sb.driver.switch_to.default_content()
                except Exception:
                    pass
        if pos:
            return pos
    return None


def _uc_connect(sb) -> bool:
    """UC 模式下 sb.open() 之后 chromedriver 是断开的 (SeleniumBase 改走 CDP),
    直接调 sb.driver.xxx (切 iframe 等) 会连不上。这里先把它连上。
    返回调用前是否已连接 (True 表示本来就是连着的)。"""
    try:
        d = sb.driver
        if getattr(d, "_is_using_uc", None) and hasattr(d, "is_connected") and not d.is_connected():
            d.connect()
            return False
    except Exception:
        pass
    return True


def _mouse_click(sb, x, y):
    """按顶层视口坐标做一次真实鼠标点击 (iframe 里的元素同样有效)"""
    try:
        sb.driver.execute_cdp_cmd("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    except Exception:
        pass
    sb.driver.execute_cdp_cmd("Input.dispatchMouseEvent",
                              {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    sb.driver.execute_cdp_cmd("Input.dispatchMouseEvent",
                              {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})


def _wait_ad_gone(sb, secs=3.0) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if not is_ad_vignette(sb):
            return True
        time.sleep(0.4)
    return not is_ad_vignette(sb)


def close_ad_vignette(sb, attempts=3) -> bool:
    """盖着广告弹窗就点 Close 关掉; 没有弹窗直接返回 True。插页消失才算成功。"""
    if not is_ad_vignette(sb):
        return True
    # 切 iframe 必须走 WebDriver: 先连上 chromedriver, 结束后恢复原状态
    was_connected = _uc_connect(sb)
    try:
        return _close_ad_vignette(sb, attempts)
    finally:
        if not was_connected:
            try:
                sb.disconnect()
            except Exception:
                pass


def _close_ad_vignette(sb, attempts=3) -> bool:
    try:
        main = sb.driver.current_window_handle
    except Exception:
        main = None
    for i in range(attempts):
        try:
            sb.switch_to_default_content()
        except Exception:
            pass
        pos = None
        try:
            pos = _click_ad_close(sb)
        except Exception as e:
            print(f"⚠️ 点击广告 Close 出错: {type(e).__name__}: {str(e)[:80]}")
        if pos is not None:
            print(f"🖱️ 已点击广告弹窗的 Close ({pos[0]:.0f}, {pos[1]:.0f}) {pos[2] if len(pos) > 2 else ''}")
            if _wait_ad_gone(sb, 3):
                break
            # 元素点击没关掉: 弹窗还在, 在 Close 文字处再点一次真实鼠标
            try:
                _mouse_click(sb, pos[0], pos[1])
                print(f"🖱️ 坐标点击广告弹窗的 Close ({pos[0]:.0f}, {pos[1]:.0f})")
                if _wait_ad_gone(sb, 3):
                    break
            except Exception as e:
                print(f"⚠️ 鼠标点击失败: {e}")
        else:
            print("ℹ️ 广告弹窗里暂未找到 Close 按钮")
            if _wait_ad_gone(sb, 2):
                break
        if i < attempts - 1:
            print("⏳ 广告弹窗还没关掉 (Close 可能在进度条走完前无效), 重试...")
    if main is not None:
        _close_extra_tabs(sb, main)
    ok = not is_ad_vignette(sb)
    print("✅ 广告弹窗已关闭" if ok else "❌ 广告弹窗未能关闭")
    return ok


def _close_extra_tabs(sb, main):
    """误点到广告会开新标签页, 关掉多余的标签页并切回原页面"""
    try:
        handles = sb.driver.window_handles
    except Exception:
        return
    for h in handles:
        if h != main:
            try:
                sb.driver.switch_to.window(h)
                sb.driver.close()
            except Exception:
                pass
    try:
        sb.driver.switch_to.window(main)
    except Exception:
        pass


_AD_DIAG_JS = """
var out = [];
var ifr = document.querySelectorAll('iframe, fencedframe');
for (var i = 0; i < ifr.length; i++) {
    var r = ifr[i].getBoundingClientRect();
    out.push(ifr[i].tagName + ' ' + Math.round(r.width) + 'x' + Math.round(r.height)
             + ' id=' + (ifr[i].id || '').slice(0, 60) + ' src=' + (ifr[i].src || '').slice(0, 80));
}
return out.join('\\n');
"""


def _diag_ad(sb):
    """广告关不掉时打印现场: 页面上各个 iframe 的尺寸和来源"""
    for line in str(js(sb, _AD_DIAG_JS, "")).splitlines():
        print("   [ad-diag] " + line)


def ensure_no_ad(sb, renew_selector=None, renew_index=None) -> bool:
    """点外部续期按钮后可能盖着 Google 广告弹窗: 检测到就点 Close 关掉, 没有就跳过。
    关不掉时刷新页面并重新点击续期按钮 (传了 renew_selector / renew_index 才做)。"""
    for _ in range(3):
        if not is_ad_vignette(sb):
            return True
        print("🖼️ 检测到广告弹窗, 尝试点击 Close 关闭...")
        try:
            sb.save_screenshot("ad_vignette.png")   # 留档: 广告长什么样
        except Exception:
            pass
        if close_ad_vignette(sb):
            return True
        _diag_ad(sb)
        if not renew_selector and renew_index is None:
            return False
        print("🔄 刷新页面并重新点击续期按钮...")
        try:
            sb.refresh()
            sb.wait_for_ready_state_complete()
        except Exception:
            pass
        sb.sleep(3)
        # 刷新后 DOM 重建, 索引可能变化, 重新扫描一次拿最新索引
        try:
            new_index, _cd, _t = find_renew_outer_button(sb)
            if new_index is not None:
                renew_index = new_index
        except Exception:
            pass
        if click_outer_button(sb, renew_index, renew_selector):
            sb.sleep(6)
        else:
            print("⚠️ 重新点击续期按钮失败")
    return not is_ad_vignette(sb)


def wait_turnstile_present(sb, timeout=12, interval=1.0) -> bool:
    """Turnstile 脚本异步渲染, 轮询等待组件出现。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if js(sb, TURNSTILE_EXISTS_JS, False):
            return True
        time.sleep(interval)
    return False


def turnstile_token(sb) -> str:
    token = js(sb, TURNSTILE_TOKEN_JS, "")
    return token if isinstance(token, str) else ""


TURNSTILE_RESET_JS = """
try {
    if (window.turnstile && typeof window.turnstile.reset === 'function') {
        window.turnstile.reset();
        return 'ok';
    }
    return 'no-api';
} catch (e) { return 'err:' + String(e).slice(0, 60); }
"""


def turnstile_reset(sb) -> str:
    """调用 Turnstile 官方 API 重置组件: 清掉 error / 卡死状态, 重新拉取一次全新挑战。
    返回 'ok' 表示已重置; 其它值为未重置原因。"""
    try:
        r = js(sb, TURNSTILE_RESET_JS, "")
        return str(r or "")
    except Exception as e:
        return f"err:{type(e).__name__}"


# 点击点最上层的元素: 用来判断点击会不会被广告 iframe / 遮罩层挡住
_ELEMENT_AT_POINT_JS = """
var el = document.elementFromPoint(%d, %d);
if (!el) return 'null';
var desc = el.tagName;
if (el.id) desc += '#' + el.id;
var cls = (typeof el.className === 'string') ? el.className : (el.getAttribute('class') || '');
if (cls) desc += '.' + cls.trim().split(/\\s+/).slice(0, 2).join('.');
if (el.tagName === 'IFRAME' || el.tagName === 'FENCEFRAME') desc += ' src=' + String(el.src || '').slice(0, 80);
return desc;
"""

# 点击点被广告 iframe 盖住时: 把广告层设成 pointer-events:none, 让点击穿透到 Turnstile
_CLEAR_AD_AT_POINT_JS = """
var el = document.elementFromPoint(%d, %d);
if (!el) return '';
var src = (el.tagName === 'IFRAME' || el.tagName === 'FENCEFRAME') ? String(el.src || '') : '';
if (!/googlesyndication|doubleclick|adservice|googleadservices/i.test(src)) return '';
el.style.pointerEvents = 'none';
return src.slice(0, 100);
"""


def _element_at(sb, x, y) -> str:
    try:
        return str(js(sb, _ELEMENT_AT_POINT_JS % (int(x), int(y)), "") or "")
    except Exception:
        return ""


def _clear_ad_at_point(sb, x, y) -> str:
    """返回被置灰的广告 iframe src (空串表示点击点没被广告挡住)。"""
    try:
        return str(js(sb, _CLEAR_AD_AT_POINT_JS % (int(x), int(y)), "") or "")
    except Exception:
        return ""


def _wait_token(sb, seconds: float, poll: float = 1.0) -> bool:
    """点击后轮询等待 token, 期间不再重复点击 (重复点击会打断 Cloudflare 的校验)。"""
    end = time.time() + max(0.0, seconds)
    while time.time() < end:
        if turnstile_token(sb):
            return True
        time.sleep(poll)
    return bool(turnstile_token(sb))


def _activate_window():
    """聚焦浏览器窗口, 保证合成点击落在页面里 (仅 X11 需要)。"""
    import shutil, subprocess
    if os.name == "nt" or not shutil.which("xdotool"):
        return
    for cls in ["chrome", "chromium", "Chromium", "Chrome", "google-chrome"]:
        try:
            r = subprocess.run(["xdotool", "search", "--onlyvisible", "--class", cls],
                               capture_output=True, text=True, timeout=3)
            wids = [w for w in r.stdout.strip().split("\n") if w.strip()]
            if wids:
                subprocess.run(["xdotool", "windowactivate", "--sync", wids[0]],
                               timeout=3, stderr=subprocess.DEVNULL)
                time.sleep(0.2)
                return
        except Exception:
            pass
    try:
        subprocess.run(["xdotool", "getactivewindow", "windowactivate"],
                       timeout=3, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def _focus_chrome_window() -> bool:
    """OS 级点击落在「鼠标坐标最上层的窗口」上: 如果 Chrome 被别的窗口(广告弹窗/控制台)盖住,
    点击会打偏且没有任何报错。点击前把 Chrome 拉回前台。返回当前是否 Chrome 在前台。"""
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32

        def _cls(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buf, 256)
            return buf.value

        if _cls(user32.GetForegroundWindow()).startswith("Chrome_WidgetWin"):
            return True
        found = []
        EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd, lparam):
            if user32.IsWindowVisible(hwnd) and _cls(hwnd).startswith("Chrome_WidgetWin"):
                found.append(hwnd)
            return True

        user32.EnumWindows(EnumProc(_cb), 0)
        if found:
            user32.ShowWindow(found[0], 9)      # SW_RESTORE
            user32.SetForegroundWindow(found[0])
            time.sleep(0.4)
            return _cls(user32.GetForegroundWindow()).startswith("Chrome_WidgetWin")
    except Exception as e:
        print(f"⚠️ 聚焦 Chrome 窗口失败: {str(e)[:80]}")
        return True
    return False


def _windows_mouse_click(x: int, y: int) -> bool:
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.08)
        user32.mouse_event(0x0002, 0, 0, 0, 0)   # LEFTDOWN
        time.sleep(0.03)
        user32.mouse_event(0x0004, 0, 0, 0, 0)   # LEFTUP
        return True
    except Exception:
        return False


def _os_click(x: int, y: int) -> bool:
    """OS 级真实鼠标点击, 对 Turnstile 最可靠; 返回是否真的发出点击。"""
    import shutil, subprocess
    if os.name == "nt":
        return _windows_mouse_click(x, y)
    if not shutil.which("xdotool"):
        return False
    _activate_window()
    try:
        subprocess.run(["xdotool", "mousemove", "--sync", str(int(x)), str(int(y))],
                       timeout=3, stderr=subprocess.DEVNULL)
        time.sleep(0.15)
        r = subprocess.run(["xdotool", "click", "1"], timeout=2, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception:
        try:
            return os.system(f"xdotool mousemove {int(x)} {int(y)} click 1 2>/dev/null") == 0
        except Exception:
            return False


def _click_turnstile(sb, locate_timeout=10, xpad=XPAD) -> bool:
    """Tier 1: 视口坐标换算成屏幕坐标后 OS 级点击 (含 DPI 缩放校正)。"""
    coords = None
    errors = []
    deadline = time.time() + locate_timeout
    while time.time() < deadline:
        coords = js(sb, TS_COORDS_JS % xpad, None, errors)
        if coords:
            break
        time.sleep(1)
    if not coords:
        print("⚠️ 无法定位 Turnstile 坐标, 打印现场诊断:")
        diag_turnstile_dom(sb, errors)
        return False

    try:
        wi = js(sb, "return '' + (window.screenX || 0) + '|' + (window.screenY || 0) + '|' +"
                    " window.outerHeight + '|' + window.innerHeight + '|' +"
                    " (window.devicePixelRatio || 1);", "")
        parts = str(wi).split("|")
        sx, sy = int(parts[0] or 0), int(parts[1] or 0)
        bar = int(parts[2] or 800) - int(parts[3] or 768)   # 浏览器边框高度
        dpr = float(parts[4] or 1) or 1.0
        # screenX/Y 与 client 坐标同处 CSS 像素空间; 进程 DPI-unaware 时
        # SetCursorPos 也按逻辑坐标处理, 直接用 CSS 坐标相加即可。
        ax = int(coords["cx"]) + sx
        ay = int(coords["cy"]) + sy + bar
        print(f"🖱️ 底层点击 Turnstile ({ax}, {ay}) [dpr={dpr}]")
        if not _focus_chrome_window():
            print("⚠️ Chrome 不在前台, 本次 OS 级点击可能打偏")
        _os_click(ax, ay)
        time.sleep(3)
        return True
    except Exception as e:
        print(f"⚠️ 底层点击失败: {e}")
        return False


def click_turnstile(sb, tier=0, locate_timeout=10, xpad=XPAD) -> bool:
    """单次点击尝试, 按 tier 执行 (每轮只点一次, 不连点, 避免打断验证):
    0: driver.uc_gui_click_captcha() —— SeleniumBase 官方 UC 方案 (会重开当前 URL, 放最后兜底)
    1: sb.cdp.solve_captcha()        —— CDP 可信点击
    2: OS 级坐标点击 (Windows ctypes / Linux xdotool, 含 dpr 校正)
    3: sb.cdp.click_captcha()        —— 兜底
    实际轮换顺序见 TIER_ORDER (2 → 1 → 3 → 0)。
    返回是否真的发出了点击 (token 是否出现由外层轮询判断)。
    """
    drv = getattr(sb, "driver", None)
    cdp = getattr(sb, "cdp", None)

    if tier == 0:
        if drv is not None and hasattr(drv, "uc_gui_click_captcha"):
            try:
                print("🖱️ 调用 driver.uc_gui_click_captcha() ...")
                drv.uc_gui_click_captcha()
                return True
            except Exception as e:
                print(f"⚠️ uc_gui_click_captcha 出错: {e}")
        return False

    if tier == 1:
        if cdp is not None and hasattr(cdp, "solve_captcha"):
            try:
                print("🖱️ 调用 sb.cdp.solve_captcha() ...")
                cdp.solve_captcha()
                return True
            except Exception as e:
                print(f"⚠️ solve_captcha 出错: {e}")
        return False

    if tier == 2:
        if _click_turnstile(sb, locate_timeout=locate_timeout, xpad=xpad):
            return True
        return False

    if tier == 3:
        if cdp is not None and hasattr(cdp, "click_captcha"):
            try:
                print("🖱️ 调用 sb.cdp.click_captcha() ...")
                cdp.click_captcha()
                return True
            except Exception as e:
                print(f"⚠️ click_captcha 出错: {e}")
        return False
    return False


def solve_turnstile(sb, timeout=120, tag="Turnstile", first_wait=FIRST_WAIT,
                    click_retry=CLICK_RETRY, click_jitter=CLICK_JITTER, xpad=XPAD,
                    tier_order=None, post_click_wait=25.0, shot_prefix="turnstile",
                    reset_on_fail=True) -> bool:
    """轮询 token; 每轮最多点一次, 按 tier_order 轮换点击方式;
    点击后先等 post_click_wait 秒看 token (不重复点击), 没有 token 就 turnstile.reset()
    清掉组件可能停留的 error/卡死状态再换下一种方式重试。
    组件不可见 (invisible/managed 模式) 时不点击, 只等 token 自动出现。
    """
    if turnstile_token(sb):
        return True

    order = tuple(tier_order) if tier_order else TIER_ORDER
    deadline = time.time() + timeout
    next_click = time.time() + first_wait
    clicks = 0
    attempts = 0
    while time.time() < deadline:
        if turnstile_token(sb):
            print(f"✅ {tag}已通过(已获取 token)")
            return True
        if time.time() >= next_click:
            clicks += 1
            apply_timezone(sb)  # 时区覆盖可能在点击/重连后丢失, 每轮重设
            if is_ad_vignette(sb):   # 广告弹窗盖住验证框时先关掉
                ensure_no_ad(sb)
            st = js(sb, TURNSTILE_STATE_JS, {}) or {}
            print(f"🔎 第 {clicks} 轮状态: present={st.get('present')} iframe={st.get('iframe')} "
                  f"wrap={st.get('wrapRect')} box={st.get('box')} token={st.get('token')} "
                  f"ts={st.get('ts')} win={st.get('win')} env={st.get('env')}")
            cdp_ifr = _cdp_turnstile_iframes(sb)
            if cdp_ifr is not None:
                print(f"🔎 CDP 穿透 iframe: {cdp_ifr}")
            if st.get("present") or st.get("iframe"):
                # 点击前先看点击点最上层是什么, 防止点到广告/遮罩上
                coords = js(sb, TS_COORDS_JS % xpad, None)
                if coords:
                    cx, cy = int(coords["cx"]), int(coords["cy"])
                    top = _element_at(sb, cx, cy)
                    print(f"🔎 点击点 ({cx}, {cy}) 最上层元素: {top}")
                    if top and top.startswith(("IFRAME", "FENCEFRAME")) and (
                            "googlesyndication" in top or "doubleclick" in top):
                        cleared = _clear_ad_at_point(sb, cx, cy)
                        if cleared:
                            print(f"⚠️ 点击点被广告 iframe 遮挡, 已设 pointer-events:none: {cleared}")
                            print(f"🔎 处理后点击点最上层元素: {_element_at(sb, cx, cy)}")
                _shot(sb, f"{shot_prefix}_r{clicks}_before.png", "(点击前)")
                # 不重载页面的点击方式优先; 弹窗场景传 tier_order=(2, 1, 3) 排除 uc_gui_click_captcha
                tier = order[attempts % len(order)]
                attempts += 1
                print(f"🖱️ 第 {clicks} 次点击 Turnstile 验证框 (方式 {tier + 1}/4)...")
                click_turnstile(sb, tier=tier, xpad=xpad)
                _shot(sb, f"{shot_prefix}_r{clicks}_after.png", "(点击后)")
                if _wait_token(sb, min(post_click_wait, max(0.0, deadline - time.time()))):
                    print(f"✅ {tag}已通过(已获取 token)")
                    return True
                # 点击后没拿到 token: 组件可能停在 error/卡死状态, 继续点同一个框不会重新开始。
                # 调 turnstile.reset() 清状态, 重新拉一次全新挑战; 有些模式下 reset 后会自动通过。
                if reset_on_fail and time.time() < deadline - 8:
                    rr = turnstile_reset(sb)
                    print(f"🔄 点击后未拿到 token, 重置 Turnstile 组件: {rr or '无返回'}")
                    if rr == "ok":
                        time.sleep(1.5)
                        if _wait_token(sb, min(8.0, max(0.0, deadline - time.time()))):
                            print(f"✅ {tag}已通过(已获取 token)")
                            return True
                next_click = time.time() + click_retry + random.uniform(0, click_jitter)
            else:
                print(f"⏳ {tag}组件尚未渲染, 不点击, 等待 token...")
                next_click = time.time() + 3
        time.sleep(1)
    ok = bool(turnstile_token(sb))
    print(f"{'✅' if ok else '❌'} {tag}{'已通过' if ok else '未通过'}")
    return ok


def handle_turnstile(sb, timeout=120, tag="Turnstile", tier_order=None,
                     post_click_wait=25.0, shot_prefix="turnstile",
                     reset_on_fail=True) -> bool:
    print("🛡️ 处理 Turnstile 验证...")
    return solve_turnstile(sb, timeout=timeout, tag=tag, first_wait=FIRST_WAIT,
                           tier_order=tier_order, post_click_wait=post_click_wait,
                           shot_prefix=shot_prefix, reset_on_fail=reset_on_fail)

# 获取当前出口ip（多源兜底；socks5:// 统一成 socks5h:// 让 DNS 也走代理）
_IP_SOURCES = ("https://api.ipify.org", "https://api.ip.sb/ip", "https://ipinfo.io/ip", "https://ifconfig.me/ip")


def _proxy_dict(proxy_server: str = ""):
    """requests 用的 proxies；socks5:// 统一成 socks5h:// 让 DNS 也走代理。"""
    if not proxy_server:
        return None
    ps = proxy_server.strip()
    if ps.startswith("socks5://"):
        ps = "socks5h://" + ps[len("socks5://"):]
    return {"http": ps, "https": ps}


def get_current_ip(proxy_server: str = "") -> str:
    proxies = _proxy_dict(proxy_server)
    for url in _IP_SOURCES:
        try:
            response = requests.get(url, proxies=proxies, timeout=10, headers={"User-Agent": "curl/8.5.0"})
            response.raise_for_status()
            ip = (response.text or "").strip()
            if re.fullmatch(r"[0-9a-fA-F:.]{7,45}", ip):
                return ip
        except Exception:
            continue
    return ""


def detect_timezone(ip: str = "", proxy_server: str = "") -> str:
    """按出口 IP 查时区（ipwho.is → ip-api），失败返回空串。
    出口在罗马尼亚却把浏览器时区写成 Asia/Tokyo 这种不一致，是 Turnstile 的加分风险项。"""
    proxies = _proxy_dict(proxy_server)
    try:
        url = f"https://ipwho.is/{ip}" if ip else "https://ipwho.is/"
        d = requests.get(url, proxies=proxies, timeout=8).json()
        tz = (d.get("timezone") or {}).get("id") if isinstance(d.get("timezone"), dict) else None
        if d.get("success") and tz:
            return str(tz)
    except Exception as e:
        print(f"⚠️ ipwho.is 时区查询失败: {str(e)[:80]}")
    try:
        fields = "status,timezone"
        url = (f"http://ip-api.com/json/{ip}?fields={fields}" if ip
               else f"http://ip-api.com/json/?fields={fields}")
        d = requests.get(url, proxies=proxies, timeout=8).json()
        if d.get("status") == "success" and d.get("timezone"):
            return str(d["timezone"])
    except Exception as e:
        print(f"⚠️ ip-api 时区查询失败: {str(e)[:80]}")
    return ""

# 时间格式化
def format_countdown(countdown_str: str) -> str:
    try:
        h, m, _ = countdown_str.split(':')
        h = int(h)
        m = int(m)
        if h > 0:
            return f"{h}h{m}min"
        else:
            return f"{m}min"
    except:
        return countdown_str

# 归一化日期为 YYYY/MM/DD
def normalize_date(date_str: str) -> str:
    parts = date_str.split('/')
    if len(parts) == 3:
        if len(parts[2]) == 4:   # MM/DD/YYYY
            return f"{parts[2]}/{int(parts[0]):02d}/{int(parts[1]):02d}"
        if len(parts[0]) == 4:   # YYYY/MM/DD
            return f"{parts[0]}/{int(parts[1]):02d}/{int(parts[2]):02d}"
    return date_str

DATE_RE = r"(\d{4}/\d{1,2}/\d{1,2}|\d{1,2}/\d{1,2}/\d{4})"

# 获取过期日期
DATE_RE = r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})"
def extract_expiry_date(page_source: str) -> str:
    patterns = [
        r"[Ee]xpires\s*[:\-]?\s*" + DATE_RE,   # 优先匹配包含 "Expires" 的
        DATE_RE,                                # 兜底匹配
    ]
    
    for pattern in patterns:
        match = re.search(pattern, page_source)
        if match:
            # match.group(1) 现在能准确拿到完整的日期字符串
            return normalize_date(match.group(1))
            
    return None

# 优先从 DOM 的 st-meta 元素提取到期日期 (不依赖页面语言)
def get_expiry_from_dom(sb) -> str:
    for selector in ['span.st-meta', '.st-meta', '[class*="st-meta"]']:
        try:
            if sb.is_element_present(selector):
                match = re.search(DATE_RE, sb.get_text(selector))
                if match:
                    return normalize_date(match.group(1))
        except Exception:
            pass
    return None

SCRIPT_VERSION = "2026-12-29-unified-photo-notify-v10"


# 主流程
# ====================== 登录（邮箱 + 密码，两步 SPA 表单） ======================
# /login 是 Svelte 单页两步表单：
#   第 1 步：input#email + button[type=submit]（Continue with email）
#   第 2 步：input#ea-email（预填）、input#ea-password、Turnstile、提交按钮
# 旧版同页表单（input[type=email] + input[type=password]）也兼容。
# 固定 sleep 在 runner 上不可靠（慢的时候不够、快的时候白等），这里全部改成轮询 + 重试。

_LOGIN_UI_JS = """
var vis = function(el) {
  if (!el) return false;
  var r = el.getBoundingClientRect();
  var s = getComputedStyle(el);
  return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden' && s.opacity !== '0';
};
var q = function(sel) { return document.querySelector(sel); };
var emailStep = q('input#email');
var eaEmail = q('input#ea-email');
var eaPass = q('input#ea-password');
var anyPass = q('input[type="password"]');
var anyEmail = q('input[type="email"]');
return {
  url: location.href,
  email_step: !!(emailStep && vis(emailStep)),
  ea_email: !!(eaEmail && vis(eaEmail)),
  password: !!(eaPass && vis(eaPass)) || !!(anyPass && vis(anyPass)),
  any_email: !!(anyEmail && vis(anyEmail)),
  ts: !!q('input[name="cf-turnstile-response"], iframe[src*="challenges.cloudflare.com"], .cf-turnstile')
};
"""


def _js_val(sb, script, default=None):
    """执行 JS 并尽量把返回值规整成 Python 对象（兼容 execute_script 与 cdp.evaluate 两条路径）。"""
    try:
        v = js(sb, script, default)
    except Exception:
        return default
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in "{[" or s in ("true", "false", "null"):
            try:
                return json.loads(s)
            except Exception:
                return v
    return v if v is not None else default


def _login_ui(sb) -> dict:
    v = _js_val(sb, _LOGIN_UI_JS, {})
    return v if isinstance(v, dict) else {}


def _fill_input(sb, selector: str, value: str, label: str = "") -> bool:
    """优先用 SeleniumBase 输入；失败时用原生 value setter + input/change 事件兜底（兼容 Svelte 绑定）。"""
    try:
        sb.wait_for_element_visible(selector, timeout=10)
        sb.input(selector, value)
        return True
    except Exception as e:
        print(f"⚠️ 输入{label or selector}失败，尝试 JS 写入: {str(e)[:100]}")
    script = """
var el = document.querySelector(%s);
if (!el) return false;
var setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
el.focus();
setter.call(el, %s);
el.dispatchEvent(new Event('input', {bubbles: true}));
el.dispatchEvent(new Event('change', {bubbles: true}));
return true;
""" % (json.dumps(selector), json.dumps(value))
    return bool(_js_val(sb, script, False))


def _click_email_step_submit(sb) -> bool:
    """第 1 步：点击邮箱表单里的 Continue with email 按钮。"""
    script = """
var inp = document.querySelector('input#email');
if (!inp) return false;
var form = inp.closest('form');
var btn = form ? form.querySelector('button[type="submit"], button') : null;
if (!btn || btn.disabled) return false;
btn.click();
return true;
"""
    if _js_val(sb, script, False):
        return True
    for sel in ('form button[type="submit"]', 'button:contains("Continue with email")'):
        try:
            sb.click(sel, timeout=5)
            return True
        except Exception:
            continue
    return False


def _submit_login_form(sb) -> bool:
    """第 2 步：点击密码表单的登录提交按钮（#ea-password 所在 form 内的 submit 按钮）。"""
    script = """
var p = document.querySelector('input#ea-password, input[type="password"]');
var form = p ? p.closest('form') : null;
var btn = form ? form.querySelector('button[type="submit"]') : null;
if (!btn) return false;
btn.scrollIntoView({block: 'center'});
btn.click();
return true;
"""
    if _js_val(sb, script, False):
        return True
    for sel in ('button:contains("Log in")', 'button:contains("Sign in")', 'button[type="submit"]'):
        try:
            sb.click(sel, timeout=5)
            return True
        except Exception:
            continue
    return False


def _read_alert(sb) -> str:
    """读取页面上的错误提示（登录失败、Turnstile 未完成等）。"""
    script = """
var els = document.querySelectorAll('[role="alert"], p.alert, .alert, .bd-note.err');
for (var i = 0; i < els.length; i++) {
  var r = els[i].getBoundingClientRect();
  var t = (els[i].innerText || '').trim();
  if (t && r.width > 0 && r.height > 0) return t;
}
return '';
"""
    return str(_js_val(sb, script, "") or "").strip()


def _is_credential_error(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in (
        "invalid email", "invalid password", "incorrect", "wrong password", "wrong email",
        "invalid credentials", "no account", "not found", "password is incorrect",
        "密码错误", "账号或密码", "账户不存在", "邮箱或密码",
    ))


def _login_diag(sb, name: str):
    """登录页异常时输出 URL / 页面文字 / 截图，方便定位是网络、页面改版还是选择器失效。"""
    try:
        print(f"📝 当前URL: {sb.get_current_url()}")
    except Exception:
        pass
    try:
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", sb.get_page_source() or ""))
        print(f"📄 页面文字({len(txt)} 字): {txt[:400]!r}")
    except Exception:
        pass
    try:
        sb.save_screenshot(name)
        print(f"📸 已保存截图: {name}")
    except Exception:
        pass


def _open_login_page(sb) -> dict:
    """打开登录页并轮询等待登录界面渲染完成，返回 _login_ui 的结果。"""
    print(f"🌐 访问 {BASE_URL}/login")
    sb.open(f"{BASE_URL}/login")
    try:
        sb.wait_for_ready_state_complete()
    except Exception:
        pass
    apply_timezone(sb)
    ui = {}
    end = time.time() + 25
    while time.time() < end:
        ui = _login_ui(sb)
        if ui.get("email_step") or ui.get("password") or ui.get("ea_email"):
            break
        time.sleep(0.8)
    return ui


def _open_and_fill_password_form(sb):
    """打开登录页，走完 邮箱 → Continue with email → 密码 的流程并等待 Turnstile 出现。
    返回 (form_ok, ts_found)"""
    ui = _open_login_page(sb)
    if not (ui.get("email_step") or ui.get("password") or ui.get("ea_email")):
        print("❌ 登录页未加载出登录表单（可能是网络/代理问题或页面结构变化）")
        _login_diag(sb, "password_form_fail.png")
        return False, False

    if not ui.get("password"):
        if not ui.get("email_step"):
            print("❌ 未识别到登录表单结构（既无 #email 也无密码框）")
            _login_diag(sb, "login_form_unknown.png")
            return False, False
        print("📧 填写邮箱并点击 Continue with email ...")
        if not _fill_input(sb, "input#email", EMAIL, "邮箱"):
            _login_diag(sb, "login_email_fill_fail.png")
            return False, False
        sb.sleep(0.5)
        if not _click_email_step_submit(sb):
            print("⚠️ 未点到 Continue with email 按钮")
            _login_diag(sb, "login_email_step_click_fail.png")
            return False, False
        end = time.time() + 25
        while time.time() < end:
            ui = _login_ui(sb)
            if ui.get("password"):
                break
            time.sleep(0.5)
        if not ui.get("password"):
            print("❌ 点击 Continue with email 后 25s 内未出现密码输入框")
            _login_diag(sb, "login_password_step_missing.png")
            return False, False
        print("✅ 已进入密码登录步骤")

    print("📧 填写邮箱...")
    email_sel = "input#ea-email" if ui.get("ea_email") else 'input[type="email"]'
    if not _fill_input(sb, email_sel, EMAIL, "邮箱"):
        _login_diag(sb, "login_email_fill_fail.png")
        return False, False
    sb.sleep(0.6)
    print("🔑 填写密码...")
    try:
        pass_sel = "input#ea-password" if sb.is_element_present("input#ea-password") else 'input[type="password"]'
    except Exception:
        pass_sel = 'input[type="password"]'
    if not _fill_input(sb, pass_sel, PASSWORD, "密码"):
        _login_diag(sb, "login_password_fill_fail.png")
        return False, False
    sb.sleep(1.0)
    ts_found = wait_turnstile_present(sb, timeout=45)
    return True, ts_found


def do_password_login(sb) -> bool:
    """用 EMAIL + PASSWORD 走表单登录 bot-hosting.net；整页最多重试 3 次（每次都是新的 Turnstile 挑战）。"""
    print("🔑 通过邮箱+密码登录...")
    last_reason = ""
    for page_try in range(1, 4):
        if page_try > 1:
            print(f"🔁 第 {page_try} 次重新加载登录页（重置 Turnstile）...")
            sb.sleep(2)
        form_ok, ts_found = _open_and_fill_password_form(sb)
        if not form_ok:
            last_reason = "登录页未加载出邮箱/密码表单"
            continue
        if not ts_found:
            last_reason = "登录页 Turnstile 控件未出现（代理出口访问 challenges.cloudflare.com 失败或页面改版）"
            print(f"⚠️ {last_reason}")
            _login_diag(sb, f"login_turnstile_missing_{page_try}.png")
            continue
        if not solve_turnstile(sb, timeout=120, tag="登录 Turnstile", shot_prefix="login"):
            last_reason = "登录页 Turnstile 验证未通过（点击后拿不到 token）"
            print(f"⚠️ {last_reason}，准备重载登录页获取新的验证...")
            try:
                sb.save_screenshot(f"login_turnstile_fail_{page_try}.png")
            except Exception:
                pass
            continue
        if not turnstile_token(sb):
            last_reason = "登录页 Turnstile token 为空，未提交表单"
            print(f"❌ {last_reason}")
            continue

        print("🖱️ 提交登录按钮")
        if not _submit_login_form(sb):
            last_reason = "未找到登录提交按钮"
            print(f"❌ {last_reason}")
            _login_diag(sb, f"login_submit_btn_missing_{page_try}.png")
            continue

        # 轮询等待结果：跳转离开 /login、跳 2FA，或页面弹出错误提示
        url_after, alert_text = "", ""
        end = time.time() + 30
        while time.time() < end:
            try:
                url_after = sb.get_current_url() or ""
            except Exception:
                url_after = ""
            if "/2fa" in url_after:
                break
            alert_text = _read_alert(sb)
            if alert_text:
                break
            if url_after and "/login" not in url_after:
                break
            time.sleep(0.8)
        if alert_text:
            print(f"📩 页面提示: {alert_text}")
        if "/2fa" in url_after:
            last_reason = "账号开启了两步验证(2FA)，密码登录后需要验证码，脚本无法自动完成"
            print(f"⚠️ 登录后跳转到了两步验证页: {url_after}")
            _login_diag(sb, f"login_2fa_{page_try}.png")
            break
        if alert_text:
            last_reason = f"提交后网站提示：{alert_text}"
            _login_diag(sb, f"login_submit_fail_{page_try}.png")
            if _is_credential_error(alert_text):
                print("⚠️ 疑似账号/密码错误，停止重试以免触发风控")
                break
            print("⚠️ 提交后页面给出错误提示，重载页面再试一轮...")
            continue
        if "/login" in url_after or not url_after:
            # URL 带 error= 参数时表示服务端拒绝了登录 (如凭证错误), 直接标记
            if "error=" in url_after:
                last_reason = f"登录被服务端拒绝（URL 参数含 error）: {url_after}"
                _login_diag(sb, f"login_submit_fail_{page_try}.png")
                print("⚠️ 登录被服务端拒绝（URL 含 error 参数），停止重试以免触发风控")
                break
            last_reason = f"提交后仍停留在登录页（URL: {url_after or '未知'}）"
            _login_diag(sb, f"login_submit_fail_{page_try}.png")
            print("⚠️ 提交后仍停留在登录页，重载页面再试一轮...")
            continue

        # 已离开 /login：打开账单页确认登录态
        try:
            sb.open(f"{BASE_URL}/dash/billings")
            sb.wait_for_ready_state_complete()
            apply_timezone(sb)
        except Exception as e:
            print(f"⚠️ 打开账单页异常: {str(e)[:120]}")
        cur = ""
        try:
            cur = sb.get_current_url() or ""
        except Exception:
            pass
        if "/dash/billings" in cur and "/login" not in cur:
            print("✅ Password 登录成功, 当前已到达账单页")
            return True
        last_reason = f"登录后未到达账单页（URL: {cur}）"
        print(f"❌ {last_reason}")
        if "error=" in cur or "/login" in cur:
            _login_diag(sb, f"login_submit_fail_{page_try}.png")
            continue
        break

    print(f"❌ 登录失败原因: {last_reason or '未知'}")
    try:
        sb.save_screenshot("login_failed.png")
        print("📸 已保存失败截图: login_failed.png")
    except Exception:
        pass
    return False


# ====================== 账单页：找外部续期按钮 ======================
# 原实现只用 3 个固定选择器（Renew free plan / btn-primary btn-sm），站点文案一改就可能选错或选不到。
# 这里直接扫描页面上所有可见按钮按文案判断：含倒计时 → 冷却中；含 Renew/续期 且可用 → 可续期。

_COOLDOWN_TEXT_RE = re.compile(
    r"(?:Renewal\s+cooldown|Renew\s+in|Renewal\s+opens?\s+in|Next\s+renewal\s+in)\s*[:：]?\s*(\d{1,2}:\d{2}:\d{2})", re.I)

_BUTTONS_JS = """
var vis = function(el) { var r = el.getBoundingClientRect(); var s = getComputedStyle(el);
  return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
var btns = Array.prototype.slice.call(document.querySelectorAll('button, [role="button"], a.btn, input[type="submit"]')).filter(vis);
var out = [];
for (var i = 0; i < btns.length; i++) {
  var b = btns[i];
  out.push({
    i: i,
    text: String(b.innerText || b.value || '').replace(/\\s+/g, ' ').trim().slice(0, 80),
    disabled: !!(b.disabled || b.getAttribute('aria-disabled') === 'true' || b.classList.contains('disabled')),
    inModal: !!b.closest('[role="dialog"], .modal, [class*="modal"], [class*="Modal"], [class*="dialog"], [class*="Dialog"]')
  });
}
return out;
"""

_CLICK_BTN_JS = """
var vis = function(el) { var r = el.getBoundingClientRect(); var s = getComputedStyle(el);
  return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
var btns = Array.prototype.slice.call(document.querySelectorAll('button, [role="button"], a.btn, input[type="submit"]')).filter(vis);
var b = btns[__IDX__];
if (!b) return false;
b.scrollIntoView({block: 'center'});
b.click();
return true;
"""


def find_renew_outer_button(sb):
    """扫描账单页可见按钮，返回 (index_or_None, countdown_or_None, text)。
    - 文案含倒计时（Renewal cooldown / Renew in HH:MM:SS）或禁用态只显示 HH:MM:SS → 冷却中；
    - 文案含 renew/续期、可用、不在弹窗内、不是 upgrade → 可续期按钮。"""
    btns = _js_val(sb, _BUTTONS_JS, [])
    if not isinstance(btns, list):
        return None, None, ""
    countdown, picked = None, None
    for b in btns:
        if not isinstance(b, dict):
            continue
        text = str(b.get("text") or "").strip()
        low = text.lower()
        if b.get("inModal"):
            continue
        m = _COOLDOWN_TEXT_RE.search(text)
        if m:
            print(f"⏳ 续期冷却中, 未到续期时间: '{text}'")
            return None, m.group(1), text
        if b.get("disabled") and len(text) <= 24:
            m2 = re.search(r"(\d{1,2}:\d{2}:\d{2})", text)
            if m2:
                print(f"⏳ 续期冷却中(纯倒计时按钮): '{text}'")
                return None, m2.group(1), text
        if ("renew" in low or "续期" in text) and "upgrade" not in low and not b.get("disabled"):
            if picked is None:
                picked = b
    if picked is not None:
        print(f"✅ 续期按钮可用: '{picked.get('text')}'")
        return int(picked.get("i", -1)), None, str(picked.get("text") or "")
    return None, countdown, ""


def click_outer_button(sb, index=None, selector=None) -> bool:
    """点击外部续期按钮：优先按扫描到的索引用 JS 点，失败再退回固定选择器。"""
    if index is not None:
        try:
            if _js_val(sb, _CLICK_BTN_JS.replace("__IDX__", str(int(index))), False):
                return True
        except Exception as e:
            print(f"⚠️ JS 点击续期按钮失败: {str(e)[:100]}")
    if selector:
        try:
            sb.click(selector)
            return True
        except Exception as e:
            print(f"⚠️ 选择器点击续期按钮失败: {str(e)[:100]}")
    return False


# ====================== 续期弹窗流程 ======================
# 弹窗里的 Turnstile 经常一次过不了 (Cloudflare 对短时间内连续两次挑战判定偏严, 组件停在
# error/卡死状态后继续点同一个框不会重新开始)。所以弹窗流程做成「整轮重试」:
# 失败 -> 刷新账单页 -> 重新找续期按钮 -> 重开弹窗 -> 面对一个全新的 Turnstile 挑战。
RENEW_FALLBACK_SELECTORS = (
    'type:button("Renew free plan")',
    'button:contains("Renew free plan")',
    '[class*="btn btn-primary btn-sm"]',
)
MODAL_MAX_ATTEMPTS = 3          # 续期弹窗整轮最多尝试次数
MODAL_TURNSTILE_TIMEOUT = 130   # 每轮弹窗 Turnstile 最长等待秒数


def _locate_renew_button(sb):
    """在账单页找可用的外部续期按钮。返回 (index, selector, countdown_text)。
    - 先 JS 扫描全部可见按钮 (不依赖固定文案/class)；
    - 扫不到再用固定选择器兜底；
    - 命中倒计时则 countdown_text 非空, index/selector 都为 None。"""
    index, countdown, _text = None, None, ""
    try:
        index, countdown, _text = find_renew_outer_button(sb)
    except Exception as e:
        print(f"⚠️ 扫描续期按钮异常: {str(e)[:100]}")
    selector = None
    if index is None and not countdown:
        for sel in RENEW_FALLBACK_SELECTORS:
            try:
                if sb.is_element_visible(sel):
                    button_text = sb.get_text(sel)
                    # "Renew in HH:MM:SS" / "Renewal cooldown HH:MM:SS" 都表示冷却中, 时间为距可续期的剩余时长
                    match = re.search(r"(?:Renew in|Renewal cooldown)\s+(\d{1,2}:\d{2}:\d{2})", button_text, re.I)
                    if match:
                        countdown = match.group(1)
                        print(f"⏳ 续期冷却中, 未到续期时间: '{button_text}'")
                        break
                    elif "Renew" in button_text:
                        selector = sel
                        print(f"✅ 续期按钮可用: '{button_text}'")
                        break
            except Exception:
                pass
    return index, selector, countdown


def _open_renew_dialog(sb, renew_index, renew_selector, shot_name="modal_open.png") -> bool:
    """点击外部续期按钮，处理中间可能出现的广告 / "Continue with the free plan" 提示，
    直到续期弹窗 (含 Turnstile) 出现。返回弹窗是否已打开。"""
    print("🔄 点击外部续期按钮，等待验证窗口...")
    try:
        sb.sleep(2)
        if not click_outer_button(sb, renew_index, renew_selector):
            raise RuntimeError("续期按钮点击未生效")
        sb.sleep(6)
    except Exception as e:
        print(f"❌ 点击外部按钮失败: {e}")
        return False

    # 点击后偶尔盖着 Google 广告弹窗: 检测到就点它的 Close 关闭, 没有就跳过
    ensure_no_ad(sb, renew_selector, renew_index)

    # 有时会先弹出 "Ads keep the free plan free" 提示框, 需先点
    # "Continue with the free plan" 才能进入续期弹窗 (有时不弹, 直接进弹窗)
    continue_selectors = [
        'button:contains("Continue with the free plan")',
        'div[role="dialog"] button.btn-ghost:contains("Continue with the free plan")',
        'xpath://button[contains(normalize-space(.), "Continue with the free plan")]',
    ]
    for _ in range(15):
        clicked = False
        for sel in continue_selectors:
            try:
                if sb.is_element_visible(sel):
                    sb.click(sel)
                    clicked = True
                    print("🖱️ 已点击 'Continue with the free plan' 按钮, 等待续期弹窗...")
                    sb.sleep(6)
                    break
            except Exception:
                pass
        if clicked:
            break
        if js(sb, TURNSTILE_EXISTS_JS, False):
            break
        sb.sleep(1)

    # 点 "Continue with the free plan" 后也可能再弹广告, 处理 Turnstile 前再确认一次
    ensure_no_ad(sb)

    # 留档: 续期弹窗刚打开时的样子 (排查用)
    sb.sleep(2)
    _shot(sb, shot_name, "(续期弹窗)")
    return True


def main() -> int:
    global _BROWSER_TZ
    print("#" * 25)
    print("   Bot-hosting 自动续期")
    print(f"   version: {SCRIPT_VERSION}")
    print("#" * 25)

    IS_PROXY = os.environ.get("IS_PROXY", "false").lower() == "true"
    PROXY_SERVER = os.environ.get("PROXY_SERVER", "").strip() or "socks5://127.0.0.1:1080"
    HEADLESS = os.environ.get("HEADLESS", "false").lower() == "true" 

    sb_kwargs = {"uc": True, "headless": HEADLESS, "locale_code": "en-US"}
    chrome_args = []

    if IS_PROXY:
        print(f"🔗 挂载代理: {PROXY_SERVER}")
        sb_kwargs["proxy"] = PROXY_SERVER
        # 代理场景下禁止 WebRTC 走直连 UDP, 避免真实 IP 泄露与出口 IP 不一致
        chrome_args.append("--force-webrtc-ip-handling-policy=disable_non_proxied_udp")
    else:
        print("🍭 未使用代理，直连访问")

    if os.name != "nt":
        # Linux/Xvfb 无 GPU: 默认 WebGL 为 none, 是 Turnstile 判定机器人的强信号。
        # 用 SwiftShader 软件渲染提供 WebGL (Chrome 132+ 还需 --enable-unsafe-swiftshader)。
        sb_kwargs["swiftshader"] = True
        chrome_args.append("--enable-unsafe-swiftshader")

    if chrome_args:
        sb_kwargs["chromium_arg"] = chrome_args

    with SB(**sb_kwargs) as sb:
        try:
            ip = get_current_ip(PROXY_SERVER if IS_PROXY else "")
            print(f"📍 当前出口IP: {ip}")
            if ip:
                tz = detect_timezone(ip, PROXY_SERVER if IS_PROXY else "")
                if tz:
                    _BROWSER_TZ = tz
                    print(f"🕒 浏览器时区对齐出口 IP: {tz}")
                else:
                    print("🕒 未识别到出口时区，浏览器时区回退 Asia/Tokyo")
        except Exception as e:
            print(f"⚠️ 获取出口 IP 失败: {e}")

        login_ok = False

        # 账号密码登录（密码不过期，唯一登录方式；整段兜异常，失败只标记 login_ok=False 走统一失败通知）
        if EMAIL and PASSWORD:
            print("🚀 启动浏览器...")
            try:
                login_ok = do_password_login(sb)
            except Exception as e:
                print(f"❌ Password 登录过程异常: {type(e).__name__}: {str(e)[:150]}")

        if not login_ok:
            # 统一成 sendPhoto 图文通知 (截图 + 文字): 失败时用现场截图 login_failed.png
            _shot(sb, "login_failed.png", "(登录失败现场)")
            _notify_with_photo(
                format_notification("❌ 登录失败", error="Password 登录失败"),
                "login_failed.png",
            )
            return 2  # 退出码 2 = 登录失败

        # 提取当前到期日期
        sb.sleep(3)
        try:
            page_source = sb.get_page_text() + "\n" + sb.get_page_source()
        except Exception:
            page_source = sb.get_page_source()
        current_expiry = get_expiry_from_dom(sb) or extract_expiry_date(page_source)
        if current_expiry:
            print(f"📅 当前到期日期: {current_expiry}")
        else:
            print("⚠️ 未能提取当前到期日期")

        # 寻找外部续期按钮：先 JS 扫描全部可见按钮（不依赖固定文案/class），扫不到再用原固定选择器兜底
        outer_renew_index, outer_renew_selector, countdown_text = _locate_renew_button(sb)

        # 点击外部续期按钮等待弹窗；Turnstile 失败则刷新账单页重开弹窗再试（全新的挑战）
        if outer_renew_selector or outer_renew_index is not None:
            turnstile_passed = False
            fail_reason = "续期弹窗 Turnstile 验证未通过"
            for modal_try in range(1, MODAL_MAX_ATTEMPTS + 1):
                if modal_try > 1:
                    print(f"🔁 续期弹窗第 {modal_try}/{MODAL_MAX_ATTEMPTS} 次尝试："
                          f"刷新账单页，重新打开弹窗获取全新的 Turnstile 挑战...")
                    try:
                        sb.open(f"{BASE_URL}/dash/billings")
                        sb.wait_for_ready_state_complete()
                        apply_timezone(sb)
                        sb.sleep(3)
                    except Exception as e:
                        print(f"⚠️ 刷新账单页异常: {str(e)[:100]}")
                        fail_reason = "刷新账单页失败，无法重试"
                        break
                    cur_url = ""
                    try:
                        cur_url = sb.get_current_url() or ""
                    except Exception:
                        pass
                    if "/login" in cur_url:
                        print(f"❌ 刷新后跳回登录页，登录态已失效: {cur_url}")
                        fail_reason = "刷新后登录态失效"
                        break
                    outer_renew_index, outer_renew_selector, countdown_text = _locate_renew_button(sb)
                    if outer_renew_index is None and not outer_renew_selector:
                        # 刷新后按钮消失/进入冷却: 可能上一轮其实已续期成功, 交给后面的结果校验判断
                        print("ℹ️ 刷新后未找到可用的续期按钮（可能已续期成功或进入冷却），停止重试")
                        break
                    _shot(sb, f"retry_{modal_try}_billings.png", "(重试前账单页)")

                shot_prefix = "modal" if modal_try == 1 else f"modal_try{modal_try}"
                if not _open_renew_dialog(sb, outer_renew_index, outer_renew_selector,
                                          shot_name=f"{shot_prefix}_open.png"):
                    fail_reason = "续期弹窗未能打开"
                    if modal_try < MODAL_MAX_ATTEMPTS:
                        continue
                    break

                # 处理弹窗中的 Turnstile —— 与登录界面同一套 solve_turnstile 逻辑
                # 弹窗内排除 tier 0 (uc_gui_click_captcha 会重开 URL, 直接冲掉弹窗),
                # 点击后先等 25s 看 token, 没拿到就 turnstile.reset() 重置组件再重试
                if not wait_turnstile_present(sb, timeout=30):
                    print("ℹ️ 弹窗内未检测到 Turnstile (30s), 可能无需验证")
                    turnstile_passed = True
                    break

                if handle_turnstile(
                        sb, timeout=MODAL_TURNSTILE_TIMEOUT, tag="续期弹窗 Turnstile",
                        tier_order=(2, 1, 3), post_click_wait=25.0,
                        shot_prefix=shot_prefix, reset_on_fail=True):
                    turnstile_passed = True
                    break

                # 本轮失败: 留档诊断, 下一轮刷新页面重开弹窗
                print(f"❌ 第 {modal_try}/{MODAL_MAX_ATTEMPTS} 次续期弹窗 Turnstile 验证未通过, 现场诊断:")
                try:
                    diag_turnstile_dom(sb)
                except Exception:
                    pass
                _shot(sb, f"{shot_prefix}_failed.png", "(续期弹窗 Turnstile 失败)")

            if not turnstile_passed:
                _shot(sb, "turnstile_failed.png", "(续期弹窗 Turnstile 失败)")
                print(f"❌ {fail_reason}，脚本退出")
                fail_msg = format_notification("❌ 续期失败", error=fail_reason)
                if not send_telegram_photo("turnstile_failed.png", fail_msg):
                    send_telegram_message(fail_msg)
                return 3  # 退出码 3 = 续期失败

            # 点击弹窗内的续期确认按钮
            print("⏳ 等待续期按钮可用并点击...")
            time.sleep(5)

            modal_button_clicked = False
            modal_click_selectors = (
                'div[role="dialog"] button.btn-primary',
                'div[role="dialog"] button[type="submit"]',
                'div[role="dialog"] button:contains("Continue")',
                'div[role="dialog"] button:contains("Renew")',
                'div[role="dialog"] button:contains("Confirm")',
                'div[role="dialog"] button:contains("Confirm renewal")',
                'div[role="dialog"] .btn-primary',
            )
            for sel in modal_click_selectors:
                try:
                    sb.click(sel, timeout=4)
                    modal_button_clicked = True
                    print(f"✅ 已点击续期按钮: {sel}")
                    break
                except Exception:
                    continue
            if not modal_button_clicked:
                # 选择器都没命中时, 用 JS 扫描弹窗内的按钮兜底
                js_click = """
var dlg = document.querySelector('div[role="dialog"], .modal, [class*="modal"], [class*="Modal"]');
if (!dlg) return false;
var btns = dlg.querySelectorAll('button, [role="button"], input[type="submit"]');
for (var i = 0; i < btns.length; i++) {
  var t = String(btns[i].innerText || btns[i].value || '').toLowerCase();
  if (t.indexOf('continue') >= 0 || t.indexOf('renew') >= 0 || t.indexOf('confirm') >= 0) {
    if (!btns[i].disabled) { btns[i].click(); return true; }
  }
}
return false;
"""
                if _js_val(sb, js_click, False):
                    modal_button_clicked = True
                    print("✅ 已点击续期按钮 (JS 扫描兜底)")
                else:
                    print("⚠️ 未能点击续期弹窗内的按钮")

            sb.sleep(5)
            sb.refresh()
            print("⏳ 等待新的过期时间...")
            sb.wait_for_ready_state_complete()
            sb.sleep(3)

            # refresh 后检测是否被踢回登录页 (登录态失效)
            try:
                after_refresh_url = sb.get_current_url() or ""
            except Exception:
                after_refresh_url = ""
            if "/login" in after_refresh_url:
                print(f"❌ 续期后页面跳回登录页: {after_refresh_url}")
                _shot(sb, "renew_session_lost.png", "(续期后被踢回登录页)")
                _notify_with_photo(
                    format_notification("❌ 续期后登录态失效", error="刷新后被重定向到登录页"),
                    "renew_session_lost.png",
                )
                return 2

            _shot(sb, "renew_result.png", "(续期后账单页)")

            # 提取新的到期日期和倒计时
            try:
                new_page_text = sb.get_page_text() + "\n" + sb.get_page_source()
            except Exception:
                new_page_text = sb.get_page_source()
            new_expiry = get_expiry_from_dom(sb) or extract_expiry_date(new_page_text)
            new_match = re.search(r"(?:Renewal cooldown|Renew in)\s+(\d{1,2}:\d{2}:\d{2})", new_page_text)
            if new_match:
                new_countdown = new_match.group(1)
                print(f"✅ 续期成功！新的倒计时: {new_countdown}")
                if new_expiry:
                    print(f"📅 新的到期日期: {new_expiry}")
                _notify_with_photo(
                    format_notification(
                        "✅ 续期成功",
                        extra=f"⏱️ 可续期时间: {format_countdown(new_countdown)}后",
                        expiry_date=new_expiry or "（未获取到）"
                    ),
                    "renew_result.png",
                )
            else:
                if new_expiry and new_expiry != current_expiry:
                    print(f"✅ 续期成功，到期日期已更新为: {new_expiry}")
                    _notify_with_photo(
                        format_notification(
                            "✅ 续期成功",
                            extra="到期日期已更新",
                            expiry_date=new_expiry
                        ),
                        "renew_result.png",
                    )
                else:
                    print("⚠️ 续期结果未知，到期日期未变化，请手动检查")
                    _notify_with_photo(
                        format_notification(
                            "⚠️ 续期可能未成功",
                            extra="请登录后台检查",
                            expiry_date=current_expiry or "（未获取到）"
                        ),
                        "renew_result.png",
                    )
                    return 3  # 退出码 3 = 续期未生效

        else:
            # 冷却中 / 状态未知: 截图当前账单页, 统一 sendPhoto 图文通知
            _shot(sb, "billings_status.png", "(账单页当前状态)")
            if countdown_text:
                friendly = format_countdown(countdown_text)
                print(f"⏳ 未到续期时间，倒计时: {countdown_text} ({friendly})")
                _notify_with_photo(
                    format_notification(
                        "⏳ 未到续期时间",
                        extra=f"⏱️ 可续期时间: {friendly}后",
                        expiry_date=current_expiry or "（未获取到）"
                    ),
                    "billings_status.png",
                )
            else:
                print("ℹ️ 未找到续期按钮或倒计时，状态未知")
                _notify_with_photo(
                    format_notification(
                        "ℹ️ 无需续期",
                        extra="当前状态未知，请手动检查",
                        expiry_date=current_expiry or "（未获取到）"
                    ),
                    "billings_status.png",
                )
                return 4  # 退出码 4 = 状态未知

        print("🏁 脚本执行完毕")
        return 0

if __name__ == "__main__":
    sys.exit(main() or 0)
