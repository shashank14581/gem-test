"""School fee rules. All amounts are integer paise, all periods are YYYY-MM."""
from collections import defaultdict

HEADS = ("Tuition", "I-card", "Tie + belt", "Exam", "Conveyance", "Books", "Prior dues", "Other")
LEAVE = ("Casual", "Medical", "Unpaid")
MARKS = (*LEAVE, "Absent")


def months(start, count):
    year, month = map(int, start.split("-"))
    for i in range(count):
        y, m = divmod(month - 1 + i, 12)
        yield f"{year + y:04d}-{m + 1:02d}"


def session_start(period):
    return int(period[:4]) - (int(period[5:7]) < 4)


def admission_lines(start, tuition, card, kit, exam, transport):
    """Generate three distinct tuition periods and the same periods for riders."""
    items = []
    for period in months(start, 3):
        items.append((period, "Tuition", tuition))
        if transport:
            items.append((period, "Conveyance", transport))
    for head, price in (("I-card", card), ("Tie + belt", kit), ("Exam", exam)):
        items.append((start, head, price))
    return items


def migrate(conn):
    """Upgrade the two v0.3 CHECK/UNIQUE constraints without renumbering any IDs."""
    if conn.in_transaction:
        raise RuntimeError("Run the register migration outside a transaction")
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""CREATE TABLE IF NOT EXISTS collections(
            code TEXT PRIMARY KEY, parent_id INTEGER REFERENCES users(id),
            upi_reference TEXT UNIQUE, actor INTEGER NOT NULL REFERENCES users(id))""")
        if "head" not in {r[1] for r in conn.execute("PRAGMA table_info(fees)")}:
            conn.execute("""CREATE TABLE upgraded_fees(
                id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id),
                month TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
                head TEXT NOT NULL DEFAULT 'Tuition', billed_class TEXT NOT NULL,
                UNIQUE(student_id,month,head))""")
            conn.execute("""INSERT INTO upgraded_fees(id,student_id,month,amount,billed_class)
                SELECT id,student_id,month,amount,(SELECT class FROM students WHERE id=student_id)
                FROM fees""")
            conn.execute("DROP TABLE fees")
            conn.execute("ALTER TABLE upgraded_fees RENAME TO fees")
        if "collection" not in {r[1] for r in conn.execute("PRAGMA table_info(payments)")}:
            conn.execute("""CREATE TABLE upgraded_payments(
                id INTEGER PRIMARY KEY, fee_id INTEGER NOT NULL REFERENCES fees(id),
                amount INTEGER NOT NULL CHECK(amount>0),
                channel TEXT NOT NULL CHECK(channel IN ('CASH','TEST','UPI')),
                reference TEXT UNIQUE NOT NULL, ts TEXT NOT NULL,
                collection TEXT REFERENCES collections(code), UNIQUE(collection,fee_id),
                CHECK(channel!='UPI' OR collection IS NOT NULL))""")
            conn.execute("""INSERT INTO upgraded_payments(id,fee_id,amount,channel,reference,ts)
                SELECT id,fee_id,amount,channel,reference,ts FROM payments""")
            conn.execute("DROP TABLE payments")
            conn.execute("ALTER TABLE upgraded_payments RENAME TO payments")
        conn.execute("CREATE INDEX IF NOT EXISTS payments_fee ON payments(fee_id,channel)")
        conn.execute("CREATE INDEX IF NOT EXISTS payments_ts ON payments(ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS fees_class ON fees(billed_class,month)")
        conn.execute("""CREATE TABLE IF NOT EXISTS rate_plans(
            student_id INTEGER NOT NULL REFERENCES students(id), effective TEXT NOT NULL,
            tuition INTEGER NOT NULL CHECK(tuition>0), transport INTEGER NOT NULL CHECK(transport>=0),
            route TEXT NOT NULL, PRIMARY KEY(student_id,effective),
            CHECK((transport=0 AND route='') OR (transport>0 AND length(route)>0)))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS closures(
            day TEXT PRIMARY KEY, reason TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS staff_marks(
            user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('Casual','Medical','Unpaid','Absent')),
            PRIMARY KEY(user_id,day))""")
        # One projection for the portal, statements, posting checks and polling API.
        conn.execute("""CREATE VIEW IF NOT EXISTS fee_balances AS
            SELECT f.*,s.name,s.admission,s.parent_id,s.active,f.billed_class AS class,
            COALESCE((SELECT SUM(amount) FROM payments WHERE fee_id=f.id AND channel IN ('CASH','UPI')),0) received,
            COALESCE((SELECT SUM(amount) FROM payments WHERE fee_id=f.id AND channel='TEST'),0) tested
            FROM fees f JOIN students s ON f.student_id=s.id""")
        conn.execute("""CREATE VIEW IF NOT EXISTS ledger_entries AS
            SELECT p.*,f.month,f.head,f.billed_class AS class,s.name,s.admission,
                   s.id AS student_id,s.parent_id,
                   COALESCE(p.collection, CASE WHEN p.reference LIKE 'FAMILY-%'
                   THEN substr(p.reference,1,length(p.reference)-length(CAST(p.fee_id AS TEXT))-1)
                   ELSE p.reference END) AS receipt
            FROM payments p JOIN fees f ON p.fee_id=f.id JOIN students s ON s.id=f.student_id""")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Unresolved foreign keys. Restore and reconcile the original database.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def balances(conn, demo, condition="1", args=()):
    # condition is a fixed SQL fragment supplied by the calling route.
    return conn.execute(f"""SELECT *,received + ? * tested AS paid FROM fee_balances
        WHERE {condition} ORDER BY month, student_id,id""", (int(demo), *args)).fetchall()


def plan_for(conn, sid, period):
    return conn.execute("""SELECT * FROM rate_plans WHERE student_id=? AND effective<=?
        ORDER BY effective DESC LIMIT 1""", (sid, period)).fetchone()


def create_month(conn, cls, period):
    """Never modify an existing invoice, including advance or partially paid charges."""
    issued, conflicts, missing = 0, [], []
    for student in conn.execute("SELECT id,admission FROM students WHERE active=1 AND class=?", (cls,)):
        sid = student["id"]
        plan = plan_for(conn, sid, period)
        if not plan:
            missing.append(student["admission"])
            continue
        for head, amount in (("Tuition", plan["tuition"]), ("Conveyance", plan["transport"])):
            existing = conn.execute("SELECT amount FROM fees WHERE student_id=? AND month=? AND head=?",
                                    (sid, period, head)).fetchone()
            if existing:
                if existing["amount"] != amount:
                    conflicts.append(f"{student['admission']} ({head})")
            elif amount:
                conn.execute("INSERT INTO fees(student_id,month,head,amount,billed_class) VALUES(?,?,?,?,?)",
                             (sid, period, head, amount, cls))
                issued += 1
    return issued, conflicts, missing


def by_receipt(entries):
    groups = defaultdict(list)
    for entry in entries:
        groups[entry["receipt"]].append(entry)
    return groups
