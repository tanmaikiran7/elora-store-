"""Read-only public catalogue API; no accounts, credentials, or real orders."""
from app import SEED
from pathlib import Path
import json,mimetypes
ROOT=Path(__file__).resolve().parent/'static'
PRODUCTS=[dict(zip(('id','name','category','image','description','price','stock'),p),rating=None,review_count=0) for p in SEED]
def application(environ,start_response):
    path=environ.get('PATH_INFO','/')
    def reply(status,body,kind):
        start_response(status,[('Content-Type',kind),('Content-Length',str(len(body))),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),('X-Frame-Options','DENY')]);return [body] if environ['REQUEST_METHOD']!='HEAD' else []
    def j(status,obj):return reply(status,json.dumps(obj).encode(),'application/json; charset=utf-8')
    if environ['REQUEST_METHOD'] not in ('GET','HEAD'):return j('403 Forbidden',{'error':'Public preview: no real orders or accounts are accepted.'})
    if path=='/api/products':return j('200 OK',PRODUCTS)
    if path=='/api/me':return j('200 OK',None)
    if path=='/api/reviews':return j('200 OK',[])
    if path.startswith('/api/'):return j('404 Not Found',{'error':'Not available in public preview'})
    f=(ROOT/('index.html' if path=='/' else path.lstrip('/'))).resolve()
    if not f.is_relative_to(ROOT) or not f.is_file():return j('404 Not Found',{'error':'Not found'})
    return reply('200 OK',f.read_bytes(),mimetypes.guess_type(f.name)[0] or 'application/octet-stream')
