import plotly.express as px
import streamlit as st

import db
import seed

st.set_page_config(page_title="Academy CRM + LMS Analytics", layout="wide")

if not seed.DB_PATH.exists():
    seed.build()

st.title("Academy CRM + LMS Analytics")
st.caption("Demo project on synthetic data. Figures are not from a real business.")

page = st.sidebar.radio("Section", ["CRM: Sales pipeline", "LMS: Learning", "Manage leads", "Data quality"])
courses = db.query("SELECT course_id, course_name FROM courses")

if page == "CRM: Sales pipeline":
    by_source = db.query(db.SOURCE_SQL)
    total, won = by_source["leads"].sum(), by_source["enrolled"].sum()
    a, b, c, d = st.columns(4)
    a.metric("Leads", f"{total:,}")
    b.metric("Enrolled", f"{won:,}")
    c.metric("Conversion", f"{100 * won / total:.1f}%")
    d.metric("Revenue", f"₹{by_source['revenue'].sum() / 1e5:.1f} L")

    left, right = st.columns(2)
    left.plotly_chart(px.funnel(db.query(db.FUNNEL_SQL), x="leads", y="stage", title="Pipeline funnel"))
    right.plotly_chart(px.bar(by_source, x="source", y="conversion_pct", title="Conversion % by lead source"))

    monthly = db.query(db.MONTHLY_SQL)
    st.plotly_chart(px.line(monthly, x="month", y=["leads", "enrolled"], markers=True,
                            title="Leads and enrollments by month lead was created"))
    st.caption("The first and last months are partial, and recent leads are still open.")
    st.subheader("Counsellor performance")
    st.dataframe(db.query(db.OWNER_SQL), hide_index=True)

elif page == "LMS: Learning":
    by_course = db.query(db.COURSE_SQL)
    days = st.sidebar.slider("At-risk after days inactive", 7, 60, 14)
    risk = db.at_risk(days)
    a, b, c = st.columns(3)
    a.metric("Enrollments", f"{by_course['enrolled'].sum():,}")
    b.metric("Completion rate", f"{(by_course['completion_pct'] * by_course['enrolled']).sum() / by_course['enrolled'].sum():.1f}%")
    c.metric("Learners at risk", f"{len(risk):,}")

    st.plotly_chart(px.bar(by_course, x="course_name", y=["avg_progress_pct", "completion_pct"],
                           barmode="group", title="Progress and completion by course"))
    st.plotly_chart(px.line(db.query(db.DROPOFF_SQL), x="lesson", y="pct_reached", color="course_name",
                            title="Drop-off: % of enrolled learners who reached each lesson"))
    st.caption("Recent enrollments have had less time, so later lessons include them as not yet reached.")
    st.dataframe(by_course, hide_index=True)
    st.subheader("At-risk learners to follow up")
    st.dataframe(risk, hide_index=True)
    st.download_button("Download follow-up list (CSV)", risk.to_csv(index=False), "at_risk.csv", "text/csv")

elif page == "Manage leads":
    st.subheader("Add a lead")
    with st.form("add", clear_on_submit=True):
        name = st.text_input("Name")
        email = st.text_input("Email")
        source = st.selectbox("Source", list(seed.SOURCES))
        course = st.selectbox("Course", courses["course_name"])
        owner = st.selectbox("Counsellor", seed.OWNERS)
        if st.form_submit_button("Add lead"):
            course_id = int(courses.loc[courses["course_name"] == course, "course_id"].iat[0])
            try:
                st.success(f"Added lead #{db.add_lead(name, email, source, course_id, owner)}")
            except ValueError as e:
                st.error(str(e))

    st.subheader("Update pipeline stage")
    with st.form("update"):
        lead_id = st.number_input("Lead ID", min_value=1, step=1)
        stage = st.selectbox("New stage", seed.STAGES)
        if st.form_submit_button("Update"):
            try:
                db.update_stage(int(lead_id), stage)
                st.success(f"Lead #{int(lead_id)} moved to {stage}")
            except ValueError as e:
                st.error(str(e))

    st.subheader("Find leads")
    term = st.text_input("Search by name or email")
    st.dataframe(db.query(
        "SELECT lead_id, name, email, source, owner, stage, created_date FROM leads "
        "WHERE name LIKE :t OR email LIKE :t ORDER BY lead_id DESC LIMIT 50", {"t": f"%{term}%"}), hide_index=True)

else:
    st.subheader("Cleaning applied to the raw data")
    st.dataframe(db.query("SELECT * FROM cleaning_report"), hide_index=True)
    st.subheader("Live integrity checks")
    checks = db.quality_checks()
    st.dataframe(checks, hide_index=True)
    if checks["failures"].sum() == 0:
        st.success("All checks pass.")
    else:
        st.error("Some checks are failing.")
