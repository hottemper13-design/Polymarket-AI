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


LOCKED_HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<body style="background:#0e1116;color:#e6edf3;font:16px Segoe UI,system-ui,sans-serif;padding:30px">
<h2 style="color:#a371f7">15M Poly AI</h2><p>This link is missing its key. Open the full link from
the app (Settings &rarr; Phone) or tap <b>Send link to my phone</b> there.</p></body>"""

PAGE_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="15M Poly AI">
<meta name="theme-color" content="#0e1116">
<title>15M Poly AI</title>
<style>
:root{--bg:#0e1116;--panel:#161b22;--panel2:#1c232c;--line:#2a323d;--text:#e6edf3;--dim:#8b949e;
--up:#2fbf71;--down:#f0565b;--warn:#e3b341;--live:#58a6ff;--accent:#a371f7}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--text);
font:15px/1.35 "Segoe UI",system-ui,-apple-system,Roboto,sans-serif;-webkit-text-size-adjust:100%}
.num{font-variant-numeric:tabular-nums}
header{display:flex;align-items:center;gap:8px;padding:calc(env(safe-area-inset-top) + 10px) 14px 10px;
background:var(--panel);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:2}
header h1{font-size:17px;margin:0}header h1 b{color:var(--accent)}
.badge{padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid #1f4a7a;color:var(--live)}
.badge.live{color:#fff;background:#8b1d22;border-color:#c53030}
.dot{width:9px;height:9px;border-radius:50%;background:var(--down);margin-left:auto}.dot.ok{background:var(--up)}
main{padding:12px;display:grid;gap:12px;padding-bottom:calc(env(safe-area-inset-bottom) + 16px)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px}
.card h2{font-size:11px;text-transform:uppercase;letter-spacing:.8px;color:var(--dim);margin:0 0 8px;font-weight:600}
.hero{display:flex;gap:14px;align-items:center}
.clock{font-size:44px;font-weight:700;line-height:1}.clock small{display:block;font-size:11px;color:var(--dim);font-weight:400;margin-top:4px}
.verdict{font-size:24px;font-weight:800;letter-spacing:.3px}
.reason{color:var(--dim);font-size:13px;margin-top:3px}
.adv{font-weight:700;font-size:14px;margin-top:4px}
.bar{height:10px;border-radius:6px;background:linear-gradient(90deg,var(--down),#3a3f47 50%,var(--up));position:relative;margin:12px 0 4px}
.bar i{position:absolute;top:-4px;width:4px;height:18px;background:#fff;border-radius:2px;transform:translateX(-2px);transition:left .4s}
.barlbl{display:flex;justify-content:space-between;color:var(--dim);font-size:12px}
.kv{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px}
.kv div{background:var(--panel2);border-radius:8px;padding:7px 9px}.kv span{display:block;color:var(--dim);font-size:10.5px}
.kv b{font-size:15px}
.gates{display:flex;gap:5px;margin-top:10px}.gates div{flex:1;text-align:center;font-size:10px;color:var(--dim)}
.gates i{display:block;height:5px;border-radius:3px;background:#2d3540;margin-bottom:3px}
.sides{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.side{border-radius:10px;padding:10px;background:var(--panel2);border:1px solid var(--line)}
.side.up{border-top:3px solid var(--up)}.side.down{border-top:3px solid var(--down)}
.side h3{margin:0 0 4px;font-size:14px;display:flex;justify-content:space-between}.side h3 span{color:var(--dim);font-weight:400}
.edge{font-size:21px;font-weight:700}.pos{color:var(--up)}.neg{color:var(--down)}
.small{color:var(--dim);font-size:12px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.stats div{background:var(--panel2);border-radius:8px;padding:7px 9px}.stats span{display:block;color:var(--dim);font-size:10.5px}
.stats b{font-size:17px}
canvas{width:100%;height:150px;display:block}
.calls div{display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid #20262f;font-size:14px}
.calls div:last-child{border-bottom:none}
.tag{font-weight:700}.tag.UP{color:var(--up)}.tag.DOWN{color:var(--down)}
.log{font:12px/1.45 Consolas,monospace;background:#0b0e12;border-radius:8px;padding:8px;max-height:260px;overflow:auto}
.log div{white-space:pre-wrap}.log .t{color:#566170}
.flash{animation:fl 1s 3}@keyframes fl{50%{background:#24303f}}
</style></head><body>
<header><h1><b>15M + 5M</b> Poly AI</h1><span class="badge" id="mode">CALL ONLY</span><span class="dot" id="dot"></span></header>
<main>
 <section class="card" id="heroCard">
  <div class="hero">
   <div class="clock num" id="clock">--:--<small id="win">window</small></div>
   <div style="min-width:0"><div class="verdict" id="verdict" style="color:var(--dim)">CONNECTING</div>
   <div class="reason" id="reason"></div><div class="adv" id="adv"></div></div>
  </div>
  <div class="bar"><i id="pin" style="left:50%"></i></div>
  <div class="barlbl"><span>DOWN</span><span id="pup" class="num">P(Up) --</span><span>UP</span></div>
  <div class="kv num">
   <div><span>BTC</span><b id="spot">--</b></div>
   <div><span>Price to beat</span><b id="ptb">--</b></div>
   <div><span>Distance</span><b id="dist">--</b></div>
  </div>
  <div class="gates" id="gates"></div>
 </section>
 <section class="card" id="m5card" style="display:none"><h2>5-minute · 5M Poly AI</h2>
  <div class="hero"><div class="clock num" id="m5clock" style="font-size:34px">--:--</div>
   <div style="min-width:0"><div class="verdict" id="m5v" style="font-size:20px;color:var(--dim)">--</div>
   <div class="reason" id="m5r"></div></div></div>
  <div class="bar"><i id="m5pin" style="left:50%"></i></div>
  <div class="barlbl"><span>DOWN</span><span id="m5pup" class="num">P(Up) --</span><span>UP</span></div>
  <div class="kv num"><div><span>UP ask · edge</span><b id="m5up">--</b></div>
   <div><span>DOWN ask · edge</span><b id="m5dn">--</b></div><div><span>W/L · day</span><b id="m5wl">--</b></div></div>
  <div class="calls num" id="m5calls" style="margin-top:8px"></div>
 </section>
 <section class="card"><h2>Polymarket book &amp; edge</h2>
  <div class="sides num"><div class="side up" id="sUP"></div><div class="side down" id="sDOWN"></div></div>
  <div class="small" id="book" style="margin-top:6px"></div>
 </section>
 <section class="card"><h2>Paper trading</h2>
  <div class="stats num">
   <div><span>Balance</span><b id="pbal">--</b></div><div><span>Profit / loss</span><b id="ppnl">--</b></div>
   <div><span>W / L</span><b id="pwl">--</b></div>
  </div>
  <div class="small" id="popen" style="margin-top:8px"></div>
 </section>
 <section class="card"><h2>BTC vs price to beat</h2><canvas id="chart"></canvas></section>
 <section class="card"><h2>Recent calls</h2><div class="calls num" id="calls"></div></section>
 <section class="card"><h2>Activity</h2><div class="log" id="log"></div></section>
 <div class="small" style="text-align:center" id="foot"></div>
</main>
<script>
const K=new URLSearchParams(location.search).get('k')||'';
const $=id=>document.getElementById(id);
const f2=v=>v==null?'--':Number(v).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
const money=v=>v==null?'--':((v>=0?'+$':'-$')+Math.abs(v).toFixed(2));
const esc=t=>String(t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let S=null,offset=0,lastOk=0,lastHead='';
const COL={UP:'var(--up)',DOWN:'var(--down)',WARN:'var(--warn)',LIVE:'var(--live)',DIM:'var(--dim)'};
async function poll(){
  try{const r=await fetch('/api/state?k='+encodeURIComponent(K),{cache:'no-store'});
      if(r.status===403){$('verdict').textContent='LINK KEY WRONG';return}
      S=await r.json();offset=S.now-Date.now()/1000;lastOk=Date.now();render()}
  catch(e){}
}
function side(el,name,ask,bid,p){
  let h=`<h3>${name}<span>ask ${ask==null?'--':ask.toFixed(2)}</span></h3>`;
  if(ask==null||p==null){el.innerHTML=h+'<div class="edge">--</div>';return}
  const fee=0.11*ask*(1-ask),net=p-ask-fee;
  el.innerHTML=h+`<div class="edge ${net>0?'pos':'neg'}">${net>=0?'+':''}${(net*100).toFixed(1)}pp</div>
   <div class="small">model ${(p*100).toFixed(0)}% · bid ${bid==null?'--':bid.toFixed(2)}</div>`;
}
function render(){
  if(!S||S.error){if(S&&S.error)$('reason').textContent=S.error;return}
  $('mode').textContent=S.live?'LIVE':'CALL ONLY';$('mode').className='badge'+(S.live?' live':'');
  tick();
  const v=S.verdict||{};$('verdict').textContent=v.head||'';$('verdict').style.color=COL[v.color]||COL.DIM;
  $('reason').innerHTML=esc(v.sub||'');$('adv').textContent=S.advisor||'';
  $('adv').style.color=(S.advisor||'').startsWith('EXIT')?COL.DOWN:COL.UP;
  if(v.head&&v.head!==lastHead&&/STRONG|HIGH|HEADS/.test(v.head)){$('heroCard').classList.remove('flash');void $('heroCard').offsetWidth;$('heroCard').classList.add('flash');
    if(navigator.vibrate)navigator.vibrate([200,100,200])}
  lastHead=v.head||'';
  const pu=S.p_up;$('pin').style.left=(pu==null?50:pu*100)+'%';$('pup').textContent='P(Up) '+(pu==null?'--':Math.round(pu*100)+'%');
  $('spot').textContent=f2(S.spot);$('ptb').textContent=f2(S.strike)+(S.strike&&S.strike_type!=='OFFICIAL'?' est':'');
  const d=(S.spot&&S.strike)?S.spot-S.strike:null;$('dist').textContent=d==null?'--':(d>=0?'+':'')+f2(d);
  $('dist').style.color=d==null?'':(d>=0?COL.UP:COL.DOWN);
  const gc={pass:'var(--up)',fail:'var(--down)',warn:'var(--warn)',wait:'#2d3540'};
  $('gates').innerHTML=['Timing','Vol','Distance','Signals','Edge'].map((n,i)=>`<div><i style="background:${gc[(S.gates||[])[i]]||'#2d3540'}"></i>${n}</div>`).join('');
  const b=S.book||{};side($('sUP'),'UP',b.ask??null,b.bid??null,pu);
  side($('sDOWN'),'DOWN',b.bid==null?null:+(1-b.bid).toFixed(2),b.ask==null?null:+(1-b.ask).toFixed(2),pu==null?null:1-pu);
  $('book').innerHTML=(S.book_live?'<span style="color:var(--up)">●</span> live order book':'<span style="color:var(--warn)">●</span> polled order book')+(b.spread!=null?' · spread '+b.spread.toFixed(2):'');
  const P=S.paper||{};$('pbal').textContent=P.balance==null?'--':'$'+P.balance.toFixed(2);
  $('ppnl').textContent=money(P.pnl);$('ppnl').style.color=(P.pnl||0)>=0?COL.UP:COL.DOWN;
  $('pwl').textContent=P.n==null?'--':`${P.wins}/${P.losses}`;
  $('popen').innerHTML=P.open?`Open: <b style="color:${P.open.dir==='UP'?COL.UP:COL.DOWN}">${P.open.dir}</b> ${P.open.qty.toFixed(2)} @ ${P.open.ask.toFixed(2)} · now ${P.open.mark.toFixed(2)} · <span style="color:${P.open.unreal>=0?COL.UP:COL.DOWN}">${money(P.open.unreal)}</span> · if win ${money(P.open.if_win)}`:esc(P.cfg||'');
  $('calls').innerHTML=(S.calls||[]).length?S.calls.map(c=>`<div><span>${esc(c.time)} <span class="tag ${c.dir}">${c.dir}</span> @ ${c.ask}</span><span style="color:${c.result==='WIN'?COL.UP:(c.result==='LOSS'?COL.DOWN:COL.DIM)}">${esc(c.result)} ${c.pnl==null?'':money(c.pnl)}</span></div>`).join(''):'<div class="small">No calls yet</div>';
  const lg=$('log');lg.innerHTML=(S.events||[]).slice().reverse().map(e=>`<div><span class="t">${esc(e.t)}</span> <span style="color:${COL[e.c]||'var(--text)'}">${esc(e.x)}</span></div>`).join('');
  render5();
  $('foot').textContent=`v${S.version} · updated ${new Date().toLocaleTimeString()}`;
  draw();
}
let last5='';
function render5(){
  const m=S.m5,card=$('m5card');if(!m){card.style.display='none';return}card.style.display='';
  const v=m.verdict||'--';$('m5v').textContent=v;
  $('m5v').style.color=v.startsWith('CALLED')?(v.includes('UP')?COL.UP:COL.DOWN):(v.startsWith('WATCH')?COL.LIVE:(v==='OFFLINE'?COL.WARN:COL.DIM));
  $('m5r').textContent=m.ok?(m.reason||''):'5M engine not running';
  $('m5pin').style.left=(m.p_up==null?50:m.p_up*100)+'%';$('m5pup').textContent='P(Up) '+(m.p_up==null?'--':Math.round(m.p_up*100)+'%');
  const se=x=>x&&x.ask!=null?`${x.ask.toFixed(2)} · <span style="color:${(x.edge||0)>0?COL.UP:COL.DOWN}">${x.edge==null?'--':((x.edge>=0?'+':'')+(x.edge*100).toFixed(0)+'pp')}</span>`:'--';
  $('m5up').innerHTML=se(m.up);$('m5dn').innerHTML=se(m.down);
  $('m5wl').innerHTML=m.wins==null?'--':`${m.wins}/${m.losses} · <span style="color:${(m.day_pnl||0)>=0?COL.UP:COL.DOWN}">${money(m.day_pnl||0)}</span>`;
  const pp=m.paper||{};$('m5r').innerHTML=esc(m.ok?(m.reason||''):'5M engine not running')+(pp.balance!=null?` · paper <b style="color:${(pp.pnl||0)>=0?COL.UP:COL.DOWN}">$${pp.balance.toFixed(2)}</b>`:'');
  $('m5calls').innerHTML=(m.calls||[]).slice(0,4).map(c=>`<div><span>${esc(c.time)} <span class="tag ${c.dir}">${c.dir}</span> @ ${c.ask==null?'--':Number(c.ask).toFixed(2)}</span><span style="color:${c.result==='WIN'?COL.UP:(c.result==='LOSS'?COL.DOWN:COL.DIM)}">${esc(c.result||'')} ${typeof c.pnl==='number'?money(c.pnl):''}</span></div>`).join('');
  if(v.startsWith('CALLED')&&v!==last5){card.classList.remove('flash');void card.offsetWidth;card.classList.add('flash');if(navigator.vibrate)navigator.vibrate([200,100,200])}
  last5=v;
}
function tick(){
  if(!S||!S.w_end)return;const now=Date.now()/1000+offset,left=Math.max(0,S.w_end-now);
  $('clock').firstChild.nodeValue=Math.floor(left/60)+':'+String(Math.floor(left%60)).padStart(2,'0');
  $('clock').style.color=(left<=S.eval_max&&left>=S.eval_min)?COL.LIVE:(left<=60?COL.WARN:'');
  $('win').textContent=S.window||'';
  if(S.m5&&S.m5.end){const l5=Math.max(0,S.m5.end-now);$('m5clock').textContent=Math.floor(l5/60)+':'+String(Math.floor(l5%60)).padStart(2,'0')}$('dot').className='dot'+(Date.now()-lastOk<5000?' ok':'');
}
function draw(){
  const c=$('chart'),dpr=window.devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;c.width=w*dpr;c.height=h*dpr;
  const g=c.getContext('2d');g.scale(dpr,dpr);g.clearRect(0,0,w,h);const sr=S.series||[];if(sr.length<2)return;
  const t0=S.w_start-60,t1=S.w_end,ys=sr.map(p=>p[1]).concat(S.strike?[S.strike]:[]);let lo=Math.min(...ys),hi=Math.max(...ys);
  const pad=Math.max((hi-lo)*.12,15);lo-=pad;hi+=pad;const X=t=>(t-t0)/(t1-t0)*(w-4)+2,Y=v=>h-4-(v-lo)/(hi-lo)*(h-8);
  g.fillStyle='rgba(88,166,255,.10)';g.fillRect(X(S.w_end-S.eval_max),0,X(S.w_end-S.eval_min)-X(S.w_end-S.eval_max),h);
  g.fillStyle='rgba(227,179,65,.12)';g.fillRect(X(S.w_end-60),0,X(S.w_end)-X(S.w_end-60),h);
  if(S.strike){g.strokeStyle='#a371f7';g.setLineDash([5,4]);g.beginPath();g.moveTo(0,Y(S.strike));g.lineTo(w,Y(S.strike));g.stroke();g.setLineDash([])}
  const last=sr[sr.length-1][1];g.strokeStyle=(!S.strike||last>=S.strike)?'#2fbf71':'#f0565b';g.lineWidth=2;g.beginPath();
  sr.forEach((p,i)=>i?g.lineTo(X(p[0]),Y(p[1])):g.moveTo(X(p[0]),Y(p[1])));g.stroke();
}
poll();setInterval(poll,1000);setInterval(tick,250);
</script></body></html>"""
