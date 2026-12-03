"""
Streamlit interface for Puente: upload, review the mapping, run, download.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe -m streamlit run app.py
"""

import io
import json
import sys
import zipfile
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from puente import keys, mapping, records, run, values  # noqa: E402
from puente.profile import DEFAULT_SOURCE, profile_csv  # noqa: E402

APP_OUTPUT = ROOT / "output" / "app"
UPLOADS = APP_OUTPUT / "uploads"
LOW_CONFIDENCE = 0.85
UNRESOLVED = "(leave unresolved)"
NEW_EVENT = "Create a new event"


def choose_source():
    """Step 1. Return the path of the CSV to work on, or None."""
    st.header("1. Upload the export")
    upload = st.file_uploader("CSV from the new ticketing platform", type="csv")
    use_sample = st.checkbox("Use the sample export (fictional data)", value=False)
    if upload:
        UPLOADS.mkdir(parents=True, exist_ok=True)
        path = UPLOADS / Path(upload.name).name
        path.write_bytes(upload.getvalue())
        return path
    return DEFAULT_SOURCE if use_sample else None


def show_profile(profile):
    """Step 2."""
    st.header("2. What is in the file")
    st.caption(f"{profile['row_count']} rows, {len(profile['columns'])} columns, "
               f"{profile['exact_duplicate_rows']} exact duplicate rows")
    st.dataframe(
        [{"Column": c["name"], "Type": c["type"], "Empty %": c["empty_pct"],
          "Distinct": c["distinct_count"], "Examples": " | ".join(c["examples"][:3]),
          "Irregularities": ", ".join(f"{k}: {v}" for k, v in c["quirks"].items())}
         for c in profile["columns"]],
        hide_index=True, width="stretch")


def review_values(source, file_id, reviewed):
    """Step 3b. Return (proposals as reviewed) or None while translations are missing."""
    choices = {"mappings": reviewed}
    found = values.source_values(choices, source)
    if not found:
        return []
    st.subheader("Category values")
    st.caption("Words the rules know are translated by code. Only unknown words are sent "
               "to a model. Words left unresolved hold their rows back.")
    key = json.dumps([file_id, [(field, column) for field, column, _ in found]])
    stored = st.session_state.get("values")
    if not stored or stored[0] != key:
        if values.needs_model(choices, source):
            st.info("Some words are unknown to the rules.")
            if not st.button("Propose value translations"):
                return None
        with st.spinner("Translating category words..."):
            stored = st.session_state.values = (key, values.propose_values(choices, source))

    allowed = values.allowed_values(keys.load_schema())
    result = []
    for p in stored[1]:
        left, right = st.columns([2, 3])
        flag = " ⚠️" if p["confidence"] < LOW_CONFIDENCE else ""
        left.markdown(f"**{p['source_value']}**{flag}  \n{p['source_column']}, "
                      f"{p['rows']} rows")
        options = [UNRESOLVED, *allowed[p["field"]]]
        chosen = right.selectbox(
            f"{p['source_column']}: {p['source_value']}", options,
            index=options.index(p["target_value"] or UNRESOLVED),
            key=f"{key}:{p['field']}:{p['source_value']}", label_visibility="collapsed")
        right.caption(f"{p['field']} · by {p['decided_by']}, confidence "
                      f"{p['confidence']:.2f}. {p['reason']}")
        result.append({**p, "target_value": "" if chosen == UNRESOLVED else chosen})
    return result


def review_mapping(source, file_id):
    """Step 3. Return the approved mapping, or None while it is not approved."""
    st.header("3. Review the column mapping")
    st.caption("A model proposes, you decide. It receives the target schema and a column "
               "profile with a few example values, not the whole file.")

    if st.button("Propose mapping"):
        with st.spinner("Asking the model..."):
            st.session_state.proposal = (file_id, mapping.propose_mapping(source))
    stored = st.session_state.get("proposal")
    if not stored or stored[0] != file_id:
        return None
    proposal = stored[1]
    if proposal["status"] == "unresolved":
        st.error("The model gave no valid answer. Map the columns by hand below.")

    targets = mapping.mappable_fields(keys.load_schema())
    reviewed = []
    for m in proposal["mappings"]:
        left, right = st.columns([2, 3])
        flag = " ⚠️" if m["confidence"] < LOW_CONFIDENCE else ""
        left.markdown(f"**{m['source_column']}**{flag}  \nConfidence: {m['confidence']:.2f}")
        chosen = right.multiselect(
            f"Target fields for {m['source_column']}", targets, default=m["target_fields"],
            key=f"{file_id}:{m['source_column']}", placeholder="Not loaded",
            label_visibility="collapsed")
        right.caption(f"{m['reason']} Suggested cleaning: {m['transformation']}")
        reviewed.append({**m, "target_fields": chosen})

    st.caption("The cleaning itself is done by fixed rules in code; the suggestion above "
               "is only a description.")
    filled = [f for m in reviewed for f in m["target_fields"]]
    # A first and last name may come from one column; no other field may have two sources.
    clashes = sorted({f for f in filled if filled.count(f) > 1})
    missing = [f for f in targets if f not in filled]
    if missing:
        st.info("Target fields with no source column: " + ", ".join(missing))
    if clashes:
        st.error("Filled by more than one column: " + ", ".join(clashes))
    ignored = records.fields_not_loaded({"mappings": reviewed})
    if ignored:
        st.warning("Mapped, but this version does not load: " + ", ".join(ignored))

    proposals = None if clashes else review_values(source, file_id, reviewed)
    translations = values.translations(proposals or [])

    # The approval belongs to this exact set of choices: any change revokes it.
    signature = json.dumps([file_id, [m["target_fields"] for m in reviewed], translations])
    if st.button("Approve mapping", type="primary", disabled=proposals is None):
        st.session_state.approved = signature
    if st.session_state.get("approved") != signature:
        st.warning("Not approved yet. Nothing can be built until you approve.")
        return None

    st.success("Mapping approved.")
    approved = {**proposal, "mappings": reviewed, "approved": True,
                "value_proposals": proposals, "value_translations": translations,
                "target_fields_without_source": missing}
    APP_OUTPUT.mkdir(parents=True, exist_ok=True)
    (APP_OUTPUT / "mapping_approved.json").write_text(
        json.dumps(approved, ensure_ascii=False, indent=2), encoding="utf-8")
    return approved


def run_step(source, file_id, approved):
    """Step 4."""
    st.header("4. Run")
    source_system = st.text_input("Name of this ticketing platform",
                                  source.stem.removesuffix("_export"), key=f"{file_id}:system")
    st.caption("Doubtful person matches are sent to a model: buyer and candidate "
               "contact details.")
    signature = json.dumps([file_id, source_system, approved["mappings"],
                            approved["value_translations"]])

    def execute(decisions):
        with st.spinner("Matching people and events, building, validating..."):
            result = run.run_pipeline(source, approved, source_system.strip(), APP_OUTPUT,
                                      event_decisions=decisions)
        st.session_state.result = (signature, result, decisions)

    if st.button("Run pipeline", type="primary", disabled=not source_system.strip()):
        execute({})
    stored = st.session_state.get("result")
    if not stored or stored[0] != signature:
        return None
    _, result, decisions = stored
    decide_events(result["open_events"], decisions, execute)
    return result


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


def zip_results():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(APP_OUTPUT.glob("load/*.csv")):
            archive.write(path, f"load/{path.name}")
        for path in sorted([*APP_OUTPUT.glob("*.csv"), APP_OUTPUT / "report.md"]):
            archive.write(path, path.name)
    return buffer.getvalue()


def show_results(result):
    """Step 5."""
    st.header("5. Results")
    if result["ready_to_load"] and not result["created"]["tickets"]:
        st.warning("Nothing to load: no ticket could be built. The report below says why.")
    elif result["ready_to_load"]:
        st.success(f"Ready to load: {result['checks_passed']} of "
                   f"{result['checks_total']} checks passed.")
    else:
        st.error(f"Validation failed ({result['checks_passed']} of "
                 f"{result['checks_total']} checks passed). No load files were written.")

    numbers = [("Source rows", result["source_rows"]),
               ("Tickets built", result["created"]["tickets"]),
               ("Duplicates removed", result["duplicate_rows_removed"]),
               ("Rows held back", result["rows_held_back"])]
    created = [("New people", result["created"]["individuals"]),
               ("New events", result["created"]["events"]),
               ("New orders", result["created"]["orders"]),
               ("Mixed-channel orders", result["orders_with_channel_conflict"])]
    for row in (numbers, created):
        for column, (label, value) in zip(st.columns(len(row)), row):
            column.metric(label, value)

    left, right = st.columns(2)
    left.download_button("Download all files (.zip)", zip_results(), "puente_results.zip",
                         type="primary")
    report_text = (APP_OUTPUT / "report.md").read_text(encoding="utf-8")
    right.download_button("Download report (.md)", report_text, "report.md")
    with st.expander("Full report", expanded=True):
        st.markdown(report_text)


def main():
    st.set_page_config(page_title="Puente", page_icon="🌉")
    st.title("Puente")
    st.write("Reconcile a ticketing export into a data model with linked person, event, "
             "order and ticket IDs.")
    try:
        source = choose_source()
        if source is None:
            return
        # Identifies the file by content, so a changed upload starts the review again.
        file_id = f"{source.name}:{hash(source.read_bytes())}"
        show_profile(profile_csv(source))
        approved = review_mapping(source, file_id)
        if approved is None:
            return
        result = run_step(source, file_id, approved)
        if result:
            show_results(result)
    except Exception as error:  # show the real error instead of a blank page
        st.error("This step failed.")
        st.exception(error)


main()
