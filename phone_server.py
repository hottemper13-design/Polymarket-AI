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

import look_font
import look_wood


def local_addresses():
    """(tailscale_ips, lan_ips) for this PC."""
    ips, main = set(), ""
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
        main = s.getsockname()[0]
        ips.add(main)
        s.close()
    except OSError:
        pass
    ts, lan = [], []
    for ip in sorted(ips, key=lambda x: (x != main, x)):   # the address really in use before virtual adapters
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
<body style="background:#0f0b08;color:#f5eee1;font:16px Segoe UI,system-ui,sans-serif;padding:30px">
<h2>Ironwood</h2><p>This link is missing its key. Open the full link from
the app (Settings &rarr; Phone) or tap <b>Send link to my phone</b> there.</p></body>"""

PAGE_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Ironwood">
<meta name="theme-color" content="#0f0b08">
<meta name="format-detection" content="telephone=no">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Ironwood</title>
<style>
@font-face{font-family:PolyHead;src:url(data:font/woff2;base64,__HEAD_FONT__) format("woff2");font-weight:100 900}
:root{--wood:url(data:image/jpeg;base64,__WOOD__);--bg:#0f0b08;--panel:#1a1714;--panel2:#2c2722;--line:#443b31;--text:#f5eee1;--dim:#b3a897;
--up:#45b85f;--down:#e8434a;--warn:#ffc233;--live:#8ab4cf;--iron:#f07c1e;--h:PolyHead,"Avenir Next Condensed","Arial Narrow",sans-serif}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html{background:var(--bg)}body{margin:0;min-height:100vh;background:linear-gradient(rgba(12,8,5,.3),rgba(12,8,5,.3)),var(--wood) 0 0/840px 392px;color:var(--text);font:16px/1.35 -apple-system,system-ui,sans-serif;-webkit-text-size-adjust:100%}
.num{font-variant-numeric:tabular-nums}
header{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:12px;background:var(--wood) 0 -100px/840px 392px;border-bottom:2px solid #94774a;box-shadow:0 5px 12px rgba(0,0,0,.6);
padding:calc(env(safe-area-inset-top) + 8px) 16px 8px;font:17px/1.2 var(--h);text-transform:uppercase;color:#dccfb8}
header b{color:var(--text);font-size:27px;font-weight:400}header .live{color:#fff;background:#a3232a;padding:3px 9px}
header span:last-child{margin-left:auto}
main{max-width:760px;margin:0 auto;padding:18px max(14px,env(safe-area-inset-right)) calc(env(safe-area-inset-bottom) + 100px) max(14px,env(safe-area-inset-left))}
.page{display:none;flex-direction:column;gap:18px}.page.on{display:flex}
.card{background:linear-gradient(90deg,#94774a,#94774a) top/100% 2px no-repeat,linear-gradient(#27221d,var(--panel) 120px);padding:16px;
clip-path:polygon(14px 0,100% 0,100% calc(100% - 14px),calc(100% - 14px) 100%,0 100%,0 14px)}
.card h2{margin:0 0 10px;font:22px/1.1 var(--h);text-transform:uppercase;color:var(--text);display:flex;justify-content:space-between}
.card h2 span:nth-child(2){color:var(--dim);font-size:18px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.verdict{font:42px/1 var(--h);text-transform:uppercase;color:var(--dim)}
.clock{font:62px/.86 var(--h);color:var(--text);text-align:right}
.win{font-size:13px;color:var(--dim);text-align:right;white-space:nowrap;margin-top:6px}
.sub{color:var(--dim);font-size:15px;margin-top:8px;min-height:20px}.extra{font-size:15px;font-weight:700;margin-top:4px}
.odds{position:relative;display:flex;height:20px;margin:14px 0 6px;overflow:hidden;background:var(--line)}
.odds i{display:block;height:100%;transition:width .5s}.odds i:first-child{background:var(--up)}.odds i:last-child{background:var(--down)}
.odds::after{content:"";position:absolute;inset:0;background:repeating-linear-gradient(90deg,transparent 0 calc(2.5% - 3px),#1d1916 calc(2.5% - 3px) 2.5%)}
.oddl{display:flex;justify-content:space-between;font:21px/1.1 var(--h);color:var(--up)}.oddl span:last-child{color:var(--down)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px 16px;margin-top:16px}.grid.three{grid-template-columns:repeat(3,1fr);gap:14px 10px}
.k{font:16px/1.15 var(--h);text-transform:uppercase;color:var(--dim)}.k .g{text-transform:none}.v{font:28px/1.1 var(--h);white-space:nowrap}.big{font-size:38px}
.checks{display:flex;gap:4px;margin-top:16px;font:15px/1 var(--h);text-transform:uppercase;color:var(--dim);white-space:nowrap}
.checks span{flex:1 1 auto;text-align:center;background:var(--panel2);padding:8px 3px;border-bottom:3px solid currentColor}
.sides{display:grid;grid-template-columns:1fr 1fr;gap:24px}
.sh{display:flex;justify-content:space-between;align-items:baseline;font:30px/1.1 var(--h)}.sh b{font-size:36px;font-weight:400;color:var(--text)}
.edge{text-align:right;font-size:14px;font-weight:600;color:var(--dim);margin-bottom:8px}
.row{display:flex;justify-content:space-between;font-size:14px;line-height:1.6}.row span:first-child{color:var(--dim)}.row span:last-child{font-weight:600}
canvas{display:block;width:100%}.chart{height:200px}.spark{height:58px;margin:12px 0 10px}
.live2{border-top:2px solid var(--line);margin-top:16px;padding-top:14px}.tag{font:18px/1.2 var(--h);text-transform:uppercase;color:var(--dim)}
table{width:100%;border-collapse:collapse;font-size:14px;font-weight:600}th{font:14px/1.1 var(--h);text-transform:uppercase;color:var(--dim);background:var(--panel2);text-align:left;padding:7px 4px}
td{padding:9px 4px;border-top:1px solid var(--line)}td:first-child{white-space:nowrap}th:last-child,td:last-child{text-align:right}
.b{font:21px/1.1 var(--h);text-transform:uppercase}.note{color:var(--dim);font-size:14px}
summary{list-style:none;color:var(--text);font:22px/1.1 var(--h);text-transform:uppercase;display:flex;justify-content:space-between;padding:2px 0}summary span{color:var(--dim);font-size:17px}
summary::-webkit-details-marker{display:none}
.log{font:12px/1.5 ui-monospace,Menlo,monospace;max-height:320px;overflow:auto;margin-top:10px}.log div{white-space:pre-wrap;word-break:break-word;margin-bottom:3px}
.log span{color:var(--dim)}
nav{position:fixed;left:0;right:0;bottom:0;z-index:6;display:flex;padding:0 0 env(safe-area-inset-bottom);background:linear-gradient(rgba(12,8,5,.35),rgba(12,8,5,.35)),var(--wood) 0 -100px/840px 392px;border-top:2px solid #94774a}
nav button{all:unset;box-sizing:border-box;flex:1;min-width:0;text-align:center;padding:9px 6px 11px;border-top:4px solid transparent;margin-top:-2px;color:#dccfb8;font:23px/1.1 var(--h);text-transform:uppercase}
nav button.on{border-top-color:var(--iron);background:rgba(15,11,8,.6);color:var(--text)}nav small{display:block;font:17px/1.2 var(--h);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
nav button:focus-visible,summary:focus-visible{outline:2px solid var(--live);outline-offset:-3px}
@media(prefers-reduced-motion:reduce){.odds i{transition:none}}
</style></head><body>
<header><b>Ironwood</b><span id="mode">Call only</span><span id="conn">Connecting…</span></header>
<main><section class="page" id="p15"></section><section class="page" id="p5"></section></main>
<nav><button id="t15"><span>15 min</span><small id="tv15">&nbsp;</small></button><button id="t5"><span>5 min</span><small id="tv5">&nbsp;</small></button></nav>
<script>
const $=id=>document.getElementById(id),q=new URLSearchParams(location.search),K=q.get('k')||'';
const C={UP:'#45b85f',DOWN:'#e8434a',WARN:'#ffc233',LIVE:'#8ab4cf',DIM:'#b3a897',TEXT:'#f5eee1',ACCENT:'#f5eee1'};
const f2=v=>v==null?'--':Number(v).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const money=v=>v==null?'--':(v>=0?'+$':'-$')+f2(Math.abs(v));
const esc=t=>String(t??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ud=v=>v==null?'':(v>=0?C.UP:C.DOWN);
const put=(id,t,c)=>{const e=$(id);e.textContent=t;e.style.color=c||''};
const kv=(id,k,big)=>`<div><div class="k">${k}</div><div class="v num${big?' big':''}" id="${id}">--</div></div>`;
for(const x of ['15','5'])$('p'+x).innerHTML=`
<div class="card"><div class="top"><div class="verdict" id="v${x}">Connecting</div><div><div class="clock num" id="ck${x}">--:--</div><div class="win" id="w${x}"></div></div></div>
<div class="sub" id="s${x}"></div><div class="extra" id="a${x}"></div>
<div class="odds"><i id="ou${x}" style="width:0"></i><i id="od${x}" style="width:0"></i></div><div class="oddl num"><span id="lu${x}">UP --</span><span id="ld${x}">DOWN --</span></div>
<div class="grid">${kv('sp'+x,'BTC price')}${kv('av'+x,'60-sec average')}${kv('pt'+x,'Price to beat')}${kv('di'+x,'Distance')}${kv('vo'+x,'Volatility')}${kv('sg'+x,'Cushion')}</div><div class="k" style="margin-top:14px;text-align:center">Pressure, last 60 sec</div><div class="odds" style="height:14px;margin:6px 0"><i id="bu${x}" style="width:0"></i><i id="se${x}" style="width:0"></i></div><div class="oddl num"><span id="lb${x}">BUYERS --</span><span id="ls${x}">SELLERS --</span></div><div class="checks" id="g${x}"></div></div>
<div class="card sides num"><div id="u${x}"></div><div id="d${x}"></div></div>
<div class="card" style="padding:12px"><canvas class="chart" id="c${x}"></canvas></div>
<div class="card"><h2><span>Paper trading</span><span id="pc${x}"></span></h2><div class="grid three" style="margin-top:0;align-items:end">${kv('pb'+x,'Balance',1)}${kv('pp'+x,'Profit / loss')}${kv('pw'+x,'Won / lost')}</div>
<canvas class="spark" id="k${x}"></canvas><div class="num" style="font-size:15px" id="po${x}"></div><div class="grid" style="margin-top:12px">${kv('pr'+x,'Return')}${kv('pd'+x,'Max drawdown')}</div>
<div class="live2"><div style="display:flex;justify-content:space-between"><h2>Live trading</h2><span class="tag" id="ct${x}"></span></div><div class="grid" style="margin-top:0">${kv('cc'+x,'Balance')}${kv('ca'+x,'Profit / loss')}${kv('cb'+x,'Won / lost')}${kv('cd'+x,'Not filled')}</div><div class="note" style="margin-top:10px" id="cn${x}"></div></div></div>
<div class="card" id="cx${x}" style="display:none"><h2>Old rules vs new rules</h2><div class="num" id="cy${x}"></div><div class="note" style="margin-top:10px" id="cz${x}"></div></div>
<div class="card"><h2>Recent calls</h2><div class="num" id="cl${x}"></div></div>
<div class="card"><details id="dt${x}"><summary>Activity<span>Show / hide</span></summary><div class="log" id="l${x}"></div></details></div>`;
let S=null,offset=0,lastOk=0,ver=null,cur='15';
try{cur=localStorage.getItem('polytab')||'15'}catch(e){}
if(q.has('tab')){cur=q.get('tab')==='5'?'5':'15';q.delete('tab');try{history.replaceState(null,'','/?'+q)}catch(e){}}
if(cur!=='5')cur='15';
function tab(x,top){cur=x;try{localStorage.setItem('polytab',x)}catch(e){}for(const y of ['15','5']){$('p'+y).classList.toggle('on',y===x);$('t'+y).classList.toggle('on',y===x)}if(top)scrollTo(0,0);render()}
$('t15').onclick=()=>tab('15',1);$('t5').onclick=()=>tab('5',1);
function cv(id){const c=$(id),d=devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;c.width=w*d;c.height=h*d;const g=c.getContext('2d');g.scale(d,d);g.font='14px PolyHead,sans-serif';return [g,w,h]}
const line=(g,pts)=>{g.beginPath();pts.forEach((p,i)=>i?g.lineTo(p[0],p[1]):g.moveTo(p[0],p[1]));g.stroke()};
function chart(id,m){const [g,w,h]=cv(id),sr=m.series||[];if(!sr.length||!m.w0){g.fillStyle=C.DIM;g.textAlign='center';g.fillText('Waiting for price data',w/2,h/2);return}
 const lead=(m.w1-m.w0)/7.5,t0=m.w0-lead,av=(m.avgline||[]).filter(p=>p[0]>=t0&&p[0]<=m.w1),ys=sr.concat(av).map(p=>p[1]);if(m.strike)ys.push(m.strike);let lo=Math.min(...ys),hi=Math.max(...ys);const pad=Math.max((hi-lo)*.1,8);lo-=pad;hi+=pad;
 const R=w-50,B=h-18,X=t=>(t-t0)/(m.w1-t0)*R,Y=v=>4+(hi-v)/(hi-lo)*(B-4),a=X(m.w1-m.emax),b=X(m.w1-60);
 g.fillStyle='#29241f';g.fillRect(a,4,b-a-2,B-4);g.fillStyle='#352e27';g.fillRect(b,4,R-b,B-4);
 g.fillStyle=C.DIM;[hi,(hi+lo)/2,lo].forEach((v,i)=>g.fillText(Math.round(v).toLocaleString('en-US'),R+6,[12,(B+4)/2+4,B][i]));
 g.fillText('OPEN',X(m.w0),h-3);g.fillText(b-a>62?'CALLS OPEN':'CALLS',a+2,h-3);g.textAlign='right';g.fillText('SETTLES',b-a>62?R:R+32,h-3);
 if(m.strike){const y=Y(m.strike);g.strokeStyle=C.DIM;g.lineWidth=1;g.setLineDash([4,4]);line(g,[[0,y],[R,y]]);g.setLineDash([])}
 if(av.length>1){g.strokeStyle=C.LIVE;g.lineWidth=2.2;line(g,av.map(p=>[X(p[0]),Y(p[1])]))}
 const l=sr[sr.length-1];g.strokeStyle=g.fillStyle=!m.strike||l[1]>=m.strike?C.UP:C.DOWN;g.lineWidth=2.5;g.lineJoin='bevel';line(g,sr.filter(p=>p[0]>=t0).map(p=>[X(p[0]),Y(p[1])]));g.fillRect(X(l[0])-5,Y(l[1])-5,10,10);g.textAlign='right';g.fillText('PRICE',R-g.measureText('60-SEC AVG').width-14,17);g.fillStyle=C.LIVE;g.fillText('60-SEC AVG',R-4,17);g.textAlign='left';
 if(m.strike){const y=Y(m.strike),t='PRICE TO BEAT '+f2(m.strike),tw=g.measureText(t).width,ty=y<24?y+17:y-6;g.fillStyle='rgba(15,11,8,.84)';g.fillRect(4,ty-13,tw+10,17);g.fillStyle=C.TEXT;g.textAlign='left';g.fillText(t,9,ty)}}
function spark(id,e){const [g,w,h]=cv(id);if(!e||e.length<2){g.fillStyle=C.DIM;g.textAlign='center';g.fillText('Balance chart appears after the first settled call',w/2,h/2);return}
 let lo=Math.min(...e),hi=Math.max(...e);if(hi-lo<1e-9){hi++;lo--}const X=i=>2+i/(e.length-1)*(w-4),Y=v=>4+(hi-v)/(hi-lo)*(h-8);
 g.strokeStyle='#94774a';g.setLineDash([4,4]);line(g,[[0,Y(e[0])],[w,Y(e[0])]]);g.setLineDash([]);g.strokeStyle=e[e.length-1]>=e[0]?C.UP:C.DOWN;g.lineWidth=3;g.lineJoin='bevel';line(g,e.map((v,i)=>[X(i),Y(v)]))}
const sm=v=>v==null?'--':(v>=0?'+':'-')+'$'+Math.abs(v).toFixed(2);
const ct=v=>v==null?'--':+(v*100).toFixed(1)+'¢';
function side(id,n,ask,bid,p,fee){const ok=ask!=null&&p!=null;if(ok&&fee==null)fee=.11*ask*(1-ask);const e=ok?p-ask-fee:null,r=(k,v)=>`<div class="row"><span>${k}</span><span>${v}</span></div>`;
 $(id).innerHTML=`<div class="sh" style="color:${C[n]}">${n}<b>${ask==null?'--':'$'+ask.toFixed(2)}</b></div><div class="edge" style="color:${e>0?C.UP:''}">${e==null?'&nbsp;':'edge '+(e>=0?'+':'-')+ct(Math.abs(e))}</div>`+r("Bot's odds",p==null?'--':Math.round(p*100)+'%')+r('Could sell at',ct(bid))+r('Fee',ct(fee))}
function view(x){if(x==='15'){const b=S.book||{},p=S.p_up,inv=v=>v==null?null:+(1-v).toFixed(4);
  return {v:S.verdict||{},win:S.window_short,w0:S.w_start,w1:S.w_end,end:S.w_end,emax:S.eval_max,emin:S.eval_min,p,spot:S.spot,strike:S.strike,est:S.strike_type!=='OFFICIAL',sg:S.sigma,z:S.z,gates:S.gates,up:[b.ask,b.bid,p],dn:[inv(b.bid),inv(b.ask),inv(p)],series:S.series,avg:S.avg,avgline:S.avgline,paper:S.paper,calls:S.calls,events:S.events}}
 const m=S.m5;if(!m)return null;const U=m.up||{},D=m.down||{};return {...m,v:m.call,win:m.window_short,p:m.p_up,strike:m.ptb,est:!m.ptb_official,up:[U.ask,U.bid,U.p,U.fee],dn:[D.ask,D.bid,D.p,D.fee]}}
function render(){if(!S||S.error)return;const live=S.live||S.m5?.mode==='LIVE_TRADE';$('mode').textContent=live?'LIVE TRADING':'Call only';$('mode').className=live?'live':'';
 $('t5').style.display=S.m5?'':'none';if(!S.m5&&cur==='5')return tab('15');
 for(const x of ['15','5']){const m=view(x);if(m)put('tv'+x,m.v?.head||'--',C[m.v?.color])}
 const x=cur,m=view(x),v=m.v||{};put('v'+x,v.head||'--',C[v.color]);put('s'+x,(v.sub||'').replace(/T-(\d)/g,'T\u2011$1'));put('a'+x,v.extra||'',/^(SELL|EXIT|EARLY EXIT)/i.test(v.extra||'')?C.DOWN:C.UP);
 const u=m.p==null?null:Math.round(m.p*100);$('ou'+x).style.width=(u??0)+'%';$('od'+x).style.width=(u==null?0:100-u)+'%';put('lu'+x,'UP '+(u==null?'--':u+'%'));put('ld'+x,'DOWN '+(u==null?'--':100-u+'%'));
 const d=m.spot&&m.strike?m.spot-m.strike:null;put('sp'+x,f2(m.spot));put('av'+x,f2(m.avg),m.avg&&m.strike?ud(m.avg-m.strike):'');put('pt'+x,f2(m.strike)+(m.strike&&m.est?' est.':''),m.strike&&m.est?C.WARN:'');put('di'+x,d==null?'--':(d>=0?'+':'')+f2(d),ud(d));
 const vol=S.vol,prs=S.press,b=prs?Math.round(prs.buy*100):null;put('vo'+x,vol?vol.level+' · $'+Math.round(vol.usd)+' / min':'--',vol?{Low:C.LIVE,High:C.WARN,Extreme:C.DOWN}[vol.level]||'':'');
 $('bu'+x).style.width=(b??0)+'%';$('se'+x).style.width=(b==null?0:100-b)+'%';put('lb'+x,'BUYERS '+(b==null?'--':b+'%'));put('ls'+x,'SELLERS '+(b==null?'--':100-b+'%'));
 put('sg'+x,m.z==null?'--':Math.abs(m.z).toFixed(1)+'× a move');
 $('g'+x).innerHTML=['Timing','Volatility','Distance','Signals','Edge'].map((n,i)=>{const s=(m.gates||[])[i],o={pass:['✓',C.UP],fail:['✕',C.DOWN],warn:['!',C.WARN]}[s]||['·',''];return `<span style="color:${o[1]}">${o[0]} ${n}</span>`}).join('');
 side('u'+x,'UP',...m.up);side('d'+x,'DOWN',...m.dn);chart('c'+x,m);
 const P=m.paper||{};put('pc'+x,'$'+(P.stake||0)+' per trade');put('pb'+x,P.balance==null?'--':'$'+f2(P.balance));put('pp'+x,money(P.pnl),ud(P.pnl));put('pw'+x,P.n==null?'--':P.wins+' / '+P.losses);
 put('pr'+x,P.roi==null?'--':(P.roi>=0?'+':'')+(P.roi*100).toFixed(1)+'%',ud(P.roi));put('pd'+x,P.max_dd?'-$'+f2(P.max_dd):'$0.00',P.max_dd?C.DOWN:'');spark('k'+x,P.equity);
 const Q=P.live||{n:0},qn=Q.n>0;put('cc'+x,Q.balance==null?'--':'$'+f2(Q.balance));put('ca'+x,qn?money(Q.pnl):'--',qn?ud(Q.pnl):'');put('cb'+x,qn?Q.wins+' / '+Q.losses:'--');put('cd'+x,qn?Q.missed:'--');put('ct'+x,Q.real?'Real money':'Test run',Q.real?C.DOWN:'');put('cn'+x,Q.note||'');
 const o=P.open;$('po'+x).innerHTML=o?`<b>Open:</b> <b style="color:${C[o.dir]}">${esc(o.dir)}</b> at $${o.ask.toFixed(2)} · now <span style="color:${ud(o.unreal)}">${money(o.unreal)}</span> · ${money(o.if_win)} if it wins`:'';
 const K2=m.cmp;$('cx'+x).style.display=K2?'':'none';if(K2){put('cz'+x,K2.note);$('cy'+x).innerHTML='<table><tr><th></th><th>Won / lost</th><th>Expected</th><th>Profit</th></tr>'+K2.rules.map(r=>`<tr><td>${r.key==='old'?'Old':'New'}</td><td>${r.wins} / ${r.losses}</td><td>${r.n?r.expected.toFixed(0)+' / '+(r.n-r.expected).toFixed(0):'--'}</td><td style="color:${r.n?ud(r.paper):''}">${r.n?money(r.paper):'--'}</td></tr>`).join('')+'</table>'}
 const cs=m.calls||[];$('cl'+x).innerHTML=cs.length?'<table><tr><th>Time</th><th>Call</th><th>Price</th><th>Odds</th><th>Result</th><th>Profit</th></tr>'+cs.map(c=>{const r=c.result==='WIN'?['Win',C.UP]:c.result==='LOSS'?['Loss',C.DOWN]:c.result==='No result'?['--','']:['Open',C.LIVE];
  return `<tr><td>${esc(c.time)}</td><td class="b" style="color:${C[c.dir]||''}">${esc(c.dir)}</td><td>${c.ask==null||c.ask===''?'--':'$'+(+c.ask).toFixed(2)}</td><td>${c.p==null||c.p===''?'--':Math.round(c.p*100)+'%'}</td><td class="b" style="color:${r[1]}">${r[0]}</td><td class="b" style="color:${c.pnl==null?'':c.pnl>=0?C.UP:C.DOWN}">${sm(c.pnl)}${'real' in c?`<div style="font-size:12px;color:${c.real==null?C.DIM:c.real>=0?C.UP:C.DOWN}">real ${c.real==null?'not filled':sm(c.real)}</div>`:''}</td></tr>`}).join('')+'</table>':'<div class="note">No calls yet</div>';
 if($('dt'+x).open)$('l'+x).innerHTML=(m.events||[]).slice().reverse().map(e=>`<div><span>${esc(e.t)}</span> <b style="font-weight:400;color:${C[e.c]||C.TEXT}">${esc(e.x)}</b></div>`).join('')}
function tick(){const on=Date.now()-lastOk<6000;$('conn').textContent=on?'Connected':lastOk?'Reconnecting…':'Connecting…';$('conn').style.color=on?'':C.WARN;if(!S||S.error)return;
 const m=view(cur);if(!m||!m.end)return;const l=Math.max(0,m.end-Date.now()/1000-offset),open=l>=m.emin&&l<=m.emax;put('ck'+cur,Math.floor(l/60)+':'+String(Math.floor(l%60)).padStart(2,'0'),open?C.LIVE:l<=60?C.WARN:'');$('w'+cur).textContent=(m.win||'')+(open?' · calls open':'')}
async function poll(){try{const r=await fetch('/api/state?k='+encodeURIComponent(K),{cache:'no-store'});if(r.status===403){put('v'+cur,'Link key is wrong');return}
 const s=await r.json();if(!s.version)return;if(ver&&s.version!==ver){location.reload();return}ver=s.version;S=s;offset=s.now-Date.now()/1000;lastOk=Date.now();render();tick()}catch(e){}}
for(const x of ['15','5'])$('dt'+x).addEventListener('toggle',render);
tab(cur);poll();document.fonts?.load('14px PolyHead').then(render);setInterval(poll,1000);setInterval(tick,250);addEventListener('resize',render);document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll()});
</script></body></html>
""".replace("__HEAD_FONT__", look_font.WOFF2).replace("__WOOD__", look_wood.PHONE)
