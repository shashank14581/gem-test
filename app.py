import os, sqlite3, secrets, hmac, hashlib, base64, io, re, time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from zoneinfo import ZoneInfo
from pathlib import Path
import requests
from dotenv import load_dotenv
from flask import Flask, g, session, request, redirect, url_for, abort, render_template, flash, send_file, jsonify, get_flashed_messages
from werkzeug.security import generate_password_hash, check_password_hash
from PIL import Image, UnidentifiedImageError

load_dotenv()
app=Flask(__name__)
app.secret_key=os.environ.get("SECRET_KEY")
if not app.secret_key or len(app.secret_key)<32:
    raise RuntimeError("Set SECRET_KEY to a random value of at least 32 characters")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE","1")=="1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8), MAX_CONTENT_LENGTH=3*1024*1024)
CLASSES=["Nursery","LKG","UKG"]+[str(x) for x in range(1,9)]
DEMO=os.getenv("LOCAL_DEMO","0")=="1"
DB=os.getenv("DATABASE_PATH","instance/sanskar.sqlite3")
if DEMO:
    DB=str(Path("instance/sanskar_demo.sqlite3").resolve())
app.jinja_env.globals["local_demo"]=DEMO
@app.get("/school-logo")
def school_logo():
    custom=Path("instance/school-logo.png")
    if custom.is_file():
        return send_file(custom.resolve(),mimetype="image/png")
    raw=base64.b64decode(Path(app.root_path,"static","logo.b64").read_text().strip())
    return send_file(io.BytesIO(raw),mimetype="image/webp")

TZ=ZoneInfo("Asia/Kolkata")
def now(): return datetime.now(TZ).isoformat(timespec="seconds")
def today(): return datetime.now(TZ).date().isoformat()
def db():
    if "db" not in g:
        g.db=sqlite3.connect(DB,timeout=15)
        g.db.row_factory=sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db
@app.teardown_appcontext
def close(_):
    if "db" in g: g.db.close()
def rows(sql,args=()): return db().execute(sql,args).fetchall()
def one(sql,args=()): return db().execute(sql,args).fetchone()
def audit(action, target=""):
    db().execute("INSERT INTO audit(ts,actor,action,target) VALUES(?,?,?,?)",
        (now(),g.user["username"] if getattr(g,"user",None) else "system",action,str(target)))
@app.cli.command("init-db")
def init_db():
    Path(DB).parent.mkdir(parents=True,exist_ok=True)
    db().executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('admin','teacher','parent')),name TEXT NOT NULL,class TEXT,phone TEXT);
    CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY,admission TEXT UNIQUE NOT NULL,name TEXT NOT NULL,class TEXT NOT NULL,parent_id INTEGER REFERENCES users(id));
    CREATE TABLE IF NOT EXISTS attendance(student_id INTEGER REFERENCES students(id),day TEXT,status TEXT CHECK(status IN ('Present','Absent','Leave')),PRIMARY KEY(student_id,day));
    CREATE TABLE IF NOT EXISTS staff_events(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),day TEXT,ts TEXT,kind TEXT CHECK(kind IN ('IN','OUT')),photo BLOB,UNIQUE(user_id,day,kind));
    CREATE TABLE IF NOT EXISTS fees(id INTEGER PRIMARY KEY,student_id INTEGER REFERENCES students(id),month TEXT,amount INTEGER CHECK(amount>0),UNIQUE(student_id,month));
    CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY,fee_id INTEGER REFERENCES fees(id),amount INTEGER CHECK(amount>0),channel TEXT CHECK(channel IN ('CASH','TEST')),reference TEXT UNIQUE NOT NULL,ts TEXT);
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,fee_id INTEGER REFERENCES fees(id),amount INTEGER NOT NULL,session_id TEXT);
    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,ts TEXT,actor TEXT,action TEXT,target TEXT);
    CREATE TABLE IF NOT EXISTS attempts(key TEXT PRIMARY KEY,n INTEGER,until INTEGER);
    """)
    # Additive migrations preserve existing SQLite databases.
    for table,column,ddl in [
        ("users","active","INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))"),
        ("users","staff_type","TEXT NOT NULL DEFAULT 'teacher'"),
        ("users","auth_version","INTEGER NOT NULL DEFAULT 0"),
        ("students","active","INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))")]:
        if column not in {r["name"] for r in rows("PRAGMA table_info("+table+")")}:
            db().execute("ALTER TABLE "+table+" ADD COLUMN "+column+" "+ddl)
    db().executescript("""
    CREATE TABLE IF NOT EXISTS family_orders(id TEXT PRIMARY KEY,parent_id INTEGER NOT NULL REFERENCES users(id),amount INTEGER NOT NULL CHECK(amount>0),created TEXT NOT NULL,settled TEXT);
    CREATE TABLE IF NOT EXISTS family_items(order_id TEXT REFERENCES family_orders(id),fee_id INTEGER REFERENCES fees(id),amount INTEGER NOT NULL CHECK(amount>0),PRIMARY KEY(order_id,fee_id));
    """)
    username=os.getenv("ADMIN_USERNAME","principal").lower()
    if not one("SELECT id FROM users WHERE username=?",(username,)):
        pw=os.getenv("ADMIN_PASSWORD","")
        if len(pw)<14: raise RuntimeError("Set ADMIN_PASSWORD to at least 14 characters")
        db().execute("INSERT INTO users(username,password,role,name) VALUES(?,?,?,?)",(username,generate_password_hash(pw),"admin","Principal"))
    db().commit()
    print("Database initialized")
@app.cli.command("seed-demo")
def seed_demo():
    if not DEMO: raise RuntimeError("Set LOCAL_DEMO=1; seed is restricted to the separate demo database")
    password=os.getenv("DEMO_PASSWORD","")
    if len(password)<14: raise RuntimeError("Set DEMO_PASSWORD to at least 14 characters")
    for username,role,name,cls,phone in [
        ("demo.teacher","teacher","Demo Teacher","4",None),
        ("demo.parent","parent","Demo Parent",None,"9999999999")]:
        db().execute("INSERT OR IGNORE INTO users(username,password,role,name,class,phone) VALUES(?,?,?,?,?,?)",
          (username,generate_password_hash(password),role,name,cls,phone))
    parent=one("SELECT id FROM users WHERE username='demo.parent'")["id"]
    for i,cls in enumerate(CLASSES,1):
        admission="SAMPLE-"+str(i).zfill(3)
        db().execute("INSERT OR IGNORE INTO students(admission,name,class,parent_id) VALUES(?,?,?,?)",
          (admission,"Sample Student "+str(i),cls,parent if cls=="4" else None))
        sid=one("SELECT id FROM students WHERE admission=?",(admission,))["id"]
        db().execute("INSERT OR IGNORE INTO fees(student_id,month,amount) VALUES(?,?,?)",(sid,today()[:7],85000))
    db().execute("UPDATE students SET parent_id=? WHERE admission IN ('SAMPLE-004','SAMPLE-007') AND parent_id IS NULL",(parent,))
    db().commit()
    print("Demo seeded; teacher demo.teacher and parent demo.parent use DEMO_PASSWORD on first setup.")

@app.before_request
def before():
    if DEMO and request.remote_addr not in ("127.0.0.1","::1"):
        abort(403)
    g.user=None
    if session.get("uid"):
        g.user=one("SELECT * FROM users WHERE id=? AND active=1 AND auth_version=?",(session["uid"],session.get("auth_version",0)))
        if not g.user: session.clear()
    if "csrf" not in session: session["csrf"]=secrets.token_urlsafe(32)
    if request.method=="POST" and request.endpoint!="cashfree_webhook":
        if not hmac.compare_digest(session["csrf"],request.form.get("csrf","")): abort(403)
@app.after_request
def headers(r):
    r.headers["Cache-Control"]="no-store"
    r.headers["X-Content-Type-Options"]="nosniff"
    r.headers["X-Frame-Options"]="DENY"
    r.headers["Referrer-Policy"]="no-referrer"
    r.headers["Permissions-Policy"]="camera=(self), microphone=(), geolocation=()"
    r.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self' https://sdk.cashfree.com; style-src 'self'; img-src 'self' data: blob:; connect-src 'self' https://*.cashfree.com; frame-src https://*.cashfree.com; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
    if app.config["SESSION_COOKIE_SECURE"]: r.headers["Strict-Transport-Security"]="max-age=31536000"
    return r
def roles(*allowed):
    def deco(f):
        @wraps(f)
        def wrapped(*a,**kw):
            if not g.user: return redirect(url_for("login"))
            if g.user["role"] not in allowed: abort(403)
            return f(*a,**kw)
        return wrapped
    return deco
def field(name,maxlen=100):
    s=request.form.get(name,"").strip()
    if not s or len(s)>maxlen: abort(400)
    return s
def klass():
    c=field("class")
    if c not in CLASSES: abort(400)
    return c
def money(s):
    try:
        v=Decimal(str(s))
        if not v.is_finite() or v<=0 or v>1000000 or v*100!=int(v*100): raise ValueError()
        return int(v*100)
    except (InvalidOperation,ValueError,OverflowError): abort(400)
@app.template_filter("rupee")
def rupee(p): return "₹{:,.2f}".format(p/100)
@app.route("/login",methods=["GET","POST"])
def login():
    if request.method=="POST":
        username=field("username",80).lower(); pw=field("password",256)
        key="ip:"+str(request.remote_addr); t=int(time.time())
        db().execute("BEGIN IMMEDIATE")
        attempt=one("SELECT * FROM attempts WHERE key=?",(key,))
        if attempt and attempt["until"]>t and attempt["n"]>=10:
            db().rollback(); abort(429)
        n=attempt["n"]+1 if attempt and attempt["until"]>t else 1
        until=attempt["until"] if attempt and attempt["until"]>t else t+900
        db().execute("INSERT INTO attempts VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET n=excluded.n,until=excluded.until",(key,n,until))
        db().commit()
        u=one("SELECT * FROM users WHERE username=?",(username,))
        if u and u["active"] and check_password_hash(u["password"],pw):
            session.clear(); session["uid"]=u["id"]; session["auth_version"]=u["auth_version"]; session.permanent=True
            g.user=u; db().execute("DELETE FROM attempts WHERE key=?",(key,)); audit("login"); db().commit()
            return redirect(url_for("home"))
        flash("Invalid login")
    return render_template("page.html",view="login")
@app.post("/logout")
@roles("admin","teacher","parent")
def logout():
    session.clear(); return redirect(url_for("login"))
@app.get("/")
@roles("admin","teacher","parent")
def home():
    role=g.user["role"]; data={}
    if role=="admin":
        data=dict(students=rows("SELECT s.*,a.status FROM students s LEFT JOIN attendance a ON a.student_id=s.id AND a.day=? ORDER BY s.class,s.name",(today(),)),users=rows("SELECT id,username,name,role,class,active,staff_type FROM users ORDER BY active DESC,name"),
          fees=rows("SELECT f.*,s.name,s.class,COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.fee_id=f.id AND p.channel IN ('CASH',CASE WHEN "+str(int(DEMO))+" THEN 'TEST' ELSE 'CASH' END)),0) paid FROM fees f JOIN students s ON s.id=f.student_id ORDER BY month DESC"),
          events=rows("SELECT e.id,e.ts,e.kind,e.photo IS NOT NULL has_photo,u.name FROM staff_events e JOIN users u ON u.id=e.user_id WHERE day=? ORDER BY ts",(today(),)),
          logs=rows("SELECT * FROM audit ORDER BY id DESC LIMIT 20"))
    elif role=="teacher":
        data=dict(students=rows("SELECT s.*,a.status FROM students s LEFT JOIN attendance a ON a.student_id=s.id AND a.day=? WHERE s.class=? AND s.active=1 ORDER BY name",(today(),g.user["class"])),
          events=rows("SELECT ts,kind FROM staff_events WHERE user_id=? AND day=?",(g.user["id"],today())))
    else:
        data=dict(fees=rows("SELECT f.*,s.name,s.class,COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.fee_id=f.id AND p.channel IN ('CASH',CASE WHEN "+str(int(DEMO))+" THEN 'TEST' ELSE 'CASH' END)),0) paid,COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.fee_id=f.id AND p.channel='TEST'),0) tested FROM fees f JOIN students s ON s.id=f.student_id WHERE s.parent_id=? ORDER BY month DESC",(g.user["id"],)))
    if request.accept_mimetypes.best=="application/json":
        return jsonify(role=role,name=g.user["name"],day=today(),classes=CLASSES,
            **{key:[dict(row) for row in value] for key,value in data.items()})
    return render_template("page.html",view=role,classes=CLASSES,day=today(),**data)
@app.get("/api/session")
def api_session():
    return jsonify(csrf=session["csrf"],role=g.user["role"] if g.user else None,
        messages=get_flashed_messages())

@app.post("/users")
@roles("admin")
def users():
    role=field("role")
    if role not in ("teacher","parent","staff"): abort(400)
    staff_type="staff" if role=="staff" else "teacher"
    role="teacher" if role=="staff" else role
    username=field("username",80).lower(); pw=field("password",256); name=field("name")
    if not re.fullmatch(r"[a-z0-9_.-]{3,80}",username) or len(pw)<14: abort(400)
    c=klass() if role=="teacher" and staff_type=="teacher" else None
    phone=request.form.get("phone","").strip()
    if role=="parent" and not re.fullmatch(r"[0-9]{10}",phone): abort(400)
    try:
        db().execute("INSERT INTO users(username,password,role,name,class,phone,staff_type) VALUES(?,?,?,?,?,?,?)",(username,generate_password_hash(pw),role,name,c,phone,staff_type))
        audit("create user",username); db().commit()
    except sqlite3.IntegrityError: db().rollback(); flash("Username already exists")
    return redirect(url_for("home"))
@app.post("/students")
@roles("admin")
def students():
    admission=field("admission",40); name=field("name"); c=klass()
    parent=request.form.get("parent_id") or None
    if parent and not one("SELECT id FROM users WHERE id=? AND role='parent' AND active=1",(parent,)): abort(400)
    db().execute("INSERT INTO students(admission,name,class,parent_id) VALUES(?,?,?,?) ON CONFLICT(admission) DO UPDATE SET name=excluded.name,class=excluded.class,parent_id=excluded.parent_id",(admission,name,c,parent))
    audit("upsert student",admission); db().commit(); return redirect(url_for("home"))
@app.post("/students/<int:sid>/status")
@roles("admin")
def student_status(sid):
    value=field("active")
    if value not in ("0","1"): abort(400)
    db().execute("BEGIN IMMEDIATE")
    if not one("SELECT id FROM students WHERE id=?",(sid,)): abort(404)
    db().execute("UPDATE students SET active=? WHERE id=?",(int(value),sid))
    audit("student restored" if value=="1" else "student archived",sid)
    db().commit(); return redirect(url_for("home"))
@app.post("/users/<int:uid>/status")
@roles("admin")
def user_status(uid):
    value=field("active")
    if value not in ("0","1"): abort(400)
    db().execute("BEGIN IMMEDIATE")
    if not one("SELECT id FROM users WHERE id=? AND role IN ('teacher','parent')",(uid,)): abort(404)
    db().execute("UPDATE users SET active=?,auth_version=auth_version+1 WHERE id=?",(int(value),uid))
    audit("account restored" if value=="1" else "account archived",uid)
    db().commit(); return redirect(url_for("home"))
@app.post("/attendance")
@roles("admin","teacher")
def attendance():
    sid=field("student_id"); status=field("status")
    s=one("SELECT * FROM students WHERE id=?",(sid,))
    if not s: abort(404)
    if not s["active"]: abort(409)
    if g.user["role"]=="teacher" and s["class"]!=g.user["class"]: abort(403)
    if status not in ("Present","Absent","Leave"): abort(400)
    db().execute("INSERT INTO attendance VALUES(?,?,?) ON CONFLICT(student_id,day) DO UPDATE SET status=excluded.status",(sid,today(),status))
    audit("student attendance",sid); db().commit(); return redirect(url_for("home"))
@app.post("/staff")
@roles("teacher","admin")
def staff():
    kind=field("kind")
    if kind not in ("IN","OUT"): abort(400)
    uid=g.user["id"]; photo=None
    if g.user["role"]=="admin":
        uid=field("teacher_id")
        if not one("SELECT id FROM users WHERE id=? AND role='teacher' AND active=1",(uid,)): abort(400)
        field("reason",200)
    else:
        try:
            raw=base64.b64decode(request.form.get("photo","").split(",",1)[1],validate=True)
            if len(raw)>1500000: abort(400)
            Image.MAX_IMAGE_PIXELS=3000000
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ("JPEG","PNG") or im.width*im.height>3000000: abort(400)
                im=im.convert("RGB"); im.thumbnail((640,640)); out=io.BytesIO(); im.save(out,"JPEG",quality=80); photo=out.getvalue()
        except (ValueError,IndexError,UnidentifiedImageError,OSError,Image.DecompressionBombError): abort(400)
    if kind=="OUT" and not one("SELECT id FROM staff_events WHERE user_id=? AND day=? AND kind='IN'",(uid,today())): flash("Check in first"); return redirect(url_for("home"))
    try:
        db().execute("INSERT INTO staff_events(user_id,day,ts,kind,photo) VALUES(?,?,?,?,?)",(uid,today(),now(),kind,photo))
        audit("staff "+kind, str(uid)+(" manual: "+request.form.get("reason","") if photo is None else "")); db().commit()
    except sqlite3.IntegrityError: db().rollback(); flash("Already recorded for today")
    return redirect(url_for("home"))
@app.get("/photo/<int:eid>")
@roles("admin")
def photo(eid):
    e=one("SELECT photo FROM staff_events WHERE id=?",(eid,))
    if not e or not e["photo"]: abort(404)
    return send_file(io.BytesIO(e["photo"]),mimetype="image/jpeg")
@app.post("/fees")
@roles("admin")
def fees():
    sid=field("student_id"); month=field("month",7); amount=money(field("amount"))
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])",month) or not one("SELECT id FROM students WHERE id=? AND active=1",(sid,)): abort(400)
    try:
        db().execute("INSERT INTO fees(student_id,month,amount) VALUES(?,?,?)",(sid,month,amount)); audit("create fee",sid); db().commit()
    except sqlite3.IntegrityError: db().rollback(); flash("Invoice already exists")
    return redirect(url_for("home"))
def fee_access(fid):
    f=one("SELECT f.*,s.parent_id,s.name FROM fees f JOIN students s ON s.id=f.student_id WHERE f.id=?",(fid,))
    if not f: abort(404)
    if g.user["role"]!="admin" and f["parent_id"]!=g.user["id"]: abort(403)
    return f
@app.post("/cash/<int:fid>")
@roles("admin")
def cash(fid):
    db().execute("BEGIN IMMEDIATE"); f=fee_access(fid)
    paid=one("SELECT COALESCE(SUM(amount),0) n FROM payments WHERE fee_id=? AND channel IN ('CASH',CASE WHEN "+str(int(DEMO))+" THEN 'TEST' ELSE 'CASH' END)",(fid,))["n"]
    amount=money(field("amount"))
    if amount>f["amount"]-paid: db().rollback(); abort(400)
    db().execute("INSERT INTO payments(fee_id,amount,channel,reference,ts) VALUES(?,?,?,?,?)",(fid,amount,"CASH","SV-"+secrets.token_hex(12),now()))
    audit("cash payment",fid); db().commit(); return redirect(url_for("receipt",fid=fid))
@app.get("/receipt/<int:fid>")
@roles("admin","parent")
def receipt(fid):
    fee=fee_access(fid)
    payments=rows("SELECT * FROM payments WHERE fee_id=? ORDER BY id",(fid,))
    if request.accept_mimetypes.best=="application/json":
        return jsonify(fee=dict(fee),payments=[dict(p) for p in payments])
    return render_template("page.html",view="receipt",fee=fee,payments=payments)
def cf(method,path,**kw):
    if not os.getenv("CASHFREE_APP_ID") or not os.getenv("CASHFREE_SECRET"): abort(503)
    try:
        r=requests.request(method,"https://sandbox.cashfree.com/pg"+path,headers={"x-client-id":os.environ["CASHFREE_APP_ID"],"x-client-secret":os.environ["CASHFREE_SECRET"],"x-api-version":"2025-01-01","Accept":"application/json"},timeout=15,**kw)
        r.raise_for_status(); return r.json()
    except (requests.RequestException,ValueError): abort(502)
@app.post("/checkout/<int:fid>")
@roles("parent")
def checkout(fid):
    f=fee_access(fid)
    if DEMO:
        db().execute("BEGIN IMMEDIATE")
        paid=one("SELECT COALESCE(SUM(amount),0) n FROM payments WHERE fee_id=? AND channel IN ('CASH','TEST')",(fid,))["n"]
        due=f["amount"]-paid
        if due<=0:
            db().rollback(); flash("Demo invoice already settled"); return redirect(url_for("home"))
        oid="local_"+secrets.token_hex(16)
        db().execute("INSERT INTO orders(id,fee_id,amount) VALUES(?,?,?)",(oid,fid,due))
        db().commit()
        return render_template("page.html",view="local_checkout",order_id=oid,amount=due,fee=f)
    base=os.getenv("PUBLIC_BASE_URL","").rstrip("/")
    if not base.startswith("https://"): abort(503)
    oid="sv_"+secrets.token_hex(16)
    db().execute("INSERT INTO orders(id,fee_id,amount) VALUES(?,?,?)",(oid,fid,f["amount"])); db().commit()
    result=cf("POST","/orders",json={"order_id":oid,"order_amount":f["amount"]/100,"order_currency":"INR","customer_details":{"customer_id":"parent_"+str(g.user["id"]),"customer_phone":g.user["phone"]},"order_meta":{"return_url":base+"/receipt/"+str(fid),"notify_url":base+"/webhook/cashfree"}})
    if not result.get("payment_session_id"): abort(502)
    db().execute("UPDATE orders SET session_id=? WHERE id=?",(result["payment_session_id"],oid)); db().commit()
    return render_template("page.html",view="checkout",payment_session=result["payment_session_id"])
def invoice_due(fid):
    f=fee_access(fid)
    paid=one("SELECT COALESCE(SUM(amount),0) n FROM payments WHERE fee_id=? AND channel IN ('CASH','TEST')",(fid,))["n"]
    return f,f["amount"]-paid
@app.post("/family/checkout")
@roles("parent")
def family_checkout():
    if not DEMO: abort(503)
    try:
        ids=list(dict.fromkeys(int(x) for x in request.form.getlist("fee_ids")))
    except ValueError: abort(400)
    if not ids or len(ids)>100: abort(400)
    db().execute("BEGIN IMMEDIATE")
    items=[]
    for fid in ids:
        f,due=invoice_due(fid)
        if due<=0: abort(409)
        items.append(dict(id=fid,name=f["name"],month=f["month"],amount=due))
    oid="family_"+secrets.token_hex(16)
    total=sum(x["amount"] for x in items)
    db().execute("INSERT INTO family_orders(id,parent_id,amount,created) VALUES(?,?,?,?)",(oid,g.user["id"],total,now()))
    db().executemany("INSERT INTO family_items VALUES(?,?,?)",[(oid,x["id"],x["amount"]) for x in items])
    db().commit()
    return render_template("page.html",view="family_checkout",order_id=oid,items=items,amount=total)
@app.post("/family/confirm/<oid>")
@roles("parent")
def family_confirm(oid):
    if not DEMO: abort(404)
    db().execute("BEGIN IMMEDIATE")
    order=one("SELECT * FROM family_orders WHERE id=? AND parent_id=?",(oid,g.user["id"]))
    if not order: abort(404)
    if order["settled"]:
        db().rollback(); return redirect(url_for("family_receipt",oid=oid))
    items=rows("SELECT * FROM family_items WHERE order_id=?",(oid,))
    if not items or sum(i["amount"] for i in items)!=order["amount"]: abort(409)
    for i in items:
        f,due=invoice_due(i["fee_id"])
        if due!=i["amount"]: abort(409)
    stamp=now()
    for i in items:
        db().execute("INSERT INTO payments(fee_id,amount,channel,reference,ts) VALUES(?,?,?,?,?)",
          (i["fee_id"],i["amount"],"TEST","FAMILY-"+oid+"-"+str(i["fee_id"]),stamp))
    db().execute("UPDATE family_orders SET settled=? WHERE id=?",(stamp,oid))
    audit("family payment settled",oid); db().commit()
    return redirect(url_for("family_receipt",oid=oid))
@app.get("/family/receipt/<oid>")
@roles("admin","parent")
def family_receipt(oid):
    if not DEMO: abort(404)
    order=one("SELECT * FROM family_orders WHERE id=? AND settled IS NOT NULL",(oid,))
    if not order: abort(404)
    if g.user["role"]=="parent" and order["parent_id"]!=g.user["id"]: abort(403)
    items=rows("SELECT i.*,s.name,s.class,f.month FROM family_items i JOIN fees f ON f.id=i.fee_id JOIN students s ON s.id=f.student_id WHERE i.order_id=?",(oid,))
    return render_template("page.html",view="family_receipt",order=order,items=items)
@app.get("/api/fee-summary")
@roles("admin")
def fee_summary():
    result=rows("SELECT f.id, f.amount,COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.fee_id=f.id AND p.channel IN ('CASH',CASE WHEN ? THEN 'TEST' ELSE 'CASH' END)),0) paid FROM fees f",(int(DEMO),))
    return jsonify(fees=[dict(r) for r in result])
@app.post("/demo/confirm/<oid>")
@roles("parent")
def demo_confirm(oid):
    if not DEMO or not oid.startswith("local_"): abort(404)
    db().execute("BEGIN IMMEDIATE")
    order=one("SELECT * FROM orders WHERE id=?",(oid,))
    if not order: abort(404)
    f=fee_access(order["fee_id"])
    ref="DEMO-"+oid
    if one("SELECT id FROM payments WHERE reference=?",(ref,)):
        db().rollback(); return redirect(url_for("receipt",fid=f["id"]))
    paid=one("SELECT COALESCE(SUM(amount),0) n FROM payments WHERE fee_id=? AND channel IN ('CASH','TEST')",(f["id"],))["n"]
    if order["amount"]!=f["amount"]-paid:
        db().rollback(); flash("Balance changed; start a new demo payment"); return redirect(url_for("home"))
    db().execute("INSERT INTO payments(fee_id,amount,channel,reference,ts) VALUES(?,?,?,?,?)",
      (f["id"],order["amount"],"TEST",ref,now()))
    audit("local simulated payment confirmed",oid); db().commit()
    flash("Simulated payment successful. Demo ledger updated automatically.")
    return redirect(url_for("receipt",fid=f["id"]))
@app.post("/webhook/cashfree")
def cashfree_webhook():
    if DEMO: abort(404)
    secret=os.getenv("CASHFREE_SECRET","")
    if not secret: abort(503)
    raw=request.get_data(); timestamp=request.headers.get("x-webhook-timestamp","")
    sig=request.headers.get("x-webhook-signature","")
    expected=base64.b64encode(hmac.new(secret.encode(),timestamp.encode()+raw,hashlib.sha256).digest()).decode()
    if not timestamp or not hmac.compare_digest(sig,expected): abort(403)
    event=request.get_json()
    if event.get("type")!="PAYMENT_SUCCESS_WEBHOOK": return "",200
    oid=event.get("data",{}).get("order",{}).get("order_id","")
    order=one("SELECT * FROM orders WHERE id=?",(oid,))
    if not order: abort(404)
    verified=cf("GET","/orders/"+oid+"/payments")
    for p in verified:
        if p.get("payment_status")=="SUCCESS" and p.get("payment_currency")=="INR" and money(p.get("payment_amount"))==order["amount"] and p.get("cf_payment_id"):
            db().execute("INSERT OR IGNORE INTO payments(fee_id,amount,channel,reference,ts) VALUES(?,?,?,?,?)",(order["fee_id"],order["amount"],"TEST","CF-"+str(p["cf_payment_id"]),now()))
            audit("sandbox payment verified",oid); db().commit()
            return "",200
    abort(409)
@app.cli.command("purge-photos")
def purge_photos():
    cutoff=(datetime.now(TZ).date()-timedelta(days=30)).isoformat()
    db().execute("UPDATE staff_events SET photo=NULL WHERE day<?",(cutoff,)); db().commit()
