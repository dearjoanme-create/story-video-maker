"""本機審核網頁：關卡一（樣張）、模型比較、關卡二（圖片總覽與勾選重生）。

只在這台電腦開一個 127.0.0.1 的暫時網頁，按下網頁上的按鈕後自動關閉。
"""
import html
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from common import fmt_time

CANCEL = threading.Event()   # 圖形介面按「取消」時設定，結束等待中的審核網頁
OPEN_PAGE = None            # 圖形介面會換成「在程式視窗裡開啟」；None = 用預設瀏覽器

CSS = """
:root{--bg:#faf7f0;--card:#fff;--ink:#3b352c;--muted:#8a8172;--gold:#b8923a;--gold2:#e9d9a8;
--line:#ece4d2;--red:#c0573e;--green:#4f8a5b;--lav:#8c7fb8}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font-family:"Microsoft JhengHei","PingFang TC","Noto Sans TC",sans-serif;line-height:1.6}
header{position:sticky;top:0;z-index:5;background:rgba(250,247,240,.96);border-bottom:1px solid var(--line);
padding:14px 24px;display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}
h1{font-size:20px;margin:0;font-weight:600}h1 small{color:var(--muted);font-weight:400;font-size:14px;margin-left:8px}
main{padding:20px 24px 80px;max-width:1500px;margin:auto}
.stats{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:18px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;min-width:150px}
.stat b{display:block;font-size:18px}.stat span{color:var(--muted);font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;position:relative}
.card.sel{outline:3px solid var(--red)}
.card img{width:100%;aspect-ratio:16/9;object-fit:cover;display:block;cursor:zoom-in;background:#efe8d8}
.noimg{aspect-ratio:16/9;display:flex;align-items:center;justify-content:center;background:#f1ebdd;color:var(--muted);font-size:14px;padding:12px;text-align:center}
.body{padding:10px 12px 12px}.id{font-weight:700;color:var(--gold)}.time{color:var(--muted);font-size:12px;margin-left:6px}
.nar{font-size:13px;margin:6px 0;max-height:4.8em;overflow:auto}.prompt{font-size:12px;color:var(--muted);white-space:pre-wrap;max-height:5em;overflow:auto}
.act{font-size:12px;color:var(--lav);margin-top:2px}
.badge{display:inline-block;font-size:12px;border-radius:20px;padding:1px 9px;margin-left:6px;background:#eee}
.b-done{background:#e5f0e7;color:var(--green)}.b-redo,.b-fail{background:#f6e2dc;color:var(--red)}.b-wait{background:#efeaf7;color:var(--lav)}
label.pick{position:absolute;top:8px;left:8px;background:rgba(255,255,255,.92);border-radius:8px;padding:3px 8px;font-size:13px;cursor:pointer}
.btn{border:0;border-radius:9px;padding:10px 18px;font-size:15px;cursor:pointer;font-family:inherit}
.btn.main{background:var(--gold);color:#fff}.btn.alt{background:#fff;border:1px solid var(--line);color:var(--ink)}
.btn.warn{background:var(--red);color:#fff}.btn:disabled{opacity:.4;cursor:default}
.note{color:var(--muted);font-size:13px}.err{color:var(--red);font-size:12px}
#lb{position:fixed;inset:0;background:rgba(20,18,14,.88);display:none;align-items:center;justify-content:center;z-index:10;cursor:zoom-out}
#lb img{max-width:96vw;max-height:94vh}
.done{max-width:520px;margin:120px auto;text-align:center;font-size:18px}
.filters button{margin-right:6px}
@media (max-width:600px){main{padding:14px}header{padding:12px 14px}}
"""

JS_COMMON = """
function zoom(src){const lb=document.getElementById('lb');lb.querySelector('img').src=src;lb.style.display='flex'}
function send(payload){fetch('/submit',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify(payload)}).then(()=>{document.body.innerHTML='<div class="done">✔ 已送出，請回到黑色視窗繼續。<br><span class="note">這個網頁可以關閉了。</span></div>'})}
"""


def _img_url(rel):
    return "/file?p=" + html.escape(rel or "")


def _badge(status):
    cls = {"已完成": "b-done", "需重生": "b-redo", "失敗": "b-fail", "生成中": "b-wait"}.get(status, "")
    return f'<span class="badge {cls}">{html.escape(status or "待生成")}</span>'


def _page(title, subtitle, header_buttons, body, script=""):
    return f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>{CSS}</style></head><body>
<header><h1>{html.escape(title)}<small>{html.escape(subtitle)}</small></h1><div>{header_buttons}</div></header>
<main>{body}</main><div id="lb" onclick="this.style.display='none'"><img alt=""></div>
<script>{JS_COMMON}{script}</script></body></html>"""


def _money(usd, rate=None):
    from common import fmt_money
    return fmt_money(usd)


# ---------- 網頁伺服器 ----------

def serve(project, page_html, handlers=None):
    """開啟網頁並等待使用者按下按鈕，回傳網頁送出的資料（dict）；按 Ctrl+C 取消則回傳 None。
    handlers = {"/路徑": 函式(dict) -> dict}：網頁上的其他按鈕（例如套用文字），不會結束網頁。"""
    handlers = handlers or {}
    root = project.dir.resolve()
    result = {}
    done = threading.Event()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/":
                data = page_html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(data)
                return
            if u.path == "/file":
                rel = unquote(parse_qs(u.query).get("p", [""])[0])
                p = (root / rel).resolve()
                if root in p.parents and p.is_file():
                    ext = p.suffix.lower()
                    ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                             ".webp": "image/webp"}.get(ext, "application/octet-stream")
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(p.read_bytes())
                    return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path in handlers:
                n = int(self.headers.get("Content-Length", 0))
                try:
                    out = handlers[self.path](json.loads(self.rfile.read(n).decode("utf-8")))
                except Exception as e:
                    out = {"error": str(e)[:300]}
                data = json.dumps(out, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path != "/submit":
                self.send_response(404)
                self.end_headers()
                return
            n = int(self.headers.get("Content-Length", 0))
            try:
                result.update(json.loads(self.rfile.read(n).decode("utf-8")))
            except Exception:
                pass
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
            done.set()

    from common import LocalHTTPServer
    srv = LocalHTTPServer(("127.0.0.1", 0), H)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    CANCEL.clear()
    if OPEN_PAGE:
        print("\n已開啟審核視窗。請在視窗裡操作，按下視窗裡的按鈕後會自動繼續。")
        OPEN_PAGE(url)
    else:
        print(f"\n已在瀏覽器打開審核網頁：{url}")
        print("請在網頁上操作，按下網頁上的按鈕後會自動回到這裡。（要取消請在這裡按 Ctrl+C）")
        webbrowser.open(url)
    try:
        while not done.wait(0.5):
            if CANCEL.is_set():
                srv.shutdown()
                return None
    except KeyboardInterrupt:
        print("\n已取消網頁審核。")
        srv.shutdown()
        return None
    srv.shutdown()
    return result


# ---------- 關卡一：樣張 ----------

def gate1_page(project, data, picks, cfg, summary, sample_cost_usd, labels=None, has_acts=False):
    labels = labels or {}
    rate = summary["rate"]
    by_id = {s["scene_id"]: s for s in data["scenes"]}
    cards = []
    for p in picks:
        s = by_id[p["scene_id"]]
        img = (f'<img src="{_img_url(s.get("image_path"))}" onclick="zoom(this.src)" alt="">'
               if s.get("image_status") == "已完成" else
               f'<div class="noimg">生成失敗：{html.escape(s.get("image_error", ""))}</div>')
        cards.append(f"""<div class="card">{img}<div class="body">
<span class="id">{s['scene_id']}</span><span class="time">{fmt_time(s['start_time'])[:8]}–{fmt_time(s['end_time'])[:8]}</span>{_badge(s.get('image_status'))}
<div class="act">{html.escape(labels.get(s['scene_id'], ''))}</div>
<div class="nar">{html.escape(s.get('narration', ''))}</div><div class="prompt">{html.escape(s.get('image_prompt', ''))}</div></div></div>""")
    total = None
    if summary["remaining_usd"] is not None and summary["redo_usd"] is not None:
        total = sample_cost_usd + summary["remaining_usd"] + summary["redo_usd"]
    mode_txt = "批次" if summary["mode"] == "batch" else "即時"
    stats = f"""<div class="stats">
<div class="stat"><span>模型／解析度</span><b>{html.escape(cfg['model'])}</b><span>{cfg['resolution']}・16:9</span></div>
<div class="stat"><span>樣張費用（估算）</span><b>{_money(sample_cost_usd, rate)}</b></div>
<div class="stat"><span>其餘 {summary['remaining_count']} 張（{mode_txt}）</span><b>{_money(summary['remaining_usd'], rate)}</b></div>
<div class="stat"><span>預計重生（約 40%）</span><b>{_money(summary['redo_usd'], rate)}</b></div>
<div class="stat"><span>這支影片預估總成本</span><b>{_money(total, rate)}</b><span>預算 {_money(__import__('common').money_cfg()['budget_usd'])}</span></div>
</div><p class="note">費用依 Google 官方參考價估算，實際以 Google 帳單為準。點圖片可放大。</p>"""
    if has_acts:
        stats += ('<p class="note">每一幕各挑了樣張。按「確認」後，這些樣張會成為同一幕其他場景的參考圖，'
                  '讓同一幕的環境、配色、角色保持一致。不滿意的話，先修改 story.txt 或 scenes.txt 再重新生成樣張。</p>')
    btns = ('<button class="btn alt" onclick="send({approve:false})">先不要，我要修改</button> '
            '<button class="btn main" onclick="send({approve:true})">✔ 確認樣張，可以批次生成</button>')
    return serve(project, _page("關卡一：樣張確認", project.name, btns,
                                stats + f'<div class="grid">{"".join(cards)}</div>'))


# ---------- 模型比較 ----------

def compare_page(project, results, models, cfg):
    from imagegen import model_entry, price_usd
    rate = cfg["usd_to_twd"]
    cols = []
    for m in models:
        entry = model_entry(m)
        pb = price_usd(m, "batch", "1K")
        items = [r for r in results if r["model"] == m]
        imgs = "".join(
            (f'<img src="{_img_url(r["file"])}" onclick="zoom(this.src)" alt="" style="margin-bottom:8px">'
             if r.get("file") else f'<div class="noimg">失敗：{html.escape(r.get("error", ""))}</div>')
            for r in items)
        cols.append(f"""<div class="card"><div class="body"><b>{html.escape(entry.get('label', m))}</b>
<div class="note">{html.escape(m)}・批次每張約 {"未知" if pb is None else __import__('common').fmt_money(pb, digits=2)}</div></div>{imgs}
<div class="body"><button class="btn main" onclick="send({{model:'{html.escape(m)}'}})">改用這個模型</button></div></div>""")
    btns = f'<button class="btn alt" onclick="send({{}})">都不改（維持 {html.escape(cfg["model"])}）</button>'
    return serve(project, _page("模型比較", "同樣的場景、不同模型", btns,
                                f'<div class="grid">{"".join(cols)}</div>'))


# ---------- 關卡二：圖片總覽 ----------

def overview_page(project, data, cfg, summary, spent_usd, outdated_ids, labels=None):
    labels = labels or {}
    rate = summary["rate"]
    scenes = data["scenes"]
    cnt = {}
    for s in scenes:
        cnt[s.get("image_status", "待生成")] = cnt.get(s.get("image_status", "待生成"), 0) + 1
    cards = []
    for s in scenes:
        st = s.get("image_status", "待生成")
        has = st in ("已完成", "需重生") and s.get("image_path") and (project.dir / s["image_path"]).exists()
        img = (f'<img loading="lazy" src="{_img_url(s["image_path"])}" onclick="zoom(this.src)" alt="">' if has
               else f'<div class="noimg">{html.escape(st)}<br>{html.escape(s.get("image_error", ""))}</div>')
        old = '<span class="badge b-wait">設定已更新</span>' if s["scene_id"] in outdated_ids else ""
        checked = "checked" if st in ("需重生", "失敗") else ""
        cards.append(f"""<div class="card" data-st="{html.escape(st)}" id="c_{s['scene_id']}">
<label class="pick"><input type="checkbox" value="{s['scene_id']}" {checked} onchange="upd()"> 重生</label>{img}
<div class="body"><span class="id">{s['scene_id']}</span><span class="time">{fmt_time(s['start_time'])[:8]}–{fmt_time(s['end_time'])[:8]}・{html.escape(s.get('motion_mode', ''))}</span>{_badge(st)}{old}
<div class="act">{html.escape(labels.get(s['scene_id'], ''))}</div>
<div class="nar">{html.escape(s.get('narration', ''))}</div><div class="prompt">{html.escape(s.get('image_prompt', ''))}</div></div></div>""")
    each = summary["each_usd"]
    from imagegen import price_usd
    std = price_usd(cfg["model"], "standard", cfg["resolution"])
    stat_items = "".join(f'<div class="stat"><span>{html.escape(k)}</span><b>{v}</b></div>' for k, v in cnt.items())
    stats = f"""<div class="stats">{stat_items}
<div class="stat"><span>已花費（估算）</span><b>{_money(spent_usd, rate)}</b><span>預算 {_money(__import__('common').money_cfg()['budget_usd'])}</span></div>
<div class="stat"><span>勾選重生預估</span><b id="est">NT$0</b><span>即時生成</span></div></div>
<div class="filters note">顯示：<button class="btn alt" onclick="flt('')">全部</button><button class="btn alt" onclick="flt('已完成')">已完成</button><button class="btn alt" onclick="flt('x')">失敗／待處理</button></div>
<p class="note">勾選不滿意的圖片後按「重生勾選的圖片」。只有勾選的會重生，其他圖片保留。要改畫面內容，請先在 scenes.txt 修改該場景的描述。</p>"""
    btns = ('<button class="btn alt" onclick="send({})">關閉</button> '
            '<button class="btn warn" id="redo" onclick="redo()" disabled>重生勾選的圖片</button> '
            '<button class="btn main" onclick="send({approve:true})">✔ 全部滿意</button>')
    script = f"""const STD={json.dumps(std)},RATE={rate};
function sel(){{return [...document.querySelectorAll('input[type=checkbox]:checked')].map(x=>x.value)}}
function upd(){{const s=sel();document.getElementById('redo').disabled=!s.length;
document.getElementById('redo').textContent='重生勾選的圖片（'+s.length+'）';
document.getElementById('est').textContent=STD==null?'未知':'NT$'+Math.round(s.length*STD*RATE);
document.querySelectorAll('.card').forEach(c=>c.classList.toggle('sel',c.querySelector('input')&&c.querySelector('input').checked))}}
function redo(){{send({{redo:sel()}})}}
function flt(k){{document.querySelectorAll('.card').forEach(c=>{{const st=c.dataset.st;
c.style.display=(!k||(k==='x'?st!=='已完成':st===k))?'':'none'}})}}
upd();"""
    return serve(project, _page("關卡二：圖片總覽", f"{project.name}・{len(scenes)} 個場景", btns,
                                stats + f'<div class="grid">{"".join(cards)}</div>', script))
