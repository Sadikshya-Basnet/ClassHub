"""ClassHub - Virtual Classroom System (course prototype).
Admin-created accounts only, role-based dashboards, classroom assignment,
live-class scheduling, materials, assignments, submissions and grading."""
import os, re, secrets, sqlite3, uuid
from datetime import datetime, timedelta
from functools import wraps
from flask import (Flask, g, render_template, request, redirect, url_for, session,
                   flash, abort, send_from_directory)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("CLASSHUB_DB", os.path.join(BASE, "classhub.db"))
UPLOADS = os.path.join(BASE, "uploads")
SCHOOL_DOMAIN = "edu.com"
MATERIAL_EXT = {"pdf", "ppt", "pptx", "doc", "docx", "txt", "mp4", "png", "jpg", "jpeg"}
SUBMIT_EXT = {"pdf", "doc", "docx", "txt", "zip", "png", "jpg", "jpeg"}
ROLES = ("student", "teacher", "administrator")
MAX_DAYS_AHEAD = 365          # classes can be scheduled at most 1 year ahead
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@" + re.escape(SCHOOL_DOMAIN) + r"$", re.I)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("CLASSHUB_SECRET", "dev-secret-change-me")
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
os.makedirs(UPLOADS, exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL, role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
  must_change INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS classrooms(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, course_code TEXT NOT NULL,
  description TEXT DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS enrollments(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  classroom_id INTEGER NOT NULL REFERENCES classrooms(id), enrolled_on TEXT NOT NULL,
  UNIQUE(user_id, classroom_id));
CREATE TABLE IF NOT EXISTS scheduled_classes(
  id INTEGER PRIMARY KEY, classroom_id INTEGER NOT NULL REFERENCES classrooms(id),
  teacher_id INTEGER NOT NULL REFERENCES users(id), topic TEXT NOT NULL,
  class_date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
  meeting_link TEXT NOT NULL, ended INTEGER NOT NULL DEFAULT 0,
  started INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS materials(
  id INTEGER PRIMARY KEY, classroom_id INTEGER NOT NULL REFERENCES classrooms(id),
  title TEXT NOT NULL, filename TEXT NOT NULL, stored_name TEXT NOT NULL,
  uploaded_by INTEGER NOT NULL REFERENCES users(id), uploaded_on TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assignments(
  id INTEGER PRIMARY KEY, classroom_id INTEGER NOT NULL REFERENCES classrooms(id),
  title TEXT NOT NULL, description TEXT NOT NULL, deadline TEXT NOT NULL,
  created_by INTEGER NOT NULL REFERENCES users(id), max_marks INTEGER NOT NULL DEFAULT 100);
CREATE TABLE IF NOT EXISTS submissions(
  id INTEGER PRIMARY KEY, assignment_id INTEGER NOT NULL REFERENCES assignments(id),
  student_id INTEGER NOT NULL REFERENCES users(id), filename TEXT NOT NULL,
  stored_name TEXT NOT NULL, submitted_at TEXT NOT NULL, grade TEXT, feedback TEXT,
  UNIQUE(assignment_id, student_id));
"""

# ---------------------------------------------------------------- database
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d:
        d.close()

def q(sql, args=(), one=False):
    cur = db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows

def run(sql, args=()):
    cur = db().execute(sql, args)
    db().commit()
    return cur.lastrowid

def init_db(seed=True):
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    # upgrade older databases that were created before these columns existed
    def add_col(table, col, ddl):
        cols = [r[1] for r in con.execute("PRAGMA table_info(%s)" % table)]
        if col not in cols:
            con.execute("ALTER TABLE %s ADD COLUMN %s" % (table, ddl))
    add_col("scheduled_classes", "started", "started INTEGER NOT NULL DEFAULT 0")
    add_col("assignments", "max_marks", "max_marks INTEGER NOT NULL DEFAULT 100")
    if seed and not con.execute("SELECT 1 FROM users").fetchone():
        def u(n, e, p, r): con.execute(
            "INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,?)",
            (n, e, generate_password_hash(p), r))
        u("School Administrator", "admin@edu.com", "Admin@123", "administrator")
        u("Aarati Ray", "aarati.ray@edu.com", "Temp@1234", "teacher")
        u("Sadikshya Basnet", "sadikshya.mit@edu.com", "Temp@1234", "student")
        u("Anisha Lama", "anisha.lama@edu.com", "Temp@1234", "student")
        con.execute("INSERT INTO classrooms(name,course_code,description) VALUES"
                    "('Software Engineering','CS401','Agile project course')")
        con.execute("INSERT INTO classrooms(name,course_code,description) VALUES"
                    "('Database Systems','CS305','Relational databases and SQL')")
        con.commit()
    con.commit(); con.close()

# ---------------------------------------------------------------- helpers
def now(): return datetime.now()
def fmt_dt(s):
    try: return datetime.strptime(s, "%Y-%m-%dT%H:%M").strftime("%d %b %Y, %H:%M")
    except Exception: return s

def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]
app.jinja_env.globals["csrf"] = csrf
app.jinja_env.filters["dt"] = fmt_dt

@app.before_request
def guard():
    if request.method == "POST":
        tok = session.get("csrf")
        if not tok or request.form.get("csrf_token") != tok:
            abort(400, "Invalid form token. Reload the page and try again.")
    g.user = None
    uid = session.get("uid")
    if uid:
        g.user = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
        if not g.user or g.user["status"] != "active":
            session.clear(); g.user = None
    if g.user and g.user["must_change"] and request.endpoint not in (
            "change_password", "logout", "static"):
        return redirect(url_for("change_password"))

def login_required(*roles):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if not g.user:
                return redirect(url_for("login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return f(*a, **k)
        return w
    return deco

def member_of(cid):
    if g.user["role"] == "administrator":
        return True
    return q("SELECT 1 FROM enrollments WHERE user_id=? AND classroom_id=?",
             (g.user["id"], cid), one=True) is not None

def classroom_or_404(cid):
    c = q("SELECT * FROM classrooms WHERE id=? AND active=1", (cid,), one=True)
    if not c: abort(404)
    if not member_of(cid): abort(403)
    return c

def ext_ok(fn, allowed):
    return "." in fn and fn.rsplit(".", 1)[1].lower() in allowed

def save_upload(f):
    stored = uuid.uuid4().hex + "_" + secure_filename(f.filename)
    f.save(os.path.join(UPLOADS, stored))
    return stored

def strong(pw):
    return len(pw) >= 8 and re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)

def to_number(v):
    try: return float(v)
    except (TypeError, ValueError): return None

def fmt_num(v):
    v = to_number(v)
    return "" if v is None else ("%g" % v)
app.jinja_env.filters["num"] = fmt_num

def marks_total(rows):
    """rows need 'grade' and 'max_marks'. Only numeric grades count.
    Returns (marks obtained, marks possible, percentage or None)."""
    got = mx = 0.0
    for r in rows:
        v = to_number(r["grade"])
        if v is None: continue
        got += v; mx += r["max_marks"]
    return got, mx, (round(got / mx * 100, 1) if mx else None)
app.jinja_env.globals["marks_total"] = marks_total

def session_status(s):
    """upcoming / live / ended for a scheduled class"""
    if s["ended"]: return "ended"
    start = datetime.strptime(s["class_date"] + " " + s["start_time"], "%Y-%m-%d %H:%M")
    end = datetime.strptime(s["class_date"] + " " + s["end_time"], "%Y-%m-%d %H:%M")
    n = now()
    if n > end: return "ended"
    if s["started"]: return "live"          # teacher started the class early
    return "live" if n >= start else "upcoming"
app.jinja_env.globals["session_status"] = session_status

# ---------------------------------------------------------------- auth
@app.route("/")
def index():
    return redirect(url_for("dashboard" if g.user else "login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user: return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        u = q("SELECT * FROM users WHERE email=?", (email,), one=True)
        if not u or not check_password_hash(u["password_hash"], request.form.get("password", "")):
            flash("Invalid email or password.", "error")
        elif u["status"] != "active":
            flash("This account is deactivated. Contact your administrator.", "error")
        else:
            session.clear(); session["uid"] = u["id"]; csrf()
            return redirect(url_for("dashboard"))
    return render_template("login.html")

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/change-password", methods=["GET", "POST"])
@login_required()
def change_password():
    if request.method == "POST":
        old, new, again = (request.form.get(k, "") for k in ("old", "new", "again"))
        if not check_password_hash(g.user["password_hash"], old):
            flash("Current password is incorrect.", "error")
        elif new != again:
            flash("The new passwords do not match.", "error")
        elif new == old:
            flash("Choose a new password that is different from the current one.", "error")
        elif not strong(new):
            flash("Use at least 8 characters with letters and numbers.", "error")
        else:
            run("UPDATE users SET password_hash=?, must_change=0 WHERE id=?",
                (generate_password_hash(new), g.user["id"]))
            flash("Password changed.", "ok")
            return redirect(url_for("dashboard"))
    return render_template("change_password.html", first=bool(g.user["must_change"]))

# ---------------------------------------------------------------- dashboards
@app.route("/dashboard")
@login_required()
def dashboard():
    r = g.user["role"]
    if r == "administrator":
        stats = {
            "users": q("SELECT COUNT(*) c FROM users", one=True)["c"],
            "classrooms": q("SELECT COUNT(*) c FROM classrooms WHERE active=1", one=True)["c"],
            "enrollments": q("SELECT COUNT(*) c FROM enrollments", one=True)["c"]}
        return render_template("admin_dashboard.html", stats=stats)
    rooms = q("""SELECT c.* FROM classrooms c JOIN enrollments e ON e.classroom_id=c.id
                 WHERE e.user_id=? AND c.active=1 ORDER BY c.name""", (g.user["id"],))
    return render_template("dashboard.html", rooms=rooms)

# ---------------------------------------------------------------- admin: users
@app.route("/admin/users", methods=["GET", "POST"])
@login_required("administrator")
def admin_users():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        role = request.form.get("role", "")
        temp = request.form.get("password", "")
        if not name or role not in ROLES:
            flash("Name and a valid role are required.", "error")
        elif not EMAIL_RE.match(email):
            flash("Use a school email address ending in @%s." % SCHOOL_DOMAIN, "error")
        elif q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            flash("An account with that email already exists.", "error")
        elif not strong(temp):
            flash("Temporary password needs 8+ characters with letters and numbers.", "error")
        else:
            run("INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,?)",
                (name, email, generate_password_hash(temp), role))
            flash("Account created for %s. They must change the password at first login." % name, "ok")
        return redirect(url_for("admin_users"))
    users = q("SELECT * FROM users ORDER BY role, name")
    return render_template("admin_users.html", users=users, domain=SCHOOL_DOMAIN)

@app.route("/admin/users/<int:uid>/edit", methods=["GET", "POST"])
@login_required("administrator")
def admin_user_edit(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True) or abort(404)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        role = request.form.get("role", "")
        if not name or role not in ROLES:
            flash("Name and a valid role are required.", "error")
        elif u["id"] == g.user["id"] and role != u["role"]:
            flash("You cannot change your own role.", "error")
        else:
            run("UPDATE users SET name=?, role=? WHERE id=?", (name, role, uid))
            temp = request.form.get("password", "")
            if temp:
                if not strong(temp):
                    flash("Temporary password needs 8+ characters with letters and numbers.", "error")
                    return redirect(url_for("admin_user_edit", uid=uid))
                run("UPDATE users SET password_hash=?, must_change=1 WHERE id=?",
                    (generate_password_hash(temp), uid))
            flash("Account updated.", "ok")
            return redirect(url_for("admin_users"))
    return render_template("admin_user_edit.html", u=u)

@app.route("/admin/users/<int:uid>/toggle", methods=["POST"])
@login_required("administrator")
def admin_user_toggle(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True) or abort(404)
    if u["id"] == g.user["id"]:
        flash("You cannot deactivate your own account.", "error")
    else:
        new = "inactive" if u["status"] == "active" else "active"
        run("UPDATE users SET status=? WHERE id=?", (new, uid))
        flash("%s is now %s." % (u["name"], new), "ok")
    return redirect(url_for("admin_users"))

@app.route("/admin/users/<int:uid>/reset-password", methods=["POST"])
@login_required("administrator")
def admin_user_reset(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True) or abort(404)
    while True:
        temp = "Temp@" + secrets.token_hex(3)
        if strong(temp): break
    run("UPDATE users SET password_hash=?, must_change=1 WHERE id=?", (generate_password_hash(temp), uid))
    flash("Password reset for %s. Temporary password: %s  (give it to the user; they must change it at first login)."
          % (u["name"], temp), "ok")
    return redirect(url_for("admin_users"))

# ---------------------------------------------------------------- admin: classrooms
@app.route("/admin/classrooms", methods=["GET", "POST"])
@login_required("administrator")
def admin_classrooms():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        code = request.form.get("course_code", "").strip().upper()
        if not name or not code:
            flash("Classroom name and course code are required.", "error")
        else:
            run("INSERT INTO classrooms(name,course_code,description) VALUES(?,?,?)",
                (name, code, request.form.get("description", "").strip()))
            flash("Classroom created.", "ok")
        return redirect(url_for("admin_classrooms"))
    rooms = q("""SELECT c.*, (SELECT COUNT(*) FROM enrollments e JOIN users u ON u.id=e.user_id
                  WHERE e.classroom_id=c.id AND u.role='student') students,
                 (SELECT COUNT(*) FROM enrollments e JOIN users u ON u.id=e.user_id
                  WHERE e.classroom_id=c.id AND u.role='teacher') teachers
                 FROM classrooms c WHERE c.active=1 ORDER BY c.name""")
    return render_template("admin_classrooms.html", rooms=rooms)

@app.route("/admin/classrooms/<int:cid>", methods=["GET", "POST"])
@login_required("administrator")
def admin_classroom(cid):
    c = q("SELECT * FROM classrooms WHERE id=? AND active=1", (cid,), one=True) or abort(404)
    if request.method == "POST":
        act = request.form.get("action")
        if act == "edit":
            name = request.form.get("name", "").strip()
            code = request.form.get("course_code", "").strip().upper()
            if not name or not code:
                flash("Classroom name and course code are required.", "error")
            else:
                run("UPDATE classrooms SET name=?, course_code=?, description=? WHERE id=?",
                    (name, code, request.form.get("description", "").strip(), cid))
                flash("Classroom updated.", "ok")
        elif act == "assign":
            ids = request.form.getlist("user_ids")
            n = 0
            for i in ids:
                u = q("SELECT * FROM users WHERE id=? AND status='active'", (i,), one=True)
                if u and u["role"] in ("student", "teacher") and not q(
                        "SELECT 1 FROM enrollments WHERE user_id=? AND classroom_id=?", (i, cid), one=True):
                    run("INSERT INTO enrollments(user_id,classroom_id,enrolled_on) VALUES(?,?,?)",
                        (i, cid, now().strftime("%Y-%m-%d"))); n += 1
            flash("%d user(s) assigned." % n if n else "Nobody new was selected.", "ok" if n else "error")
        elif act == "remove":
            run("DELETE FROM enrollments WHERE user_id=? AND classroom_id=?",
                (request.form.get("user_id"), cid))
            flash("User removed from the classroom.", "ok")
        return redirect(url_for("admin_classroom", cid=cid))
    members = q("""SELECT u.* FROM users u JOIN enrollments e ON e.user_id=u.id
                   WHERE e.classroom_id=? ORDER BY u.role DESC, u.name""", (cid,))
    available = q("""SELECT * FROM users WHERE status='active' AND role IN ('student','teacher')
                     AND id NOT IN (SELECT user_id FROM enrollments WHERE classroom_id=?)
                     ORDER BY role, name""", (cid,))
    return render_template("admin_classroom.html", c=c, members=members, available=available)

@app.route("/admin/classrooms/<int:cid>/delete", methods=["POST"])
@login_required("administrator")
def admin_classroom_delete(cid):
    if request.form.get("confirm") != "yes":
        flash("Tick the box to confirm deletion.", "error")
        return redirect(url_for("admin_classroom", cid=cid))
    run("UPDATE classrooms SET active=0 WHERE id=?", (cid,))
    flash("Classroom deleted.", "ok")
    return redirect(url_for("admin_classrooms"))

# ---------------------------------------------------------------- classroom page
@app.route("/classroom/<int:cid>")
@login_required("student", "teacher", "administrator")
def classroom(cid):
    c = classroom_or_404(cid)
    sched = q("SELECT s.*, u.name teacher FROM scheduled_classes s JOIN users u ON u.id=s.teacher_id "
              "WHERE classroom_id=? ORDER BY class_date, start_time", (cid,))
    mats = q("SELECT m.*, u.name uploader FROM materials m JOIN users u ON u.id=m.uploaded_by "
             "WHERE classroom_id=? ORDER BY m.id DESC", (cid,))
    asg = q("SELECT * FROM assignments WHERE classroom_id=? ORDER BY deadline", (cid,))
    subs = {}
    if g.user["role"] == "student":
        for s in q("SELECT * FROM submissions WHERE student_id=? AND assignment_id IN "
                   "(SELECT id FROM assignments WHERE classroom_id=?)", (g.user["id"], cid)):
            subs[s["assignment_id"]] = s
    counts = {a["id"]: q("SELECT COUNT(*) c FROM submissions WHERE assignment_id=?",
                         (a["id"],), one=True)["c"] for a in asg}
    people = q("SELECT u.name, u.role FROM users u JOIN enrollments e ON e.user_id=u.id "
               "WHERE e.classroom_id=? ORDER BY u.role DESC, u.name", (cid,))
    my_total = None
    if g.user["role"] == "student":
        graded = [{"grade": s["grade"], "max_marks": a["max_marks"]}
                  for a in asg for s in [subs.get(a["id"])] if s]
        my_total = marks_total(graded)
    return render_template("classroom.html", c=c, sched=sched, mats=mats, asg=asg, subs=subs,
                           counts=counts, people=people, nowstr=now().strftime("%Y-%m-%dT%H:%M"),
                           today=now().strftime("%Y-%m-%d"),
                           maxdate=(now() + timedelta(days=MAX_DAYS_AHEAD)).strftime("%Y-%m-%d"),
                           my_total=my_total)

# ---------------------------------------------------------------- teacher tools
def teacher_of(cid):
    c = classroom_or_404(cid)
    if g.user["role"] != "teacher": abort(403)
    return c

def find_clash(cid, teacher_id, d, st, en):
    """Return a message if the new class overlaps an existing one, else None."""
    rows = q("""SELECT s.*, c.name cname FROM scheduled_classes s JOIN classrooms c ON c.id=s.classroom_id
                WHERE s.class_date=? AND s.ended=0 AND c.active=1
                AND s.start_time < ? AND s.end_time > ?""", (d, en, st))
    students = {r["user_id"] for r in q(
        "SELECT e.user_id FROM enrollments e JOIN users u ON u.id=e.user_id "
        "WHERE e.classroom_id=? AND u.role='student'", (cid,))}
    for r in rows:
        when = "%s–%s" % (r["start_time"], r["end_time"])
        if r["teacher_id"] == teacher_id:
            return "You already teach %s (%s) at that time." % (r["cname"], when)
        if r["classroom_id"] == cid:
            return "This classroom already has a class at that time (%s)." % when
        shared = students & {x["user_id"] for x in q(
            "SELECT e.user_id FROM enrollments e JOIN users u ON u.id=e.user_id "
            "WHERE e.classroom_id=? AND u.role='student'", (r["classroom_id"],))}
        if shared:
            return ("%d student(s) in this classroom already have %s (%s) at that time."
                    % (len(shared), r["cname"], when))
    return None

@app.route("/classroom/<int:cid>/schedule", methods=["POST"])
@login_required("teacher")
def schedule_class(cid):
    teacher_of(cid)
    topic = request.form.get("topic", "").strip()
    d, st, en = (request.form.get(k, "") for k in ("class_date", "start_time", "end_time"))
    try:
        s = datetime.strptime(d + " " + st, "%Y-%m-%d %H:%M")
        e = datetime.strptime(d + " " + en, "%Y-%m-%d %H:%M")
    except ValueError:
        flash("Enter a valid date and time.", "error"); return redirect(url_for("classroom", cid=cid))
    if not topic:
        flash("Enter a topic.", "error")
    elif e <= s:
        flash("End time must be after the start time.", "error")
    elif e < now():
        flash("That class time has already passed.", "error")
    elif s > now() + timedelta(days=MAX_DAYS_AHEAD):
        flash("Classes can only be scheduled up to 1 year ahead (by %s)."
              % (now() + timedelta(days=MAX_DAYS_AHEAD)).strftime("%d %b %Y"), "error")
    else:
        clash = find_clash(cid, g.user["id"], d, st, en)
        if clash:
            flash(clash, "error")
            return redirect(url_for("classroom", cid=cid))
        link = "classhub-" + secrets.token_hex(4)
        run("INSERT INTO scheduled_classes(classroom_id,teacher_id,topic,class_date,start_time,end_time,meeting_link)"
            " VALUES(?,?,?,?,?,?,?)", (cid, g.user["id"], topic, d, st, en, link))
        flash("Class scheduled. Students can join from the classroom page.", "ok")
    return redirect(url_for("classroom", cid=cid))

@app.route("/class/<int:sid>/end", methods=["POST"])
@login_required("teacher")
def end_class(sid):
    s = q("SELECT * FROM scheduled_classes WHERE id=?", (sid,), one=True) or abort(404)
    teacher_of(s["classroom_id"])
    run("UPDATE scheduled_classes SET ended=1 WHERE id=?", (sid,))
    flash("Class ended.", "ok")
    return redirect(url_for("classroom", cid=s["classroom_id"]))

@app.route("/classroom/<int:cid>/materials", methods=["POST"])
@login_required("teacher")
def upload_material(cid):
    teacher_of(cid)
    f = request.files.get("file")
    title = request.form.get("title", "").strip()
    if not f or not f.filename:
        flash("Choose a file to upload.", "error")
    elif not ext_ok(f.filename, MATERIAL_EXT):
        flash("Unsupported format. Allowed: " + ", ".join(sorted(MATERIAL_EXT)) + ".", "error")
    else:
        run("INSERT INTO materials(classroom_id,title,filename,stored_name,uploaded_by,uploaded_on)"
            " VALUES(?,?,?,?,?,?)", (cid, title or f.filename, secure_filename(f.filename),
                                      save_upload(f), g.user["id"], now().strftime("%Y-%m-%d %H:%M")))
        flash("Material uploaded.", "ok")
    return redirect(url_for("classroom", cid=cid))

@app.route("/classroom/<int:cid>/assignments", methods=["POST"])
@login_required("teacher")
def create_assignment(cid):
    teacher_of(cid)
    title = request.form.get("title", "").strip()
    desc = request.form.get("description", "").strip()
    dl = request.form.get("deadline", "")
    try: datetime.strptime(dl, "%Y-%m-%dT%H:%M"); ok = True
    except ValueError: ok = False
    try: mm = int(request.form.get("max_marks", "100"))
    except ValueError: mm = 0
    if not (title and desc and ok):
        flash("Title, description and a valid deadline are required.", "error")
    elif not 1 <= mm <= 1000:
        flash("Total marks must be a whole number from 1 to 1000.", "error")
    else:
        run("INSERT INTO assignments(classroom_id,title,description,deadline,created_by,max_marks) VALUES(?,?,?,?,?,?)",
            (cid, title, desc, dl, g.user["id"], mm))
        flash("Assignment created.", "ok")
    return redirect(url_for("classroom", cid=cid))

@app.route("/assignment/<int:aid>")
@login_required("teacher")
def submissions(aid):
    a = q("SELECT * FROM assignments WHERE id=?", (aid,), one=True) or abort(404)
    c = teacher_of(a["classroom_id"])
    rows = q("""SELECT u.id sid, u.name, s.id subid, s.filename, s.submitted_at, s.grade, s.feedback
                FROM users u JOIN enrollments e ON e.user_id=u.id AND e.classroom_id=?
                LEFT JOIN submissions s ON s.student_id=u.id AND s.assignment_id=?
                WHERE u.role='student' ORDER BY u.name""", (a["classroom_id"], aid))
    return render_template("submissions.html", a=a, c=c, rows=rows)

@app.route("/submission/<int:sub>/grade", methods=["POST"])
@login_required("teacher")
def grade(sub):
    s = q("SELECT s.*, a.classroom_id, a.max_marks FROM submissions s JOIN assignments a ON a.id=s.assignment_id "
          "WHERE s.id=?", (sub,), one=True) or abort(404)
    teacher_of(s["classroom_id"])
    gr = to_number(request.form.get("grade", "").strip())
    if gr is None:
        flash("Enter the marks as a number.", "error")
    elif not 0 <= gr <= s["max_marks"]:
        flash("Marks must be between 0 and %d." % s["max_marks"], "error")
    else:
        run("UPDATE submissions SET grade=?, feedback=? WHERE id=?",
            ("%g" % gr, request.form.get("feedback", "").strip(), sub))
        flash("Marks and feedback saved.", "ok")
    return redirect(url_for("submissions", aid=s["assignment_id"]))

# ---------------------------------------------------------------- student tools
@app.route("/assignment/<int:aid>/submit", methods=["POST"])
@login_required("student")
def submit(aid):
    a = q("SELECT * FROM assignments WHERE id=?", (aid,), one=True) or abort(404)
    classroom_or_404(a["classroom_id"])
    if now() > datetime.strptime(a["deadline"], "%Y-%m-%dT%H:%M"):
        flash("The deadline has passed. Submissions are closed.", "error")
    elif q("SELECT 1 FROM submissions WHERE assignment_id=? AND student_id=?", (aid, g.user["id"]), one=True):
        flash("You have already submitted this assignment.", "error")
    else:
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Choose a file to submit.", "error")
        elif not ext_ok(f.filename, SUBMIT_EXT):
            flash("Unsupported file. Allowed: " + ", ".join(sorted(SUBMIT_EXT)) + ".", "error")
        else:
            run("INSERT INTO submissions(assignment_id,student_id,filename,stored_name,submitted_at)"
                " VALUES(?,?,?,?,?)", (aid, g.user["id"], secure_filename(f.filename), save_upload(f),
                                       now().strftime("%Y-%m-%d %H:%M")))
            flash("Submission received. Your work was submitted successfully.", "ok")
    return redirect(url_for("classroom", cid=a["classroom_id"]))

@app.route("/grades")
@login_required("student")
def my_grades():
    rows = q("""SELECT s.*, a.title, a.max_marks, c.id classroom_id, c.name classroom
                FROM submissions s JOIN assignments a ON a.id=s.assignment_id
                JOIN classrooms c ON c.id=a.classroom_id
                WHERE s.student_id=? AND c.active=1 ORDER BY c.name, a.deadline""", (g.user["id"],))
    groups = {}
    for r in rows:
        groups.setdefault(r["classroom_id"], {"name": r["classroom"], "rows": []})["rows"].append(r)
    groups = list(groups.values())
    for grp in groups:
        grp["got"], grp["mx"], grp["pct"] = marks_total(grp["rows"])
    return render_template("grades.html", groups=groups)

@app.route("/classroom/<int:cid>/marks")
@login_required("teacher", "administrator")
def marks_summary(cid):
    c = classroom_or_404(cid)
    asg = q("SELECT * FROM assignments WHERE classroom_id=? ORDER BY deadline", (cid,))
    studs = q("""SELECT u.id, u.name FROM users u JOIN enrollments e ON e.user_id=u.id
                 WHERE e.classroom_id=? AND u.role='student' ORDER BY u.name""", (cid,))
    subs = {(r["assignment_id"], r["student_id"]): r for r in q(
        "SELECT * FROM submissions WHERE assignment_id IN (SELECT id FROM assignments WHERE classroom_id=?)", (cid,))}
    table = []
    for st in studs:
        cells, graded = [], []
        for a in asg:
            sb = subs.get((a["id"], st["id"]))
            cells.append(sb)
            if sb: graded.append({"grade": sb["grade"], "max_marks": a["max_marks"]})
        got, mx, pct = marks_total(graded)
        table.append({"name": st["name"], "cells": cells, "got": got, "mx": mx, "pct": pct})
    return render_template("marks.html", c=c, asg=asg, table=table)

@app.route("/live/<int:sid>")
@login_required("student", "teacher")
def live(sid):
    s = q("SELECT s.*, c.name classroom FROM scheduled_classes s JOIN classrooms c ON c.id=s.classroom_id "
          "WHERE s.id=?", (sid,), one=True) or abort(404)
    classroom_or_404(s["classroom_id"])
    st = session_status(s)
    if st == "ended":
        flash("This live class has ended.", "error")
        return redirect(url_for("classroom", cid=s["classroom_id"]))
    if st == "upcoming" and g.user["role"] == "student":
        flash("Your teacher has not started this class yet (scheduled %s, %s). Refresh this page once it starts."
              % (s["class_date"], s["start_time"]), "error")
        return redirect(url_for("classroom", cid=s["classroom_id"]))
    if st == "upcoming" and g.user["role"] == "teacher":
        run("UPDATE scheduled_classes SET started=1 WHERE id=?", (sid,))   # students can now join
    return render_template("live.html", s=s)

# ---------------------------------------------------------------- downloads
@app.route("/download/material/<int:mid>")
@login_required("student", "teacher", "administrator")
def dl_material(mid):
    m = q("SELECT * FROM materials WHERE id=?", (mid,), one=True) or abort(404)
    classroom_or_404(m["classroom_id"])
    return send_from_directory(UPLOADS, m["stored_name"], as_attachment=True, download_name=m["filename"])

@app.route("/download/submission/<int:sid>")
@login_required("student", "teacher")
def dl_submission(sid):
    s = q("SELECT s.*, a.classroom_id FROM submissions s JOIN assignments a ON a.id=s.assignment_id "
          "WHERE s.id=?", (sid,), one=True) or abort(404)
    if g.user["role"] == "student" and s["student_id"] != g.user["id"]: abort(403)
    if g.user["role"] == "teacher": teacher_of(s["classroom_id"])
    return send_from_directory(UPLOADS, s["stored_name"], as_attachment=True, download_name=s["filename"])

@app.errorhandler(403)
def e403(e): return render_template("error.html", code=403, msg="You do not have access to this page."), 403
@app.errorhandler(404)
def e404(e): return render_template("error.html", code=404, msg="Page not found."), 404
@app.errorhandler(400)
def e400(e): return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request.")), 400
@app.errorhandler(413)
def e413(e): return render_template("error.html", code=413, msg="File too large (25 MB maximum)."), 413

init_db()
if __name__ == "__main__":
    app.run(debug=False, port=5000)
