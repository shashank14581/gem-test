import os,tempfile,unittest
tmp=tempfile.TemporaryDirectory()
os.environ.update(SECRET_KEY="test-only-"+("x"*40),ADMIN_PASSWORD="test-password-123456",DATABASE_PATH=tmp.name+"/test.sqlite",COOKIE_SECURE="0")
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
if __name__=="__main__": unittest.main()
