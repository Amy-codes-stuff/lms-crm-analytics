"""SQL queries and write operations. All analysis logic lives here so it can be tested."""
import sqlite3
from contextlib import closing

import pandas as pd

from seed import DB_PATH, SOURCES, STAGES, TODAY

# Funnel: an open lead counts for every stage it has passed. Lost leads count only as "New"
# because the stage they were lost from is not recorded.
FUNNEL_SQL = """
WITH ranked AS (
    SELECT CASE stage WHEN 'New' THEN 1 WHEN 'Contacted' THEN 2 WHEN 'Demo' THEN 3
                      WHEN 'Negotiation' THEN 4 WHEN 'Enrolled' THEN 5 ELSE 1 END AS reached
    FROM leads
),
steps(step, stage) AS (VALUES (1,'New'),(2,'Contacted'),(3,'Demo'),(4,'Negotiation'),(5,'Enrolled'))
SELECT s.stage, COUNT(r.reached) AS leads
FROM steps s LEFT JOIN ranked r ON r.reached >= s.step
GROUP BY s.step, s.stage ORDER BY s.step
"""

SOURCE_SQL = """
SELECT source, COUNT(*) AS leads, SUM(stage = 'Enrolled') AS enrolled,
       ROUND(100.0 * SUM(stage = 'Enrolled') / COUNT(*), 1) AS conversion_pct,
       SUM(CASE WHEN stage = 'Enrolled' THEN deal_value ELSE 0 END) AS revenue
FROM leads GROUP BY source ORDER BY conversion_pct DESC
"""

OWNER_SQL = """
SELECT owner, COUNT(*) AS leads, SUM(stage = 'Enrolled') AS enrolled,
       SUM(CASE WHEN stage = 'Enrolled' THEN deal_value ELSE 0 END) AS revenue,
       RANK() OVER (ORDER BY SUM(CASE WHEN stage = 'Enrolled' THEN deal_value ELSE 0 END) DESC) AS revenue_rank
FROM leads GROUP BY owner ORDER BY revenue_rank
"""

MONTHLY_SQL = """
SELECT substr(created_date, 1, 7) AS month, COUNT(*) AS leads, SUM(stage = 'Enrolled') AS enrolled
FROM leads GROUP BY month ORDER BY month
"""

COURSE_SQL = """
SELECT c.course_name, COUNT(e.enrollment_id) AS enrolled,
       ROUND(100.0 * AVG(e.lessons_done * 1.0 / c.total_lessons), 1) AS avg_progress_pct,
       ROUND(100.0 * SUM(e.lessons_done = c.total_lessons) / COUNT(e.enrollment_id), 1) AS completion_pct,
       ROUND(AVG(e.quiz_score), 1) AS avg_quiz_score
FROM courses c JOIN enrollments e USING (course_id)
GROUP BY c.course_id ORDER BY completion_pct DESC
"""

DROPOFF_SQL = """
WITH RECURSIVE lesson(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM lesson WHERE n < 16)
SELECT c.course_name, lesson.n AS lesson,
       ROUND(100.0 * SUM(e.lessons_done >= lesson.n) / COUNT(*), 1) AS pct_reached
FROM courses c
JOIN enrollments e USING (course_id)
JOIN lesson ON lesson.n <= c.total_lessons
GROUP BY c.course_name, lesson.n ORDER BY c.course_name, lesson.n
"""

AT_RISK_SQL = """
SELECT l.name, l.email, c.course_name,
       ROUND(100.0 * e.lessons_done / c.total_lessons) AS progress_pct,
       CAST(julianday(:today) - julianday(e.last_active) AS INTEGER) AS days_inactive
FROM enrollments e JOIN leads l USING (lead_id) JOIN courses c ON c.course_id = e.course_id
WHERE e.lessons_done < c.total_lessons
  AND julianday(:today) - julianday(e.last_active) >= :days
ORDER BY days_inactive DESC, progress_pct
"""

QUALITY_SQL = {
    "Duplicate lead IDs": "SELECT COUNT(*) - COUNT(DISTINCT lead_id) FROM leads",
    "Leads with missing fields": "SELECT COUNT(*) FROM leads WHERE name IS NULL OR email IS NULL OR source IS NULL",
    "Invalid stages": "SELECT COUNT(*) FROM leads WHERE stage NOT IN ('New','Contacted','Demo','Negotiation','Enrolled','Lost')",
    "Enrollments without a lead": "SELECT COUNT(*) FROM enrollments e LEFT JOIN leads l USING (lead_id) WHERE l.lead_id IS NULL",
    "Enrolled leads without an enrollment": "SELECT COUNT(*) FROM leads l LEFT JOIN enrollments e USING (lead_id) WHERE l.stage = 'Enrolled' AND e.lead_id IS NULL",
}


def query(sql, params=None, db_path=DB_PATH):
    with closing(sqlite3.connect(db_path)) as con:
        return pd.read_sql_query(sql, con, params=params)


def at_risk(days=14, db_path=DB_PATH):
    return query(AT_RISK_SQL, {"today": TODAY.isoformat(), "days": days}, db_path)


def quality_checks(db_path=DB_PATH):
    return pd.DataFrame(
        [{"check": name, "failures": int(query(sql, db_path=db_path).iat[0, 0])} for name, sql in QUALITY_SQL.items()]
    )


def add_lead(name, email, source, course_id, owner, db_path=DB_PATH):
    name, email = name.strip(), email.strip().lower()
    if not name or "@" not in email:
        raise ValueError("Enter a name and a valid email.")
    if source not in SOURCES:
        raise ValueError("Unknown source.")
    with closing(sqlite3.connect(db_path)) as con, con:
        if con.execute("SELECT 1 FROM leads WHERE email = ?", (email,)).fetchone():
            raise ValueError("A lead with this email already exists.")
        price = con.execute("SELECT price FROM courses WHERE course_id = ?", (course_id,)).fetchone()
        if price is None:
            raise ValueError("Unknown course.")
        lead_id = con.execute("SELECT COALESCE(MAX(lead_id), 0) + 1 FROM leads").fetchone()[0]
        con.execute(
            "INSERT INTO leads (lead_id, name, email, source, course_id, owner, created_date, stage, deal_value) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'New', ?)",
            (lead_id, name, email, source, course_id, owner, TODAY.isoformat(), price[0]),
        )
    return lead_id


def update_stage(lead_id, stage, db_path=DB_PATH):
    """Move a lead through the pipeline. Enrolling also creates the LMS record."""
    if stage not in STAGES:
        raise ValueError("Unknown stage.")
    with closing(sqlite3.connect(db_path)) as con, con:
        row = con.execute("SELECT course_id, stage FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        if row is None:
            raise ValueError("No lead with that ID.")
        course_id, current = row
        if current == "Enrolled" and stage != "Enrolled":
            raise ValueError("This lead is already enrolled and has a course record.")
        con.execute("UPDATE leads SET stage = ? WHERE lead_id = ?", (stage, lead_id))
        if stage == "Enrolled" and current != "Enrolled":
            next_id = con.execute("SELECT COALESCE(MAX(enrollment_id), 0) + 1 FROM enrollments").fetchone()[0]
            con.execute(
                "INSERT INTO enrollments (enrollment_id, lead_id, course_id, enrolled_date, lessons_done, last_active) "
                "VALUES (?, ?, ?, ?, 0, ?)",
                (next_id, lead_id, course_id, TODAY.isoformat(), TODAY.isoformat()),
            )
