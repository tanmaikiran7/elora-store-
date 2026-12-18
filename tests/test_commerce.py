import io
import os
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor

from commerce import Commerce, Database, digest

ORIGIN="http://127.0.0.1:8000"
PW="local-test-password-123"
ADMIN="operator@example.test"
PRODUCT=("test-product","Local test item","Rings","ring.jpg","Synthetic fixture",120000,2)

class Client:
    def __init__(self,app,address="127.0.0.1"):
        self.app=app
        self.cookie=""
        self.csrf=""
        self.address=address
    def call(self,path,data=None,csrf=True,origin=ORIGIN):
        body=json.dumps(data).encode() if data is not None else b""
        p,_,query=path.partition("?")
        env=dict(REQUEST_METHOD="POST" if data is not None else "GET",PATH_INFO=p,QUERY_STRING=query,
                 CONTENT_TYPE="application/json",CONTENT_LENGTH=str(len(body)),HTTP_ORIGIN=origin,
                 HTTP_COOKIE=self.cookie,HTTP_X_CSRF=self.csrf if csrf else "",REMOTE_ADDR=self.address,
                 **{"wsgi.input":io.BytesIO(body)})
        captured={}
        def start(status,headers):
            captured["status"]=int(status.split()[0])
            captured["headers"]=dict(headers)
        result=self.app(env,start)
        try:
            raw=b"".join(result)
        finally:
            if hasattr(result,"close"): result.close()
        cookie=captured["headers"].get("Set-Cookie")
        if cookie is not None: self.cookie=cookie.split(";")[0]
        content=captured["headers"].get("Content-Type","")
        payload=json.loads(raw) if content.startswith("application/json") else raw
        if isinstance(payload,dict) and "csrf" in payload:
            self.csrf=payload["csrf"]
        return captured["status"],payload,captured["headers"]
    def register(self,email="test@example.test"):
        return self.call("/api/register",{"email":email,"name":"Test Buyer","password":PW})
    def login(self,email,pw=PW):
        return self.call("/api/login",{"email":email,"password":pw})

def isolated_test_db(test):
    """Only opt into a disposable local PostgreSQL named elora_test."""
    url=os.getenv("ELORA_TEST_DATABASE_URL","")
    if not url:
        tmp=tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        return Database(path=Path(tmp.name)/"test.db")
    parts=urlparse(url)
    if parts.hostname not in ("localhost","127.0.0.1","::1") or parts.path!="/elora_test":
        raise RuntimeError("Tests require a disposable localhost elora_test database, never production")
    schema="elora_test_"+secrets.token_hex(8)
    db=Database(url=url,schema=schema)
    def cleanup():
        with db.connect() as c:
            c.execute("DROP SCHEMA IF EXISTS "+schema+" CASCADE")
    test.addCleanup(cleanup)
    return db

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.db=isolated_test_db(self)
        self.app=Commerce(self.db,ORIGIN,local=True,orders=True,admin_email=ADMIN,admin_password=PW)
        self.app.initialize()
        with self.db.transaction(write=True) as c:
            self.db.execute(c,"INSERT INTO products(id,name,category,image,description,price,stock) VALUES(?,?,?,?,?,?,?)",PRODUCT)
        self.client=Client(self.app)
    def test_catalog_health_and_frontend(self):
        self.assertEqual(self.client.call("/health")[0],200)
        self.assertEqual(self.client.call("/api/products")[1][0]["id"],PRODUCT[0])
        self.assertEqual(self.client.call("/api/me")[1],None)
        status,page,_=self.client.call("/")
        self.assertEqual(status,200);self.assertIn(b"/commerce.js",page);self.assertNotIn(b"/preview.js",page)
        self.assertEqual(self.client.call("/app.py")[0],404)
    def test_registration_password_and_session_hash(self):
        status,user,headers=self.client.register()
        self.assertEqual(status,200);self.assertEqual(user["role"],"customer")
        self.assertNotIn("password",user)
        self.assertIn("HttpOnly",headers["Set-Cookie"])
        self.assertIn("SameSite=Strict",headers["Set-Cookie"])
        token=self.client.cookie.split("=",1)[1]
        with self.db.transaction() as c:
            row=self.db.execute(c,"SELECT password FROM users WHERE email=?",("test@example.test",)).fetchone()
            self.assertNotEqual(row["password"],PW)
            stored=self.db.execute(c,"SELECT token_hash FROM sessions").fetchone()["token_hash"]
            self.assertEqual(stored,digest(token))
            self.assertNotEqual(stored,token)
        self.assertEqual(self.client.call("/api/me")[1]["id"],user["id"])
        self.assertEqual(self.client.register()[0],409)
    def test_login_logout_and_session_rotation(self):
        self.client.register()
        old=self.client.cookie
        self.assertEqual(self.client.login("test@example.test")[0],200)
        self.assertNotEqual(old,self.client.cookie)
        other=Client(self.app);other.cookie=old
        self.assertIsNone(other.call("/api/me")[1])
        self.assertEqual(self.client.call("/api/logout",{})[0],200)
        self.assertIsNone(self.client.call("/api/me")[1])
    def test_auth_csrf_and_origin(self):
        self.assertEqual(self.client.call("/api/cart")[0],401)
        self.assertEqual(self.client.call("/api/register",{"email":"test@example.test","name":"Test","password":PW},origin="https://elsewhere.example")[0],403)
        self.client.register()
        d={"pid":PRODUCT[0],"qty":1}
        self.assertEqual(self.client.call("/api/cart",d,csrf=False)[0],403)
        self.client.csrf="non-ascii-π"
        self.assertEqual(self.client.call("/api/cart",d)[0],403)
        self.client.call("/api/me")
        self.assertEqual(self.client.call("/api/cart",d)[0],200)
    def test_customer_isolation_admin_permissions(self):
        self.client.register()
        self.client.call("/api/cart",{"pid":PRODUCT[0],"qty":1})
        self.client.call("/api/wishlist",{"pid":PRODUCT[0]})
        other=Client(self.app);other.register("other@example.test")
        self.assertEqual(other.call("/api/cart")[1],[])
        self.assertEqual(other.call("/api/wishlist")[1],[])
        self.assertEqual(other.call("/api/admin/data")[0],403)
        admin=Client(self.app);self.assertEqual(admin.login(ADMIN)[0],200)
        self.assertEqual(admin.call("/api/admin/data")[0],200)
    def order(self,client,request_id=None,qty=1):
        self.assertEqual(client.call("/api/cart",{"pid":PRODUCT[0],"qty":qty})[0],200)
        d={"request_id":request_id or secrets.token_urlsafe(18),"address":"Synthetic test address 12345","phone":"0000000000","payment":"COD"}
        return d,client.call("/api/checkout",d)
    def test_order_stock_isolation_idempotency_and_review_gating(self):
        self.client.register()
        d,(status,order,_)=self.order(self.client)
        self.assertEqual(status,200); self.assertEqual(order["total"],120000)
        self.assertEqual(self.client.call("/api/checkout",d)[1],order)
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],1)
        self.assertEqual(self.client.call("/api/cart")[1],[])
        self.assertEqual(len(self.client.call("/api/orders")[1]),1)
        self.assertEqual(self.client.call("/api/review",{"pid":PRODUCT[0],"rating":5,"body":"Test"})[0],403)
        other=Client(self.app);other.register("other@example.test")
        self.assertEqual(other.call("/api/orders")[1],[])
        admin=Client(self.app);admin.login(ADMIN)
        for state in ["Confirmed","Packed","Shipped","Delivered"]:
            self.assertEqual(admin.call("/api/admin/order",{"id":order["id"],"status":state})[0],200)
        self.assertEqual(self.client.call("/api/review",{"pid":PRODUCT[0],"rating":5,"body":"Test"})[0],200)
    def test_admin_cancel_restores_stock_once(self):
        self.client.register()
        _,(status,order,_)=self.order(self.client,qty=2)
        self.assertEqual(status,200)
        admin=Client(self.app);admin.login(ADMIN)
        self.assertEqual(admin.call("/api/admin/order",{"id":order["id"],"status":"Cancelled"})[0],200)
        self.assertEqual(admin.call("/api/admin/order",{"id":order["id"],"status":"Cancelled"})[0],409)
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],2)
    def test_order_disabled(self):
        app=Commerce(self.db,ORIGIN,local=True,orders=False)
        client=Client(app);client.register()
        self.assertFalse(client.call("/api/config")[1]["orders_enabled"])
        self.assertEqual(client.call("/api/checkout",{})[0],403)
    def test_rate_limit(self):
        for _ in range(8):
            self.assertEqual(self.client.login("wrong@example.test")[0],401)
        self.assertEqual(self.client.login("wrong@example.test")[0],429)
    def test_concurrent_checkout_no_oversell(self):
        self.client.register()
        other=Client(self.app);other.register("other@example.test")
        for c in [self.client,other]:
            self.assertEqual(c.call("/api/cart",{"pid":PRODUCT[0],"qty":2})[0],200)
        def buy(c):
            return c.call("/api/checkout",{"request_id":secrets.token_urlsafe(18),"address":"Synthetic test address 12345","phone":"0000000000","payment":"COD"})[0]
        with ThreadPoolExecutor(2) as ex:
            results=list(ex.map(buy,[self.client,other]))
        self.assertEqual(sorted(results),[200,409])
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],0)

if __name__=="__main__":
    unittest.main()
