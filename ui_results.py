"""
The parts of the app that show a run: event decisions, results and downloads.
"""

import io
import zipfile
from pathlib import Path

import streamlit as st

APP_OUTPUT = Path(__file__).resolve().parent / "output" / "app"
UNRESOLVED = "(leave unresolved)"
NEW_EVENT = "Create a new event"


def run_and_show(signature, label, build, disabled=False):
    """
    A run button and what follows it. build(event_decisions) runs the pipeline.
    The results disappear when the signature, so what was approved, changes.
    """
    def execute(decisions):
        with st.spinner("Matching people and events, building, validating..."):
            result = build(decisions)
        st.session_state.result = (signature, result, decisions)

    if st.button(label, type="primary", disabled=disabled):
        execute({})
    stored = st.session_state.get("result")
    if not stored or stored[0] != signature:
        return
    _, result, decisions = stored
    decide_events(result["open_events"], decisions, execute)
    show_results(result)


def decide_events(open_events, decisions, execute):
    """Let a human settle the events that the rules left unresolved."""
    if not open_events and not decisions:
        return
    st.subheader("Events that need your decision")
    chosen = {}
    for event in open_events:
        labels = {f"{c['event_id']} · {c['event_name']}": c["event_id"]
                  for c in event["candidates"]}
        labels[NEW_EVENT] = "new"
        answer = st.selectbox(
            f"{' / '.join(event['source_names'])} ({event['event_date']}, "
            f"{event['rows']} rows)", [UNRESOLVED, *labels], key=event["decision_key"])
        st.caption(event["reason"])
        if answer != UNRESOLVED:
            chosen[event["decision_key"]] = labels[answer]
    if open_events and st.button("Run again with these decisions", disabled=not chosen):
        execute({**decisions, **chosen})
        st.rerun()
    if decisions:
        st.caption(f"{len(decisions)} event decisions applied.")
        if st.button("Undo event decisions"):
            execute({})
            st.rerun()


def show_numbers(result):
    numbers = [("Source rows", result["source_rows"]),
               ("Tickets built", result["created"]["tickets"]),
               ("Duplicates removed", result["duplicate_rows_removed"]),
               ("Rows held back", result["rows_held_back"])]
    created = [("New people", result["created"]["individuals"]),
               ("New events", result["created"]["events"]),
               ("New orders", result["created"]["orders"]),
               ("Model calls", result["model_calls"])]
    for row in (numbers, created):
        for column, (label, value) in zip(st.columns(len(row)), row):
            column.metric(label, value)
    if result["orders_with_channel_conflict"]:
        st.caption(f"{result['orders_with_channel_conflict']} orders had mixed channels; "
                   "see the report.")


def zip_results():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(APP_OUTPUT.glob("load/*.csv")):
            archive.write(path, f"load/{path.name}")
        for path in sorted([*APP_OUTPUT.glob("*.csv"), APP_OUTPUT / "report.md"]):
            archive.write(path, path.name)
    return buffer.getvalue()


def show_results(result):
    st.header("Results")
    if result["ready_to_load"] and not result["created"]["tickets"]:
        st.warning("Nothing to load: no ticket could be built. The report below says why.")
    elif result["ready_to_load"]:
        st.success(f"Ready to load: {result['checks_passed']} of "
                   f"{result['checks_total']} checks passed.")
    else:
        st.error(f"Validation failed ({result['checks_passed']} of "
                 f"{result['checks_total']} checks passed). No load files were written.")
    show_numbers(result)

    left, right = st.columns(2)
    left.download_button("Download all files (.zip)", zip_results(), "puente_results.zip",
                         type="primary")
    report_text = (APP_OUTPUT / "report.md").read_text(encoding="utf-8")
    right.download_button("Download report (.md)", report_text, "report.md")
    with st.expander("Full report", expanded=True):
        st.markdown(report_text)
