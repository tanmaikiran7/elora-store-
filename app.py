import os, sqlite3, secrets, hashlib, hmac, json, re, html
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from http.cookies import SimpleCookie
ROOT=Path(__file__).resolve().parent
DB=Path(os.getenv('ELORA_DB',str(ROOT/'store.db')))
CATS=['Bracelets','Necklaces','Rings','Earrings','Collections']
STATES=['Placed','Confirmed','Packed','Shipped','Delivered','Cancelled']
SEED=[('heritage','Heritage Engraved Bracelet','Bracelets','bracelet.jpg','Intricate engraved silver-tone bracelet.',149900,12),('signature','Signature Accessories Collection','Collections','collection.png','Coordinated statement accessories.',299900,8),('pendant','Obsidian-Tone Pendant','Necklaces','pendant.jpg','Black geometric pendant with silver-tone chain.',89900,20),('ring','Signature Chain Ring','Rings','ring.jpg','Chain-inspired detailing.',59900,15),('hoops','Polished Hoop Earrings','Earrings','hoops.jpg','Minimal silver-tone hoops.',49900,15),('curb','Classic Curb Bracelet','Bracelets','curb.jpg','Polished interlocking links.',99900,15)]
def conn():
 c=sqlite3.connect(DB,timeout=10);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
def password(p,s=None):
 s=s or secrets.token_hex(16);return s+':'+hashlib.scrypt(p.encode(),salt=bytes.fromhex(s),n=16384,r=8,p=1).hex()
def init():
 with conn() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,name TEXT,password TEXT,role TEXT DEFAULT 'customer');CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,uid INTEGER REFERENCES users(id),csrf TEXT,expires INTEGER);CREATE TABLE IF NOT EXISTS products(id TEXT PRIMARY KEY,name TEXT,category TEXT,image TEXT,description TEXT,price INTEGER,stock INTEGER,active INTEGER DEFAULT 1);CREATE TABLE IF NOT EXISTS cart(uid INTEGER,pid TEXT,qty INTEGER,PRIMARY KEY(uid,pid));CREATE TABLE IF NOT EXISTS wishlist(uid INTEGER,pid TEXT,PRIMARY KEY(uid,pid));CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY,uid INTEGER,address TEXT,total INTEGER,status TEXT,payment TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);CREATE TABLE IF NOT EXISTS items(oid INTEGER,pid TEXT,name TEXT,price INTEGER,qty INTEGER);CREATE TABLE IF NOT EXISTS reviews(uid INTEGER,pid TEXT,rating INTEGER,body TEXT,PRIMARY KEY(uid,pid));CREATE TABLE IF NOT EXISTS coupons(code TEXT PRIMARY KEY,percent INTEGER,active INTEGER);CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);''')
  if not c.execute("SELECT 1 FROM meta WHERE key='seed'").fetchone():
   c.executemany('INSERT INTO products(id,name,category,image,description,price,stock) VALUES(?,?,?,?,?,?,?)',SEED);c.execute("INSERT INTO coupons VALUES('ELORA10',10,1)");c.execute("INSERT INTO meta VALUES('seed','1')")
  if not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
   p=os.getenv('ELORA_ADMIN_PASSWORD') or secrets.token_urlsafe(15);c.execute('INSERT INTO users(email,name,password,role) VALUES(?,?,?,?)',(os.getenv('ELORA_ADMIN_EMAIL','admin@elora.local'),'Store administrator',password(p),'admin'));print('Initial admin password:',p,flush=True)
def rows(c,q,*a):return [dict(r) for r in c.execute(q,a)]
class Error(Exception):pass
class Handler(BaseHTTPRequestHandler):
 def sendj(self,data,status=200,cookie=None):
  b=json.dumps(data).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');
  if cookie:self.send_header('Set-Cookie',cookie)
  self.end_headers();self.wfile.write(b)
 def do_GET(self):self.handle_request()
 def do_POST(self):self.handle_request()
 def handle_request(self):
  import time,mimetypes
  path=urlparse(self.path).path
  if not path.startswith('/api/'):
   if self.command!='GET':return self.sendj({'error':'Not found'},404)
   f=(ROOT/'static'/('index.html' if path=='/' else path.lstrip('/'))).resolve()
   if not f.is_relative_to(ROOT/'static') or not f.is_file():return self.sendj({'error':'Not found'},404)
   self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(f)[0] or 'application/octet-stream');self.send_header('Content-Length',str(f.stat().st_size));self.send_header('X-Content-Type-Options','nosniff');self.end_headers();
   with f.open('rb') as s:
    import shutil;shutil.copyfileobj(s,self.wfile)
   return
  try:
   with conn() as c:
    cookie=SimpleCookie(self.headers.get('Cookie',''));token=cookie['elora'].value if 'elora' in cookie else '';u=c.execute('SELECT users.id,email,name,role,csrf FROM sessions JOIN users ON uid=users.id WHERE token=? AND expires>?',(token,int(time.time()))).fetchone();uid=u['id'] if u else None
    d={};post=self.command=='POST'
    if post:
     n=int(self.headers.get('Content-Length','0'))
     if n>100000:raise Error('Request too large')
     d=json.loads(self.rfile.read(n) or b'{}')
     if not isinstance(d,dict):raise Error('Invalid request')
     if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise Error('JSON required')
     if path not in ['/api/login','/api/register'] and (not u or not hmac.compare_digest(self.headers.get('X-CSRF',''),u['csrf'])):raise Error('Sign in required or session expired')
    if path=='/api/products' and not post:return self.sendj(rows(c,'SELECT p.*, (SELECT AVG(rating) FROM reviews WHERE pid=p.id) rating,(SELECT COUNT(*) FROM reviews WHERE pid=p.id) review_count FROM products p WHERE active=1'))
    if path=='/api/me' and not post:return self.sendj(dict(u) if u else None)
    if path in ['/api/login','/api/register'] and post:
     email=str(d.get('email','')).strip().lower();pw=str(d.get('password',''))
     if len(email)>254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or not 10<=len(pw)<=128:raise Error('Enter a valid email and a password of 10–128 characters')
     if path.endswith('register'):
      name=str(d.get('name','')).strip()[:80]
      if not name:raise Error('Name required')
      try:c.execute('INSERT INTO users(email,name,password) VALUES(?,?,?)',(email,name,password(pw)))
      except sqlite3.IntegrityError:raise Error('Email already registered')
     user=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
     if not user or not hmac.compare_digest(user['password'],password(pw,user['password'].split(':')[0])):raise Error('Invalid email or password')
     t=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24);c.execute('DELETE FROM sessions WHERE expires<? OR token=?',(int(time.time()),token));c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(t,user['id'],csrf,int(time.time())+86400));c.commit();return self.sendj({'id':user['id'],'name':user['name'],'email':email,'role':user['role'],'csrf':csrf},cookie='elora='+t+'; HttpOnly; SameSite=Strict; Path=/; Max-Age=86400'+('; Secure' if os.getenv('ELORA_HTTPS')=='1' else ''))
    if path=='/api/reviews' and not post:return self.sendj(rows(c,'SELECT reviews.rating,reviews.body,users.name FROM reviews JOIN users ON users.id=uid WHERE pid=?',parse_qs(urlparse(self.path).query).get('pid',[''])[0]))
    if not u:raise Error('Please sign in first')
    if path=='/api/logout' and post:c.execute('DELETE FROM sessions WHERE token=?',(token,));c.commit();return self.sendj({},cookie='elora=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict')
    if path=='/api/cart':
     if post:
      pid=str(d.get('pid'));qty=int(d.get('qty',0));p=c.execute('SELECT stock FROM products WHERE id=? AND active=1',(pid,)).fetchone()
      if qty<0 or qty>99 or (qty and (not p or qty>p['stock'])):raise Error('Quantity exceeds available stock')
      if qty:c.execute('INSERT INTO cart VALUES(?,?,?) ON CONFLICT(uid,pid) DO UPDATE SET qty=excluded.qty',(uid,pid,qty))
      else:c.execute('DELETE FROM cart WHERE uid=? AND pid=?',(uid,pid))
     c.commit();return self.sendj(rows(c,'SELECT p.*,cart.qty FROM cart JOIN products p ON p.id=pid WHERE uid=?',uid))
    if path=='/api/wishlist':
     if post:
      pid=str(d.get('pid'));p=c.execute('SELECT 1 FROM products WHERE id=? AND active=1',(pid,)).fetchone()
      if not p:raise Error('Product unavailable')
      if c.execute('SELECT 1 FROM wishlist WHERE uid=? AND pid=?',(uid,pid)).fetchone():c.execute('DELETE FROM wishlist WHERE uid=? AND pid=?',(uid,pid))
      else:c.execute('INSERT INTO wishlist VALUES(?,?)',(uid,pid))
     c.commit();return self.sendj(rows(c,'SELECT p.* FROM wishlist JOIN products p ON p.id=pid WHERE uid=? AND active=1',uid))
    if path in ['/api/quote','/api/checkout'] and post:
     c.execute('BEGIN IMMEDIATE');items=rows(c,'SELECT p.*,cart.qty FROM cart JOIN products p ON p.id=pid WHERE uid=?',uid)
     if not items or any(not p['active'] or p['qty']>p['stock'] for p in items):raise Error('Bag empty or stock changed')
     subtotal=sum(p['price']*p['qty'] for p in items);code=str(d.get('coupon','')).upper().strip();cp=c.execute('SELECT percent FROM coupons WHERE code=? AND active=1',(code,)).fetchone();
     if code and not cp:raise Error('Invalid coupon')
     discount=subtotal*(cp['percent'] if cp else 0)//100;shipping=0 if subtotal>=100000 else 4900;total=subtotal-discount+shipping
     if path.endswith('quote'):return self.sendj(dict(subtotal=subtotal,discount=discount,shipping=shipping,total=total))
     address=str(d.get('address','')).strip();phone=str(d.get('phone','')).strip()
     if len(address)<15 or len(address)>500 or not re.fullmatch(r'[0-9+ ()-]{10,18}',phone):raise Error('Complete delivery address and phone required')
     if d.get('payment')!='COD':raise Error('Only demo COD is enabled')
     oid=c.execute('INSERT INTO orders(uid,address,total,status,payment) VALUES(?,?,?,?,?)',(uid,address+' | '+phone,total,'Placed','Demo COD')).lastrowid
     for p in items:c.execute('INSERT INTO items VALUES(?,?,?,?,?)',(oid,p['id'],p['name'],p['price'],p['qty']));c.execute('UPDATE products SET stock=stock-? WHERE id=?',(p['qty'],p['id']))
     c.execute('DELETE FROM cart WHERE uid=?',(uid,));c.commit();return self.sendj({'id':oid,'total':total})
    if path=='/api/orders' and not post:
     orders=rows(c,'SELECT * FROM orders WHERE uid=? ORDER BY id DESC',uid)
     for o in orders:o['items']=rows(c,'SELECT * FROM items WHERE oid=?',o['id'])
     return self.sendj(orders)
    if path=='/api/review' and post:
     pid=str(d.get('pid'));rating=int(d.get('rating',0));body=str(d.get('body','')).strip()[:500]
     if not 1<=rating<=5 or not body:raise Error('Review and rating required')
     if not c.execute("SELECT 1 FROM orders JOIN items ON orders.id=oid WHERE uid=? AND pid=? AND status='Delivered'",(uid,pid)).fetchone():raise Error('Only delivered purchases can be reviewed')
     c.execute('INSERT INTO reviews VALUES(?,?,?,?) ON CONFLICT(uid,pid) DO UPDATE SET rating=excluded.rating,body=excluded.body',(uid,pid,rating,body));c.commit();return self.sendj({})
    if path.startswith('/api/admin/'):
     if u['role']!='admin':return self.sendj({'error':'Forbidden'},403)
     if path.endswith('/data') and not post:return self.sendj({'products':rows(c,'SELECT * FROM products'),'orders':rows(c,'SELECT orders.*,users.email FROM orders JOIN users ON uid=users.id ORDER BY orders.id DESC'),'customers':rows(c,"SELECT id,name,email FROM users WHERE role='customer'"),'coupons':rows(c,'SELECT * FROM coupons')})
     if path.endswith('/product') and post:
      pid=str(d.get('id','')).strip() or secrets.token_hex(6);name=str(d.get('name','')).strip()[:120];cat=d.get('category');price=int(d.get('price',0));stock=int(d.get('stock',0));img=str(d.get('image',''));desc=str(d.get('description',''))[:1000];active=int(bool(d.get('active')))
      if not re.fullmatch('[a-zA-Z0-9_-]{1,60}',pid) or not name or cat not in CATS or not 0<price<=100000000 or not 0<=stock<=100000 or not re.fullmatch(r'[\w.-]+\.(jpg|png|jpeg|webp)',img) or not (ROOT/'static/assets'/img).is_file():raise Error('Invalid product fields or image filename')
      c.execute('INSERT INTO products VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,category=excluded.category,image=excluded.image,description=excluded.description,price=excluded.price,stock=excluded.stock,active=excluded.active',(pid,name,cat,img,desc,price,stock,active))
     elif path.endswith('/order') and post:
      oid=int(d.get('id'));status=d.get('status');c.execute('BEGIN IMMEDIATE');o=c.execute('SELECT status FROM orders WHERE id=?',(oid,)).fetchone()
      if not o or status not in STATES or o['status'] in ['Cancelled','Delivered'] or (status!='Cancelled' and STATES.index(status)!=STATES.index(o['status'])+1):raise Error('Invalid status transition')
      if status=='Cancelled':
       for item in rows(c,'SELECT * FROM items WHERE oid=?',oid):c.execute('UPDATE products SET stock=stock+? WHERE id=?',(item['qty'],item['pid']))
      c.execute('UPDATE orders SET status=? WHERE id=?',(status,oid))
     elif path.endswith('/coupon') and post:
      code=str(d.get('code','')).upper();percent=int(d.get('percent',0));
      if not re.fullmatch('[A-Z0-9]{3,20}',code) or not 1<=percent<=90:raise Error('Invalid coupon')
      c.execute('INSERT INTO coupons VALUES(?,?,?) ON CONFLICT(code) DO UPDATE SET percent=excluded.percent,active=excluded.active',(code,percent,int(bool(d.get('active')))))
     else:return self.sendj({'error':'Not found'},404)
     c.commit();return self.sendj({})
    return self.sendj({'error':'Not found'},404)
  except (Error,ValueError,TypeError,KeyError) as e:return self.sendj({'error':str(e) or 'Invalid request'},400)
  except Exception as e:print(type(e).__name__,str(e),flush=True);return self.sendj({'error':'Server error'},500)
if __name__=='__main__':
 init();host=os.getenv('ELORA_HOST','127.0.0.1');port=int(os.getenv('PORT','8000'));print(f'Open http://{host}:{port}',flush=True);ThreadingHTTPServer((host,port),Handler).serve_forever()
