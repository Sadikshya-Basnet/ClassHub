"""Automated checks for the ClassHub prototype. Run: python3 test_classhub.py"""
import io, os, re, tempfile, sys
from datetime import datetime, timedelta
os.environ["CLASSHUB_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
import app as A

c = A.app.test_client
results = []
def check(name, cond):
    results.append((name, bool(cond))); print(("PASS " if cond else "FAIL ") + name)

def token(cl, url="/login"):
    h = cl.get(url).get_data(as_text=True)
    m = re.search(r'name="csrf_token" value="([^"]+)"', h)
    return m.group(1) if m else None

def post(cl, url, data=None, **kw):
    with cl.session_transaction() as s:
        t = s.get("csrf") or "x"; s["csrf"] = t
    d = dict(data or {}); d["csrf_token"] = t
    return cl.post(url, data=d, follow_redirects=True, **kw)

def login(email, pw):
    cl = c(); token(cl)
    r = post(cl, "/login", {"email": email, "password": pw})
    return cl, r.get_data(as_text=True)

# ---- login / first-login rules
cl, h = login("admin@edu.com", "wrong")
check("wrong password rejected", "Invalid email or password" in h)
cl, h = login("admin@edu.com", "Admin@123")
check("first login forces password change", "Set your new password" in h)
check("cannot skip password change", "Set your new password" in cl.get("/admin/users", follow_redirects=True).get_data(as_text=True))
h = post(cl, "/change-password", {"old": "Admin@123", "new": "Admin@123", "again": "Admin@123"}).get_data(as_text=True)
check("new password must differ from temporary", "different" in h)
h = post(cl, "/change-password", {"old": "Admin@123", "new": "short", "again": "short"}).get_data(as_text=True)
check("weak password rejected", "at least 8" in h)
h = post(cl, "/change-password", {"old": "Admin@123", "new": "Admin@456", "again": "Admin@456"}).get_data(as_text=True)
check("admin lands on administrator dashboard", "Administrator dashboard" in h)
admin = cl

# ---- admin creates accounts
h = post(admin, "/admin/users", {"name": "X", "email": "x@gmail.com", "role": "student", "password": "Temp@1234"}).get_data(as_text=True)
check("non-school email rejected", "school email" in h)
h = post(admin, "/admin/users", {"name": "Dup", "email": "aarati.ray@edu.com", "role": "student", "password": "Temp@1234"}).get_data(as_text=True)
check("duplicate email rejected", "already exists" in h)
h = post(admin, "/admin/users", {"name": "New Student", "email": "new.student@edu.com", "role": "student", "password": "Temp@1234"}).get_data(as_text=True)
check("admin creates account", "Account created" in h and "new.student@edu.com" in h)
check("no registration route", c().get("/register").status_code == 404)

# ---- classroom assignment
h = post(admin, "/admin/classrooms", {"name": "Networks", "course_code": "cs201", "description": "d"}).get_data(as_text=True)
check("admin creates classroom", "Networks" in h and "CS201" in h)
st, _ = login("sadikshya.mit@edu.com", "Temp@1234")
h = post(st, "/change-password", {"old": "Temp@1234", "new": "Student@1", "again": "Student@1"}).get_data(as_text=True)
check("student empty state before assignment", "No classrooms assigned yet" in h)
check("student blocked from admin pages", st.get("/admin/users").status_code == 403)
uid = A.q("SELECT id FROM users WHERE email='sadikshya.mit@edu.com'", one=True)["id"] if False else None
with A.app.app_context():
    sid = A.q("SELECT id FROM users WHERE email='sadikshya.mit@edu.com'", one=True)["id"]
    tid = A.q("SELECT id FROM users WHERE email='aarati.ray@edu.com'", one=True)["id"]
    cid = A.q("SELECT id FROM classrooms WHERE course_code='CS401'", one=True)["id"]
    other = A.q("SELECT id FROM classrooms WHERE course_code='CS305'", one=True)["id"]
post(admin, f"/admin/classrooms/{cid}", {"action": "assign", "user_ids": [str(sid), str(tid)]})
h = st.get("/dashboard").get_data(as_text=True)
check("assigned classroom appears automatically after login", "Software Engineering" in h)
check("unassigned classroom hidden", "Database Systems" not in h)
check("student cannot open unassigned classroom", st.get(f"/classroom/{other}").status_code == 403)
check("student opens assigned classroom", st.get(f"/classroom/{cid}").status_code == 200)

# ---- teacher
te, _ = login("aarati.ray@edu.com", "Temp@1234")
post(te, "/change-password", {"old": "Temp@1234", "new": "Teacher@1", "again": "Teacher@1"})
d = datetime.now().strftime("%Y-%m-%d")
past = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
h = post(te, f"/classroom/{cid}/schedule", {"topic": "Old", "class_date": past, "start_time": "09:00", "end_time": "10:00"}).get_data(as_text=True)
check("past class time rejected", "already passed" in h)
start = (datetime.now() - timedelta(minutes=5)).strftime("%H:%M"); end = "23:59"
if start > end: start = "00:00"
h = post(te, f"/classroom/{cid}/schedule", {"topic": "Sprint demo", "class_date": d, "start_time": "00:00", "end_time": "23:59"}).get_data(as_text=True)
check("teacher schedules class", "Sprint demo" in h and "live" in h)
sid_cls = A.sqlite3.connect(A.DB).execute("SELECT id FROM scheduled_classes").fetchone()[0]
r = st.get(f"/live/{sid_cls}")
check("student joins live class and sees mic/camera controls", r.status_code == 200 and "Mute microphone" in r.get_data(as_text=True))
post(te, f"/class/{sid_cls}/end")
h = st.get(f"/live/{sid_cls}", follow_redirects=True).get_data(as_text=True)
check("ended class is blocked", "has ended" in h)
h = post(te, f"/classroom/{cid}/materials", {"title": "Bad", "file": (io.BytesIO(b"x"), "virus.exe")}, content_type="multipart/form-data").get_data(as_text=True)
check("unsupported material format rejected", "Unsupported format" in h)
h = post(te, f"/classroom/{cid}/materials", {"title": "Notes", "file": (io.BytesIO(b"hello"), "notes.pdf")}, content_type="multipart/form-data").get_data(as_text=True)
check("teacher uploads material", "Material uploaded" in h)
with A.app.app_context(): mid = A.q("SELECT id FROM materials", one=True)["id"]
r = st.get(f"/download/material/{mid}")
check("student downloads material", r.status_code == 200 and r.data == b"hello")
h = post(te, f"/classroom/{cid}/assignments", {"title": "A1", "description": "d", "deadline": ""}).get_data(as_text=True)
check("assignment needs deadline", "valid deadline" in h)
fut = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
post(te, f"/classroom/{cid}/assignments", {"title": "Open work", "description": "do it", "deadline": fut})
pastdl = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
post(te, f"/classroom/{cid}/assignments", {"title": "Late work", "description": "too late", "deadline": pastdl})
with A.app.app_context():
    ao = A.q("SELECT id FROM assignments WHERE title='Open work'", one=True)["id"]
    al = A.q("SELECT id FROM assignments WHERE title='Late work'", one=True)["id"]

# ---- scheduling clashes
tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
post(te, f"/classroom/{cid}/schedule", {"topic": "A", "class_date": tomorrow, "start_time": "08:00", "end_time": "09:00"})
h = post(te, f"/classroom/{cid}/schedule", {"topic": "B", "class_date": tomorrow, "start_time": "08:30", "end_time": "09:30"}).get_data(as_text=True)
check("same teacher cannot double-book", "already teach" in h)
check("back-to-back classes allowed", "Class scheduled" in post(te, f"/classroom/{cid}/schedule", {"topic": "C", "class_date": tomorrow, "start_time": "09:00", "end_time": "10:00"}).get_data(as_text=True))
post(admin, "/admin/users", {"name": "Second Teacher", "email": "t2@edu.com", "role": "teacher", "password": "Temp@1234"})
with A.app.app_context(): t2 = A.q("SELECT id FROM users WHERE email='t2@edu.com'", one=True)["id"]
post(admin, "/admin/classrooms", {"name": "Maths", "course_code": "m1", "description": ""})
with A.app.app_context(): mc = A.q("SELECT id FROM classrooms WHERE course_code='M1'", one=True)["id"]
post(admin, f"/admin/classrooms/{mc}", {"action": "assign", "user_ids": [str(t2), str(sid)]})
te2, _ = login("t2@edu.com", "Temp@1234"); post(te2, "/change-password", {"old": "Temp@1234", "new": "Teacher@2", "again": "Teacher@2"})
h = post(te2, f"/classroom/{mc}/schedule", {"topic": "Maths", "class_date": tomorrow, "start_time": "08:00", "end_time": "09:00"}).get_data(as_text=True)
check("class blocked when a shared student is already booked", "student(s) in this classroom already have" in h)
check("different time for same students is fine", "Class scheduled" in post(te2, f"/classroom/{mc}/schedule", {"topic": "Maths", "class_date": tomorrow, "start_time": "13:00", "end_time": "14:00"}).get_data(as_text=True))

# ---- 1-year limit and start-early join
far = (datetime.now() + timedelta(days=800)).strftime("%Y-%m-%d")
h = post(te, f"/classroom/{cid}/schedule", {"topic": "Far", "class_date": far, "start_time": "10:00", "end_time": "11:00"}).get_data(as_text=True)
check("class more than 1 year ahead rejected", "up to 1 year ahead" in h)
nxt = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
post(te, f"/classroom/{cid}/schedule", {"topic": "Next month", "class_date": nxt, "start_time": "10:00", "end_time": "11:00"})
with A.app.app_context(): fid = A.q("SELECT id FROM scheduled_classes WHERE topic='Next month'", one=True)["id"]
h = st.get(f"/live/{fid}", follow_redirects=True).get_data(as_text=True)
check("student cannot join before teacher starts", "has not started this class yet" in h)
check("no Join button before start", "Join class" not in st.get(f"/classroom/{cid}").get_data(as_text=True).split("Next month")[1][:600])
te.get(f"/live/{fid}")
check("after teacher starts, student sees Join button", "Join class" in st.get(f"/classroom/{cid}").get_data(as_text=True))
check("after teacher starts, student can join", st.get(f"/live/{fid}").status_code == 200)

# ---- student submit
h = post(st, f"/assignment/{al}/submit", {"file": (io.BytesIO(b"x"), "a.pdf")}, content_type="multipart/form-data").get_data(as_text=True)
check("submission after deadline blocked", "deadline has passed" in h)
h = post(st, f"/assignment/{ao}/submit", {"file": (io.BytesIO(b"x"), "a.exe")}, content_type="multipart/form-data").get_data(as_text=True)
check("unsupported submission format rejected", "Unsupported file" in h)
h = post(st, f"/assignment/{ao}/submit", {"file": (io.BytesIO(b"work"), "answer.pdf")}, content_type="multipart/form-data").get_data(as_text=True)
check("submission confirmed", "submitted successfully" in h)

# ---- teacher grades
h = te.get(f"/assignment/{ao}").get_data(as_text=True)
check("teacher sees submission", "answer.pdf" in h)
with A.app.app_context(): sub = A.q("SELECT id FROM submissions", one=True)["id"]
check("teacher downloads submission", te.get(f"/download/submission/{sub}").data == b"work")
h = post(te, f"/submission/{sub}/grade", {"grade": "abc"}).get_data(as_text=True)
check("non-numeric marks rejected", "as a number" in h)
h = post(te, f"/submission/{sub}/grade", {"grade": "101"}).get_data(as_text=True)
check("marks above the total are rejected", "between 0 and 100" in h)
post(te, f"/submission/{sub}/grade", {"grade": "85", "feedback": "Well done"})
h = st.get(f"/classroom/{cid}").get_data(as_text=True)
check("student sees marks and feedback", "Well done" in h and "85 / 100" in h)
# second graded assignment in the same subject -> aggregate
post(te, f"/classroom/{cid}/assignments", {"title": "Week 2", "description": "d", "deadline": fut, "max_marks": "50"})
with A.app.app_context(): a2 = A.q("SELECT id FROM assignments WHERE title='Week 2'", one=True)["id"]
post(st, f"/assignment/{a2}/submit", {"file": (io.BytesIO(b"w2"), "w2.pdf")}, content_type="multipart/form-data")
with A.app.app_context(): sub2 = A.q("SELECT id FROM submissions WHERE assignment_id=?", (a2,), one=True)["id"]
post(te, f"/submission/{sub2}/grade", {"grade": "40"})
h = st.get("/grades").get_data(as_text=True)
check("grades page groups by subject with an aggregate total", "125 / 150" in h and "83.3%" in h)
check("student classroom page shows running total", "125 / 150" in st.get(f"/classroom/{cid}").get_data(as_text=True))
h = te.get(f"/classroom/{cid}/marks").get_data(as_text=True)
check("teacher marks summary shows each student's total", "125 / 150" in h)
check("student cannot open the marks summary", st.get(f"/classroom/{cid}/marks").status_code == 403)
check("bad total marks rejected", "Total marks must be" in post(te, f"/classroom/{cid}/assignments", {"title": "Z", "description": "d", "deadline": fut, "max_marks": "0"}).get_data(as_text=True))
check("student cannot grade", post(st, f"/submission/{sub}/grade", {"grade": "F"}).status_code == 403)

# ---- admin management
post(admin, "/admin/users/%d/toggle" % sid)
x, h = login("sadikshya.mit@edu.com", "Student@1")
check("deactivated account cannot log in", "deactivated" in h)
post(admin, "/admin/users/%d/toggle" % sid)
x, h = login("sadikshya.mit@edu.com", "Student@1")
check("reactivated account can log in", "My classrooms" in h)
h = post(admin, f"/admin/classrooms/{other}/delete", {}).get_data(as_text=True)
check("delete needs confirmation", "confirm" in h.lower())
h = post(admin, f"/admin/classrooms/{other}/delete", {"confirm": "yes"}).get_data(as_text=True)
check("classroom deleted leaves active list", "Database Systems" not in h)
# ---- admin password reset
x, _ = login("t2@edu.com", "Teacher@2")
h = post(admin, "/admin/users/%d/reset-password" % t2).get_data(as_text=True)
m = re.search(r"Temporary password: (Temp@[0-9a-f]{6})", h)
check("admin resets a user's password and sees the temporary one", bool(m))
x, h = login("t2@edu.com", "Teacher@2")
check("old password stops working after reset", "Invalid email or password" in h)
x, h = login("t2@edu.com", m.group(1))
check("reset password forces a change at next login", "Set your new password" in h)
check("non-admin cannot reset passwords", st.post("/admin/users/%d/reset-password" % t2, data={"csrf_token": "x"}).status_code in (400, 403))
r = c().post("/login", data={"email": "a", "password": "b"})
check("forms without CSRF token rejected", r.status_code == 400)

bad = [n for n, ok in results if not ok]
print("\n%d checks, %d failed" % (len(results), len(bad)))
sys.exit(1 if bad else 0)
