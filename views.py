"""Reviewed cloud snapshots, history and household projections."""
import hashlib
import json
from datetime import date

import altair as alt
import numpy as np
import pandas as pd
import psycopg
import streamlit as st
from psycopg.types.json import Jsonb


TABLE = "fairfax_finance.snapshots"


def connect(dsn):
    return psycopg.connect(dsn, sslmode="require", connect_timeout=8)


def save_snapshot(dsn, scope, rows, day):
    # Fingerprint includes the scope and date so retries and double-clicks are harmless.
    payload = [{"account": hashlib.sha256(r["id"].encode()).hexdigest(),
                **{k: r[k] for k in ("name", "source", "bucket", "day", "amount")}}
               for r in sorted(rows, key=lambda r: r["id"])]
    digest = hashlib.sha256(json.dumps([str(day), scope, payload], sort_keys=True).encode()).hexdigest()
    with connect(dsn) as db:
        db.execute("SELECT pg_advisory_xact_lock(58302419)")
        db.execute("CREATE SCHEMA IF NOT EXISTS fairfax_finance")
        db.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
            id text PRIMARY KEY, saved_at timestamptz NOT NULL DEFAULT now(),
            day date NOT NULL, scope text NOT NULL, accounts jsonb NOT NULL)""")
        result = db.execute(f"""INSERT INTO {TABLE} (id,day,scope,accounts) VALUES (%s,%s,%s,%s)
                                ON CONFLICT (id) DO NOTHING RETURNING id""",
                            (digest, day, scope, Jsonb(payload))).fetchone()
    return result is not None


def load_history(dsn):
    if not dsn:
        st.info("Configure Supabase to save and review snapshots.")
        return []
    try:
        with connect(dsn) as db:
            if db.execute("SELECT to_regclass(%s)", (TABLE,)).fetchone()[0] is None:
                return []
            return db.execute(f"SELECT saved_at, scope, accounts FROM {TABLE} ORDER BY saved_at").fetchall()
    except psycopg.Error:
        st.error("Could not read Supabase history. Check Connections and database permissions.")
        return []


def account_table(rows):
    frame = pd.DataFrame([{"Account": r["name"], "Source": r["source"], "Group": r["bucket"],
                           "Valued": r["day"], "Balance ($)": r["amount"] / 1000} for r in rows])
    st.dataframe(frame, hide_index=True)
    return frame


def edit_snapshot_accounts(scope, current, db):
    accounts = [r for r in current if r["bucket"] == scope]
    if not accounts:
        return
    with st.expander("Edit snapshot accounts"):
        st.caption("Clear Include to omit an account from totals and future saves. Select it again to restore it.")
        frame = pd.DataFrame([{"Include": bool(r["included"]), "Account": r["name"],
                               "Source": r["source"], "Balance ($)": r["amount"] / 1000}
                              for r in accounts], index=[r["id"] for r in accounts])
        with st.form("edit_snapshot_" + scope):
            edited = st.data_editor(frame, hide_index=True, disabled=["Account", "Source", "Balance ($)"],
                                    num_rows="fixed")
            if st.form_submit_button("Apply account changes"):
                changes = [(bool(value), account_id) for account_id, value in edited["Include"].items()
                           if value != frame.at[account_id, "Include"]]
                with db:
                    db.executemany("UPDATE accounts SET included=? WHERE id=?", changes)
                st.rerun()


def show_snapshot(scope, current, dsn, day, db=None):
    if db is not None:
        edit_snapshot_accounts(scope, current, db)
    rows = [r for r in current if r["included"] and r["bucket"] == scope]
    excluded = [r["name"] for r in current if not r["included"] and r["bucket"] == scope]
    if excluded:
        st.caption("Excluded by account coverage: " + ", ".join(excluded))
    if not rows:
        st.info("Sync accounts or review sidebar coverage to include balances here.")
        return
    positive = sum(max(0, r["amount"]) for r in rows) / 1000
    debt = -sum(min(0, r["amount"]) for r in rows) / 1000
    for col, label, value in zip(st.columns(3), ["Positive balances", "Debt", "Net " + scope.lower()],
                                 [positive, debt, positive - debt]):
        col.metric(label, f"${value:,.2f}")
    frame = account_table(rows)
    # A row index keeps accounts with identical names visually distinct.
    frame["Label"] = [f"{i}. {name}" for i, name in enumerate(frame["Account"], 1)]
    st.altair_chart(alt.Chart(frame).mark_bar().encode(
        x=alt.X("Balance ($):Q"), y=alt.Y("Label:N", title=None, sort="-x"),
        tooltip=["Account", "Source", "Valued", "Balance ($)"]), use_container_width=True)
    full = [r for r in current if r["included"] and r["bucket"]]
    complete = {r["bucket"] for r in full} == {"Cash", "Assets"} and all(
        r["bucket"] for r in current if r["included"])
    if st.button(f"Save {scope.lower()} snapshot", disabled=not dsn):
        save_reviewed(dsn, scope, rows, day)
    if st.button("Save full household snapshot", key="full_" + scope, disabled=not (dsn and complete)):
        save_reviewed(dsn, "Household", full, day)


def save_reviewed(dsn, scope, rows, day):
    try:
        created = save_snapshot(dsn, scope, rows, day)
    except psycopg.Error:
        st.error("Save could not be confirmed. Check Supabase schema permissions and retry.")
    else:
        st.success("Snapshot saved." if created else "These balances were already saved today.")


def show_history(saved):
    if not saved:
        st.caption("Save your first snapshot to begin your history.")
        return
    labels = [f"{t:%Y-%m-%d %H:%M:%S %Z} · {scope}" for t, scope, _ in saved]
    chart = st.radio("Historical view", ["Net worth over time", "Account balances", "Compare two snapshots"])
    if chart == "Compare two snapshots":
        scope = st.selectbox("Compare snapshots of", sorted({s for _, s, _ in saved}))
        idx = [i for i, (_, s, _) in enumerate(saved) if s == scope]
        if len(idx) < 2:
            st.caption("Save two snapshots of this type to compare them.")
        else:
            a = st.selectbox("From", idx, format_func=labels.__getitem__)
            b = st.selectbox("To", idx, index=len(idx)-1, format_func=labels.__getitem__)
            old = {r["account"]: r for r in saved[a][2]}
            new = {r["account"]: r for r in saved[b][2]}
            diffs = [{"Account": (new.get(k) or old[k])["name"], "Change ($)":
                      (new.get(k, {}).get("amount", 0)-old.get(k, {}).get("amount", 0))/1000}
                     for k in sorted(old.keys() | new.keys())]
            st.dataframe(diffs, hide_index=True)
            st.caption("Changes include accounts entering or leaving snapshot coverage.")
    else:
        points = []
        for stamp, scope, rows in saved:
            if chart == "Account balances":
                points.extend({"Date": stamp, "Series": r["name"] + " · " + r["account"][:6],
                               "USD": r["amount"]/1000} for r in rows)
            else:
                for bucket in {r["bucket"] for r in rows}:
                    points.append({"Date": stamp, "Series": bucket, "USD":
                                   sum(r["amount"] for r in rows if r["bucket"] == bucket)/1000})
                if scope == "Household":
                    points.append({"Date": stamp, "Series": "Household", "USD": sum(r["amount"] for r in rows)/1000})
        frame = pd.DataFrame(points)
        series = sorted(frame.Series.unique())
        selected = st.multiselect("Show series", series, default=series, key="series_"+chart)
        st.altair_chart(alt.Chart(frame[frame.Series.isin(selected)]).mark_line(point=True).encode(
            x="Date:T", y="USD:Q", color="Series:N", tooltip=["Date:T", "Series", "USD"]), use_container_width=True)
    i = st.selectbox("Reopen snapshot", range(len(saved)), index=len(saved)-1, format_func=labels.__getitem__)
    account_table(saved[i][2])


def show_model(saved, current, db):
    choices = [("Current included balances", [r for r in current if r["included"] and r["bucket"]])]
    choices.extend((f"{stamp:%Y-%m-%d %H:%M:%S} · {scope}", rows) for stamp, scope, rows in reversed(saved))
    i = st.selectbox("Starting snapshot", range(len(choices)), format_func=lambda n: choices[n][0])
    rows = choices[i][1]
    if not rows:
        st.info("Sync balances or select a saved snapshot to start modeling.")
        return
    invested = st.multiselect("Accounts receiving investment returns", range(len(rows)),
                              default=[n for n,r in enumerate(rows) if r["source"]=="Schwab" and r["amount"]>0],
                              format_func=lambda n: rows[n]["name"], key=f"invest_{i}")
    first = date.today().replace(day=1).isoformat()
    months = db.execute("""SELECT substr(day,1,7), SUM(amount) FROM activity
                        WHERE day < ? AND kind IN ('income','spending')
                        GROUP BY substr(day,1,7) ORDER BY 1 DESC LIMIT 12""", (first,)).fetchall()
    net = sum(m[1] for m in months)/1000/len(months) if months else 0.0
    st.caption(f"Monthly surplus defaults to the mean of {len(months)} prior months with recorded YNAB activity.")
    surplus = st.number_input("Monthly income less expenses ($)", value=float(round(net,2)))
    transfer = st.number_input("Monthly transfer from cash to investments ($)", min_value=0.0)
    annual = st.slider("Expected annual investment return (%)", -20, 25, 5)/100
    vol = st.slider("Annual investment volatility (%)", 0, 60, 15)/100
    years = st.slider("Years", 1, 50, 10)
    goal = st.number_input("Target net worth ($)", min_value=0.0, value=100000.0)
    investment = np.full(2000, sum(rows[n]["amount"] for n in invested)/1000)
    cash = sum(r["amount"] for n,r in enumerate(rows) if r["bucket"]=="Cash" and n not in invested)/1000
    fixed = sum(r["amount"] for r in rows)/1000-investment[0]-cash
    rng = np.random.default_rng(42)
    points = []
    for month in range(years*12+1):
        if month:
            cash += surplus
            move = min(transfer, max(cash, 0))
            cash -= move
            investment *= np.exp((np.log1p(annual)-vol**2/2)/12 + vol/np.sqrt(12)*rng.standard_normal(2000))
            investment += move
        low, median, high = np.percentile(fixed+cash+investment, [10,50,90])
        points.append({"Year": month/12, "Median":median, "Low":low, "High":high})
    chart = alt.Chart(pd.DataFrame(points)).encode(x="Year:Q")
    st.altair_chart(chart.mark_area(opacity=.2).encode(y="Low:Q",y2="High:Q") +
                    chart.mark_line().encode(y="Median:Q"), use_container_width=True)
    st.metric("Paths at or above target at horizon", f"{np.mean(fixed+cash+investment>=goal):.1%}")
    st.caption("2,000 simulated paths in nominal dollars. Shading spans the 10th to 90th percentiles. "
               "Unselected balances are held flat except for cash flows. Taxes and fees are omitted.")
