"""Small server-only Razorpay REST client. No payment data or secrets are logged."""
import base64
import hashlib
import hmac
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

ORDER_ID = re.compile(r"order_[A-Za-z0-9]{8,64}")
PAYMENT_ID = re.compile(r"pay_[A-Za-z0-9]{8,64}")
SIGNATURE = re.compile(r"[0-9a-fA-F]{64}")

class GatewayError(Exception):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward server credentials to an unexpected redirect destination.
        return None


def signed(secret, payload, signature):
    return bool(SIGNATURE.fullmatch(str(signature))) and hmac.compare_digest(
        hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest(),
        str(signature).lower())

class Razorpay:
    origin = "https://api.razorpay.com/v1"
    def __init__(self, key_id, key_secret, webhook_secret, mode="test"):
        if mode not in ("test","live") or not key_id.startswith("rzp_"+mode+"_") or not key_secret or not webhook_secret:
            raise ValueError("Razorpay mode and credentials must be configured together")
        self.key_id, self.key_secret, self.webhook_secret, self.mode = key_id,key_secret,webhook_secret,mode

    def request(self, method, path, data=None):
        auth=base64.b64encode((self.key_id+":"+self.key_secret).encode()).decode()
        req=Request(self.origin+path,data=json.dumps(data).encode() if data is not None else None,
                    headers={"Authorization":"Basic "+auth,"Content-Type":"application/json","Accept":"application/json"},method=method)
        try:
            with build_opener(NoRedirect()).open(req,timeout=8) as response:
                value=json.loads(response.read(500000))
                if not isinstance(value,dict):
                    raise GatewayError("Unexpected gateway response")
                return value
        except (HTTPError,URLError,TimeoutError,ValueError,OSError):
            raise GatewayError("Payment provider is temporarily unavailable") from None

    def create_order(self, amount, receipt):
        value=self.request("POST","/orders",{"amount":amount,"currency":"INR","receipt":receipt,"partial_payment":False})
        if not ORDER_ID.fullmatch(str(value.get("id",""))) or value.get("amount")!=amount or value.get("currency")!="INR":
            raise GatewayError("Invalid payment order response")
        return value

    def fetch_payment(self,payment_id):
        if not PAYMENT_ID.fullmatch(payment_id):
            raise GatewayError("Invalid payment identifier")
        return self.request("GET","/payments/"+payment_id)

    def verify_checkout(self,order_id,payment_id,signature):
        return bool(ORDER_ID.fullmatch(order_id) and PAYMENT_ID.fullmatch(payment_id)) and signed(
            self.key_secret,(order_id+"|"+payment_id).encode(),signature)

    def verify_webhook(self,raw,signature):
        return signed(self.webhook_secret,raw,signature)
