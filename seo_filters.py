"""
SEO Audit Toolkit - the "Filters and columns" panel above result tables

  panel(df, key, ...)   draws the panel and returns (row mask, columns to show)

Quick filters (URL text, status code, indexability, crawl depth, word count, title and meta length, folder)
and any number of extra conditions on any column all apply together. Filter sets can be saved as presets for
this session, and downloaded or uploaded as a small file to reuse them another day.
"""

import json
import re
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

OPERATORS = ["contains", "does not contain", "equals", "does not equal", "starts with", "ends with",
             "matches regex", "greater than", "less than", "is empty", "is not empty"]
URL_RULES = ["contains", "does not contain", "matches regex"]
PRESETS_KEY = "filter_presets"
FIELDS = ["url_rule", "url_text", "status", "indexable", "depth", "words", "title_len", "meta_len", "folders", "conds"]


def folder_of(url: str) -> str:
    try:
        parts = [p for p in urlsplit(url).path.split("/") if p]
    except ValueError:
        return "(other)"
    return f"/{parts[0]}/" if len(parts) > 1 else "/ (root pages)"


def _num(df, col):
    return pd.to_numeric(df[col], errors="coerce") if col in df.columns else None


def status_label(v) -> str:
    try:
        return "No response" if v is None or pd.isna(v) else str(int(v))
    except (TypeError, ValueError):
        return str(v)


def condition_mask(df: pd.DataFrame, col: str, op: str, value: str) -> pd.Series:
    """One condition on one column. Text comparisons ignore upper and lower case."""
    if col not in df.columns:
        return pd.Series(True, index=df.index)
    s = df[col]
    text = s.astype(object).where(s.notna(), "").astype(str)
    value = "" if value is None else str(value)
    low, v = text.str.lower(), value.lower()
    if op == "contains":
        return low.str.contains(v, regex=False)
    if op == "does not contain":
        return ~low.str.contains(v, regex=False)
    if op == "equals":
        return low == v
    if op == "does not equal":
        return low != v
    if op == "starts with":
        return low.str.startswith(v)
    if op == "ends with":
        return low.str.endswith(v)
    if op == "matches regex":
        try:
            return text.str.contains(value, case=False, regex=True)
        except re.error:
            st.warning(f"The regular expression for {col} is not valid, so that condition is ignored.")
            return pd.Series(True, index=df.index)
    if op in ("greater than", "less than"):
        num = pd.to_numeric(s, errors="coerce")
        try:
            target = float(value)
        except ValueError:
            st.warning(f"{col} {op} needs a number, so that condition is ignored.")
            return pd.Series(True, index=df.index)
        return (num > target if op == "greater than" else num < target).fillna(False)
    if op == "is empty":
        return text.str.strip() == ""
    if op == "is not empty":
        return text.str.strip() != ""
    return pd.Series(True, index=df.index)


def _range(col, df, key, label, help_text=None):
    """A range slider for a number column. Returns the key's value or None when the column is missing."""
    num = _num(df, col)
    if num is None or num.dropna().empty:
        return None
    hi = int(num.max())
    if hi <= 0:
        return None
    full = (0, hi)
    cur = st.session_state.get(key)
    if not isinstance(cur, (tuple, list)) or len(cur) != 2 or cur[1] > hi or cur[0] > hi:
        st.session_state[key] = full
    return st.slider(label, 0, hi, key=key, help=help_text)


def _apply_preset(key: str, name: str):
    preset = st.session_state.get(PRESETS_KEY, {}).get(name)
    if not preset:
        return
    for field in FIELDS:
        if field in preset:
            value = preset[field]
            if field in ("depth", "words", "title_len", "meta_len") and value is not None:
                value = tuple(value)
            if field == "conds":
                st.session_state[f"{key}_conds_data"] = pd.DataFrame(value or [], columns=["Column", "Condition", "Value"])
                st.session_state[f"{key}_conds_ver"] = st.session_state.get(f"{key}_conds_ver", 0) + 1
                continue
            st.session_state[f"{key}_{field}"] = value


def _clear(key: str):
    for field in FIELDS:
        st.session_state.pop(f"{key}_{field}", None)
    st.session_state[f"{key}_conds_data"] = pd.DataFrame(columns=["Column", "Condition", "Value"])
    st.session_state[f"{key}_conds_ver"] = st.session_state.get(f"{key}_conds_ver", 0) + 1


def panel(df: pd.DataFrame, key: str, default_cols: list = None, all_cols: list = None, columns: bool = True,
          cols_key: str = None):
    """Draws the panel. Returns (mask, columns). columns is default_cols when the column picker is off.
    cols_key  a separate key for the column picker (so each result tab keeps its own columns)"""
    state = st.session_state
    mask = pd.Series(True, index=df.index)
    all_cols = [c for c in (all_cols or list(df.columns)) if not str(c).startswith("_")]
    default_cols = default_cols or all_cols
    active = 0
    with st.expander("Filters and columns", icon=":material/filter_list:"):
        c1, c2, c3, c4 = st.columns([1.2, 2, 1.6, 1])
        rule = c1.selectbox("URL", URL_RULES, key=f"{key}_url_rule")
        text = c2.text_input("URL text", key=f"{key}_url_text", placeholder="/blog/   or   ^https://example.com/(en|in)/",
                             help="Regex example: /(blog|news)/ finds URLs in either folder.")
        if text.strip():
            active += 1
            if rule == "matches regex":
                mask &= condition_mask(df, "URL", "matches regex", text.strip())
            else:
                mask &= condition_mask(df, "URL", rule, text.strip())
        if "Status Code" in df.columns:
            codes = sorted({status_label(v) for v in df["Status Code"]}, key=lambda s: (s == "No response", s))
            picked = c3.multiselect("Status code", codes, key=f"{key}_status")
            if picked:
                active += 1
                mask &= df["Status Code"].map(status_label).isin(picked)
        if "Indexable" in df.columns:
            idx = c4.selectbox("Indexable", ["Any", "Yes", "No"], key=f"{key}_indexable")
            if idx != "Any":
                active += 1
                mask &= df["Indexable"] == idx

        r1, r2, r3, r4 = st.columns(4)
        for col_name, col_widget, label, field in (("Crawl Depth", r1, "Crawl depth (clicks)", "depth"),
                                                   ("Word Count", r2, "Word count", "words"),
                                                   ("Title Length", r3, "Title length (characters)", "title_len"),
                                                   ("Meta Length", r4, "Meta description length", "meta_len")):
            with col_widget:
                val = _range(col_name, df, f"{key}_{field}", label)
            if val is not None:
                hi = int(_num(df, col_name).max())
                if tuple(val) != (0, hi):
                    active += 1
                    num = _num(df, col_name)
                    mask &= num.between(val[0], val[1]).fillna(False)

        folders = df["URL"].map(folder_of)
        options = folders.value_counts().index.tolist()
        f1, f2 = st.columns([2, 3])
        picked_f = f1.multiselect("Folder", options, key=f"{key}_folders")
        if picked_f:
            active += 1
            mask &= folders.isin(picked_f)
        shown_cols = default_cols
        if columns:
            choice = f2.multiselect("Columns to show", all_cols, default=[c for c in default_cols if c in all_cols],
                                    key=cols_key or f"{key}_cols",
                                    help="Pick the columns for the table and its CSV download.")
            shown_cols = ["URL"] + [c for c in choice if c != "URL"] if choice else default_cols

        st.markdown("**More conditions** (all must match)")
        data = state.get(f"{key}_conds_data")
        if data is None:
            data = pd.DataFrame(columns=["Column", "Condition", "Value"])
        edited = st.data_editor(
            data, num_rows="dynamic", width="stretch", hide_index=True,
            key=f"{key}_conds_{state.get(f'{key}_conds_ver', 0)}",
            column_config={
                "Column": st.column_config.SelectboxColumn("Column", options=all_cols, required=True, width="medium"),
                "Condition": st.column_config.SelectboxColumn("Condition", options=OPERATORS, required=True,
                                                              default="contains"),
                "Value": st.column_config.TextColumn("Value", width="medium"),
            })
        conds = []
        for r in edited.to_dict("records"):
            col, op = r.get("Column"), r.get("Condition")
            if not col or not op or (pd.isna(col) if not isinstance(col, str) else False):
                continue
            value = "" if r.get("Value") is None or (isinstance(r.get("Value"), float) and pd.isna(r.get("Value"))) else r["Value"]
            if op not in ("is empty", "is not empty") and str(value).strip() == "":
                continue
            conds.append({"Column": col, "Condition": op, "Value": str(value)})
            mask &= condition_mask(df, col, op, str(value))
        active += len(conds)
        state[f"{key}_conds_now"] = conds

        # presets
        presets = state.setdefault(PRESETS_KEY, {})
        p1, p2, p3, p4 = st.columns([2, 1, 2, 1], vertical_alignment="bottom")
        name = p1.text_input("Save these filters as", key=f"{key}_preset_name", placeholder="e.g. Blog pages, thin content")
        if p2.button("Save preset", key=f"{key}_preset_save", width="stretch") and name.strip():
            presets[name.strip()] = {
                "url_rule": rule, "url_text": text, "status": state.get(f"{key}_status", []),
                "indexable": state.get(f"{key}_indexable", "Any"), "folders": picked_f,
                **{f: list(state[f"{key}_{f}"]) for f in ("depth", "words", "title_len", "meta_len") if f"{key}_{f}" in state},
                "conds": conds,
            }
            st.toast(f"Saved the preset {name.strip()}", icon="✅")
        if presets:
            chosen = p3.selectbox("Saved presets", list(presets), key=f"{key}_preset_pick")
            p4.button("Apply", key=f"{key}_preset_apply", width="stretch", on_click=_apply_preset, args=(key, chosen))
        b1, b2, b3 = st.columns([1, 1, 2], vertical_alignment="bottom")
        b1.button("Clear all filters", key=f"{key}_clear", on_click=_clear, args=(key,), width="stretch")
        if presets:
            b2.download_button("⬇ Presets file", json.dumps(presets, indent=2).encode("utf-8"), "filter-presets.json",
                               "application/json", key=f"{key}_preset_dl", width="stretch", on_click="ignore")
        up = b3.file_uploader("Load a presets file", type=["json"], key=f"{key}_preset_up", label_visibility="collapsed")
        up_id = (getattr(up, "file_id", None) or up.name) if up is not None else None
        if up is not None and state.get(f"{key}_preset_loaded") != up_id:
            try:
                loaded = json.loads(up.getvalue().decode("utf-8"))
                if isinstance(loaded, dict):
                    presets.update({str(k): v for k, v in loaded.items() if isinstance(v, dict)})
                    st.toast(f"Loaded {len(loaded)} preset(s)", icon="✅")
            except (ValueError, UnicodeDecodeError):
                st.warning("That file is not a presets file from this tool.")
            state[f"{key}_preset_loaded"] = up_id
        st.caption("Presets last for this session. Download the presets file to use them again another day.")
    if active:
        st.caption(f"{active} filter{'s' if active != 1 else ''} on: {int(mask.sum()):,} of {len(df):,} rows match.")
    return mask, shown_cols
