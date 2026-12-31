import atexit, hmac, json, os, secrets, shutil, signal, subprocess, sys, threading, time
from collections import deque
from pathlib import Path
from flask import Flask, abort, redirect, render_template_string, request, session

PASSWORD = os.environ.get("ADMIN_PASSWORD")
if not PASSWORD:
    sys.exit("Pehle ADMIN_PASSWORD set karo")

BOTS = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent / "bots")
BOTS.mkdir(parents=True, exist_ok=True)
DB = BOTS / "db.json"
db = json.loads(DB.read_text()) if DB.exists() else {}
procs = {}
lock = threading.RLock()

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
app.config.update(SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=1024 * 1024)


def save():
    DB.write_text(json.dumps(db))


def running(i):
    return i in procs and procs[i].poll() is None


def start(i):
    with lock:
        if i not in db or running(i):
            return
        env = {k: v for k, v in os.environ.items() if k != "ADMIN_PASSWORD"}
        env.update(BOT_TOKEN=db[i]["token"], PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        with open(BOTS / i / "log.txt", "a") as log:
            procs[i] = subprocess.Popen([sys.executable, "bot.py"], cwd=BOTS / i,
                                        env=env, stdout=log, stderr=log)


def stop(i):
    with lock:
        if running(i):
            procs[i].terminate()
            try:
                procs[i].wait(5)
            except subprocess.TimeoutExpired:
                procs[i].kill()
        procs.pop(i, None)


def watchdog():
    # Crash hua bot dobara chalu karta hai
    while True:
        with lock:
            for i, bot in db.items():
                if bot["on"]:
                    start(i)
        time.sleep(10)


def tail(i):
    log = BOTS / i / "log.txt"
    if not log.exists():
        return "Abhi koi log nahi"
    with open(log, errors="replace") as f:
        return "".join(deque(f, maxlen=30))


PAGE = """<!doctype html><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>BotDock</title>
<style>
:root{color-scheme:light dark}
body{font:16px system-ui,sans-serif;max-width:600px;margin:auto;padding:16px}
h1{color:#229ED9}
.box{border-left:4px solid #8886;background:#8881;padding:14px;margin:14px 0}
.box.up{border-color:#1faa59}
input,button{font:inherit;padding:10px;border-radius:8px;border:1px solid #8886}
input{width:100%;box-sizing:border-box;margin-bottom:8px}
button{margin:8px 4px 0 0;cursor:pointer}
.main{background:#229ED9;color:#fff;border:0}
pre{overflow:auto;max-height:220px;font-size:12px}
</style>
<h1>BotDock</h1>
{% if not session.ok %}
<form method=post action="/login">
  <input type=password name=password placeholder="Admin password" required>
  <button class=main>Login</button>
</form>
{% else %}
<form method=post action="/add" enctype="multipart/form-data" class=box>
  <input name=name placeholder="Bot ka naam" required>
  <input type=password name=token placeholder="BotFather token" required>
  <input type=file name=file accept=".py" required>
  <button class=main>Bot deploy karo</button>
</form>
{% for i, bot in bots.items() %}
<div class="box {{ 'up' if running(i) }}">
  <b>{{ bot.name }}</b>: {{ "chal raha hai" if running(i) else "band hai" }}
  <form method=post action="/bot/{{ i }}">
    <button name=do value=start>Start</button>
    <button name=do value=stop>Stop</button>
    <button name=do value=restart>Restart</button>
    <button name=do value=delete onclick="return confirm('Delete karein?')">Delete</button>
  </form>
  <details><summary>Logs</summary><pre>{{ tail(i) }}</pre></details>
</div>
{% else %}
<p>Koi bot nahi hai. Upar se pehla bot deploy karo.</p>
{% endfor %}
<a href="/">Refresh</a>
{% endif %}"""


@app.before_request
def guard():
    if request.path not in ("/", "/login") and not session.get("ok"):
        abort(403)


@app.get("/")
def home():
    with lock:
        bots = dict(db)
    return render_template_string(PAGE, bots=bots, running=running, tail=tail)


@app.post("/login")
def login():
    if hmac.compare_digest(request.form["password"].encode(), PASSWORD.encode()):
        session["ok"] = True
    else:
        time.sleep(2)
    return redirect("/")


@app.post("/add")
def add():
    i = secrets.token_hex(4)
    (BOTS / i).mkdir()
    request.files["file"].save(BOTS / i / "bot.py")
    with lock:
        db[i] = {"name": request.form["name"], "token": request.form["token"].strip(), "on": True}
        save()
        start(i)
    return redirect("/")


@app.post("/bot/<i>")
def action(i):
    do = request.form["do"]
    with lock:
        if i not in db or do not in ("start", "stop", "restart", "delete"):
            abort(404)
        if do != "start":
            stop(i)
        db[i]["on"] = do in ("start", "restart")
        if db[i]["on"]:
            start(i)
        if do == "delete":
            del db[i]
            shutil.rmtree(BOTS / i)
        save()
    return redirect("/")


if __name__ == "__main__":
    from waitress import serve
    atexit.register(lambda: [stop(i) for i in list(procs)])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    threading.Thread(target=watchdog, daemon=True).start()
    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
