"""
Streamlit interface for Puente: upload a file, then either load it with its recipe
or review a new mapping, run, download and keep the recipe.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe -m streamlit run app.py
"""

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from puente import drift, keys, mapping, records, run, values  # noqa: E402
from puente.profile import DEFAULT_SOURCE, profile_csv  # noqa: E402
import ui_recipes  # noqa: E402
from ui_results import APP_OUTPUT, UNRESOLVED, run_and_show  # noqa: E402

UPLOADS = APP_OUTPUT / "uploads"
LOW_CONFIDENCE = 0.85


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
    above = profile.get("lines_above_header")
    if above:
        st.info("Lines above the table, not read as data:\n\n"
                + "\n".join(f"- {line or '(blank line)'}" for line in above))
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
        right.caption(f"{m['reason']} Model's note (not executed): {m['transformation']}")
        reviewed.append({**m, "target_fields": chosen})

    st.caption("The cleaning itself is done by fixed rules in code; the model's note above "
               "is only a description. What the code cannot read is listed below.")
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
    if proposals is not None:
        show_unreadable(source, {**proposal, "mappings": reviewed,
                                 "value_translations": translations})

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


def show_unreadable(source, chosen):
    """What the code cannot read with these choices, before anyone approves them."""
    found = records.unreadable_values(chosen, source)
    if found:
        st.warning("Values the code cannot read. Their rows are held back, or the "
                   "field stays empty.")
        st.table([{"Column": f["column"], "Field": f["field"],
                   "Unreadable": f"{f['unreadable']} of {f['filled']}",
                   "Examples": ", ".join(f["examples"])} for f in found])


def run_step(source, file_id, approved):
    """Step 4."""
    st.header("4. Run")
    source_system = st.text_input("Name of this ticketing platform",
                                  source.stem.removesuffix("_export"), key=f"{file_id}:system")
    st.caption("Doubtful person matches are sent to a model: buyer and candidate "
               "contact details.")
    signature = json.dumps([file_id, source_system, approved["mappings"],
                            approved["value_translations"]])
    run_and_show(signature, "Run pipeline",
                 lambda decisions: run.run_pipeline(source, approved, source_system.strip(),
                                                    APP_OUTPUT, event_decisions=decisions),
                 disabled=not source_system.strip())


def load_file():
    source = choose_source()
    if source is None:
        return
    # Identifies the file by content, so a changed upload starts the review again.
    file_id = f"{source.name}:{hash(source.read_bytes())}"
    show_profile(profile_csv(source))

    found = drift.find(source)
    if found and not st.checkbox("Ignore the saved recipe and map this file from scratch"):
        ui_recipes.load_with_recipe(*found, source, file_id)
        return
    approved = review_mapping(source, file_id)
    if approved is None:
        return
    run_step(source, file_id, approved)
    ui_recipes.offer_to_save(source, file_id, approved)


def main():
    st.set_page_config(page_title="Puente", page_icon="🌉")
    st.title("Puente")
    st.write("Reconcile a ticketing export into a data model with linked person, event, "
             "order and ticket IDs.")
    if "message" in st.session_state:
        st.success(st.session_state.pop("message"))
    load_tab, recipes_tab = st.tabs(["Load a file", "Recipes"])
    for tab, screen in ((load_tab, load_file), (recipes_tab, ui_recipes.show_recipes)):
        with tab:
            try:
                screen()
            except Exception as error:  # show the real error instead of a blank page
                st.error("This step failed.")
                st.exception(error)


main()
