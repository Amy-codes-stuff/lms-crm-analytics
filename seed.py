"""Generate a synthetic (made-up) CRM + LMS dataset, clean it, and load it into SQLite."""
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).with_name("academy.db")
TODAY = date(2026, 12, 25)

STAGES = ["New", "Contacted", "Demo", "Negotiation", "Enrolled", "Lost"]
SOURCES = {"Website": 0.22, "Referral": 0.38, "LinkedIn": 0.18, "Instagram": 0.10, "Webinar": 0.28}
OWNERS = ["Priya", "Rahul", "Sneha", "Arjun"]
COURSES = [  # id, name, price (INR), lessons, difficulty
    (1, "Data Analytics Foundations", 12000, 12, 0.02),
    (2, "SQL for Analysts", 8000, 10, 0.03),
    (3, "Power BI Dashboards", 10000, 8, 0.02),
    (4, "Python for Data", 15000, 14, 0.05),
    (5, "Machine Learning Basics", 20000, 16, 0.07),
]


def make_raw_leads(n=1500, seed=42):
    """Raw leads with deliberate quality problems, so the cleaning step has real work."""
    rng = random.Random(seed)
    rows = []
    for i in range(1, n + 1):
        source = rng.choices(list(SOURCES), weights=[30, 15, 20, 25, 10])[0]
        course = rng.choice(COURSES)
        created = TODAY - timedelta(days=rng.randint(0, 364))
        age = (TODAY - created).days
        won = rng.random() < SOURCES[source]
        if age < 21:
            stage = rng.choice(STAGES[:4])  # recent leads are still open
        elif won:
            stage = "Enrolled"
        else:
            stage = rng.choices(["Lost", "New", "Contacted", "Demo", "Negotiation"], [70, 7, 10, 8, 5])[0]
        rows.append({
            "lead_id": i, "name": f"Lead {i:04d}", "email": f"lead{i:04d}@example.com",
            "source": source, "course_id": course[0], "owner": rng.choice(OWNERS),
            "created_date": created.isoformat(), "stage": stage, "deal_value": course[2],
        })
    df = pd.DataFrame(rows)
    # Inject problems: messy text, missing source, duplicate rows.
    messy = df.sample(120, random_state=seed).index
    df.loc[messy, "source"] = "  " + df.loc[messy, "source"].str.lower() + " "
    df.loc[df.sample(40, random_state=seed + 1).index, "source"] = None
    return pd.concat([df, df.sample(35, random_state=seed + 2)], ignore_index=True)


def clean_leads(raw):
    """Return (clean dataframe, report of what was fixed)."""
    df = raw.drop_duplicates(subset="lead_id").copy()
    report = {"raw_rows": len(raw), "duplicates_removed": len(raw) - len(df)}
    canonical = {s.lower(): s for s in SOURCES}
    fixed = df["source"].str.strip().str.lower().map(canonical)
    report["source_text_standardised"] = int((df["source"].notna() & (df["source"] != fixed)).sum())
    report["missing_source_filled"] = int(df["source"].isna().sum())
    df["source"] = fixed.fillna("Unknown")
    report["clean_rows"] = len(df)
    return df.reset_index(drop=True), report


def make_enrollments(leads, seed=42):
    rng = random.Random(seed)
    lessons = {c[0]: (c[3], c[4]) for c in COURSES}
    rows = []
    for lead in leads[leads["stage"] == "Enrolled"].itertuples():
        total, difficulty = lessons[lead.course_id]
        enrolled = min(date.fromisoformat(lead.created_date) + timedelta(days=rng.randint(3, 20)), TODAY)
        weeks = (TODAY - enrolled).days // 7
        done = 0
        while done < min(total, weeks) and rng.random() > difficulty + (0.04 if done < 3 else 0):
            done += 1
        stopped = done < min(total, weeks)
        last_active = TODAY - timedelta(days=rng.randint(15, 60) if stopped else rng.randint(0, 6))
        rows.append({
            "enrollment_id": len(rows) + 1, "lead_id": lead.lead_id, "course_id": lead.course_id,
            "enrolled_date": enrolled.isoformat(), "lessons_done": done,
            "last_active": max(last_active, enrolled).isoformat(),
            "quiz_score": round(min(100, max(20, rng.gauss(55 + 30 * done / total, 10))), 1) if done else None,
        })
    return pd.DataFrame(rows)


def build(db_path=DB_PATH):
    leads, report = clean_leads(make_raw_leads())
    courses = pd.DataFrame(COURSES, columns=["course_id", "course_name", "price", "total_lessons", "difficulty"])
    con = sqlite3.connect(db_path)
    try:
        courses.drop(columns="difficulty").to_sql("courses", con, index=False, if_exists="replace")
        leads.to_sql("leads", con, index=False, if_exists="replace")
        make_enrollments(leads).to_sql("enrollments", con, index=False, if_exists="replace")
        pd.DataFrame([report]).to_sql("cleaning_report", con, index=False, if_exists="replace")
        con.execute("CREATE UNIQUE INDEX ix_leads ON leads(lead_id)")
        con.commit()
    finally:
        con.close()
    return report


if __name__ == "__main__":
    print(build())
