"""Read-only local web page for the paper tests. Only this computer can open it."""
import csv
import json
import os
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765


def _rows(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def _state(out_dir):
    path = os.path.join(out_dir, "paper_mtf.json")
    mtf = None
    if os.path.exists(path):
        with open(path) as f:
            mtf = json.load(f)
    path = os.path.join(out_dir, "announcements.json")
    news = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            news = json.load(f)
    path = os.path.join(out_dir, "deals.json")
    deals = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            deals = json.load(f)
    path = os.path.join(out_dir, "sectors.json")
    sectors = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            sectors = json.load(f)
    path = os.path.join(out_dir, "charts.json")
    charts = None
    if os.path.exists(path):
        with open(path) as f:
            charts = json.load(f)
    picks = _rows(os.path.join(out_dir, "paper_momentum_picks.csv"))
    last = max((p["signal_date"] for p in picks), default=None)
    equity = _rows(os.path.join(out_dir, "paper_momentum_equity.csv"))
    return {"mtf": mtf, "news": news, "deals": deals, "sectors": sectors, "charts": charts, "momentum": {
        "date": last, "latest": equity[-1] if equity else None,
        "picks": [p["symbol"] for p in picks
                  if p["signal_date"] == last and p["group"] == "momentum30"]}}


def publish(out_dir, docs_dir):
    """Copy the page and its data to docs_dir, which GitHub Pages publishes."""
    os.makedirs(docs_dir, exist_ok=True)
    shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html"),
                    os.path.join(docs_dir, "index.html"))
    with open(os.path.join(docs_dir, "data.json"), "w") as f:
        json.dump(_state(out_dir), f)
    open(os.path.join(docs_dir, ".nojekyll"), "w").close()


def serve(out_dir):
    page = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                with open(page, "rb") as f:
                    body, kind = f.read(), "text/html; charset=utf-8"
            elif self.path == "/data.json":
                body, kind = json.dumps(_state(out_dir)).encode(), "application/json"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    ThreadingHTTPServer.allow_reuse_address = False     # Windows would let two copies share the port
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Port {PORT} is in use; the dashboard is probably already running: "
              f"http://localhost:{PORT}")
        return
    print(f"Dashboard: http://localhost:{PORT}  (keep this window open; Ctrl+C stops it)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
