"""
The recipe screens: recognising a file, patching and approving, and the list of recipes.

A recipe is only saved after a trial run and with the name of the person approving it.
"""

import json

import streamlit as st

from puente import connect, keys, patch, recipe, values
from ui_results import APP_OUTPUT, run_and_show, show_numbers

HOLD = "(hold those rows)"
NO_CONSTANT = "(no fixed value: rows are held)"


def trial_and_approve(draft, source, signature, label):
    """Try a draft on the file, then ask for a name before saving it."""
    if st.button(f"Try the {label} on this file"):
        with st.spinner("Trial run, nothing is approved..."):
            st.session_state.trial = (signature, connect.run_recipe(
                draft, source, APP_OUTPUT / "trial", dry_run=True))
    stored = st.session_state.get("trial")
    if not stored or stored[0] != signature:
        st.caption("A trial run is needed before approving.")
        return
    show_numbers(stored[1])
    report = APP_OUTPUT / "trial" / "report.md"
    with st.expander("Trial report"):
        st.markdown(report.read_text(encoding="utf-8"))
    approver = st.text_input("Your name, as the person who approves", key=f"by:{signature}")
    if st.button(f"Approve {label}", type="primary", disabled=not approver.strip()):
        saved = recipe.approve(draft, approver)
        st.session_state.message = (
            f"Saved recipe {saved['source_system']}, version {saved['meta']['version']}.")
        st.rerun()


def offer_to_save(source, file_id, approved):
    """After a mapping is approved, keep it as the recipe of this platform."""
    st.header("Save as a recipe")
    st.caption("The next file of this platform is then loaded by code, with no model.")
    name = st.text_input("Name of this ticketing platform",
                         source.stem.removesuffix("_export"), key=f"{file_id}:recipe")
    try:
        draft = recipe.draft(approved, source, name.strip())
        recipe.check(draft, keys.load_schema())
    except ValueError as error:
        st.error(str(error))
        return
    if any(r["source_system"] == name.strip() for r in recipe.saved()):
        st.warning("A recipe with this name exists. Approving saves a new version.")
    signature = json.dumps([file_id, draft["source_system"], draft["columns"],
                            draft["value_maps"]], ensure_ascii=False)
    trial_and_approve(draft, source, signature, "recipe")


def show_findings(connector, comparison):
    st.success(f"This looks like **{connector['source_system']}**, "
               f"version {connector['meta']['version']}.")
    if not comparison["findings"]:
        st.caption("The file fits the recipe. No model is needed.")
        return
    st.write(f"Format differences, overall: **{comparison['risk']}**")
    st.dataframe([{"Risk": f["risk"], "What changed": f["detail"]}
                  for f in comparison["findings"]], hide_index=True, width="stretch")


def review_patch(connector, source, file_id):
    """Propose changes for a changed format, let a person decide, try, approve."""
    st.header("Patch the recipe")
    st.caption("Only what changed is looked at. A model is asked about new category words "
               "and new columns; renames and date formats are worked out by code.")
    key = f"{file_id}:{connector['source_system']}:{connector['meta']['version']}"
    if st.button("Propose patch"):
        with st.spinner("Working out the changes..."):
            st.session_state.patch = (key, patch.propose(connector, source))
    stored = st.session_state.get("patch")
    if not stored or stored[0] != key:
        return
    proposed = stored[1]
    allowed = values.allowed_values(keys.load_schema())

    st.subheader("Proposed changes")
    choices, constants = {}, {}
    for number, change in enumerate(proposed["changes"]):
        st.markdown(f"- {patch.describe(change)}")
        if change["type"] == "new_value":
            options = [HOLD, *allowed[change["field"]]]
            chosen = st.selectbox(
                f"Load {change['value']!r} as", options,
                index=options.index(change["target"] or HOLD), key=f"{key}:{number}")
            choices[(change["field"], change["value"])] = "" if chosen == HOLD else chosen
        if change["type"] == "remove_column":
            refilled = {f for c in proposed["changes"] if c["type"] == "add_column"
                        for f in c["targets"]}
            for field in change["fields"]:
                if field in allowed and field not in refilled:
                    chosen = st.selectbox(
                        f"Fixed value for every row of {field}",
                        [NO_CONSTANT, *allowed[field]], key=f"{key}:{number}:{field}")
                    if chosen != NO_CONSTANT:
                        constants[field] = chosen
                        st.warning("A fixed value does not recover the lost data. Every "
                                   "row gets it, and the report says so.")
    if any(c["type"] == "unreadable" for c in proposed["changes"]):
        st.error("Some values need a transformation that the library does not have.")
        return
    draft = patch.apply(connector, proposed, source, choices, constants)
    signature = json.dumps([key, [list(k) + [v] for k, v in choices.items()], constants],
                           ensure_ascii=False)
    trial_and_approve(draft, source, signature, "patch")


def load_with_recipe(connector, comparison, source, file_id):
    """What to do with a file that a saved recipe fits or resembles."""
    show_findings(connector, comparison)
    if comparison["risk"] != "compatible":
        review_patch(connector, source, file_id)
        return
    st.header("Run")
    signature = json.dumps([file_id, connector["source_system"], connector["meta"]["version"]])
    run_and_show(signature, "Run recipe (no model)",
                 lambda decisions: connect.run_recipe(connector, source, APP_OUTPUT, decisions))


# ---------- the list of recipes ----------

def column_rows(connector):
    return [{"Column": c["source_column"],
             "Loaded as": ", ".join(c["targets"]) or "not loaded",
             "How": "; ".join(" > ".join(step["name"] for step in chain)
                              for chain in c["targets"].values()) or c["unmapped"],
             "Confidence": c["confidence"]}
            for c in connector["columns"]]


def show_recipe(connector):
    meta = connector["meta"]
    st.caption(f"Approved by {meta['approved_by']} on {meta['approved_at']}, "
               f"made from {meta['source_file']}.")
    if meta.get("changes"):
        st.markdown("Changes in this version:\n" + "\n".join(f"- {c}" for c in meta["changes"]))
    st.dataframe(column_rows(connector), hide_index=True, width="stretch")
    st.dataframe([{"Field": field, "Source word": word, "Loaded as": value}
                  for field, words in connector["value_maps"].items()
                  for word, value in words.items()], hide_index=True, width="stretch")
    for field, words in connector.get("held_values", {}).items():
        st.write(f"Held back on purpose, {field}: {', '.join(words)}")
    for field, value in connector.get("constants", {}).items():
        st.write(f"Fixed value: {field} = {value}")
    st.write("Conventions: " + ", ".join(f"{k} = {v}" for k, v in connector["conventions"].items()))
    older = sorted((recipe.RECIPES / "history").glob(f"{connector['source_system']}_v*.json"))
    if older:
        st.write("Earlier versions: " + ", ".join(
            f"v{r['meta']['version']} (approved by {r['meta']['approved_by']})"
            for r in map(recipe.read, older)))


def show_recipes():
    saved = recipe.saved()
    if not saved:
        st.info("No recipes yet. Load a file, approve its mapping and save it as a recipe.")
    for connector in saved:
        with st.expander(f"{connector['source_system']}, version {connector['meta']['version']}"):
            show_recipe(connector)
