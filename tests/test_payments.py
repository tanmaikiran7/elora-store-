"""Razorpay flow tests with a fake provider; no external calls or money."""
import hashlib
import hmac
import io
import json
import secrets
import tempfile
import time
import unittest
from pathlib import Path

from commerce import Commerce,Database
from gateway import Razorpay,GatewayError
from test_commerce import Client,ORIGIN,PW,ADMIN,PRODUCT,isolated_test_db

class FakeRazorpay(Razorpay):
    def __init__(self):
        super().__init__("rzp_test_mockkey","synthetic-secret","synthetic-webhook-secret","test")
        self.created={}
        self.payments={}
        self.fail_creation=False

    def create_order(self,amount,receipt):
        if self.fail_creation:
            raise GatewayError("Synthetic provider timeout")
        order_id="order_"+secrets.token_hex(8)
        order={"id":order_id,"amount":amount,"currency":"INR"}
        self.created[order_id]=order
        return order

    def pay(self,order,status="captured",amount=None):
        pid="pay_"+secrets.token_hex(8)
        value={"id":pid,"order_id":order["gateway_order"],"amount":order["total"] if amount is None else amount,
               "currency":"INR","status":status,"captured":status=="captured","amount_refunded":0}
        self.payments[pid]=value
        return pid

    def fetch_payment(self,pid):
        return self.payments[pid].copy()

    def confirmation(self,order,pid):
        sig=hmac.new(self.key_secret.encode(),(order["gateway_order"]+"|"+pid).encode(),hashlib.sha256).hexdigest()
        return {"id":order["id"],"razorpay_order_id":order["gateway_order"],"razorpay_payment_id":pid,"razorpay_signature":sig}

class PaymentTests(unittest.TestCase):
    def setUp(self):
        self.db=isolated_test_db(self)
        self.gateway=FakeRazorpay()
        self.app=Commerce(self.db,ORIGIN,local=True,gateway=self.gateway,admin_email=ADMIN,admin_password=PW)
        self.app.initialize()
        with self.db.transaction(write=True) as c:
            self.db.execute(c,"INSERT INTO products(id,name,category,image,description,price,stock) VALUES(?,?,?,?,?,?,?)",PRODUCT)
        self.client=Client(self.app)
        self.client.register()
        self.client.call("/api/cart",{"pid":PRODUCT[0],"qty":1})

    def data(self):
        return {"request_id":secrets.token_urlsafe(18),"address":"Synthetic local testing address 12345",
                "phone":"0000000000","payment":"RAZORPAY","amount":1}
    def start(self,data=None):
        d=data or self.data()
        status,order,_=self.client.call("/api/payments/start",d)
        self.assertEqual(status,200)
        self.assertEqual(order["total"],120000)
        return order
    def webhook(self,pid,event_id=None,bad=False,event="payment.captured"):
        entity=self.gateway.payments[pid]
        body=json.dumps({"event":event,"payload":{"payment":{"entity":entity},
              "refund":{"entity":{"payment_id":pid}}}},separators=(",",":")).encode()
        sig=hmac.new(self.gateway.webhook_secret.encode(),body,hashlib.sha256).hexdigest()
        env={"REQUEST_METHOD":"POST","PATH_INFO":"/api/webhooks/razorpay","CONTENT_TYPE":"application/json",
             "CONTENT_LENGTH":str(len(body)),"HTTP_X_RAZORPAY_EVENT_ID":event_id or secrets.token_hex(16),
             "HTTP_X_RAZORPAY_SIGNATURE":"0"*64 if bad else sig,"wsgi.input":io.BytesIO(body)}
        cap={}
        def respond(status,headers): cap["status"]=int(status.split()[0])
        out=b"".join(self.app(env,respond))
        return cap["status"],json.loads(out)
    def order(self):
        return self.client.call("/api/orders")[1][0]

    def test_test_mode_separate_and_price_server_calculated(self):
        config=self.client.call("/api/config")[1]
        self.assertEqual(config["payment_methods"],["RAZORPAY"]);self.assertEqual(config["payment_mode"],"test")
        self.assertEqual(self.client.call("/api/checkout",{"payment":"COD"})[0],403)
        order=self.start()
        self.assertEqual(self.gateway.created[order["gateway_order"]]["amount"],120000)
        self.assertEqual(self.order()["status"],"Awaiting payment")
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],1)
        self.assertNotIn("synthetic-secret",json.dumps(order))

    def test_duplicate_start_reuses_order_and_blocks_second_pending(self):
        data=self.data();first=self.start(data);second=self.start(data)
        self.assertEqual(first["gateway_order"],second["gateway_order"]);self.assertEqual(len(self.gateway.created),1)
        self.client.call("/api/cart",{"pid":PRODUCT[0],"qty":1})
        self.assertEqual(self.client.call("/api/payments/start",self.data())[0],409)

    def test_verify_requires_auth_signature_amount_and_capture(self):
        order=self.start()
        pid=self.gateway.pay(order,status="authorized")
        d=self.gateway.confirmation(order,pid)
        self.assertEqual(self.client.call("/api/payments/verify",d)[0],409)
        bad=dict(d,razorpay_signature="0"*64)
        self.assertEqual(self.client.call("/api/payments/verify",bad)[0],403)
        another=Client(self.app);another.register("other@example.test")
        self.assertEqual(another.call("/api/payments/verify",d)[0],404)
        self.assertEqual(another.call("/api/payments/resume",{"id":order["id"]})[0],409)
        otherpid=self.gateway.pay(order,amount=1)
        self.assertEqual(self.client.call("/api/payments/verify",self.gateway.confirmation(order,otherpid))[0],409)
        self.assertEqual(self.order()["status"],"Awaiting payment")
        self.gateway.payments[pid].update(status="captured",captured=True)
        self.assertEqual(self.client.call("/api/payments/verify",d)[1]["state"],"paid")
        self.assertEqual(self.client.call("/api/payments/verify",d)[1]["state"],"paid")
        self.assertEqual(self.order()["status"],"Placed")

    def test_webhook_signature_and_idempotency(self):
        order=self.start();pid=self.gateway.pay(order)
        self.assertEqual(self.webhook(pid,bad=True)[0],403)
        self.assertEqual(self.order()["status"],"Awaiting payment")
        self.assertEqual(self.webhook(pid,event_id="same-event")[0],200)
        self.assertTrue(self.webhook(pid,event_id="same-event")[1]["duplicate"])
        self.assertEqual(self.order()["status"],"Placed")
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],1)

    def test_late_capture_after_expiry_never_fulfills(self):
        order=self.start()
        with self.db.transaction(write=True) as c:
            self.db.execute(c,"UPDATE payment_intents SET expires=? WHERE oid=?",(int(time.time())-1,order["id"]))
        self.assertEqual(self.client.call("/api/payments/resume",{"id":order["id"]})[0],409)
        self.assertEqual(self.order()["status"],"Payment expired")
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],2)
        pid=self.gateway.pay(order)
        self.assertEqual(self.webhook(pid)[0],200)
        self.assertEqual(self.order()["status"],"Payment review")
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],2)

    def test_gateway_timeout_rolls_back_order_and_stock(self):
        self.gateway.fail_creation=True
        self.assertEqual(self.client.call("/api/payments/start",self.data())[0],502)
        self.assertEqual(self.client.call("/api/orders")[1],[])
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],2)
        self.assertEqual(self.client.call("/api/cart")[1][0]["qty"],1)

    def test_admin_cannot_fulfill_unpaid_or_cancel_paid_without_refund(self):
        admin=Client(self.app);admin.login(ADMIN);order=self.start()
        self.assertEqual(admin.call("/api/admin/order",{"id":order["id"],"status":"Confirmed"})[0],409)
        pid=self.gateway.pay(order);self.webhook(pid)
        self.assertEqual(admin.call("/api/admin/order",{"id":order["id"],"status":"Confirmed"})[0],200)
        self.assertEqual(admin.call("/api/admin/order",{"id":order["id"],"status":"Cancelled"})[0],409)
        self.gateway.payments[pid].update(status="refunded",amount_refunded=order["total"])
        self.assertEqual(self.webhook(pid,event="refund.processed")[0],200)
        self.assertEqual(self.order()["status"],"Refund review")
        self.assertEqual(admin.call("/api/admin/order",{"id":order["id"],"status":"Shipped"})[0],409)

    def test_cancel_pending_restores_stock_once(self):
        order=self.start()
        self.assertEqual(self.client.call("/api/payments/cancel",{"id":order["id"]})[0],200)
        self.assertEqual(self.client.call("/api/payments/cancel",{"id":order["id"]})[0],409)
        self.assertEqual(self.client.call("/api/products")[1][0]["stock"],2)

if __name__=="__main__":
    unittest.main()
