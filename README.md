# ClassHub – Virtual Classroom System (course prototype)

Python Flask + SQLite. All 10 user stories: admin-created accounts (no registration),
login with forced password change, role dashboards, classrooms and assignment,
live-class scheduling, materials, assignments, submissions and grading.

## Run it
    pip install -r requirements.txt
    python app.py
Open http://localhost:5000. The database (classhub.db) is created on first start.

## First logins (temporary passwords: you must change them at first login)
| Role | Email | Temporary password |
|---|---|---|
| Administrator | admin@edu.com | Admin@123 |
| Teacher | aarati.ray@edu.com | Temp@1234 |
| Student | sadikshya.mit@edu.com | Temp@1234 |
| Student | anisha.lama@edu.com | Temp@1234 |

Optional demo data (classrooms, a live class, an assignment; passwords pre-changed):
    python seed_demo.py     # run once, before or after first start
Demo passwords: admin@edu.com / Admin@123, aarati.ray@edu.com / Teacher@1, sadikshya.mit@edu.com / Student@1.
To start over, stop the app and delete classhub.db and the uploads folder contents.

## Try the main flow
1. Log in as the administrator, create an account (school emails end in @edu.com).
2. Classrooms -> Manage and assign -> assign the student and teacher.
3. Log in as the teacher: schedule a class, upload a material, create an assignment.
4. Log in as the student: the classroom is listed automatically; join the class, download, submit.
5. Teacher: open Submissions, download, grade. Student sees the grade.

## Run the automated checks
    python test_classhub.py       # 38 checks, uses a temporary database

## Notes
- The live class room is a simulated page (mic/camera toggles); a real build would connect a video service.
- Change SCHOOL_DOMAIN in app.py to use a different school email domain.
- Set the CLASSHUB_SECRET environment variable for any real deployment.
