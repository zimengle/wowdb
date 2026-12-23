"""Validated, append-only imports from ForeverAH and Goldvein export folders."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import csv
import json
import sqlite3
import sys
import tempfile
import time
import zipfile
import zlib

import export as fah
import market
from paths import BASE

INBOX = BASE/'Inbox'
EXPORTS = BASE/'Exports'
INTERVAL = 5
PACKAGE = ('meta.json','prices.csv','auctions.csv')
BAD = ('failed','incomplete')


def files(path):
    if path.name.lower()=='meta.json':
        return [path.parent/name for name in PACKAGE]
    return [path]


def signature(path):
    return tuple((s.st_size,s.st_mtime_ns) for f in files(path) for s in (f.stat(),))


def candidates(folder):
    if not folder.is_dir():
        return
    for p in folder.rglob('*'):
        if (p.name.lower()=='meta.json' or p.suffix.lower() in ('.lua','.bak')) and p.is_file() and not p.is_symlink():
            yield p


def sources():
    for p in market.sources():
        yield p,'WTF'
    for p in candidates(INBOX):
        yield p,'Inbox'
    for p in candidates(EXPORTS):
        if p.name.lower()=='meta.json':
            yield p,'Exports'


def csv_tables(path, meta):
    # Reverse only the structure of our own three-file export. Never guess
    # a price ladder from summary data or from the order of rows in a file.
    labels=[str(meta[k]) for k in fah.LABELS]
    scan={'meta':meta,'columns':{},'items':{},'prices':{},'variants':{}}
    with (path.parent/'prices.csv').open(encoding='utf-8-sig',newline='') as f:
        reader=csv.reader(f)
        header=next(reader)
        if len(header)!=37 or header[4:6]!=['itemID','auctionCount'] or header[19]!='itemName':
            raise ValueError('prices.csv 表头异常')
        scan['columns']['prices']=header[4:19]
        scan['columns']['items']=['itemID']+header[19:]
        for row in reader:
            if len(row)!=37 or row[:4]!=labels or row[4] in scan['items']:
                raise ValueError('物品汇总重复或不属于该市场与时间')
            scan['prices'][row[4]]=row[5:19]
            scan['items'][row[4]]=row[19:]

    def read_rows():
        with (path.parent/'auctions.csv').open(encoding='utf-8-sig',newline='') as f:
            reader=csv.reader(f)
            header=next(reader)
            if len(header)!=58 or header[4:7]!=['index','itemID','variantID'] or header[20:22]!=['issue','name']:
                raise ValueError('auctions.csv 表头异常')
            scan['columns']['auctions']=header[4:21]
            scan['columns']['variants']=['variantID','itemID']+header[21:40]
            for row in reader:
                if len(row)!=58 or row[:4]!=labels:
                    raise ValueError('挂单不属于该市场与时间')
                variant=[row[5]]+row[21:40]
                if scan['variants'].setdefault(row[6],variant)!=variant:
                    raise ValueError('物品变体不一致')
                yield row[4:21]
    return scan,read_rows()


def archive(path, before):
    dest=market.HISTORY.parent/'archives'
    dest.mkdir(exist_ok=True)
    digest=sha256()
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        target=Path(tmp)/'scan.zip'
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
            for file in files(path):
                label=file.name if path.name.lower()=='meta.json' else 'ForeverAH.lua'
                with file.open('rb') as src,z.open(label,'w',force_zip64=True) as out:
                    while chunk:=src.read(1024*1024):
                        digest.update(chunk)
                        out.write(chunk)
        if before!=signature(path):
            raise ValueError('存档仍在写入，请稍后重试')
        name=digest.hexdigest()+'.zip'
        if not (dest/name).exists():
            target.replace(dest/name)
    return name


def event(db,source,filename,status,message,meta=None):
    m=meta or {}
    row=dict(at=int(time.time()),source=source,filename=filename[:160],status=status,
             market=m.get('key'),ts=m.get('observedAt'),rows=m.get('rows'),message=message[:250])
    db.execute("""INSERT INTO imports(at,source,filename,status,market,ts,rows,message)
                VALUES(:at,:source,:filename,:status,:market,:ts,:rows,:message)""",row)
    return row


def validate_meta(m,stamp):
    if not isinstance(m,dict) or not all(isinstance(v,str) for v in m.values()):
        raise ValueError('快照元数据格式错误')
    key='/'.join(m[k] for k in ('region','ruleset','realm','faction'))
    if (key!=m['key'] or m['observedAt']!=stamp or not 0<int(stamp)<=int(time.time())+3600
            or m['currency']!='copper' or not 0<int(m['rows'])<2**31):
        raise ValueError('市场、时间、行数或单位异常')
    if (not m['rows'].isdecimal() or not stamp.isdecimal() or len(key)>220
            or not m['ruleset'] or not m['faction'] or m['complete'] not in ('0','1')):
        raise ValueError('快照标识异常')


def ingest(path,source='文件',name=None,log_duplicate=True):
    path=Path(path)
    filename=name or (path.parent.name if path.name.lower()=='meta.json' else path.name)
    results=[]
    archived=None
    with closing(market.connect()) as db:
        try:
            before=signature(path)
            csv_input=path.name.lower()=='meta.json'
            if csv_input:
                m=json.loads(path.read_text(encoding='utf-8-sig'))
                scans={m['observedAt']:{'meta':m}}
            else:
                scans=fah.parse_tables(path)
            for stamp,scan in scans.items():
                m=scan['meta']
                try:
                    validate_meta(m,stamp)
                    key=(m['key'],int(stamp))
                    if m['complete']!='1':
                        with db:
                            results.append(event(db,source,filename,'incomplete','不完整快照，跳过',m))
                        continue
                    old=db.execute("""SELECT s.meta,a.filename FROM scans s LEFT JOIN archives a
                        USING(market,ts) WHERE s.market=? AND s.ts=?""",key).fetchone()
                    if old:
                        existing=json.loads(old[0])
                        if any(existing[k]!=m[k] for k in ('rows','quantity','itemCount','buyoutCount')):
                            raise ValueError('相同市场和时间的统计冲突，未覆盖原记录')
                        if old[1] and (market.HISTORY.parent/'archives'/old[1]).is_file():
                            if log_duplicate:
                                with db:
                                    results.append(event(db,source,filename,'duplicate','同市场同一快照，已去重',m))
                            else:
                                results.append(dict(at=int(time.time()),source=source,filename=filename[:160],
                                                    status='duplicate',market=m.get('key'),ts=m.get('observedAt'),
                                                    rows=m.get('rows'),message='同市场同一快照，已去重'))
                            continue
                    rows=None
                    if csv_input:
                        scan,rows=csv_tables(path,m)
                    book=market.read_book(files(path)[-1],stamp,scan,rows)
                    if old:
                        previous=db.execute('SELECT payload FROM scans WHERE market=? AND ts=?',key).fetchone()[0]
                        if book!=json.loads(zlib.decompress(previous)):
                            raise ValueError('同一市场与时间的原始行情与历史库不一致，保留原记录')
                    if signature(path)!=before:
                        raise ValueError('文件在导入时发生变化')
                    if not archived:
                        archived=archive(path,before)
                    payload=zlib.compress(json.dumps(book,ensure_ascii=False,separators=(',',':')).encode(),3)
                    with db:
                        inserted=db.execute("INSERT OR IGNORE INTO scans VALUES(?,?,?,?)",
                                            (*key,json.dumps(m),payload)).rowcount
                        if inserted:
                            db.executemany("INSERT INTO history VALUES(?,?,?,?,?,?)",
                                ((key[0],r['id'],key[1],r['low'],r['median'],r['units']) for r in book.values()))
                        db.execute("INSERT OR REPLACE INTO archives VALUES(?,?,?)",(*key,archived))
                        result=event(db,source,filename,'added' if inserted else 'archived',
                                     '已保存快照与原始文件' if inserted else '已补存原始文件',m)
                    results.append(result)
                except (ValueError,KeyError,IndexError,TypeError,OverflowError,StopIteration,csv.Error) as exc:
                    with db:
                        results.append(event(db,source,filename,'failed','校验失败，'+str(exc)))
        except (ValueError,KeyError,IndexError,TypeError,OverflowError,RecursionError,OSError,sqlite3.Error) as exc:
            message='文件未写完或导出包缺少文件' if isinstance(exc,OSError) else str(exc)
            with db:
                results.append(event(db,source,filename,'failed',message))
    return results


def summary(events):
    return (sum(e['status']=='added' for e in events),
            list(dict.fromkeys(e['filename']+' · '+e['message'] for e in events if e['status'] in BAD)))


def recent(limit=40):
    with closing(market.connect()) as db:
        db.row_factory=sqlite3.Row
        logs=[dict(row) for row in db.execute('SELECT * FROM imports ORDER BY id DESC LIMIT ?',(limit,))]
        archives=db.execute('SELECT count(*) FROM archives').fetchone()[0]
    return dict(logs=logs,archived=archives)


class Monitor:
    """Scan all accounts independently. Retry a file that was still being written."""
    def __init__(self):
        self.seen={}
        self.pending={}
        self.errors={}
        self.checked=0
        self.retry={}
        INBOX.mkdir(exist_ok=True)

    def poll(self,force=False,log_duplicate=None):
        if log_duplicate is None:
            log_duplicate=force
        results=[]
        current=dict(sources())
        for p in set(self.seen)|set(self.pending)|set(self.errors):
            if p not in current:
                for table in (self.seen,self.pending,self.errors,self.retry):
                    table.pop(p,None)
        for path,source in current.items():
            try:
                sig=signature(path)
            except OSError:
                sig=()
            if not force:
                if self.seen.get(path)==sig and time.time()<self.retry.get(path,float('inf')):
                    self.pending.pop(path,None)
                    continue
                if self.pending.get(path)!=sig:
                    self.pending[path]=sig
                    continue
            events=ingest(path,source,log_duplicate=log_duplicate)
            results.extend(events)
            self.seen[path]=sig
            self.pending.pop(path,None)
            self.errors[path]=summary(events)[1]
            if any(r['status']=='failed' for r in events):
                self.retry[path]=time.time()+300
            else:
                self.retry.pop(path,None)
        self.checked=int(time.time())
        return results

    @property
    def notes(self):
        return [s for values in self.errors.values() for s in values]


def main():
    market.initialize()
    if len(sys.argv)>1:
        paths=set()
        for arg in sys.argv[1:]:
            path=Path(arg)
            if path.is_dir():
                paths.update(candidates(path))
            elif path.name in PACKAGE:
                paths.add(path.parent/'meta.json')
            else:
                paths.add(path)
        results=[r for p in sorted(paths) for r in ingest(p,'批量导入')]
    else:
        results=Monitor().poll(force=True)
    for r in results:
        print(r['filename'],r['message'],r['market'] or '',r['ts'] or '')
    print(f'新增 {summary(results)[0]} 份，库内共 {len(market.scans())} 份')
    return int(any(r['status'] in BAD for r in results))


if __name__=='__main__':
    raise SystemExit(main())
