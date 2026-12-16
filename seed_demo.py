"""Optional: fill ClassHub with demo data (run once, before starting the app).
Passwords here are already changed so you can log in straight away:
  admin@edu.com / Admin@123   aarati.ray@edu.com / Teacher@1   sadikshya.mit@edu.com / Student@1
Delete classhub.db to start again from the plain seed (temporary passwords)."""
import app as A
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash as h
with A.app.app_context():
    d = A.db()
    for e, p in (("admin@edu.com", "Admin@123"), ("aarati.ray@edu.com", "Teacher@1"),
                 ("sadikshya.mit@edu.com", "Student@1"), ("anisha.lama@edu.com", "Student@2")):
        d.execute("UPDATE users SET password_hash=?, must_change=0 WHERE email=?", (h(p), e))
    t = d.execute("SELECT id FROM users WHERE email='aarati.ray@edu.com'").fetchone()[0]
    studs = [r[0] for r in d.execute("SELECT id FROM users WHERE role='student'")]
    c1, c2 = [r[0] for r in d.execute("SELECT id FROM classrooms ORDER BY id")]
    today = datetime.now().strftime("%Y-%m-%d")
    for u in [t] + studs:
        d.execute("INSERT OR IGNORE INTO enrollments(user_id,classroom_id,enrolled_on) VALUES(?,?,?)", (u, c1, today))
    d.execute("INSERT OR IGNORE INTO enrollments(user_id,classroom_id,enrolled_on) VALUES(?,?,?)", (studs[0], c2, today))
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    d.execute("INSERT INTO scheduled_classes(classroom_id,teacher_id,topic,class_date,start_time,end_time,meeting_link) VALUES(?,?,?,?,?,?,?)",
              (c1, t, "Sprint review walkthrough", today, "00:00", "23:59", "classhub-demo01"))
    d.execute("INSERT INTO scheduled_classes(classroom_id,teacher_id,topic,class_date,start_time,end_time,meeting_link) VALUES(?,?,?,?,?,?,?)",
              (c1, t, "UML diagrams", tomorrow, "10:00", "11:00", "classhub-demo02"))
    d.execute("INSERT INTO assignments(classroom_id,title,description,deadline,created_by) VALUES(?,?,?,?,?)",
              (c1, "Use case diagram", "Draw the use case diagram for ClassHub.",
               (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%dT18:00"), t))
    d.commit()
print("Demo data added.")
