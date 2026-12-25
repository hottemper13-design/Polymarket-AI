# =============================================================================
#  phone_server.py  -  read-only phone dashboard for 15M Poly AI
# -----------------------------------------------------------------------------
#  Serves a mobile page + JSON state from the PC. Every request must carry the
#  secret link key (?k=...). No controls, no API keys, nothing writable.
#  Reach it from anywhere with Tailscale (private network between your devices).
# =============================================================================
import json
import socket
import socketserver
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def local_addresses():
    """(tailscale_ips, lan_ips) for this PC."""
    ips = set()
    try:
        if sys.platform == "darwin":        # looking up its own name can hang a Mac for a minute
            from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
            for a in QNetworkInterface.allAddresses():
                if a.protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol and \
                        a.toString().startswith("100."):     # Tailscale; the Wi-Fi one is found below
                    ips.add(a.toString())
        for info in [] if sys.platform == "darwin" else socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:                                    # primary LAN address
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    ts, lan = [], []
    for ip in sorted(ips):
        a, b = (int(x) for x in ip.split(".")[:2])
        if a == 100 and 64 <= b <= 127:
            ts.append(ip)
        elif not ip.startswith("127."):
            lan.append(ip)
    return ts, lan


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        """Skip HTTPServer's reverse name lookup (unused here; it can hang a Mac at startup)."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class PhoneServer:
    def __init__(self, port: int, token: str, state_fn):
        self.port, self.token, self.state_fn = port, token, state_fn
        self.httpd = None
        self.error = ""

    def start(self):
        srv = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):          # windowed exe has no stderr
                pass

            def _send(self, code, body, ctype):
                data = body.encode("utf-8") if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                u = urlparse(self.path)
                if u.path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/favicon.ico"):
                    self._send(200, ICON_PNG, "image/png")     # Home Screen icon (no key needed)
                    return
                key = (parse_qs(u.query).get("k") or [""])[0]
                if key != srv.token:
                    self._send(403, LOCKED_HTML, "text/html; charset=utf-8")
                    return
                if u.path in ("/", "/index.html"):
                    self._send(200, PAGE_HTML, "text/html; charset=utf-8")
                elif u.path == "/api/state":
                    try:
                        body = json.dumps(srv.state_fn(), default=str)
                    except Exception as e:  # noqa: BLE001
                        body = json.dumps({"error": f"{type(e).__name__}: {e}"})
                    self._send(200, body, "application/json")
                else:
                    self._send(404, "not found", "text/plain")

        try:
            self.httpd = Server(("0.0.0.0", self.port), H)
            self.httpd.daemon_threads = True
            threading.Thread(target=self.httpd.serve_forever, name="phone-server", daemon=True).start()
            self.error = ""
            return True
        except OSError as e:
            self.error = str(e)
            return False

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:  # noqa: BLE001
                pass
            self.httpd = None


import base64 as _b64

ICON_PNG = _b64.b64decode("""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""")

LOCKED_HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<body style="background:#0e1116;color:#e6edf3;font:16px Segoe UI,system-ui,sans-serif;padding:30px">
<h2 style="color:#a371f7">15M Poly AI</h2><p>This link is missing its key. Open the full link from
the app (Settings &rarr; Phone) or tap <b>Send link to my phone</b> there.</p></body>"""

PAGE_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Poly AI">
<meta name="theme-color" content="#0e1116">
<meta name="format-detection" content="telephone=no">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Poly AI</title>
<style>
:root{--bg:#0b0e13;--panel:#151b23;--panel2:#1b222c;--line:#252d38;--text:#e8edf4;--dim:#8a96a8;--cap:#7d8a9c;
--up:#2fbf71;--down:#f0565b;--warn:#e3b341;--live:#58a6ff;--accent:#a371f7;--tint:transparent}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--bg);color:var(--text);font:16px/1.35 -apple-system,"SF Pro Text",system-ui,sans-serif;
-webkit-text-size-adjust:100%;overscroll-behavior-y:none}
body{background:radial-gradient(120% 50% at 50% -10%,#1a2230 0%,var(--bg) 60%) fixed}
.num{font-variant-numeric:tabular-nums}
header{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:8px;
padding:calc(env(safe-area-inset-top) + 8px) 18px 10px;background:rgba(11,14,19,.72);
-webkit-backdrop-filter:saturate(160%) blur(18px);backdrop-filter:saturate(160%) blur(18px);border-bottom:1px solid rgba(255,255,255,.05)}
header h1{font:700 18px/1 -apple-system,"SF Pro Display",system-ui;margin:0;letter-spacing:.2px}
header h1 b{color:var(--accent)}
.badge{font-size:11px;font-weight:700;padding:3px 9px;border-radius:999px;border:1px solid #1f4a7a;color:var(--live);letter-spacing:.3px}
.badge.live{background:#8b1d22;border-color:#c53030;color:#fff}
.conn{margin-left:auto;display:flex;align-items:center;gap:6px;font-size:12px;color:var(--dim)}
.conn i{width:8px;height:8px;border-radius:50%;background:var(--down);box-shadow:0 0 0 3px rgba(240,86,91,.18)}
.conn i.ok{background:var(--up);box-shadow:0 0 0 3px rgba(47,191,113,.18)}
main{padding:14px max(16px,env(safe-area-inset-right)) calc(env(safe-area-inset-bottom) + 96px) max(16px,env(safe-area-inset-left));max-width:760px;margin:0 auto}
.page{display:none;gap:14px;flex-direction:column}.page.on{display:flex}
.card{background:linear-gradient(180deg,#18202a,#141a22);border:1px solid var(--line);border-radius:20px;padding:16px;
box-shadow:0 10px 28px rgba(0,0,0,.35)}
.card h2{margin:0 0 10px;font-size:11px;font-weight:700;letter-spacing:1.4px;color:var(--cap);text-transform:uppercase;
display:flex;align-items:center;gap:8px}
.card h2 span{margin-left:auto;font-weight:600;letter-spacing:0;text-transform:none;color:var(--dim)}
.hero{background:linear-gradient(135deg,var(--tint) 0%,#18202a 55%,#141a22 100%);transition:background .6s,border-color .6s}
.herotop{display:flex;gap:16px;align-items:center}
.ringwrap{position:relative;width:118px;height:118px;flex:none}
.ringwrap svg{transform:rotate(-90deg)}
.ringtxt{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center}
.ringtxt b{font:700 28px/1 -apple-system,"SF Pro Display",system-ui;letter-spacing:-.5px}
.ringtxt small{font-size:9px;font-weight:700;letter-spacing:1.2px;color:var(--dim);margin-top:3px}
.win{font-size:11.5px;color:var(--dim);text-align:center;margin-top:4px}
.verdict{font:800 25px/1.08 -apple-system,"SF Pro Display",system-ui;letter-spacing:.2px}
.sub{color:var(--dim);font-size:13.5px;margin-top:6px}
.adv{font-weight:700;font-size:13.5px;margin-top:6px}
.bar{height:10px;border-radius:6px;background:linear-gradient(90deg,var(--down),#3a3f47 50%,var(--up));position:relative;margin:16px 2px 6px}
.bar i{position:absolute;top:-5px;width:5px;height:20px;background:#fff;border-radius:3px;transform:translateX(-2.5px);
box-shadow:0 0 8px rgba(255,255,255,.6);transition:left .5s}
.barlbl{display:flex;justify-content:space-between;color:var(--dim);font-size:12px}
.tiles{display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-top:12px}
.tile{background:var(--panel2);border:1px solid #222a35;border-radius:13px;padding:9px 11px;min-width:0}
.tile span{display:block;font-size:9.5px;font-weight:700;letter-spacing:.8px;color:var(--cap);text-transform:uppercase}
.tile b{font-size:18px;display:block;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tiles.three{grid-template-columns:repeat(3,1fr)}
.gates{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;margin-top:12px}
.gate{font-size:10.5px;font-weight:700;text-align:center;padding:6px 2px;border-radius:11px;border:1px solid #252d38;background:#1a212b;color:#6b7686;white-space:nowrap;overflow:hidden}
.sides{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.side{background:var(--panel2);border:1px solid var(--line);border-radius:15px;padding:11px 12px}
.side.UP{border-top:3px solid var(--up)}.side.DOWN{border-top:3px solid var(--down)}
.side .h{display:flex;justify-content:space-between;align-items:baseline;font-weight:700}
.side .h span{color:var(--dim);font-weight:500;font-size:13px}
.edge{font:700 24px/1.15 -apple-system,"SF Pro Display",system-ui;margin:4px 0 3px}
.pos{color:var(--up)}.neg{color:var(--down)}
.small{color:var(--dim);font-size:12.5px}
.persist{height:5px;border-radius:3px;background:#2d3540;margin-top:8px;overflow:hidden}.persist i{display:block;height:100%;background:var(--live);width:0}
canvas{width:100%;display:block}#c15{height:190px}#sp15,#sp5{height:58px}
.rows .r{display:flex;align-items:center;gap:10px;padding:10px 0;border-bottom:1px solid #20262f;font-size:14.5px}
.rows .r:last-child{border-bottom:none}
.rows .t{color:var(--dim);width:66px;flex:none;font-size:13px}
.pill{font-size:11px;font-weight:800;padding:3px 10px;border-radius:999px;border:1px solid;letter-spacing:.3px;white-space:nowrap}
.pill.UP{color:var(--up);border-color:rgba(47,191,113,.7);background:rgba(47,191,113,.14)}
.pill.DOWN{color:var(--down);border-color:rgba(240,86,91,.7);background:rgba(240,86,91,.14)}
.pill.WIN{color:#0b0e13;background:var(--up);border-color:var(--up)}
.pill.LOSS{color:#0b0e13;background:var(--down);border-color:var(--down)}
.pill.OPEN{color:var(--live);border-color:rgba(88,166,255,.7);background:rgba(88,166,255,.12)}
.rows .end{margin-left:auto;text-align:right}
.chips{display:flex;flex-wrap:wrap;gap:7px}
.chip{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:6px 10px;font-size:12.5px}
.chip i{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px;background:var(--down)}.chip i.ok{background:var(--up)}
details summary{list-style:none;cursor:pointer}details summary::-webkit-details-marker{display:none}
.log{font:11.5px/1.5 ui-monospace,Menlo,monospace;background:#0b0e12;border:1px solid #1c232c;border-radius:12px;padding:10px;max-height:300px;overflow:auto;margin-top:10px}
.log div{white-space:pre-wrap;word-break:break-word}.log .t{color:#566170}
.empty{color:var(--dim);font-size:13.5px;padding:6px 0}
.flash{animation:fl 1.1s 3}@keyframes fl{50%{box-shadow:0 0 0 2px var(--flash,#58a6ff),0 10px 28px rgba(0,0,0,.35)}}
nav{position:fixed;left:12px;right:12px;bottom:calc(env(safe-area-inset-bottom) + 8px);z-index:6;display:grid;grid-template-columns:1fr 1fr;gap:6px;
padding:6px;border-radius:22px;background:rgba(21,27,35,.78);-webkit-backdrop-filter:saturate(160%) blur(20px);backdrop-filter:saturate(160%) blur(20px);
border:1px solid rgba(255,255,255,.07);box-shadow:0 12px 30px rgba(0,0,0,.45)}
nav button{all:unset;display:flex;flex-direction:column;align-items:center;gap:2px;padding:9px 6px;border-radius:16px;color:var(--cap);text-align:center}
nav button.on{background:#1f2834;color:var(--text);box-shadow:inset 0 0 0 1px #2c3644}
nav b{font-size:13px;letter-spacing:.6px;display:flex;align-items:center;gap:6px}
nav b i{width:7px;height:7px;border-radius:50%;background:var(--accent)}
nav small{font-size:11.5px;font-weight:600;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
footer{text-align:center;color:#566170;font-size:11.5px;margin-top:4px}
</style></head><body>
<header><h1><b>15M + 5M</b> Poly AI</h1><span class="badge" id="mode">CALL ONLY</span>
<div class="conn"><i id="dot"></i><span id="upd">connecting</span></div></header>
<main>
<!-- ============ 15-MINUTE ============ -->
<section class="page on" id="p15">
 <div class="card hero" id="h15">
  <div class="herotop">
   <div><div class="ringwrap" id="r15"></div><div class="win" id="w15"></div></div>
   <div style="min-width:0;flex:1"><div class="verdict" id="v15" style="color:var(--dim)">CONNECTING</div>
   <div class="sub" id="s15"></div><div class="adv" id="a15"></div></div>
  </div>
  <div class="bar"><i id="pin15" style="left:50%"></i></div>
  <div class="barlbl"><span>DOWN</span><span id="pu15" class="num">P(Up) --</span><span>UP</span></div>
  <div class="tiles num">
   <div class="tile"><span>BTC</span><b id="spot15">--</b></div><div class="tile"><span>Price to beat</span><b id="ptb15">--</b></div>
   <div class="tile"><span>Distance</span><b id="dist15">--</b></div><div class="tile"><span>Volatility · Z</span><b id="sig15">--</b></div>
  </div>
  <div class="gates" id="g15"></div>
 </div>
 <div class="card"><h2>Book &amp; edge <span id="bk15"></span></h2><div class="sides num"><div class="side UP" id="u15"></div><div class="side DOWN" id="d15"></div></div></div>
 <div class="card"><h2>BTC vs price to beat</h2><canvas id="c15" height="170"></canvas></div>
 <div class="card"><h2>Paper trading <span id="pc15"></span></h2>
  <div class="tiles three num"><div class="tile"><span>Balance</span><b id="pb15">--</b></div><div class="tile"><span>Profit</span><b id="pp15">--</b></div><div class="tile"><span>Return</span><b id="pr15">--</b></div>
  <div class="tile"><span>W / L</span><b id="pw15">--</b></div><div class="tile"><span>Drawdown</span><b id="pd15">--</b></div><div class="tile"><span>Trades</span><b id="pn15">--</b></div></div>
  <canvas id="sp15" height="58" style="margin-top:10px"></canvas><div class="small" id="po15" style="margin-top:8px"></div></div>
 <div class="card"><h2>Calls <span id="td15"></span></h2><div class="rows num" id="cl15"></div></div>
 <div class="card"><h2>Price feeds</h2><div class="chips num" id="f15"></div>
  <div class="tiles three num" id="dr15" style="margin-top:10px"></div></div>
 <div class="card"><details><summary><h2 style="margin:0">Activity <span>tap to show</span></h2></summary><div class="log" id="l15"></div></details></div>
</section>
<!-- ============ 5-MINUTE ============ -->
<section class="page" id="p5">
 <div class="card hero" id="h5">
  <div class="herotop">
   <div><div class="ringwrap" id="r5"></div><div class="win" id="w5"></div></div>
   <div style="min-width:0;flex:1"><div class="verdict" id="v5" style="color:var(--dim)">--</div>
   <div class="sub" id="s5"></div><div class="adv" id="a5" style="color:var(--live)"></div></div>
  </div>
  <div class="bar"><i id="pin5" style="left:50%"></i></div>
  <div class="barlbl"><span>DOWN</span><span id="pu5" class="num">P(Up) --</span><span>UP</span></div>
  <div class="tiles num">
   <div class="tile"><span>BTC</span><b id="spot5">--</b></div><div class="tile"><span>Price to beat</span><b id="ptb5">--</b></div>
   <div class="tile"><span>Distance</span><b id="dist5">--</b></div><div class="tile"><span>ATR · crosses</span><b id="atr5">--</b></div>
  </div>
 </div>
 <div class="card"><h2>Book &amp; edge (5-min)</h2><div class="sides num"><div class="side UP" id="u5"></div><div class="side DOWN" id="d5"></div></div>
  <div class="small" id="rules5" style="margin-top:10px"></div></div>
 <div class="card"><h2>5M paper trading <span id="pc5"></span></h2>
  <div class="tiles three num"><div class="tile"><span>Balance</span><b id="pb5">--</b></div><div class="tile"><span>Profit</span><b id="pp5">--</b></div><div class="tile"><span>Return</span><b id="pr5">--</b></div>
  <div class="tile"><span>W / L</span><b id="pw5">--</b></div><div class="tile"><span>Drawdown</span><b id="pd5">--</b></div><div class="tile"><span>Trades</span><b id="pn5">--</b></div></div>
  <canvas id="sp5" height="58" style="margin-top:10px"></canvas><div class="small" id="po5" style="margin-top:8px"></div></div>
 <div class="card"><h2>5M session</h2><div class="tiles three num" style="margin-top:0">
  <div class="tile"><span>Day P&amp;L</span><b id="sd5">--</b></div><div class="tile"><span>W / L</span><b id="sw5">--</b></div><div class="tile"><span>Win rate</span><b id="sr5">--</b></div></div></div>
 <div class="card"><h2>5M calls</h2><div class="rows num" id="cl5"></div></div>
 <div class="card"><h2>5M price feeds</h2><div class="chips num" id="f5"></div></div>
 <div class="card"><details><summary><h2 style="margin:0">5M activity <span>tap to show</span></h2></summary><div class="log" id="l5"></div></details></div>
</section>
<footer id="foot"></footer>
</main>
<nav><button id="t15" class="on" onclick="tab(0)"><b><i id="ti15"></i>15-MINUTE</b><small id="tv15">--</small></button>
<button id="t5" onclick="tab(1)"><b><i id="ti5"></i>5-MINUTE</b><small id="tv5">--</small></button></nav>
<script>
const K=new URLSearchParams(location.search).get('k')||'';
const $=id=>document.getElementById(id);
const C={UP:'#2fbf71',DOWN:'#f0565b',WARN:'#e3b341',LIVE:'#58a6ff',DIM:'#8a96a8',ACCENT:'#a371f7',TEXT:'#e8edf4'};
const f2=v=>v==null?'--':Number(v).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
const money=v=>v==null?'--':((v>=0?'+$':'-$')+Math.abs(v).toFixed(2));
const esc=t=>String(t??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const rgba=(h,a)=>{const n=parseInt(h.slice(1),16);return `rgba(${n>>16},${n>>8&255},${n&255},${a})`};
let S=null,offset=0,lastOk=0,cur=0,seen={};
try{cur=+(localStorage.getItem('tab')||0)}catch(e){}
{const q=new URLSearchParams(location.search);if(q.has('tab')){cur=q.get('tab')==='5'?1:0;q.delete('tab');try{history.replaceState(null,'','/?'+q)}catch(e){}}}
function tab(k){cur=k;try{localStorage.setItem('tab',k)}catch(e){};$('p15').classList.toggle('on',k===0);$('p5').classList.toggle('on',k===1);
 $('t15').classList.toggle('on',k===0);$('t5').classList.toggle('on',k===1);window.scrollTo({top:0});if(S)render()}
function ring(el,left,total,color){
 const R=50,L=2*Math.PI*R,frac=left==null?0:Math.max(0,Math.min(1,left/total));
 el.innerHTML=`<svg width="118" height="118" viewBox="0 0 118 118"><circle cx="59" cy="59" r="${R}" fill="none" stroke="#232b36" stroke-width="9"/>
 <circle cx="59" cy="59" r="${R}" fill="none" stroke="${rgba(color,.28)}" stroke-width="15" stroke-linecap="round" stroke-dasharray="${frac*L} ${L}"/>
 <circle cx="59" cy="59" r="${R}" fill="none" stroke="${color}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${frac*L} ${L}"/></svg>
 <div class="ringtxt"><b class="num">${left==null?'--:--':Math.floor(left/60)+':'+String(Math.floor(left%60)).padStart(2,'0')}</b><small>LEFT</small></div>`}
function tint(el,color){el.style.setProperty('--tint',color?rgba(color,.22):'transparent');el.style.borderColor=color?rgba(color,.55):''}
function flash(el,key,val,color){if(val&&seen[key]!==undefined&&seen[key]!==val){el.style.setProperty('--flash',color);el.classList.remove('flash');void el.offsetWidth;el.classList.add('flash')}seen[key]=val}
function side(el,name,ask,bid,p,edge,fee,persist,need){
 if(edge==null&&ask!=null&&p!=null){fee=0.11*ask*(1-ask);edge=p-ask-fee}
 el.innerHTML=`<div class="h">${name}<span>ask ${ask==null?'--':ask.toFixed(2)}</span></div>
 <div class="edge ${edge==null?'':(edge>0?'pos':'neg')}">${edge==null?'--':(edge>=0?'+':'')+(edge*100).toFixed(1)+'pp'}</div>
 <div class="small">model ${p==null?'--':Math.round(p*100)+'%'} · bid ${bid==null?'--':bid.toFixed(2)}${fee!=null?' · fee '+fee.toFixed(3):''}</div>`+
 (persist!=null?`<div class="persist"><i style="width:${Math.min(100,persist/(need||4)*100)}%"></i></div>`:'')}
function spark(cv,eq){const d=window.devicePixelRatio||1,w=cv.clientWidth,h=cv.clientHeight||58;cv.width=w*d;cv.height=h*d;const g=cv.getContext('2d');g.scale(d,d);
 if(!eq||eq.length<2){g.fillStyle=C.DIM;g.font='12px -apple-system';g.textAlign='center';g.fillText('balance chart appears after the first settled call',w/2,h/2+4);return}
 let lo=Math.min(...eq),hi=Math.max(...eq);if(hi-lo<1e-9){hi+=1;lo-=1}const X=i=>2+i/(eq.length-1)*(w-4),Y=v=>h-4-(v-lo)/(hi-lo)*(h-8);
 const col=eq[eq.length-1]>=eq[0]?C.UP:C.DOWN;g.setLineDash([4,4]);g.strokeStyle='#2d3540';g.beginPath();g.moveTo(0,Y(eq[0]));g.lineTo(w,Y(eq[0]));g.stroke();g.setLineDash([]);
 const gr=g.createLinearGradient(0,0,0,h);gr.addColorStop(0,rgba(col,.32));gr.addColorStop(1,rgba(col,0));
 g.beginPath();eq.forEach((v,i)=>i?g.lineTo(X(i),Y(v)):g.moveTo(X(i),Y(v)));g.lineTo(X(eq.length-1),h);g.lineTo(X(0),h);g.closePath();g.fillStyle=gr;g.fill();
 g.beginPath();eq.forEach((v,i)=>i?g.lineTo(X(i),Y(v)):g.moveTo(X(i),Y(v)));g.strokeStyle=col;g.lineWidth=2;g.stroke()}
function paper(sfx,P,stake){
 P=P||{};$('pb'+sfx).textContent=P.balance==null?'--':'$'+P.balance.toFixed(2);
 const pn=$('pp'+sfx);pn.textContent=money(P.pnl);pn.style.color=(P.pnl||0)>=0?C.UP:C.DOWN;
 const pr=$('pr'+sfx);pr.textContent=P.roi==null?'--':((P.roi>=0?'+':'')+(P.roi*100).toFixed(1)+'%');pr.style.color=(P.roi||0)>=0?C.UP:C.DOWN;
 $('pw'+sfx).textContent=P.n==null?'--':`${P.wins}/${P.losses}`;$('pn'+sfx).textContent=P.n??'--';
 const dd=$('pd'+sfx);dd.textContent=P.max_dd?'-$'+P.max_dd.toFixed(2):'$0.00';dd.style.color=P.max_dd?C.DOWN:'';
 $('pc'+sfx).textContent=`$${(P.stake||0).toFixed(0)} per trade`;spark($('sp'+sfx),P.equity);
 const o=P.open;$('po'+sfx).innerHTML=o?`Open <span class="pill ${o.dir}">${o.dir}</span> ${o.qty.toFixed(2)} @ ${o.ask.toFixed(2)} · now ${o.mark.toFixed(2)} · <b style="color:${o.unreal>=0?C.UP:C.DOWN}">${money(o.unreal)}</b> · if win ${money(o.if_win)}`:''}
function rows(el,list,cols){el.innerHTML=list.length?list.map(cols).join(''):'<div class="empty">No calls yet</div>'}
function log(el,evs){const open=el.parentElement.open;if(!open)return;el.innerHTML=(evs||[]).slice().reverse().map(e=>`<div><span class="t">${esc(e.t)}</span> <span style="color:${C[e.c]||C.TEXT}">${esc(e.x)}</span></div>`).join('')}
function chart(cv,s){const d=window.devicePixelRatio||1,w=cv.clientWidth,h=cv.clientHeight||170;cv.width=w*d;cv.height=h*d;const g=cv.getContext('2d');g.scale(d,d);
 const sr=s.series||[];if(sr.length<2){g.fillStyle=C.DIM;g.font='13px -apple-system';g.textAlign='center';g.fillText('Waiting for price feeds…',w/2,h/2);return}
 const t0=s.w_start-60,t1=s.w_end,ys=sr.map(p=>p[1]).concat(s.strike?[s.strike]:[]);let lo=Math.min(...ys),hi=Math.max(...ys);const pad=Math.max((hi-lo)*.12,15);lo-=pad;hi+=pad;
 const pr=46,X=t=>(t-t0)/(t1-t0)*(w-pr-4)+2,Y=v=>h-16-(v-lo)/(hi-lo)*(h-24);
 g.fillStyle='rgba(88,166,255,.09)';g.fillRect(X(s.w_end-s.eval_max),0,X(s.w_end-s.eval_min)-X(s.w_end-s.eval_max),h-14);
 g.fillStyle='rgba(227,179,65,.11)';g.fillRect(X(s.w_end-60),0,X(s.w_end)-X(s.w_end-60),h-14);
 g.font='10px -apple-system';g.fillStyle=C.DIM;g.textAlign='left';
 for(let i=0;i<4;i++){const v=lo+(hi-lo)*i/3,y=Y(v);g.strokeStyle='#1f2630';g.beginPath();g.moveTo(0,y);g.lineTo(w-pr,y);g.stroke();g.fillText(Math.round(v).toLocaleString(),w-pr+4,y+3)}
 [['open',s.w_start],['calls',s.w_end-s.eval_max],['settle',s.w_end-60]].forEach(([n,t])=>g.fillText(n,X(t)+2,h-3));
 const last=sr[sr.length-1][1],col=(!s.strike||last>=s.strike)?C.UP:C.DOWN;
 const gr=g.createLinearGradient(0,0,0,h);gr.addColorStop(0,rgba(col,.30));gr.addColorStop(1,rgba(col,0));
 g.beginPath();sr.forEach((p,i)=>i?g.lineTo(X(p[0]),Y(p[1])):g.moveTo(X(p[0]),Y(p[1])));g.lineTo(X(sr[sr.length-1][0]),h-14);g.lineTo(X(sr[0][0]),h-14);g.closePath();g.fillStyle=gr;g.fill();
 if(s.strike){g.strokeStyle=C.ACCENT;g.setLineDash([5,4]);g.beginPath();g.moveTo(0,Y(s.strike));g.lineTo(w-pr,Y(s.strike));g.stroke();g.setLineDash([]);
  const tag='to beat '+f2(s.strike),tw=g.measureText(tag).width+12;g.fillStyle='rgba(163,113,247,.25)';g.beginPath();g.roundRect(w-pr-tw-4,Y(s.strike)-18,tw,15,7);g.fill();g.fillStyle='#d2b8ff';g.fillText(tag,w-pr-tw+2,Y(s.strike)-7)}
 g.beginPath();sr.forEach((p,i)=>i?g.lineTo(X(p[0]),Y(p[1])):g.moveTo(X(p[0]),Y(p[1])));g.strokeStyle=col;g.lineWidth=2.2;g.stroke();
 const lx=X(sr[sr.length-1][0]),ly=Y(last);g.fillStyle=rgba(col,.3);g.beginPath();g.arc(lx,ly,8,0,7);g.fill();g.fillStyle=col;g.beginPath();g.arc(lx,ly,4,0,7);g.fill()}
const gateS={pass:[C.UP,'✓'],fail:[C.DOWN,'✕'],warn:[C.WARN,'!'],wait:['#3a4452','•']};
function render(){
 if(!S||S.error)return;
 $('mode').textContent=S.live?'LIVE':'CALL ONLY';$('mode').className='badge'+(S.live?' live':'');
 const v=S.verdict||{},vc=C[v.color]||C.DIM;
 // tabs
 $('tv15').textContent=v.head||'--';$('tv15').style.color=vc;$('ti15').style.background=vc;
 const m=S.m5;$('t5').style.display=m?'':'none';
 if(m){const v5=m.verdict||'--',c5=v5.startsWith('CALLED')?(v5.includes('UP')?C.UP:C.DOWN):(v5.startsWith('WATCH')?C.LIVE:(v5==='OFFLINE'?C.WARN:C.DIM));
  $('tv5').textContent=v5;$('tv5').style.color=c5;$('ti5').style.background=c5;flash($('t5'),'v5',v5.startsWith('CALLED')?v5:'',c5)}
 flash($('t15'),'v15',/STRONG|HIGH/.test(v.head||'')?v.head:'',vc);
 if(cur===0)render15(v,vc);else if(m)render5(m);
 $('foot').textContent=`v${S.version} · updated ${new Date().toLocaleTimeString([], {hour:'numeric',minute:'2-digit',second:'2-digit'})}`;
}
function render15(v,vc){
 $('v15').textContent=v.head||'';$('v15').style.color=vc;$('s15').textContent=v.sub||'';
 $('a15').textContent=S.advisor||'';$('a15').style.color=(S.advisor||'').startsWith('EXIT')?C.DOWN:C.UP;
 tint($('h15'),(S.call||S.headsup)?vc:null);flash($('h15'),'h15',S.call?v.head:'',vc);
 const pu=S.p_up;$('pin15').style.left=(pu==null?50:pu*100)+'%';$('pu15').textContent='P(Up) '+(pu==null?'--':Math.round(pu*100)+'%');
 $('spot15').textContent=f2(S.spot);$('ptb15').textContent=f2(S.strike)+(S.strike&&S.strike_type!=='OFFICIAL'?' est':'');
 const d=(S.spot&&S.strike)?S.spot-S.strike:null,de=$('dist15');de.textContent=d==null?'--':(d>=0?'+':'')+f2(d);de.style.color=d==null?'':(d>=0?C.UP:C.DOWN);
 $('sig15').textContent=S.sigma==null?'--':`$${Math.round(S.sigma)} · ${S.z==null?'--':(S.z>=0?'+':'')+S.z.toFixed(2)}`;
 $('g15').innerHTML=['Timing','Vol','Distance','Signals','Edge'].map((n,i)=>{const st=(S.gates||[])[i]||'wait',[c,ic]=gateS[st]||gateS.wait,on=st!=='wait';
  return `<div class="gate" style="${on?`color:${c};background:${rgba(c,.13)};border-color:${rgba(c,.45)}`:''}">${ic} ${n}</div>`}).join('');
 const b=S.book||{};side($('u15'),'UP',b.ask??null,b.bid??null,pu);side($('d15'),'DOWN',b.bid==null?null:+(1-b.bid).toFixed(2),b.ask==null?null:+(1-b.ask).toFixed(2),pu==null?null:1-pu);
 $('bk15').innerHTML=(S.book_live?'<b style="color:var(--up)">●</b> live':'<b style="color:var(--warn)">●</b> polled')+(b.spread!=null?' · spread '+b.spread.toFixed(2):'');
 chart($('c15'),S);paper('15',S.paper);
 const T=S.today||{};$('td15').innerHTML=`${T.wins||0}–${T.losses||0}${T.win_rate!=null?' · '+Math.round(T.win_rate*100)+'%':''}`;
 rows($('cl15'),S.calls||[],c=>`<div class="r"><span class="t">${esc(c.time)}</span><span class="pill ${c.dir}">${c.dir}</span><span>@ ${c.ask}</span>
  <span class="end"><span class="pill ${c.result==='WIN'?'WIN':(c.result==='LOSS'?'LOSS':'OPEN')}">${esc((c.result||'').toUpperCase())}</span></span></div>`);
 $('f15').innerHTML=(S.feeds||[]).map(f=>`<span class="chip"><i class="${f.healthy?'ok':''}"></i>${esc(f.name)} ${f2(f.price)}</span>`).join('');
 const D=S.drivers||{},dv=(x,dg)=>x==null?'--':(x>=0?'+':'')+x.toFixed(dg),dc=x=>x==null?'':(x>=0?C.UP:C.DOWN);
 $('dr15').innerHTML=[['Momentum 60s',dv(D.mom,0),dc(D.mom)],['EMA 9/21',dv(D.ema,1),dc(D.ema)],['PM imbalance',dv(D.imb,2),dc(D.imb)]]
  .map(([n,x,c])=>`<div class="tile"><span>${n}</span><b style="color:${c}">${x}</b></div>`).join('');
 log($('l15'),S.events);
}
function render5(m){
 const v=m.verdict||'--',vc=v.startsWith('CALLED')?(v.includes('UP')?C.UP:C.DOWN):(v.startsWith('WATCH')?C.LIVE:(v==='OFFLINE'||v==='NO TRADE'?C.WARN:C.DIM));
 $('v5').textContent=v;$('v5').style.color=vc;$('s5').textContent=m.ok?(m.reason||''):'5M engine not running — it restarts automatically';
 $('a5').textContent=m.plan||'';tint($('h5'),(v.startsWith('CALLED')||v.startsWith('WATCH'))?vc:null);flash($('h5'),'h5',v.startsWith('CALLED')?v:'',vc);
 $('w5').textContent=m.window_short||'';
 const pu=m.p_up;$('pin5').style.left=(pu==null?50:pu*100)+'%';$('pu5').textContent='P(Up) '+(pu==null?'--':Math.round(pu*100)+'%');
 $('spot5').textContent=f2(m.spot);$('ptb5').textContent=f2(m.ptb)+(m.ptb&&!m.ptb_official?' est':'');
 const d=(m.spot&&m.ptb)?m.spot-m.ptb:null,de=$('dist5');de.textContent=d==null?'--':(d>=0?'+':'')+f2(d);de.style.color=d==null?'':(d>=0?C.UP:C.DOWN);
 $('atr5').textContent=m.atr==null?'--':`$${Math.round(m.atr)} · ${m.crosses??0}`;
 const R=m.rules||{},U=m.up||{},Dn=m.down||{};
 side($('u5'),'UP',U.ask,U.bid,U.p,U.edge,U.fee,U.persist??0,R.PERSIST_SECONDS);side($('d5'),'DOWN',Dn.ask,Dn.bid,Dn.p,Dn.edge,Dn.fee,Dn.persist??0,R.PERSIST_SECONDS);
 $('rules5').textContent=R.MIN_EDGE!=null?`Calls need edge ≥ ${Math.round(R.MIN_EDGE*100)}pp held ${R.PERSIST_SECONDS}s, price $${(+R.PRICE_MIN).toFixed(2)}–$${(+R.PRICE_MAX).toFixed(2)}, ${R.TAU_MAX}s–${R.TAU_MIN}s left`:'';
 paper('5',m.paper);
 const sd=$('sd5');sd.textContent=money(m.day_pnl||0);sd.style.color=(m.day_pnl||0)>=0?C.UP:C.DOWN;
 $('sw5').textContent=m.wins==null?'--':`${m.wins}/${m.losses}`;$('sr5').textContent=(m.wins+m.losses)?Math.round(m.wins/(m.wins+m.losses)*1000)/10+'%':'--';
 rows($('cl5'),m.calls||[],c=>{const r=c.result||'',k=r==='WIN'?'WIN':(r==='LOSS'?'LOSS':'OPEN');
  return `<div class="r"><span class="t">${esc(c.time)}</span><span class="pill ${c.dir}">${c.dir}</span><span>@ ${c.ask==null?'--':(+c.ask).toFixed(2)}</span>
  <span class="end"><span class="pill ${k}">${esc(r.toUpperCase())}${typeof c.pnl==='number'?' '+money(c.pnl):''}</span></span></div>`});
 $('f5').innerHTML=(m.feeds||[]).map(f=>`<span class="chip"><i class="${f.healthy?'ok':''}"></i>${esc(f.name)} ${f2(f.price)}</span>`).join('');
 log($('l5'),m.events);
}
function tick(){
 if(!S)return;const now=Date.now()/1000+offset;
 $('dot').className=Date.now()-lastOk<5000?'ok':'';$('upd').textContent=Date.now()-lastOk<5000?'live':'reconnecting…';
 if(cur===0&&S.w_end){const left=Math.max(0,S.w_end-now),col=(left<=S.eval_max&&left>=S.eval_min)?C.LIVE:(left<=60?C.WARN:C.ACCENT);
  ring($('r15'),left,900,col);$('w15').textContent=(S.window_short||'')+((left<=S.eval_max&&left>=S.eval_min)?' · calls open':'')}
 if(cur===1&&S.m5){const m=S.m5,R=m.rules||{},left=m.end?Math.max(0,m.end-now):null;
  const col=left==null?C.DIM:((left<=(R.TAU_MAX||150)&&left>=(R.TAU_MIN||20))?C.LIVE:(left<=60?C.WARN:C.ACCENT));ring($('r5'),left,300,col)}
}
async function poll(){
 try{const r=await fetch('/api/state?k='+encodeURIComponent(K),{cache:'no-store'});
  if(r.status===403){$('v15').textContent='LINK KEY WRONG';return}
  S=await r.json();offset=S.now-Date.now()/1000;lastOk=Date.now();render();tick()}catch(e){}
}
document.querySelectorAll('details').forEach(d=>d.addEventListener('toggle',()=>S&&render()));
tab(cur);poll();setInterval(poll,1000);setInterval(tick,250);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll()});
</script></body></html>
"""
