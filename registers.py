"""Admissions, fee collection, and printable school registers."""
import calendar
import re
import secrets
from collections import Counter, defaultdict
from datetime import date

from flask import abort, flash, g, redirect, render_template, request, url_for

import accounting as books


def period(value):
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", value):
        abort(400, "Select a valid billing month.")
    return value


def calendar_day(value):
    try:
        day = date.fromisoformat(value)
    except ValueError:
        abort(400, "Select a valid date.")
    if day.isoformat() != value or not 2000 <= day.year <= 2099:
        abort(400)
    return day


def install_registers(app):
    import app as erp
    from app import CLASSES, audit, db, field, klass, money, now, one, roles, rows, today

    app.jinja_env.globals.update(heads=books.HEADS, month_names=calendar.month_abbr,
                                 session_start=books.session_start)

    def render(view, **data):
        return render_template("registers.html", view=view, classes=CLASSES, day=today(), **data)

    def rates():
        tuition = money(field("tuition"))
        riding = field("rider")
        if riding == "yes":
            return tuition, money(field("transport")), field("route", 80)
        if riding != "no" or request.form.get("transport") or request.form.get("route"):
            abort(400, "Only school pickup/drop students can have a route and conveyance rate.")
        return tuition, 0, ""

    def student(sid):
        record = one("SELECT * FROM students WHERE id=?", (sid,))
        if not record:
            abort(404)
        if g.user["role"] == "parent" and record["parent_id"] != g.user["id"]:
            abort(403)
        return record

    def roster():
        return rows("SELECT id,name,class,admission,active FROM students ORDER BY name,admission")

    @app.route("/admissions", methods=["GET", "POST"])
    @roles("admin")
    def admissions():
        if request.method == "GET" or request.form.get("phase") == "edit":
            return render("admissions", parents=rows(
                "SELECT id,name,username FROM users WHERE role='parent' AND active=1 ORDER BY name"))
        admission, name, cls = field("admission", 40), field("name"), klass()
        start = period(field("start"))
        if start > "2099-10":
            abort(400)
        tuition, transport, route = rates()
        lines = books.admission_lines(start, tuition, money(field("card")), money(field("kit")),
                                      money(field("exam")), transport)
        phase = field("phase")
        if phase not in ("review", "issue"):
            abort(400)
        if phase == "issue":
            db().execute("BEGIN IMMEDIATE")
        if one("SELECT id FROM students WHERE admission=?", (admission,)):
            abort(409, "Admission ID already exists. Review the existing student and fee card.")
        parent = request.form.get("parent_id") or None
        guardian = None
        if parent:
            guardian = one("SELECT name,username FROM users WHERE id=? AND role='parent' AND active=1", (parent,))
            if not guardian:
                abort(400, "Select an active parent.")
        if phase == "review":
            keys = ("admission", "name", "class", "start", "tuition", "rider", "transport",
                    "route", "card", "kit", "exam", "parent_id")
            return render("review", details={k: request.form.get(k, "") for k in keys},
                          guardian=guardian, lines=lines, total=sum(line[2] for line in lines))
        sid = db().execute("INSERT INTO students(admission,name,class,parent_id) VALUES(?,?,?,?)",
                           (admission, name, cls, parent)).lastrowid
        db().execute("INSERT INTO rate_plans VALUES(?,?,?,?,?)", (sid, start, tuition, transport, route))
        db().executemany("INSERT INTO fees(student_id,billed_class,month,head,amount) VALUES(?,?,?,?,?)",
                         [(sid, cls, *line) for line in lines])
        audit("admission and fee assessment", f"{sid} {start} {len(lines)} items")
        db().commit()
        flash("Admission saved. Record the money received below, or leave the charges outstanding.")
        return redirect(url_for("collect", sid=sid))

    @app.route("/billing", methods=["GET", "POST"])
    @roles("admin")
    def billing():
        if request.method == "GET":
            return render("billing", students=roster(), plans=rows("""
                SELECT r.*,s.name,s.admission,s.class FROM rate_plans r
                JOIN students s ON s.id=r.student_id ORDER BY s.name,r.effective DESC"""))
        month = period(field("month"))
        db().execute("BEGIN IMMEDIATE")
        action = field("action")
        if action == "plan":
            sid = field("student_id")
            if not student(sid)["active"]:
                abort(409)
            if one("SELECT 1 FROM rate_plans WHERE student_id=? AND effective>=?", (sid, month)):
                abort(409, "A plan already starts in this or a later month.")
            if one("SELECT 1 FROM fees WHERE student_id=? AND month>=? AND head IN ('Tuition','Conveyance')",
                   (sid, month)):
                abort(409, "Start the new plan after the last billed month. Review existing charges first.")
            db().execute("INSERT INTO rate_plans VALUES(?,?,?,?,?)", (sid, month, *rates()))
            audit("new rate plan", f"{sid} {month}")
            flash("Rate plan saved. Run monthly billing to issue charges.")
        elif action == "issue":
            cls = klass()
            issued, conflicts, missing = books.create_month(db(), cls, month)
            audit("monthly billing", f"{cls} {month} {issued} items")
            flash(f"Class {cls} · {month} · {issued} new charges. Previously billed items were left unchanged.")
            if conflicts:
                flash("Existing amounts differ from plan. Check " + ", ".join(conflicts))
            if missing:
                flash("Skipped students with no applicable rate plan · " + ", ".join(missing))
        else:
            abort(400)
        db().commit()
        return redirect(url_for("billing"))

    @app.route("/collect", methods=["GET", "POST"])
    @roles("admin")
    def collect():
        if request.method == "GET":
            sid = request.args.get("sid")
            selected, due = None, []
            if sid:
                selected = student(sid)
                due = books.balances(db(), erp.DEMO,
                    "(student_id=? OR parent_id=?) AND amount>received+?*tested",
                    (sid, selected["parent_id"], int(erp.DEMO)))
            return render("collect", students=roster(), selected=selected, due=due,
                          token=secrets.token_hex(12))

        sid, token = field("sid"), field("token")
        if not re.fullmatch(r"[0-9a-f]{24}", token):
            abort(400)
        code = "SV-" + token
        channel, total = field("channel"), money(field("amount"))
        ref = request.form.get("upi_reference", "").strip().upper()
        if channel == "UPI":
            if not re.fullmatch(r"[A-Z0-9]{6,40}", ref) or request.form.get("verified") != "yes":
                abort(400, "Check the credit in the school bank account and enter the UPI reference.")
        elif channel != "CASH" or ref:
            abort(400)
        amounts = {}
        for key in request.form:
            if key.startswith("pay_") and request.form[key]:
                if not re.fullmatch(r"pay_[1-9][0-9]{0,17}", key) or len(request.form.getlist(key)) != 1:
                    abort(400)
                amounts[int(key[4:])] = money(field(key))
        if not amounts or sum(amounts.values()) != total:
            abort(400, "Allocated amounts must add up to the amount received.")

        db().execute("BEGIN IMMEDIATE")
        anchor = student(sid)
        parent = anchor["parent_id"]
        existing = one("SELECT * FROM collections WHERE code=?", (code,))
        if existing:
            allocations = rows("SELECT * FROM payments WHERE collection=?", (code,))
            if (existing["upi_reference"] != (ref or None) or allocations[0]["channel"] != channel
                    or {p["fee_id"]: p["amount"] for p in allocations} != amounts):
                abort(409, "This receipt was already posted. Open a fresh collection form.")
            db().rollback()
            return redirect(url_for("payment_receipt", code=code))
        if ref and one("SELECT 1 FROM collections WHERE upi_reference=?", (ref,)):
            abort(409, "This UPI reference has already been recorded.")
        for fid, amount in amounts.items():
            invoice, outstanding = erp.invoice_due(fid)
            if invoice["student_id"] != anchor["id"] and (parent is None or parent != invoice["parent_id"]):
                abort(403)
            if amount > outstanding:
                abort(409, "An allocation exceeds the current balance. Refresh the card and review the split.")
        db().execute("INSERT INTO collections VALUES(?,?,?,?)", (code, parent, ref or None, g.user["id"]))
        stamp = now()
        db().executemany("""INSERT INTO payments(fee_id,amount,channel,reference,ts,collection)
            VALUES(?,?,?,?,?,?)""", [(fid, value, channel, f"{code}-{fid}", stamp, code)
                                     for fid, value in amounts.items()])
        audit("record " + channel, code)
        db().commit()
        return redirect(url_for("payment_receipt", code=code))

    @app.get("/collections/<code>")
    @roles("admin", "parent")
    def payment_receipt(code):
        items = rows("SELECT * FROM ledger_entries WHERE receipt=? ORDER BY id", (code,))
        if not items or (items[0]["channel"] == "TEST" and not erp.DEMO):
            abort(404)
        record = one("""SELECT c.*,u.name FROM collections c JOIN users u ON u.id=c.actor WHERE code=?""",
                     (code,))
        if g.user["role"] == "parent":
            uid = g.user["id"]
            if any(i["parent_id"] != uid for i in items) or (record and record["parent_id"] != uid):
                abort(403)
            if code.startswith("FAMILY-") and not one("SELECT 1 FROM family_orders WHERE id=? AND parent_id=?",
                                                       (code[7:], uid)):
                abort(403)
        return render("payment", items=items, record=record, code=code)

    @app.get("/daybook")
    @roles("admin")
    def daybook():
        day = calendar_day(request.args.get("date", today())).isoformat()
        entries = rows("""SELECT l.*,c.upi_reference FROM ledger_entries l
            LEFT JOIN collections c ON c.code=l.collection
            WHERE l.ts>=? AND l.ts<? AND (l.channel!='TEST' OR ?) ORDER BY l.ts,l.id""",
                       (day, day + "T24", int(erp.DEMO)))
        totals = Counter()
        for item in entries:
            totals[item["channel"]] += item["amount"]
        return render("daybook", selected_day=day, groups=books.by_receipt(entries), totals=totals)

    def school_year():
        year = request.args.get("year", str(books.session_start(today())))
        if not re.fullmatch(r"(?:1999|20[0-9]{2})", year):
            abort(400, "Choose the starting year of the April–March session.")
        return int(year)

    @app.get("/fee-card/<int:sid>")
    @roles("admin", "parent")
    def fee_card(sid):
        child = student(sid)
        year = school_year()
        start, end = f"{year}-04", f"{year+1}-04"
        earlier = later = 0
        charges = []
        for f in books.balances(db(), erp.DEMO, "student_id=?", (sid,)):
            if f["month"] < start:
                earlier += f["amount"] - f["paid"]
            elif f["month"] >= end:
                later += f["amount"] - f["paid"]
            else:
                charges.append(f)
        entries = defaultdict(list)
        for p in rows("""SELECT * FROM ledger_entries WHERE student_id=? AND month>=? AND month<?
                        AND (channel!='TEST' OR ?) ORDER BY ts,id""", (sid, start, end, int(erp.DEMO))):
            entries[p["fee_id"]].append(p)
        return render("card", child=child, year=year, charges=charges,
                      entries=entries, earlier=earlier, later=later)

    @app.get("/class-register")
    @roles("admin")
    def class_register():
        cls, year = request.args.get("class", CLASSES[0]), school_year()
        if cls not in CLASSES:
            abort(400)
        periods = list(books.months(f"{year}-04", 12))
        matrix = {}
        for child in rows("""SELECT id,name,admission FROM students WHERE
            (active=1 AND class=?) OR id IN (SELECT student_id FROM fees
            WHERE billed_class=? AND month BETWEEN ? AND ?) ORDER BY name,admission""",
                          (cls, cls, periods[0], periods[-1])):
            matrix[child["id"]] = dict(child=child, cells=defaultdict(Counter), due=0, paid=0)
        for f in books.balances(db(), erp.DEMO, "class=? AND month BETWEEN ? AND ?",
                                (cls, periods[0], periods[-1])):
            record = matrix[f["student_id"]]
            cell = record["cells"][f["month"]]
            cell["paid"] += f["paid"]
            cell["due"] += f["amount"] - f["paid"]
            record["due"] += f["amount"] - f["paid"]
            record["paid"] += f["paid"]
        return render("class", cls=cls, year=year, periods=periods, matrix=list(matrix.values()))

    @app.route("/staff-register", methods=["GET", "POST"])
    @roles("admin")
    def staff_register():
        if request.method == "POST":
            day = calendar_day(field("day"))
            day_key, kind = day.isoformat(), field("kind")
            db().execute("BEGIN IMMEDIATE")
            if kind in ("Holiday", "Reopen"):
                if kind == "Holiday":
                    if one("SELECT 1 FROM staff_marks WHERE day=?", (day_key,)):
                        abort(409, "Review existing leave or absence marks before declaring a holiday.")
                    reason = field("reason", 120)
                    db().execute("INSERT OR REPLACE INTO closures VALUES(?,?)", (day_key, reason))
                else:
                    db().execute("DELETE FROM closures WHERE day=?", (day_key,))
                audit(kind, day_key)
            elif kind in (*books.MARKS, "Clear"):
                uid = field("user_id")
                if not one("SELECT 1 FROM users WHERE id=? AND role='teacher' AND active=1", (uid,)):
                    abort(400)
                if kind == "Clear":
                    db().execute("DELETE FROM staff_marks WHERE user_id=? AND day=?", (uid, day_key))
                else:
                    if day.weekday() == 6 or one("SELECT 1 FROM closures WHERE day=?", (day_key,)):
                        abort(409, "Leave and absence cannot be charged on closed days.")
                    if one("SELECT 1 FROM staff_events WHERE user_id=? AND day=?", (uid, day_key)):
                        abort(409, "A check-in already exists for this date.")
                    if kind == "Absent" and day_key > today():
                        abort(400)
                    db().execute("INSERT OR REPLACE INTO staff_marks VALUES(?,?,?)", (uid, day_key, kind))
                audit("staff mark " + kind, f"{uid} {day_key}")
            else:
                abort(400)
            db().commit()
            return redirect(url_for("staff_register", month=day_key[:7]))

        month = period(request.args.get("month", today()[:7]))
        year, number = map(int, month.split("-"))
        days = [date(year, number, d) for d in range(1, calendar.monthrange(year, number)[1]+1)]
        start, end = f"{books.session_start(month)}-04-01", days[-1].isoformat()
        closed = {d.isoformat(): "Sunday" for d in days if d.weekday() == 6}
        closed.update({r["day"]: r["reason"] for r in rows(
            "SELECT * FROM closures WHERE day BETWEEN ? AND ?", (days[0].isoformat(), end))})
        marks = defaultdict(dict)
        for r in rows("SELECT * FROM staff_marks WHERE day BETWEEN ? AND ?", (start, end)):
            marks[r["user_id"]][r["day"]] = r["kind"]
        for r in rows("SELECT * FROM staff_events WHERE day BETWEEN ? AND ? ORDER BY ts", (start, end)):
            mark = marks[r["user_id"]]
            if r["kind"] == "IN":
                mark[r["day"]] = r["ts"][11:16]
            elif r["day"] in mark:
                mark[r["day"]] += "–" + r["ts"][11:16]
        people = []
        for u in rows("SELECT id,name,staff_type,active FROM users WHERE role='teacher' ORDER BY name"):
            history = marks[u["id"]]
            if not u["active"] and not history:
                continue
            current, cumulative = Counter(), Counter()
            for key, value in history.items():
                label = value if value in books.MARKS else "Present"
                cumulative[label] += 1
                if key.startswith(month):
                    current[label] += 1
            people.append((u, history, current, cumulative))
        return render("staff", days=days, closed=closed, people=people, month=month,
                      marks=books.MARKS, start=start, end=end)
