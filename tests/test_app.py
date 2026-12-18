import os,tempfile,unittest
tmp=tempfile.TemporaryDirectory()
os.environ.update(SECRET_KEY="test-only-"+("x"*40),ADMIN_PASSWORD="test-password-123456",DATABASE_PATH=tmp.name+"/test.sqlite",COOKIE_SECURE="0",LOCAL_DEMO="0")
from app import app,db
class TestERP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r=app.test_cli_runner().invoke(args=["init-db"])
        assert r.exit_code==0,r.output
    def setUp(self):
        self.c=app.test_client()
    def csrf(self):
        with self.c.session_transaction() as s: return s["csrf"]
    def login(self):
        self.c.get("/login")
        return self.c.post("/login",data={"username":"principal","password":"test-password-123456","csrf":self.csrf()})
    def test_access(self):
        self.assertEqual(self.c.get("/").status_code,302)
        self.assertEqual(self.c.post("/login",data={}).status_code,403)
        self.assertEqual(self.login().status_code,302)
        self.assertEqual(self.c.get("/").status_code,200)
    def test_student_upsert_and_fee(self):
        self.login(); token=self.csrf() if self.c.get("/").status_code==200 else ""
        for name in ["Sample Student","Updated Sample"]:
            self.assertEqual(self.c.post("/students",data={"csrf":token,"admission":"DEMO-1","name":name,"class":"Nursery"}).status_code,302)
        with app.app_context(): s=db().execute("SELECT * FROM students WHERE admission='DEMO-1'").fetchone(); self.assertEqual(s["name"],"Updated Sample"); sid=s["id"]
        self.assertEqual(self.c.post("/fees",data={"csrf":token,"student_id":sid,"month":"2026-12","amount":"850"}).status_code,302)
        with app.app_context(): fid=db().execute("SELECT id FROM fees WHERE student_id=?",(sid,)).fetchone()["id"]
        self.assertEqual(self.c.post("/cash/"+str(fid),data={"csrf":token,"amount":"850"}).status_code,302)
        self.assertEqual(self.c.post("/cash/"+str(fid),data={"csrf":token,"amount":"1"}).status_code,400)
    def test_webhook_fail_closed(self):
        self.assertIn(self.c.post("/webhook/cashfree",json={}).status_code,(403,503))
    def test_local_demo_flow(self):
        import app as module
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d, patch.object(module,"DB",d+"/demo.sqlite"), patch.object(module,"DEMO",True), patch.dict(os.environ,{"DEMO_PASSWORD":"sample-password-123456"}), patch.dict(app.jinja_env.globals,{"local_demo":True}):
            self.assertEqual(app.test_cli_runner().invoke(args=["init-db"]).exit_code,0)
            self.assertEqual(app.test_cli_runner().invoke(args=["seed-demo"]).exit_code,0)
            parent=app.test_client()
            parent.get("/login")
            with parent.session_transaction() as s: token=s["csrf"]
            self.assertEqual(parent.post("/login",data={"username":"demo.parent","password":"sample-password-123456","csrf":token}).status_code,302)
            result=parent.get("/",headers={"Accept":"application/json"}).get_json()
            fid=result["fees"][0]["id"]
            self.assertEqual(result["fees"][0]["paid"],0)
            with parent.session_transaction() as s: token=s["csrf"]
            self.assertEqual(parent.post("/checkout/"+str(fid),data={"csrf":token}).status_code,200)
            with app.app_context(): oid=db().execute("SELECT id FROM orders").fetchone()["id"]
            for _ in range(2):
                self.assertEqual(parent.post("/demo/confirm/"+oid,data={"csrf":token}).status_code,302)
            self.assertEqual(parent.get("/",headers={"Accept":"application/json"}).get_json()["fees"][0]["paid"],85000)
            principal=app.test_client()
            principal.get("/login")
            with principal.session_transaction() as s: token=s["csrf"]
            principal.post("/login",data={"username":"principal","password":"test-password-123456","csrf":token})
            data=principal.get("/",headers={"Accept":"application/json"}).get_json()
            self.assertEqual(next(x for x in data["fees"] if x["id"]==fid)["paid"],85000)
            with app.app_context(): self.assertEqual(db().execute("SELECT COUNT(*) FROM payments").fetchone()[0],1)
            self.assertEqual(principal.get("/school-logo").status_code,200)
    def test_family_and_archive(self):
        import app as module
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d, patch.object(module,"DB",d+"/family.sqlite"), patch.object(module,"DEMO",True), patch.dict(os.environ,{"DEMO_PASSWORD":"sample-password-123456"}), patch.dict(app.jinja_env.globals,{"local_demo":True}):
            self.assertEqual(app.test_cli_runner().invoke(args=["init-db"]).exit_code,0)
            self.assertEqual(app.test_cli_runner().invoke(args=["seed-demo"]).exit_code,0)
            def sign_in(client,name,pw):
                client.get("/login")
                with client.session_transaction() as s: token=s["csrf"]
                self.assertEqual(client.post("/login",data={"username":name,"password":pw,"csrf":token}).status_code,302)
                self.assertEqual(client.get("/").status_code,200)
            def post(client,url,data):
                with client.session_transaction() as s: token=s["csrf"]
                return client.post(url,data={**data,"csrf":token})
            admin=app.test_client(); parent=app.test_client(); teacher=app.test_client()
            sign_in(admin,"principal","test-password-123456")
            sign_in(parent,"demo.parent","sample-password-123456")
            sign_in(teacher,"demo.teacher","sample-password-123456")
            visible=parent.get("/",headers={"Accept":"application/json"}).get_json()["fees"]
            self.assertGreaterEqual(len({x["class"] for x in visible}),2)
            ids=[str(x["id"]) for x in visible[:2]]
            with app.app_context():
                outsider=db().execute("SELECT f.id FROM fees f JOIN students s ON s.id=f.student_id WHERE s.parent_id IS NULL LIMIT 1").fetchone()[0]
                uid=db().execute("SELECT id FROM users WHERE username='demo.teacher'").fetchone()[0]
                sid=db().execute("SELECT id FROM students WHERE class='4'").fetchone()[0]
            self.assertEqual(post(parent,"/family/checkout",{"fee_ids":[ids[0],str(outsider)]}).status_code,403)
            self.assertEqual(post(parent,"/family/checkout",{"fee_ids":ids}).status_code,200)
            with app.app_context(): oid=db().execute("SELECT id FROM family_orders").fetchone()[0]
            for _ in range(2):
                self.assertEqual(post(parent,"/family/confirm/"+oid,{}).status_code,302)
            self.assertEqual(parent.get("/family/receipt/"+oid).status_code,200)
            self.assertEqual(teacher.get("/api/fee-summary").status_code,403)
            summary=admin.get("/api/fee-summary").get_json()["fees"]
            self.assertEqual(sum(x["paid"] for x in summary),170000)
            with app.app_context(): self.assertEqual(db().execute("SELECT COUNT(*) FROM payments").fetchone()[0],2)
            self.assertEqual(post(admin,"/students/"+str(sid)+"/status",{"active":"0"}).status_code,302)
            self.assertEqual(teacher.get("/",headers={"Accept":"application/json"}).get_json()["students"],[])
            self.assertEqual(post(admin,"/students/"+str(sid)+"/status",{"active":"1"}).status_code,302)
            self.assertEqual(len(teacher.get("/",headers={"Accept":"application/json"}).get_json()["students"]),1)
            self.assertEqual(post(admin,"/users/"+str(uid)+"/status",{"active":"0"}).status_code,302)
            self.assertEqual(teacher.get("/").status_code,302)
            self.assertEqual(post(admin,"/users/"+str(uid)+"/status",{"active":"1"}).status_code,302)
            self.assertEqual(teacher.get("/").status_code,302)
            sign_in(teacher,"demo.teacher","sample-password-123456")
            self.assertEqual(post(admin,"/users",{"role":"staff","username":"demo.staff","password":"sample-password-123456","name":"Sample Staff"}).status_code,302)
            staff=app.test_client(); sign_in(staff,"demo.staff","sample-password-123456")
            self.assertEqual(staff.get("/",headers={"Accept":"application/json"}).get_json()["students"],[])
if __name__=="__main__": unittest.main()


