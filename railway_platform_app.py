"""Single-file Streamlit app for Railway Station Platform Assignment & Delay Repair.

Uses the Welsh-Powell Graph Coloring algorithm (W11 slides 9-14).
Run directly in VS Code (▶ Run Python File) or via:
    python railway_platform_app.py
"""

from __future__ import annotations

import csv
import io
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable

import pandas as pd
import plotly.express as px
import streamlit as st
from streamlit import runtime
from streamlit.web import cli as stcli

TEMPLATE_COLUMNS = [
    "Time",
    "Train",
    "Train_Id",
    "Type",
    "Route",
    "Duration",
    "Platform",
]

REQUIRED_SCHEDULE_COLUMNS = [
    "Time",
    "Train",
    "Train_Id",
    "Type",
    "Route",
    "Duration",
]

COLUMN_ALIASES = {
    "arrival time": "Time",
    "arrival_time": "Time",
    "time": "Time",
    "train": "Train",
    "train id": "Train_Id",
    "train_id": "Train_Id",
    "type": "Type",
    "route": "Route",
    "duration": "Duration",
    "platform": "Platform",
}

TEMPLATE_CSV_BYTES = (",".join(TEMPLATE_COLUMNS) + "\n").encode("utf-8")


@dataclass(frozen=True)
class DelaySpec:
    """Represents a delay applied to a specific train visit."""

    row_index: int
    delay_minutes: int


@dataclass
class ScheduleResult:
    """Result returned by the scheduling / delay-repair pipeline."""

    ok: bool
    error_message: str | None = None
    blank_platform_rows: list[int] | None = None
    optimal_platforms: int = 0
    platforms_used: int = 0
    schedule_df: pd.DataFrame | None = None
    visible_df: pd.DataFrame | None = None
    changes: list[str] | None = None
    warnings: list[str] | None = None


def parse_time_to_minutes(value: object) -> int | None:
    """Convert 'HH:MM' (or 'H:MM') string to minutes since 00:00."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) != 2:
        return None
    try:
        hours = int(parts[0])
        minutes = int(parts[1])
    except ValueError:
        return None
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        return None
    return hours * 60 + minutes


def format_minutes_to_time(total_minutes: int) -> str:
    """Format minutes since 00:00 as 'HH:MM' (wrapping past 24h if delayed)."""
    total_minutes = int(total_minutes) % (24 * 60)
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


def platform_label(index: int) -> str:
    """Convert 0-based platform index to label A, B, ..., Z, P27, ..."""
    if index < 26:
        return chr(ord("A") + index)
    return f"P{index + 1}"


def load_schedule_csv(file_bytes_or_text: bytes | str) -> pd.DataFrame:
    """Load a CSV (comma or semicolon separated) and normalize to TEMPLATE_COLUMNS."""
    if isinstance(file_bytes_or_text, bytes):
        text = file_bytes_or_text.decode("utf-8-sig")
    else:
        text = file_bytes_or_text

    sample = text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delimiter = dialect.delimiter
    except csv.Error:
        if sample.count(";") > sample.count(","):
            delimiter = ";"

    df = pd.read_csv(io.StringIO(text), sep=delimiter, dtype=str, keep_default_na=False)
    df.columns = [str(col).strip() for col in df.columns]

    rename_map: dict[str, str] = {}
    for col in df.columns:
        normalized = COLUMN_ALIASES.get(col.lower())
        if normalized:
            rename_map[col] = normalized
    df = df.rename(columns=rename_map)

    for col in TEMPLATE_COLUMNS:
        if col not in df.columns:
            df[col] = ""

    df = df[TEMPLATE_COLUMNS].copy()
    for col in TEMPLATE_COLUMNS:
        df[col] = df[col].astype(str).str.strip()

    non_empty_mask = df.apply(lambda r: any(val != "" for val in r), axis=1)
    return df[non_empty_mask].reset_index(drop=True)


def validate_schedule_columns(df: pd.DataFrame) -> tuple[bool, list[str]]:
    """Verify all required schedule columns are filled and valid for every train row."""
    if df.empty:
        return False, ["The CSV contains no train rows."]

    errors: list[str] = []
    for idx, row in df.iterrows():
        row_num = idx + 1
        for col in REQUIRED_SCHEDULE_COLUMNS:
            val = str(row.get(col, "")).strip()
            if not val:
                errors.append(f"Row {row_num}: '{col}' is blank.")

        time_val = str(row.get("Time", "")).strip()
        if time_val and parse_time_to_minutes(time_val) is None:
            errors.append(f"Row {row_num}: Invalid Time '{time_val}' (expected HH:MM).")

        dur_val = str(row.get("Duration", "")).strip()
        if dur_val:
            try:
                dur_int = int(float(dur_val))
                if dur_int <= 0:
                    errors.append(f"Row {row_num}: Duration must be > 0 (got {dur_val}).")
            except ValueError:
                errors.append(f"Row {row_num}: Invalid Duration '{dur_val}'.")

    return len(errors) == 0, errors


def find_blank_platform_rows(df: pd.DataFrame) -> list[int]:
    """Return 1-based row numbers where Platform is blank."""
    return [
        idx + 1
        for idx, row in df.iterrows()
        if not str(row.get("Platform", "")).strip()
    ]


def _intervals_overlap(s1: int, e1: int, s2: int, e2: int) -> bool:
    """Return True if half-open intervals [s1, e1) and [s2, e2) overlap."""
    return s1 < e2 and s2 < e1


def build_conflict_graph(
    items: list[dict],
    buffer_minutes: int,
) -> dict[int, set[int]]:
    """
    Build an undirected conflict graph where vertices are train visits (row_idx)
    and an edge connects two trains whose station intervals [start, end + buffer) overlap.
    """
    adj: dict[int, set[int]] = {it["row_idx"]: set() for it in items}
    n = len(items)
    for i in range(n):
        u = items[i]
        u_start = u["start_min"]
        u_end = u["end_min"] + buffer_minutes
        for j in range(i + 1, n):
            v = items[j]
            v_start = v["start_min"]
            v_end = v["end_min"] + buffer_minutes
            if _intervals_overlap(u_start, u_end, v_start, v_end):
                adj[u["row_idx"]].add(v["row_idx"])
                adj[v["row_idx"]].add(u["row_idx"])
    return adj


def welsh_powell_coloring(
    items: list[dict],
    adj: dict[int, set[int]],
    locked_colors: dict[int, str] | None = None,
    allowed_platforms: list[str] | None = None,
) -> tuple[dict[int, str], int]:
    """
    Color the conflict graph using the Welsh-Powell algorithm (W11 slides 9-14):
      1. Find the degree of each vertex.
      2. Sort vertices in descending order of degree.
      3. Color the first uncolored vertex with color c, then move down the list
         and color all uncolored vertices not adjacent to any vertex of color c.
      4. Repeat with the next color until all vertices are colored.
    """
    locked = locked_colors or {}
    item_by_id = {it["row_idx"]: it for it in items}

    uncolored = [it["row_idx"] for it in items if it["row_idx"] not in locked]
    uncolored.sort(
        key=lambda vid: (-len(adj[vid]), item_by_id[vid]["start_min"], vid)
    )

    color_of: dict[int, str] = dict(locked)
    color_idx = 0

    while uncolored:
        if allowed_platforms and color_idx < len(allowed_platforms):
            color_name = allowed_platforms[color_idx]
        else:
            color_name = platform_label(color_idx)
            while allowed_platforms and color_name in allowed_platforms:
                color_idx += 1
                color_name = platform_label(color_idx)

        colored_with_c = {vid for vid, col in color_of.items() if col == color_name}

        remaining: list[int] = []
        for vid in uncolored:
            if any(nb in colored_with_c for nb in adj[vid]):
                remaining.append(vid)
            else:
                color_of[vid] = color_name
                colored_with_c.add(vid)

        uncolored = remaining
        color_idx += 1

    used_platforms = len(set(color_of.values()))
    return color_of, used_platforms


def rebalance_platform_colors(
    color_of: dict[int, str],
    adj: dict[int, set[int]],
    allowed_platforms: list[str],
    locked_ids: set[int],
) -> dict[int, str]:
    """
    Distribute unlocked trains as equally as possible across all allowed_platforms
    while preserving a valid graph coloring (no adjacent vertices share a platform).
    """
    balanced = dict(color_of)
    counts: dict[str, int] = {p: 0 for p in allowed_platforms}
    for col in balanced.values():
        if col in counts:
            counts[col] += 1

    unlocked_ids = [vid for vid in balanced if vid not in locked_ids]

    changed = True
    while changed:
        changed = False
        # Sort unlocked vertices so we try moving from the busiest platforms first
        unlocked_ids.sort(key=lambda vid: -counts.get(balanced[vid], 0))
        for vid in unlocked_ids:
            curr_p = balanced[vid]
            curr_count = counts.get(curr_p, 0)
            neighbor_colors = {balanced[nb] for nb in adj.get(vid, ())}

            valid_targets = [
                p for p in allowed_platforms
                if p != curr_p and p not in neighbor_colors
            ]
            if not valid_targets:
                continue

            best_p = min(valid_targets, key=lambda p: (counts[p], allowed_platforms.index(p)))
            if curr_count - counts[best_p] >= 2:
                balanced[vid] = best_p
                counts[curr_p] -= 1
                counts[best_p] += 1
                changed = True

    return balanced


def _repair_existing_platforms(
    items: list[dict],
    locked_items: list[dict],
    buffer_minutes: int,
) -> tuple[dict[int, str], list[str], list[str]]:
    """Keep existing platforms for locked trains and repair only conflicting upcoming ones."""
    existing_names = sorted(
        {
            str(it["orig_platform"]).strip()
            for it in (locked_items + items)
            if str(it["orig_platform"]).strip()
        }
    )
    if not existing_names:
        existing_names = ["A"]

    occupancy: dict[str, list[tuple[int, int]]] = {p: [] for p in existing_names}
    for it in locked_items:
        p = str(it["orig_platform"]).strip()
        occupancy.setdefault(p, []).append((it["start_min"], it["end_min"] + buffer_minutes))

    assignments: dict[int, str] = {}
    changes: list[str] = []
    warnings: list[str] = []

    sorted_items = sorted(items, key=lambda x: (x["start_min"], x["end_min"], x["row_idx"]))

    for it in sorted_items:
        start = it["start_min"]
        end_with_buf = it["end_min"] + buffer_minutes
        preferred = str(it["orig_platform"]).strip()

        preferred_conflict = any(
            _intervals_overlap(start, end_with_buf, s, e)
            for s, e in occupancy.get(preferred, [])
        )

        if not preferred_conflict and preferred:
            assignments[it["row_idx"]] = preferred
            occupancy.setdefault(preferred, []).append((start, end_with_buf))
            continue

        candidates: list[tuple[int, int, str]] = []
        for p_name in existing_names:
            intervals = occupancy.get(p_name, [])
            if not any(_intervals_overlap(start, end_with_buf, s, e) for s, e in intervals):
                prev_ends = [e for _, e in intervals if e <= start]
                last_end = max(prev_ends) if prev_ends else -1
                candidates.append((len(intervals), last_end, p_name))

        if candidates:
            candidates.sort(key=lambda x: (x[0], x[1], x[2]))
            chosen = candidates[0][2]
        else:
            idx = len(existing_names)
            chosen = platform_label(idx)
            while chosen in existing_names:
                idx += 1
                chosen = platform_label(idx)
            existing_names.append(chosen)
            occupancy[chosen] = []
            warnings.append(
                f"Existing platforms were all busy at {format_minutes_to_time(start)}; "
                f"added overflow Platform {chosen}."
            )

        assignments[it["row_idx"]] = chosen
        occupancy[chosen].append((start, end_with_buf))
        if chosen != preferred:
            changes.append(
                f"Change: {it['train']} ({it['train_id']}) moves from Platform {preferred} to Platform {chosen}"
            )

    return assignments, changes, warnings


def run_scheduling_pipeline(
    df: pd.DataFrame,
    use_existing_platforms: bool,
    num_platforms: int | None,
    current_time_str: str,
    delays: Iterable[DelaySpec] = (),
    buffer_minutes: int = 5,
) -> ScheduleResult:
    """Execute validation, delay-repair, Welsh-Powell coloring, and current-time filtering."""
    valid_cols, col_errors = validate_schedule_columns(df)
    if not valid_cols:
        return ScheduleResult(
            ok=False,
            error_message="CSV validation failed:\n- " + "\n- ".join(col_errors[:10]),
        )

    current_min = parse_time_to_minutes(current_time_str)
    if current_min is None:
        return ScheduleResult(
            ok=False,
            error_message=f"Invalid Current Time '{current_time_str}'. Expected HH:MM.",
        )

    if use_existing_platforms:
        blank_rows = find_blank_platform_rows(df)
        if blank_rows:
            return ScheduleResult(
                ok=False,
                error_message="Blank platform detected",
                blank_platform_rows=blank_rows,
            )

    delay_map: dict[int, int] = {}
    for d in delays:
        if d.delay_minutes > 0:
            delay_map[d.row_index] = delay_map.get(d.row_index, 0) + int(d.delay_minutes)

    records: list[dict] = []
    for idx, row in df.iterrows():
        orig_start = parse_time_to_minutes(row["Time"])
        assert orig_start is not None
        duration = int(float(row["Duration"]))
        delay_min = delay_map.get(idx, 0)
        eff_start = orig_start + delay_min
        eff_end = eff_start + duration

        if eff_end <= current_min:
            status = "Departed"
        elif eff_start <= current_min < eff_end:
            status = "At Station"
        else:
            status = "Upcoming"

        records.append(
            {
                "row_idx": idx,
                "orig_time": row["Time"],
                "orig_start_min": orig_start,
                "delay_min": delay_min,
                "start_min": eff_start,
                "end_min": eff_end,
                "effective_time": format_minutes_to_time(eff_start),
                "train": row["Train"],
                "train_id": row["Train_Id"],
                "type": row["Type"],
                "route": row["Route"],
                "duration": duration,
                "orig_platform": row["Platform"],
                "status": status,
            }
        )

    active_and_upcoming = [r for r in records if r["status"] != "Departed"]
    target_for_opt = active_and_upcoming if active_and_upcoming else records
    opt_adj = build_conflict_graph(target_for_opt, buffer_minutes=buffer_minutes)
    _, optimal_needed = welsh_powell_coloring(target_for_opt, opt_adj)
    optimal_needed = max(optimal_needed, 1)

    changes: list[str] = []
    warnings: list[str] = []

    if use_existing_platforms:
        locked = [r for r in records if r["status"] in ("Departed", "At Station")]
        unlocked = [r for r in records if r["status"] == "Upcoming"]
        assignments, changes, warnings = _repair_existing_platforms(
            unlocked, locked, buffer_minutes=buffer_minutes
        )
        for r in records:
            r["platform"] = assignments.get(r["row_idx"], r["orig_platform"])
    else:
        if num_platforms is None or num_platforms < 1:
            return ScheduleResult(
                ok=False,
                error_message="Please input a valid number of platforms (>= 1).",
            )

        platform_names = [platform_label(i) for i in range(num_platforms)]
        locked_colors: dict[int, str] = {}
        for r in records:
            p = str(r["orig_platform"]).strip()
            if r["status"] in ("Departed", "At Station") and p in platform_names:
                locked_colors[r["row_idx"]] = p

        full_adj = build_conflict_graph(records, buffer_minutes=buffer_minutes)
        color_of, colors_used = welsh_powell_coloring(
            records,
            full_adj,
            locked_colors=locked_colors,
            allowed_platforms=platform_names,
        )

        used_set = set(color_of.values())
        if colors_used > num_platforms or not used_set.issubset(set(platform_names)):
            return ScheduleResult(
                ok=False,
                error_message=(
                    f"Not Possible — {num_platforms} platform(s) is below the optimal "
                    f"requirement of {optimal_needed} platform(s)."
                ),
                optimal_platforms=optimal_needed,
            )

        color_of = rebalance_platform_colors(
            color_of=color_of,
            adj=full_adj,
            allowed_platforms=platform_names,
            locked_ids=set(locked_colors.keys()),
        )

        for r in records:
            r["platform"] = color_of[r["row_idx"]]
            if r["orig_platform"] and r["orig_platform"] != r["platform"] and r["status"] == "Upcoming":
                changes.append(
                    f"Change: {r['train']} ({r['train_id']}) moves from Platform {r['orig_platform']} to Platform {r['platform']}"
                )

    out_df = pd.DataFrame(
        [
            {
                "Time": r["effective_time"],
                "Train": r["train"],
                "Train_Id": r["train_id"],
                "Type": r["type"],
                "Route": r["route"],
                "Duration": r["duration"],
                "Platform": r["platform"],
                "Original_Time": r["orig_time"],
                "Delay_Min": r["delay_min"],
                "Status": r["status"],
                "Start_Min": r["start_min"],
                "End_Min": r["end_min"],
            }
            for r in records
        ]
    )

    visible_df = out_df[out_df["Status"].isin(["At Station", "Upcoming"])].reset_index(drop=True)
    platforms_used = out_df["Platform"].nunique() if not out_df.empty else 0

    return ScheduleResult(
        ok=True,
        optimal_platforms=optimal_needed,
        platforms_used=platforms_used,
        schedule_df=out_df,
        visible_df=visible_df,
        changes=changes,
        warnings=warnings,
    )


def to_template_csv_bytes(schedule_df: pd.DataFrame) -> bytes:
    """Export the resulting schedule in template.csv column format."""
    return schedule_df[TEMPLATE_COLUMNS].copy().to_csv(index=False).encode("utf-8")


def _init_state() -> None:
    if "schedule_df" not in st.session_state:
        st.session_state.schedule_df = pd.DataFrame(columns=TEMPLATE_COLUMNS)
        st.session_state.data_source_label = "None (upload a CSV or add trains below)"
    if "delays" not in st.session_state:
        st.session_state.delays = []
    if "last_upload_sig" not in st.session_state:
        st.session_state.last_upload_sig = None
    if "last_result" not in st.session_state:
        st.session_state.last_result = None


def _build_timeline_figure(visible_df: pd.DataFrame, current_time_str: str):
    """Build a Plotly Gantt/timeline chart showing present & upcoming trains."""
    base_day = date(2026, 1, 1)
    rows = []
    for _, r in visible_df.iterrows():
        start_dt = datetime.combine(base_day, time(0, 0)) + timedelta(
            minutes=int(r["Start_Min"])
        )
        end_dt = datetime.combine(base_day, time(0, 0)) + timedelta(
            minutes=int(r["End_Min"])
        )
        delay_tag = f" (+{int(r['Delay_Min'])}m)" if int(r["Delay_Min"]) > 0 else ""
        rows.append(
            {
                "Platform": f"Platform {r['Platform']}",
                "Start": start_dt,
                "Finish": end_dt,
                "Train": f"{r['Train']} ({r['Train_Id']}){delay_tag}",
                "Train_Id": r["Train_Id"],
                "Type": r["Type"],
                "Route": r["Route"],
                "Status": r["Status"],
                "Time": r["Time"],
                "Duration": f"{r['Duration']} min",
            }
        )

    plot_df = pd.DataFrame(rows)
    platform_order = sorted(plot_df["Platform"].unique())

    fig = px.timeline(
        plot_df,
        x_start="Start",
        x_end="Finish",
        y="Platform",
        color="Type",
        text="Train",
        hover_data={
            "Train": True,
            "Time": True,
            "Duration": True,
            "Route": True,
            "Status": True,
            "Start": False,
            "Finish": False,
            "Platform": False,
        },
        category_orders={"Platform": platform_order},
        title="Present & Upcoming Train Platform Schedule",
    )
    fig.update_yaxes(autorange="reversed")
    fig.update_traces(textposition="inside", insidetextanchor="middle")
    fig.update_xaxes(tickformat="%H:%M")

    hh, mm = map(int, current_time_str.split(":"))
    now_dt = datetime.combine(base_day, time(hh, mm))
    fig.add_vline(
        x=now_dt.timestamp() * 1000,
        line_width=2,
        line_dash="dash",
        line_color="#ef4444",
        annotation_text=f"Current Time ({current_time_str})",
        annotation_position="top right",
    )
    fig.update_layout(height=max(360, 65 * len(platform_order) + 120), margin=dict(t=60, b=40))
    return fig


def main() -> None:
    st.set_page_config(
        page_title="Railway Platform Assignment & Delay Repair",
        page_icon="🚆",
        layout="wide",
    )
    _init_state()

    st.title("🚆 Railway Station Platform Assignment & Delay Repair")
    st.caption("Group 4 — Welsh–Powell Graph Coloring & Delay Repair")

    left_col, right_col = st.columns([1.05, 1.55], gap="large")

    with left_col:
        st.subheader("1. CSV Input")
        st.download_button(
            "⬇ Download template.csv",
            data=TEMPLATE_CSV_BYTES,
            file_name="template.csv",
            mime="text/csv",
            use_container_width=True,
        )

        uploaded_file = st.file_uploader(
            "Upload station schedule (.csv)",
            type=["csv"],
            help="Follows template.xlsx format (also supports semicolon-delimited CSVs).",
        )
        if uploaded_file is not None:
            sig = (uploaded_file.name, uploaded_file.size)
            if sig != st.session_state.last_upload_sig:
                st.session_state.schedule_df = load_schedule_csv(uploaded_file.getvalue())
                st.session_state.data_source_label = uploaded_file.name
                st.session_state.delays = []
                st.session_state.last_upload_sig = sig
                st.session_state.last_result = None

        st.info(
            f"Active dataset: **{st.session_state.data_source_label}** "
            f"({len(st.session_state.schedule_df)} train rows)"
        )

        st.divider()
        st.subheader("2. Platform & Time Settings")

        use_existing_platforms = st.checkbox(
            "Use existing Platform column from CSV",
            value=False,
            help=(
                "Ticked: checks for blank platforms and runs using the CSV's existing Platform column. "
                "Unticked: automatically assigns platforms using your inputted platform count."
            ),
        )

        num_platforms = None
        if not use_existing_platforms:
            num_platforms = int(
                st.number_input(
                    "Number of platforms available",
                    min_value=1,
                    max_value=50,
                    value=4,
                    step=1,
                )
            )

        c_time_col, c_buf_col = st.columns(2)
        with c_time_col:
            current_time_val = st.time_input(
                "Current Time",
                value=time(8, 0),
                step=timedelta(minutes=5),
            )
            current_time_str = current_time_val.strftime("%H:%M")
        with c_buf_col:
            buffer_minutes = int(
                st.number_input(
                    "Turnaround Buffer (min)",
                    min_value=0,
                    max_value=60,
                    value=5,
                    step=1,
                    help="Safety gap between consecutive trains on the same platform to prevent crowding.",
                )
            )

        st.divider()
        st.subheader("3. Delay Input (Optional)")
        df_curr: pd.DataFrame = st.session_state.schedule_df
        if not df_curr.empty:
            train_options = {
                idx: f"{row['Time']} | {row['Train']} ({row['Train_Id']}) — {row['Route']}"
                for idx, row in df_curr.iterrows()
            }
            d_col1, d_col2, d_col3 = st.columns([2.2, 1.0, 0.8])
            with d_col1:
                selected_row = st.selectbox(
                    "Train",
                    options=list(train_options.keys()),
                    format_func=lambda k: train_options[k],
                    key="delay_train_select",
                )
            with d_col2:
                delay_mins = int(
                    st.number_input(
                        "Duration (min)",
                        min_value=1,
                        max_value=720,
                        value=15,
                        step=5,
                        key="delay_duration_input",
                    )
                )
            with d_col3:
                st.write("")
                st.write("")
                if st.button("➕ Add", use_container_width=True):
                    st.session_state.delays.append(
                        {"row_index": int(selected_row), "delay_minutes": delay_mins}
                    )

            if st.session_state.delays:
                st.caption("Queued delays:")
                for i, d in enumerate(list(st.session_state.delays)):
                    row_idx = d["row_index"]
                    label = train_options.get(row_idx, f"Row {row_idx + 1}")
                    q1, q2 = st.columns([4, 1])
                    q1.write(f"• **{label}** → `+{d['delay_minutes']} min`")
                    if q2.button("✖", key=f"rm_delay_{i}"):
                        st.session_state.delays.pop(i)
                        st.rerun()

        st.divider()
        with st.expander("➕ Add New Train to Schedule"):
            with st.form("add_train_form", clear_on_submit=True):
                f1, f2 = st.columns(2)
                new_time = f1.text_input("Time (HH:MM)", placeholder="08:30")
                new_duration = f2.number_input("Duration (min)", min_value=1, max_value=240, value=10)
                f3, f4 = st.columns(2)
                new_train = f3.text_input("Train Name", placeholder="Sancaka")
                new_train_id = f4.text_input("Train_Id", placeholder="102")
                f5, f6 = st.columns(2)
                new_type = f5.selectbox("Type", ["Antarkota", "Commuter Line", "Lokal", "Other"])
                new_platform = f6.text_input("Platform (optional)", placeholder="A")
                new_route = st.text_input("Route", placeholder="SBI-Yogyakarta")

                submitted = st.form_submit_button("Add Train", use_container_width=True)
                if submitted:
                    new_row = pd.DataFrame(
                        [
                            {
                                "Time": new_time.strip(),
                                "Train": new_train.strip(),
                                "Train_Id": new_train_id.strip(),
                                "Type": new_type.strip(),
                                "Route": new_route.strip(),
                                "Duration": str(int(new_duration)),
                                "Platform": new_platform.strip(),
                            }
                        ]
                    )
                    st.session_state.schedule_df = pd.concat(
                        [st.session_state.schedule_df, new_row], ignore_index=True
                    )
                    st.success(f"Added {new_train.strip()} ({new_train_id.strip()}) at {new_time.strip()}.")
                    st.rerun()

        create_clicked = st.button("CREATE SCHEDULE", type="primary", use_container_width=True)
        if create_clicked:
            delay_specs = [
                DelaySpec(row_index=d["row_index"], delay_minutes=d["delay_minutes"])
                for d in st.session_state.delays
            ]
            st.session_state.last_result = run_scheduling_pipeline(
                df=st.session_state.schedule_df,
                use_existing_platforms=use_existing_platforms,
                num_platforms=num_platforms,
                current_time_str=current_time_str,
                delays=delay_specs,
                buffer_minutes=buffer_minutes,
            )

    with right_col:
        st.subheader("Output")
        result = st.session_state.last_result

        if result is None:
            st.info(
                "Configure your inputs on the left and click **CREATE SCHEDULE** "
                "to generate the platform graph and updated CSV."
            )
            with st.expander("Preview Loaded Schedule Data"):
                st.dataframe(st.session_state.schedule_df, use_container_width=True, height=350)
            return

        if not result.ok:
            st.error(result.error_message)
            if result.blank_platform_rows:
                st.warning(
                    f"Blank platforms found on row(s): {result.blank_platform_rows[:15]}"
                    + (" ..." if len(result.blank_platform_rows) > 15 else "")
                    + "\n\n**Options:**\n"
                    "1. Fix the CSV file by filling all `Platform` cells and re-upload, **or**\n"
                    "2. Untick **Use existing Platform column from CSV** and enter the number of platforms manually."
                )
            if result.optimal_platforms > 0:
                st.info(f"Optimal number of platforms needed: **{result.optimal_platforms}**")
            return

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Optimal Platforms", result.optimal_platforms)
        m2.metric("Platforms Used", result.platforms_used)
        m3.metric("Present & Upcoming", len(result.visible_df))
        departed_count = len(result.schedule_df) - len(result.visible_df)
        m4.metric("Already Departed", departed_count)

        if not use_existing_platforms:
            st.success(
                f"Optimal number of platforms for this schedule: **{result.optimal_platforms}** "
                f"(Assigned equally across **{result.platforms_used}** platform(s) via "
                f"**Welsh–Powell Graph Coloring** + anti-crowding rebalance, {buffer_minutes} min buffer)."
            )

        if result.warnings:
            for w in result.warnings:
                st.warning(w)

        if result.changes:
            with st.expander(f"Platform Changes ({len(result.changes)})", expanded=True):
                for ch in result.changes:
                    st.write(f"- {ch}")

        if result.visible_df.empty:
            st.warning(f"No trains are at the station or upcoming after {current_time_str}.")
        else:
            fig = _build_timeline_figure(result.visible_df, current_time_str)
            st.plotly_chart(fig, use_container_width=True)

        if not result.visible_df.empty:
            st.markdown("#### Platform Crowding & Balance")
            counts = (
                result.visible_df.groupby("Platform")
                .agg(
                    Trains=("Train_Id", "count"),
                    Total_Occupied_Min=("Duration", "sum"),
                )
                .reset_index()
                .sort_values("Platform")
            )
            st.dataframe(counts, use_container_width=True, hide_index=True)

        csv_bytes = to_template_csv_bytes(result.schedule_df)
        st.download_button(
            "⬇ download.csv (Updated Schedule)",
            data=csv_bytes,
            file_name="download.csv",
            mime="text/csv",
            type="primary",
            use_container_width=True,
        )

        with st.expander("Full Updated Schedule Table"):
            st.dataframe(result.schedule_df, use_container_width=True, height=320)


if __name__ == "__main__":
    if runtime.exists():
        main()
    else:
        sys.argv = ["streamlit", "run", __file__, *sys.argv[1:]]
        sys.exit(stcli.main())
