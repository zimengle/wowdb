"""Local-only Goldvein UI, archive ingestion and market watcher."""
import argparse
from contextlib import closing
from functools import lru_cache
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
from statistics import median
import tempfile
import threading
import traceback
from urllib.parse import urlsplit, parse_qsl, unquote
import webbrowser

import engine
import importer
import leveling
import market
from paths import BASE, ROOT, DB, WTF, PROF

WEB = BASE/'web'
TS_NETS = (ipaddress.ip_network('100.64.0.0/10'), ipaddress.ip_network('fd7a:115c:a1e0::/48'))
ASSETS = {'/':('index.html','text/html'),'/style.css':('style.css','text/css'),
          '/history.js':('history.js','text/javascript'),'/history.css':('history.css','text/css'),
          '/leveling.js':('leveling.js','text/javascript'),'/leveling.css':('leveling.css','text/css'),
          '/app.js':('app.js','text/javascript'),'/logo.svg':('logo.svg','image/svg+xml')}


class Terminal:
    def __init__(self):
        market.initialize()
        self.items, self.spells, self.origin = market.game_catalog()
        self.recipes, self.vendors = market.recipes_and_vendors(self.items,self.spells)
        self.watchlists, self.watchlist_meta = market.watchlist()
        self._level_cat = None
        self.lock = threading.Lock()
        self.monitor = importer.Monitor()
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.watch,daemon=True)
        self.version = -1
        self.notes = []
        self.refresh(True)

    def watch(self):
        while not self.stop.wait(importer.INTERVAL):
            try:
                self.refresh()
            except Exception:
                self.notes = ['自动导入遇到错误，将继续重试']
                traceback.print_exc()

    def invalidate(self):
        with closing(market.connect()) as db:
            version = db.execute('SELECT count(*) FROM scans').fetchone()[0]
        if self.version != version:
            self.version = version
            self.book.cache_clear()
            self.analyze.cache_clear()
            self.level_overview.cache_clear()
            self.level_plan.cache_clear()

    def refresh(self,force=False):
        with self.lock:
            events = self.monitor.poll(force)
            self.notes = self.monitor.notes
            self.invalidate()
            return importer.summary(events)[0]

    def upload(self,path,name):
        with self.lock:
            events = importer.ingest(path,'网页',name)
            self.invalidate()
        added,notes = importer.summary(events)
        return dict(added=added,notes=notes,logs=events)

    @lru_cache(maxsize=3)
    def book(self,key,ts):
        return market.load(key,ts,self.items)

    @lru_cache(maxsize=6)
    def analyze(self,key,ts,cfg_items):
        cfg = dict(cfg_items)
        return tuple(engine.analyze(self.book(key,ts),self.items,self.recipes,self.vendors,cfg,
                                    watchlist=market.watchlist_for(key,self.watchlists)))

    def level_catalog(self):
        if self._level_cat is None:
            self._level_cat = leveling.Catalog(self.items)
        return self._level_cat

    @lru_cache(maxsize=6)
    def level_overview(self,key,ts,opts_items):
        return leveling.overview(self.level_catalog(),self.book(key,ts),self.vendors,
                                 market.watchlist_for(key,self.watchlists),dict(opts_items))

    @lru_cache(maxsize=24)
    def level_plan(self,key,ts,slug,opts_items):
        return leveling.plan_profession(self.level_catalog(),self.book(key,ts),self.vendors,
                                        market.watchlist_for(key,self.watchlists),slug,dict(opts_items))

    def route(self,path,params):
        if path=='/api/imports':
            return dict(**importer.recent(),checked=self.monitor.checked,
                        running=self.worker.is_alive(),interval=importer.INTERVAL)
        if path in ('/api/sync','/api/state'):
            added = self.refresh(True) if path=='/api/sync' else 0
            scans = market.scans()
            if self.version != len(scans):
                with self.lock:
                    self.invalidate()
            paths = dict(db=str(DB),game=str(ROOT/'Data'),prof=str(PROF),wtf=str(WTF/'<账号>'/'SavedVariables'/'ForeverAH.lua'),
                         history=str(market.HISTORY),inbox=str(importer.INBOX),exports=str(importer.EXPORTS),
                         archives=str(market.HISTORY.parent/'archives'))
            return dict(scans=scans,added=added,notes=self.notes,origin=self.origin,items=len(self.items),
                        spells=len(self.spells),recipes=len(self.recipes),defaults=engine.DEFAULTS,
                        watchlistMeta=self.watchlist_meta,paths=paths)
        key,ts = params['key'],int(params['ts'])
        if path=='/api/history':
            return dict(series=market.timeline(key,int(params['id']),ts))
        if path=='/api/history-items':
            with closing(market.connect()) as db:
                ids=db.execute('SELECT DISTINCT item FROM history WHERE market=? AND ts<=?',(key,ts))
                return [[i,self.items.get(i,{}).get('name','')] for i, in ids]
        book = self.book(key,ts)
        if path=='/api/analysis':
            cfg = engine.settings(params)
            wl = market.watchlist_for(key,self.watchlists)
            result = list(self.analyze(key,ts,tuple(sorted(cfg.items()))))
            port = engine.portfolio(result,book,self.recipes,self.vendors,cfg,self.items,
                                    prof=params.get('comboProf',''))
            def row_of(r, off_ah=False):
                out = ({k:v for k,v in r.items() if k not in ('history','levels','variants','cls')} |
                       {'variants':len(r['variants']), 'samples':len(r['history']),
                        'reference':median(p for _,p in r['history']) if len(r['history'])>=3 else None})
                if r['id'] in wl:
                    out['dailySold'], out['grade'] = wl[r['id']]
                if off_ah:
                    out['offAh'] = True
                return out
            rows = [row_of(r) for r in book.values()]
            seen = set(book)
            for p in result:
                if p['id'] not in seen:
                    seen.add(p['id'])
                    synth = engine._synth_item(p['id'],self.items)
                    synth['category'] = market.CLASSES.get(synth['cls'],'其它')
                    rows.append(row_of(synth, True))
            return dict(plans=result,items=rows,settings=cfg,portfolio=port,
                        matched=sum(i in self.items for i in book),
                        unknown=sum(r['name'].startswith('物品 #') for r in book.values()))
        if path=='/api/portfolio':
            cfg = engine.settings(params)
            result = self.analyze(key,ts,tuple(sorted(cfg.items())))
            return engine.portfolio(result,book,self.recipes,self.vendors,cfg,self.items,
                                    prof=params.get('prof',''),
                                    include_gear=params.get('includeGear','1')!='0')
        if path=='/api/leveling-overview':
            opts = tuple(sorted((k,params[k]) for k in ('faction','start','target','mode','sources','reserve','maxColor','overtime','allowExotic','fee') if k in params))
            return self.level_overview(key,ts,opts)
        if path=='/api/leveling':
            slug = params['slug']
            opts = tuple(sorted((k,params[k]) for k in ('faction','start','target','mode','sources','reserve','maxColor','overtime','spec','allowExotic','routeMode','fee') if k in params))
            return self.level_plan(key,ts,slug,opts)
        if path=='/api/item':
            i = int(params['id'])
            entry = book.get(i,{})
            return dict(levels=entry.get('levels',[]),variants=entry.get('variants',[]),
                        series=market.timeline(key,i,ts),dbPrice=self.items.get(i,{}).get('sell_price_copper'))
        raise ValueError('未知接口')


class Handler(BaseHTTPRequestHandler):
    def respond(self,body,mime='application/json',code=200):
        self.send_response(code)
        if len(body)>5000 and 'gzip' in self.headers.get('Accept-Encoding','') and mime!='image/png':
            body = gzip.compress(body,compresslevel=2)
            self.send_header('Content-Encoding','gzip')
        self.send_header('Content-Type',mime+('; charset=utf-8' if not mime.startswith('image/') else ''))
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','public, max-age=86400' if mime=='image/png' else 'no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        port = self.server.server_port
        host = self.headers.get('Host') or ''
        allow_ts = getattr(self.server, 'allow_tailscale', False)
        if not allow_ts:
            return host in (f'127.0.0.1:{port}', f'localhost:{port}')
        try:
            pip = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        if not (pip.is_loopback or any(pip in net for net in TS_NETS)):
            return False
        if host in (f'127.0.0.1:{port}', f'localhost:{port}'):
            return True
        if host.startswith('['):
            suffix = f']:{port}'
            if not host.endswith(suffix):
                return False
            h = host[1:-len(suffix)]
        elif ':' in host:
            h, p = host.rsplit(':', 1)
            if p != str(port):
                return False
        elif pip.is_loopback and host.endswith('.ts.net'):
            # Allow local reverse proxy such as `tailscale serve` forwarding HTTPS on 443.
            h = host
        else:
            return False
        try:
            hip = ipaddress.ip_address(h)
            return hip.is_loopback or any(hip in net for net in TS_NETS)
        except ValueError:
            return h == 'localhost' or (h.endswith('.ts.net') and bool(re.fullmatch(r'[a-zA-Z0-9.-]+', h)))

    def do_POST(self):
        host = self.headers.get('Host') or ''
        origin = self.headers.get('Origin') or ''
        origin_ok = origin == 'http://' + host or (
            getattr(self.server, 'allow_tailscale', False) and origin == 'https://' + host and host.endswith('.ts.net')
        )
        if (self.path!='/api/import' or not self.allowed() or self.headers.get('X-Goldvein-Import')!='1'
                or not origin_ok):
            return self.send_error(403)
        size=self.headers.get('Content-Length','')
        if not re.fullmatch(r'[0-9]{1,9}',size) or not 0<int(size)<=256*1024**2:
            return self.send_error(413)
        name=Path(unquote(self.headers.get('X-Filename',''))).name
        if not name.lower().endswith(('.lua','.bak')):
            return self.send_error(400)
        try:
            self.connection.settimeout(60)
            with tempfile.TemporaryDirectory(dir=market.HISTORY.parent) as tmp:
                target=Path(tmp)/'ForeverAH.lua'
                left=int(size)
                with target.open('wb') as f:
                    while left:
                        chunk=self.rfile.read(min(left,1024**2))
                        if not chunk:
                            return self.send_error(400)
                        f.write(chunk)
                        left-=len(chunk)
                result=self.server.terminal.upload(target,name)
            self.respond(json.dumps(result).encode())
        except (ConnectionError,TimeoutError):
            return
        except Exception:
            traceback.print_exc()
            self.respond(b'{"error":"import failed"}',code=500)

    def do_GET(self):
        if not self.allowed() or self.headers.get('Sec-Fetch-Site')=='cross-site' and self.path!='/':
            return self.send_error(403)
        url = urlsplit(self.path)
        icon = re.fullmatch(r'/icons/(\d{1,10}\.png)',url.path)
        try:
            if url.path in ASSETS:
                name,mime = ASSETS[url.path]
                return self.respond((WEB/name).read_bytes(),mime)
            if icon:
                file = BASE/'data'/'icons'/icon[1]
                if not file.is_file():
                    return self.respond((WEB/'logo.svg').read_bytes(),'image/svg+xml')
                return self.respond(file.read_bytes(),'image/png')
            if not url.path.startswith('/api/'):
                return self.send_error(404)
            response = self.server.terminal.route(url.path,dict(parse_qsl(url.query,max_num_fields=28)))
            self.respond(json.dumps(response,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())
        except (ValueError,KeyError,OverflowError):
            self.respond(b'{"error":"invalid request"}',code=400)
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):
            return
        except Exception:
            traceback.print_exc()
            self.respond(b'{"error":"internal error"}',code=500)

    def log_message(self,*args):
        pass


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = os.name!='nt'

    def server_bind(self):
        if os.name=='nt':
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=18765)
    parser.add_argument('--host',default=None)
    parser.add_argument('--tailscale',action='store_true')
    parser.add_argument('--open',action='store_true')
    args = parser.parse_args()
    bind = args.host or ('0.0.0.0' if args.tailscale else '127.0.0.1')
    url = f'http://127.0.0.1:{args.port}/'
    try:
        server = LocalServer((bind,args.port),Handler)
    except OSError:
        from urllib.request import build_opener, ProxyHandler
        with build_opener(ProxyHandler({})).open(url+'api/state',timeout=15) as response:
            if 'scans' in json.load(response):
                if args.open:
                    webbrowser.open(url)
                return
        raise
    server.allow_tailscale = args.tailscale
    server.terminal = Terminal()
    server.terminal.worker.start()
    note = '（已放行 Tailscale 100.64.0.0/10）' if args.tailscale else ''
    print('金脉交易台',url+note,'按 Ctrl+C 停止',flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.terminal.stop.set()
        server.terminal.worker.join()
        server.server_close()


if __name__ == '__main__':
    main()
