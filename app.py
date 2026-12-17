import os, json, sqlite3, secrets, hashlib, hmac, time, re, math, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlsplit
DB=os.getenv('DATABASE_URL'); CLOUD=bool(os.getenv('RENDER'))
if CLOUD and not DB: raise RuntimeError('Set DATABASE_URL before deployment')
if DB: import psycopg
@contextmanager
def conn():
    c=psycopg.connect(DB) if DB else sqlite3.connect(os.getenv('SQLITE_PATH','carbontrack.db'),timeout=10)
    try:
        yield c; c.commit()
    except Exception:
        c.rollback(); raise
    finally: c.close()
def sql(c,q,p=()): return c.execute(q.replace('?', '%s') if DB else q,p)
def init():
    with conn() as c:
        sql(c,'CREATE TABLE IF NOT EXISTS users (email TEXT PRIMARY KEY, password TEXT NOT NULL, data TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)')
        sql(c,'CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, email TEXT NOT NULL REFERENCES users(email), expires BIGINT NOT NULL)')
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def password(s,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.scrypt(s.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def blank(): return {'company':{'org':'','year':2026,'industry':'','boundary':''},'records':[]}
def validate(x):
    if not isinstance(x,dict): raise ValueError('資料格式錯誤')
    co=x['company']; rs=x['records']; y=int(co['year'])
    if not 1900<=y<=2100 or not isinstance(rs,list) or len(rs)>3000: raise ValueError('年度或筆數不符')
    def txt(v,n=1000):
        if not isinstance(v,str) or len(v)>n: raise ValueError('文字欄位不符')
        return v
    out={'company':{k:txt(co.get(k,'')) for k in ['org','industry','boundary']},'records':[]}; out['company']['year']=y
    ids=set()
    for r in rs:
        a={k:txt(str(r.get(k,''))) for k in ['id','scope','preset','source','period','unit','reference','evidence','remark']}
        if a['scope'] not in ['1','2','3'] or not re.fullmatch(r'(19\d\d|20\d\d|2100)-(0[1-9]|1[0-2])',a['period']) or not all(a[k].strip() for k in ['id','source','unit','reference']) or a['id'] in ids: raise ValueError('紀錄欄位不符')
        ids.add(a['id'])
        for k in ['amount','factor']:
            v=float(r[k]);
            if not math.isfinite(v) or not 0<=v<=1e15: raise ValueError('數值不符')
            a[k]=v
        out['records'].append(a)
    return out
limits={}; lock=threading.Lock()
class Handler(BaseHTTPRequestHandler):
    def send(self,status,data,kind='application/json; charset=utf-8',cookie=None):
        b=json.dumps(data,ensure_ascii=False).encode() if isinstance(data,dict) else data
        self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(b))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('X-Frame-Options','DENY'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if cookie: self.send_header('Set-Cookie',cookie)
        self.end_headers(); self.wfile.write(b)
    def token(self):
        try: return SimpleCookie(self.headers.get('Cookie',''))['ct_session'].value
        except Exception: return ''
    def user(self,c):
        t=self.token(); return sql(c,'SELECT email FROM sessions WHERE token=? AND expires>?',(digest(t),int(time.time()))).fetchone() if t else None
    def cookie(self,t,age): return f'ct_session={t}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}'+('; Secure' if CLOUD else '')
    def do_GET(self):
        try:
            p=urlsplit(self.path).path
            if p=='/': return self.send(200,Path(__file__).with_name('index.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/health':
                with conn() as c: sql(c,'SELECT 1').fetchone()
                return self.send(200,{'ok':True})
            if p=='/api/state':
                with conn() as c:
                    u=self.user(c)
                    if not u: return self.send(401,{'error':'尚未登入'})
                    r=sql(c,'SELECT data, revision FROM users WHERE email=?',(u[0],)).fetchone()
                    return self.send(200,{'email':u[0],'state':json.loads(r[0]),'revision':r[1]})
            self.send(404,{'error':'找不到頁面'})
        except Exception: self.send(503,{'error':'服務暫時無法使用'})
    def do_POST(self):
        try:
            if self.headers.get('X-CarbonTrack')!='1' or self.headers.get_content_type()!='application/json': return self.send(403,{'error':'請由網站操作'})
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=4000000: return self.send(400,{'error':'資料大小不符'})
            x=json.loads(self.rfile.read(n)); p=urlsplit(self.path).path
            if p in ['/api/login','/api/register']:
                key=self.client_address[0]; now=time.time()
                with lock:
                    for k in list(limits):
                        if now-limits[k][0]>300: del limits[k]
                    start,count=limits.get(key,(now,0)); limits[key]=(start,count+1)
                    if count>=30: return self.send(429,{'error':'操作過於頻繁，請稍後再試'})
                email=str(x.get('email','')).strip().lower(); pw=x.get('password','')
                if not re.fullmatch(r'[^\s@]{1,100}@[^\s@]{1,150}\.[^\s@]+',email) or len(email)>254 or not isinstance(pw,str) or not 10<=len(pw)<=128: raise ValueError('請輸入有效電子郵件及 10–128 字元密碼')
                with conn() as c:
                    r=sql(c,'SELECT password FROM users WHERE email=?',(email,)).fetchone()
                    if p.endswith('register'):
                        if r: return self.send(409,{'error':'此帳號無法註冊'})
                        cur=sql(c,'INSERT INTO users(email,password,data) VALUES(?,?,?) ON CONFLICT(email) DO NOTHING',(email,password(pw),json.dumps(blank())))
                        if cur.rowcount!=1: return self.send(409,{'error':'此帳號無法註冊'})
                    elif not hmac.compare_digest(password(pw,r[0].split(':')[0] if r else '00'*16),r[0] if r else 'invalid'): return self.send(401,{'error':'帳號或密碼錯誤'})
                    t=secrets.token_urlsafe(32); sql(c,'DELETE FROM sessions WHERE expires<? OR token=?',(int(now),digest(self.token())))
                    sql(c,'INSERT INTO sessions VALUES(?,?,?)',(digest(t),email,int(now)+86400*7))
                return self.send(200,{'ok':True},cookie=self.cookie(t,86400*7))
            with conn() as c:
                if p=='/api/logout':
                    sql(c,'DELETE FROM sessions WHERE token=?',(digest(self.token()),)); c.commit(); return self.send(200,{'ok':True},cookie=self.cookie('',0))
                u=self.user(c)
                if not u: return self.send(401,{'error':'請先登入'})
                if p=='/api/state':
                    data=validate(x['state']); rev=int(x['revision']); cur=sql(c,'UPDATE users SET data=?, revision=revision+1 WHERE email=? AND revision=?',(json.dumps(data,ensure_ascii=False),u[0],rev))
                    if cur.rowcount!=1: return self.send(409,{'error':'其他裝置已更新，請匯出備份後重新整理'})
                    c.commit(); return self.send(200,{'revision':rev+1})
            self.send(404,{'error':'找不到功能'})
        except (ValueError,KeyError,TypeError,OverflowError) as e: self.send(400,{'error':'輸入資料不符規格'})
        except Exception: self.send(503,{'error':'服務暫時無法使用，請重試'})
if __name__=='__main__':
    init(); ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8000'))),Handler).serve_forever()
