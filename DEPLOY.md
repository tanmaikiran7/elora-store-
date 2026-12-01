# ÉLORA public demo
Upload the extracted contents, not the ZIP itself, to the GitHub repository root. On Render choose Python, free, Singapore; build `pip install -r requirements.txt`; start `gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 2 demo:application`.

The public preview uses a read-only Python API and a browser-session simulation for bags, wishlists and orders. No personal data or payments are accepted. app.py retains the original local full-stack prototype but is not the public entry point. The original local database and credentials are not included. The video is included.
