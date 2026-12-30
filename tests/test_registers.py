import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "x" * 40)
import app as erp
import accounting


class Registers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(erp, "DB", tmp.name + "/pilot.sqlite"))
        self.enterContext(patch.object(erp, "DEMO", False))
        self.enterContext(patch.dict(os.environ, {"ADMIN_PASSWORD": "test-only-password", "ADMIN_USERNAME": "principal"}))
        self.enterContext(patch.dict(erp.app.config, {"TESTING": True, "SESSION_COOKIE_SECURE": False}))
        self.initialize()
        with erp.app.app_context():
            erp.db().executemany("INSERT INTO users(id,username,name,role,password) VALUES(?,?,?,?,?)", [
                (2, "family", "Parent A", "parent", "unused"),
                (3, "other", "Parent B", "parent", "unused"),
                (4, "staff", "Teacher A", "teacher", "unused")])
            erp.db().commit()
        self.admin = self.client(1)
        self.parent = self.client(2)
        self.other = self.client(3)
        self.staff = self.client(4)

    def initialize(self):
        r = erp.app.test_cli_runner().invoke(args=["init-db"])
        if r.exception:
            raise r.exception

    def client(self, uid):
        client = erp.app.test_client()
        with client.session_transaction() as s:
            s.update(uid=uid, csrf="test-token")
        return client

    def post(self, path, data, status=302, client=None):
        response = (client or self.admin).post(path, data={"csrf": "test-token", **data})
        self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:400])
        return response

    def query(self, sql, *args):
        with erp.app.app_context():
            return erp.rows(sql, args)

    def charge(self, sid, head="Tuition", period="2026-12"):
        return self.query("SELECT * FROM fee_balances WHERE student_id=? AND head=? AND month=?",
                          sid, head, period)[0]

    def admit(self, key="A", rider=False, status=302, **updates):
        data = {"admission": key, "name": "Student " + key, "class": "LKG", "parent_id": "2",
                "start": "2026-12", "tuition": "875.25", "card": "50", "kit": "125",
                "exam": "250", "rider": "no", "phase": "issue"}
        if rider is True:
            data.update(rider="yes", route="Route A", transport="400")
        elif rider:
            data["rider"] = rider
        return self.post("/admissions", {**data, **updates}, status)

    def test_preview_issue_repeat_and_cross_year(self):
        preview = self.admit(rider=True, phase="review", status=200)
        self.assertIn("₹4,250.75", preview.get_data(as_text=True))
        edit = self.admit(rider=True, phase="edit", status=200)
        self.assertIn('value="Route A"', edit.text)
        self.assertIn('value="875.25"', edit.text)
        self.assertFalse(self.query("SELECT * FROM students"))
        self.admit(rider=True)
        self.admit(rider=True, status=409)
        charges = self.query("SELECT * FROM fees")
        self.assertEqual(len(charges), 9)
        self.assertEqual(sum(x["amount"] for x in charges), 425075)
        for head in ("Tuition", "Conveyance"):
            self.assertEqual(sorted(x["month"] for x in charges if x["head"] == head),
                             ["2026-12", "2027-01", "2027-02"])
        self.assertCountEqual([x["head"] for x in charges if x["month"] == "2026-12"],
                              ["Exam", "I-card", "Tie + belt", "Tuition", "Conveyance"])
        self.assertFalse(self.query("SELECT * FROM payments"))
        self.initialize()
        self.assertEqual(len(self.query("SELECT * FROM fees")), 9)

    def test_non_riders_and_input_validation(self):
        for overrides in ({"exam": ""}, {"kit": "-1"}, {"tuition": "1.005"}, {"start": "2026-13"},
                          {"transport": "200"}, {"parent_id": "4"}, {"rider": "yes"}):
            self.admit(status=400, **overrides)
        self.assertFalse(self.query("SELECT * FROM students"))
        self.admit()
        self.assertEqual(len(self.query("SELECT * FROM fees")), 6)
        self.post("/fees", dict(student_id=1, month="2027-01", head="Conveyance", amount=400), 400)
        self.post("/fees", dict(student_id=1, month="2026-12", head="Books", amount="900"))
        self.assertEqual(self.charge(1, "Books")["amount"], 90000)
        self.assertFalse(self.query("SELECT * FROM fees WHERE head='Conveyance'"))

    def test_recurring_billing_does_not_rebill_or_change_history(self):
        self.admit(rider=True)
        self.admit("B")
        self.admit("C")
        self.post("/students/3/status", {"active": "0"})
        for month in ("2027-01", "2027-03", "2027-03"):
            self.post("/billing", {"class": "LKG", "month": month, "action": "issue"})
        self.assertEqual(len(self.query("SELECT * FROM fees WHERE month='2027-01'")), 4)
        self.assertEqual(len(self.query("SELECT * FROM fees WHERE month='2027-03'")), 3)
        plan = dict(student_id=1, tuition="920", rider="no", action="plan")
        self.post("/billing", dict(plan, month="2027-03"), 409)
        self.post("/billing", dict(plan, month="2027-04"))
        self.post("/students", {"admission": "A", "class": "UKG", "name": "Student A", "parent_id": "2"})
        self.post("/billing", {"class": "UKG", "month": "2027-04", "action": "issue"})
        self.assertEqual(self.charge(1, period="2027-04")["amount"], 92000)
        self.assertEqual(self.charge(1)["class"], "LKG")
        self.assertFalse(self.query("SELECT * FROM fees WHERE month='2027-04' AND head='Conveyance'"))
        self.assertIn("Student A", self.admin.get("/class-register?class=LKG&year=2026").text)

    def test_partial_sibling_collection_reconciles_all_views(self):
        self.admit()
        self.admit("B", **{"class": "6"})
        first, second = self.charge(1)["id"], self.charge(2, "Exam")["id"]
        data = {"sid": 1, "channel": "UPI", "upi_reference": "test01234", "verified": "yes",
                "amount": "350.25", "token": "a"*24, f"pay_{first}": "100.25", f"pay_{second}": "250"}
        self.post("/collect", dict(data, verified=""), 400)
        self.post("/collect", dict(data, amount="1"), 400)
        response = self.post("/collect", data)
        self.assertEqual(self.post("/collect", data).location, response.location)
        self.post("/collect", dict(data, token="b"*24, upi_reference="TEST01234"), 409)
        self.post("/collect", dict(data, channel="CASH", upi_reference=""), 409)
        self.assertEqual(self.charge(1)["received"], 10025)
        self.assertEqual(self.charge(2, "Exam")["received"], 25000)
        self.assertEqual(len(self.query("SELECT * FROM collections")), 1)
        self.assertEqual(len(self.query("SELECT * FROM payments")), 2)
        self.assertEqual(sum(f["paid"] for f in self.admin.get("/api/fee-summary").json["fees"]), 35025)
        for url in ["/daybook", response.location]:
            self.assertIn("₹350.25", self.admin.get(url).text)
        self.assertEqual(self.admin.get("/daybook").text.count(response.location), 1)
        for sid in (1,2):
            card = self.parent.get(f"/fee-card/{sid}?year=2026").text
            self.assertIn(response.location, card)
            self.assertNotIn("TEST01234", card)
            self.assertEqual(self.other.get(f"/fee-card/{sid}").status_code, 403)
        self.assertIn("₹775.00", self.parent.get("/fee-card/1?year=2026").text)
        self.assertEqual(self.parent.get(response.location).status_code, 200)
        self.assertEqual(self.other.get(response.location).status_code, 403)
        self.post(f"/cash/{first}", {"amount":"775.01"}, 400)
        self.post("/students", {"admission":"B", "name":"Student B", "class":"6", "parent_id":3})
        for client in (self.parent, self.other):
            self.assertEqual(client.get(response.location).status_code, 403)

    def test_reject_bad_split_and_unrelated_families_atomically(self):
        self.admit()
        self.admit("B", parent_id="3")
        self.admit("C", parent_id="")
        self.admit("D", parent_id="")
        a, b, c, d = (self.charge(i)["id"] for i in range(1,5))
        data = {"sid": 1, "channel": "CASH", "amount": "20", "token": "a"*24}
        self.post("/collect", {**data, f"pay_{a}":"10", f"pay_{b}":"10"}, 403)
        self.post("/collect", {**data, "sid":3, f"pay_{c}":"10", f"pay_{d}":"10"}, 403)
        self.post("/collect", {**data, "amount":"1000", f"pay_{a}":"1000"}, 409)
        self.assertFalse(self.query("SELECT * FROM payments"))
        self.assertFalse(self.query("SELECT * FROM collections"))
        self.post("/collect", {**data, f"pay_{a}":"20"})
        self.assertEqual(self.charge(1)["received"],2000)

    def test_staff_leave_holidays_and_checkins(self):
        for kind, day in [("Casual","2026-04-01"), ("Medical","2026-05-01"), ("Unpaid","2026-05-02")]:
            self.post("/staff-register", dict(user_id=4, kind=kind, day=day))
        self.post("/staff-register", dict(kind="Holiday", reason="School closed", day="2026-05-04"))
        for day in ("2026-05-03", "2026-05-04"):
            self.post("/staff-register", dict(user_id=4, kind="Unpaid", day=day), 409)
        with patch.object(erp,"today",return_value="2026-05-01"), patch.object(erp,"now",return_value="2026-05-01T08:15:00+05:30"):
            self.post("/staff", dict(kind="IN",teacher_id=4,reason="Test"),409)
            self.post("/staff-register", dict(user_id=4, kind="Clear", day="2026-05-01"))
            self.post("/staff", dict(kind="IN",teacher_id=4,reason="Test"))
            self.post("/staff-register", dict(user_id=4, kind="Unpaid", day="2026-05-01"),409)
        report = self.admin.get("/staff-register?month=2026-05").text
        for item in ("School closed","08:15","Unpaid","0 / 1","1 / 1"):
            self.assertIn(item, report)

    def test_authorization_and_rendering(self):
        self.admit()
        for path in ("/admissions","/billing","/collect?sid=1","/class-register","/staff-register","/daybook"):
            self.assertEqual(self.admin.get(path).status_code, 200)
            for client in (self.parent, self.staff):
                self.assertEqual(client.get(path).status_code, 403)
        self.assertEqual(self.staff.get("/fee-card/1").status_code,403)
        self.assertEqual(self.admin.post("/admissions",data={}).status_code,403)
        self.post("/collect", {}, 403, client=self.parent)
        self.post("/admissions", {}, 403, client=self.staff)
        self.assertEqual(self.admin.get("/daybook?date=2026-02-30").status_code,400)

    def test_upgrade_preserves_foreign_keys_and_ignores_sandbox(self):
        with erp.app.app_context():
            db = erp.db()
            db.executescript("""
                DROP VIEW ledger_entries;
                DROP VIEW fee_balances;
                DROP TABLE payments;
                DROP TABLE fees;
                CREATE TABLE fees(id INTEGER PRIMARY KEY,student_id INTEGER REFERENCES students(id),
                    month TEXT,amount INTEGER,UNIQUE(student_id,month));
                CREATE TABLE payments(id INTEGER PRIMARY KEY,fee_id INTEGER REFERENCES fees(id),
                    amount INTEGER,channel TEXT,reference TEXT UNIQUE,ts TEXT);
                INSERT INTO students VALUES(9,'OLD','Legacy','4',2,1);
                INSERT INTO fees VALUES(27,9,'2026-08',50000);
                INSERT INTO payments VALUES(51,27,12000,'CASH','old-cash','2026-08-01T10:01:00+05:30');
                INSERT INTO payments VALUES(52,27,50000,'TEST','old-test','2026-08-01T10:02:00+05:30');
                INSERT INTO orders VALUES('old-order',27,50000,NULL);
                INSERT INTO family_orders VALUES('old-family',2,50000,'2026-08-01',NULL);
                INSERT INTO family_items VALUES('old-family',27,50000);
            """)
            accounting.migrate(db)
            accounting.migrate(db)
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(db.execute("SELECT fee_id FROM payments WHERE id=51").fetchone()[0],27)
            self.assertEqual(db.execute("SELECT fee_id FROM family_items").fetchone()[0],27)
        self.assertEqual(self.admin.get("/api/fee-summary").json["fees"][0]["paid"],12000)
        for path in ("/fee-card/9?year=2026", "/daybook?date=2026-08-01"):
            html = self.admin.get(path).text
            self.assertIn("old-cash", html)
            self.assertNotIn("old-test", html)
        self.assertEqual(self.parent.get("/collections/old-test").status_code,404)
