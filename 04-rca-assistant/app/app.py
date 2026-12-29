"""Pipeline RCA Assistant: ask why a Databricks workflow failed, see the evidence and the fix."""

import os
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from databricks.sdk import WorkspaceClient  # noqa: E402

from framework.settings import Settings  # noqa: E402
from rca_agent import RcaAgent, RcaTools, WarehouseSql  # noqa: E402

MODELS = {
    "GPT OSS 120B": "system.ai.gpt-oss-120b",
    "Llama 4 Maverick": "system.ai.llama-4-maverick",
    "Qwen3.5 122B": "system.ai.qwen35-122b-a10b",
}
SUGGESTIONS = [
    "Why did the latest run fail?",
    "What changed since the last successful run?",
    "Which tasks depend on silver_orders?",
    "Show the data quality results of the latest run",
    "Suggest a code fix for the latest failure",
]

st.set_page_config(page_title="Pipeline RCA Assistant", page_icon="🔎", layout="wide")

st.markdown(
    """
<style>
  .block-container {padding-top: 1.6rem; max-width: 1250px;}
  .hero {background: linear-gradient(120deg, #0b2545 0%, #13315c 55%, #1b4d89 100%);
         color: #fff; padding: 22px 28px; border-radius: 16px; margin-bottom: 18px;}
  .hero h1 {font-size: 1.7rem; margin: 0 0 4px 0; color: #fff;}
  .hero p {margin: 0; opacity: .85; font-size: .98rem;}
  .card {border: 1px solid rgba(128,128,128,.25); border-radius: 14px; padding: 14px 18px;
         background: rgba(127,127,127,.04);}
  .card .label {font-size: .78rem; text-transform: uppercase; letter-spacing: .06em; opacity: .7;}
  .card .value {font-size: 1.6rem; font-weight: 700; margin-top: 2px;}
  .pill {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .78rem; font-weight: 600;}
  .ok {background:#d9f2e3; color:#106b3b;} .bad {background:#fde0e0; color:#9b1c1c;}
  .run {background:#e3ecfb; color:#1d4f9c;} .muted {background:#eceff3; color:#4b5563;}
  div[data-testid="stChatMessage"] {border-radius: 14px;}
</style>
""",
    unsafe_allow_html=True,
)


@st.cache_resource
def get_tools():
    w = WorkspaceClient()
    settings = Settings(catalog=os.getenv("RCA_CATALOG", "workspace"))
    sql = WarehouseSql(w, os.environ["DATABRICKS_WAREHOUSE_ID"])
    return w, RcaTools(w, sql, settings)


def label(result):
    return "FAILED" if result == "SUCCESS_WITH_FAILURES" else result


def pill(result):
    result = label(result) if result else result
    if result == "SUCCESS":
        return '<span class="pill ok">SUCCESS</span>'
    if result in ("FAILED", "INTERNAL_ERROR", "TIMEDOUT", "CANCELED"):
        return f'<span class="pill bad">{result}</span>'
    if result is None:
        return '<span class="pill run">RUNNING</span>'
    return f'<span class="pill muted">{result}</span>'


w, tools = get_tools()

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown("### Settings")
    model_label = st.selectbox("Model", list(MODELS), index=0)
    model = MODELS[model_label]
    st.caption(f"Workflow: `{tools.job_name}`")
    if st.button("Run the workflow now", use_container_width=True):
        try:
            run = w.jobs.run_now(job_id=tools.job_id())
            st.success(f"Started run {run.run_id}")
        except Exception as e:
            st.error(f"Could not start the workflow: {e}")
    if st.button("Refresh", use_container_width=True):
        st.cache_data.clear()
        st.rerun()
    st.divider()
    st.caption("The assistant reads runs, errors, code and metadata. It suggests fixes but never "
               "changes code or reruns jobs on its own.")

st.markdown(
    """<div class="hero"><h1>🔎 Pipeline RCA Assistant</h1>
    <p>Ask why a workflow failed. Answers come from the real run, its errors, the code and the
    framework metadata, with a suggested fix.</p></div>""",
    unsafe_allow_html=True,
)


@st.cache_data(ttl=60, show_spinner=False)
def load_runs():
    return tools.list_recent_runs(15)


try:
    runs = load_runs()
except Exception as e:
    runs = []
    st.warning(f"Could not read workflow runs yet: {e}")

done = [r for r in runs if r["result"]]
failed = [r for r in done if r["result"] != "SUCCESS"]
rate = f"{100 * (len(done) - len(failed)) / len(done):.0f}%" if done else "n/a"
c1, c2, c3, c4 = st.columns(4)
for col, label, value in [
    (c1, "Recent runs", len(runs)),
    (c2, "Failed", len(failed)),
    (c3, "Success rate", rate),
    (c4, "Last result", (label(runs[0]["result"]) or "RUNNING") if runs else "none"),
]:
    col.markdown(f'<div class="card"><div class="label">{label}</div><div class="value">{value}</div></div>',
                 unsafe_allow_html=True)
st.write("")

tab_ask, tab_genie, tab_runs, tab_history = st.tabs(["💬 Ask the RCA agent", "🧞 Ask Genie", "🧭 Runs", "📚 RCA history"])

# ---------------------------------------------------------------------- ask
with tab_ask:
    if "messages" not in st.session_state:
        st.session_state.messages = []

    cols = st.columns(len(SUGGESTIONS))
    clicked = None
    for col, text in zip(cols, SUGGESTIONS):
        if col.button(text, use_container_width=True):
            clicked = text

    for m in st.session_state.messages:
        with st.chat_message(m["role"], avatar="🧑‍💻" if m["role"] == "user" else "🔎"):
            st.markdown(m["content"])
            if m.get("tools"):
                st.caption("Checked: " + " → ".join(m["tools"]))

    question = st.chat_input("Ask about a failure, a run, a table or a fix...") or clicked
    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user", avatar="🧑‍💻"):
            st.markdown(question)
        with st.chat_message("assistant", avatar="🔎"):
            with st.spinner("Investigating the workflow..."):
                agent = RcaAgent(tools, w, model=model)
                history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages]
                try:
                    answer = agent.chat(history)
                except Exception as e:
                    answer = f"Sorry, the investigation failed: `{type(e).__name__}: {e}`"
            st.markdown(answer)
            used = [t["tool"] for t in agent.trace]
            if used:
                st.caption("Checked: " + " → ".join(used))
        st.session_state.messages.append({"role": "assistant", "content": answer, "tools": used})

    if st.session_state.messages and st.button("Clear conversation"):
        st.session_state.messages = []
        st.rerun()

# -------------------------------------------------------------------- genie
GENIE_SPACE_ID = os.getenv("GENIE_SPACE_ID", "")
with tab_genie:
    st.caption("Genie answers with SQL over the RCA metadata tables and functions: errors, run comparisons, "
               "data quality, schema changes, dependencies and saved RCA reports. Use the agent for code fixes.")
    if not GENIE_SPACE_ID:
        st.info("No Genie space is configured. Run notebooks/08_genie_space to create one.")
    else:
        if "genie" not in st.session_state:
            st.session_state.genie = {"conversation_id": None, "turns": []}
        g = st.session_state.genie
        for turn in g["turns"]:
            with st.chat_message("user", avatar="🧑‍💻"):
                st.markdown(turn["question"])
            with st.chat_message("assistant", avatar="🧞"):
                st.markdown(turn["text"] or "_Genie returned no text._")
                if turn.get("sql"):
                    with st.expander("SQL Genie ran"):
                        st.code(turn["sql"], language="sql")
                if turn.get("table") is not None:
                    st.dataframe(turn["table"], use_container_width=True, hide_index=True)
        gq = st.chat_input("Ask Genie about runs, errors, DQ results or schema changes...", key="genie_input")
        if gq:
            with st.spinner("Genie is writing and running SQL..."):
                try:
                    if g["conversation_id"]:
                        msg = w.genie.create_message_and_wait(GENIE_SPACE_ID, g["conversation_id"], gq)
                    else:
                        msg = w.genie.start_conversation_and_wait(GENIE_SPACE_ID, gq)
                        g["conversation_id"] = msg.conversation_id
                    turn = {"question": gq, "text": "", "sql": None, "table": None}
                    for a in msg.attachments or []:
                        if a.text and a.text.content:
                            turn["text"] += a.text.content + "\n\n"
                        if a.query:
                            turn["sql"] = a.query.query
                            if not turn["text"] and a.query.description:
                                turn["text"] = a.query.description + "\n\n"
                            res = w.genie.get_message_attachment_query_result(
                                GENIE_SPACE_ID, msg.conversation_id, msg.id, a.attachment_id)
                            sr = res.statement_response
                            if sr and sr.result and sr.manifest:
                                cols = [c.name for c in sr.manifest.schema.columns]
                                turn["table"] = pd.DataFrame(sr.result.data_array or [], columns=cols)
                except Exception as e:
                    turn = {"question": gq, "text": f"Genie failed: `{type(e).__name__}: {e}`"}
            g["turns"].append(turn)
            st.rerun()

# --------------------------------------------------------------------- runs
with tab_runs:
    if not runs:
        st.info("No runs yet. Start the workflow from the sidebar.")
    else:
        table = "".join(
            f"<tr><td><a href='{r['url']}' target='_blank'>{r['run_id']}</a></td><td>{(r['start'] or '')[:19]}</td>"
            f"<td>{r['duration_s']} s</td><td>{pill(r['result'])}</td>"
            f"<td>{', '.join(dict.fromkeys(r['not_successful_tasks'])) or '-'}</td></tr>"
            for r in runs
        )
        st.markdown(
            "<table style='width:100%'><tr><th>Run</th><th>Started (UTC)</th><th>Duration</th>"
            f"<th>Result</th><th>Tasks not successful</th></tr>{table}</table>",
            unsafe_allow_html=True,
        )
        st.write("")
        if failed:
            choice = st.selectbox("Investigate a failed run", [r["run_id"] for r in failed])
            if st.button("Run RCA", type="primary"):
                with st.spinner(f"Collecting evidence for run {choice} and analysing..."):
                    agent = RcaAgent(tools, w, model=model)
                    result = agent.investigate(int(choice))
                    case = tools.save_rca(str(choice), ", ".join(result["failed_tasks"]), result["category"],
                                          result["status"], result["summary"], result["report_md"], model, "app")
                st.success(f"Saved as RCA case {case[:8]}")
                st.markdown(result["report_md"])
                with st.expander("Evidence collected before the model reasoned"):
                    st.json(result["evidence"], expanded=False)

# ------------------------------------------------------------------ history
with tab_history:
    try:
        cases = tools.recent_rcas(20)
    except Exception as e:
        cases = []
        st.warning(f"Could not read RCA history: {e}")
    if not cases:
        st.info("No RCA reports yet. They appear here after a failed run or when you run an RCA.")
    for c in cases:
        title = f"Run {c['job_run_id']} · {c['failed_tasks'] or '?'} · {c['root_cause_category']} · {c['status']}"
        with st.expander(f"{(c['created_ts'] or '')[:19]}  {title}"):
            st.caption(f"Source: {c['source']}")
            st.markdown(c["report_md"] or c["summary"] or "")
    if cases:
        df = pd.DataFrame(cases)
        st.bar_chart(df.groupby("root_cause_category").size(), horizontal=True)
