# GROUP 4 - Railway Station Platform Assignment and Delay Repair

|Name|NRP|
|---|---|
|Naura Rizky Ameira|5025251001|
|Farras Al Ghifari|5025251006|
|Nisrina Zahralilla|5025251013|
|Safiya Nadira Az-zahra|5025251268|

## OVERVIEW

Train stations have a limited number of platforms, and no two trains can use the same platform at the same time. This project uses graph coloring to assign train visits to platforms without overlap, and to repair the assignment with minimal changes when a train is late.

The tool works with any station's timetable and platform count (including real-time mid-day `Current Time` filtering and adding new trains), and we test it on real timetables from **Surabaya Pasar Turi** and **Waru**.

## PROBLEMS

- **The problem**: Timetables indicate when trains arrive and depart, but not which platform each train uses. This matters because trains that are at the station at the same time need different platforms.
- **For whom**: Station staff who assign platforms and re-plan when a train is late. Passengers also benefit indirectly.
- **Why it matters**: Platforms are limited, so one late train can turn a plan that worked on paper into a clash. Staff must re-check every overlapping train, and may have to move trains to other platforms, or find that none is free.

## CONCEPTS

- **Graph Coloring**: Assigns a platform (color) to each train visit so no two overlapping trains share a platform.
  - **Vertices**: Train visits at the station.
  - **Time Windows and Edges**: Each vertex has a platform window `[Arrival, Arrival + Duration + Turnaround Buffer)`. Edges connect two visits whose time windows overlap.
  - **Undirected and Unweighted**: Time overlap is mutual (no direction) and binary (conflict vs. no conflict).
- **Gantt <-> Graph Translation**: Each horizontal bar is a vertex, each platform row is a color, and the Gantt chart shows only the **present and upcoming** conflict-free schedule relative to `Current Time`.
- **Welsh–Powell Algorithm**:
  1. Compute the degree (number of overlapping trains) for each vertex.
  2. Sort vertices in descending order of degree.
  3. Color the highest-degree uncolored vertex and all non-adjacent vertices with Platform `A`, then repeat for `B`, `C`, ... until all vertices are colored.
- **Equal-Load Platform Rebalancing (Anti-Crowding)**: When the user provides $N$ platforms (e.g., 6 platforms), unlocked trains are rebalanced across all $N$ conflict-free platforms so traffic is distributed equally rather than overloading Platform `A`.
- **Minimal-Perturbation Delay Repair**: When using existing CSV platforms (`Platform` column ticked), trains that have already departed or are currently at the station are locked, and only conflicting upcoming trains are moved to the least-crowded conflict-free platform.

## PRACTICAL BENEFITS

- **Prevents Platform Clashes**: Turns messy timetable overlaps into a clear conflict graph, ensuring no two simultaneous trains are sent to the same platform (with a configurable turnaround buffer).
- **Tests Capacity Limits**: Shows the optimal number of platforms needed and warns `"Not Possible"` if the inputted platform count is too low.
- **Prevents Overcrowding**: Distributes trains evenly across all available platforms.
- **Supports Real-Time Delay Recovery**: Uses `Current Time` so already-departed and in-station trains stay untouched while only conflicting upcoming trains are reassigned.

## DATA PROCESSING

- **Type Filtering**: Filtered raw schedules to include only `Antarkota` (Intercity) and `Commuter Line` services.
- **Physical Train Merging**: Merged consecutive entries sharing the same physical trainset and turnaround (where `Train_Id` and `Route` change, e.g., `474A/475A`) to prevent assigning one physical train to two different platforms.
- **Platform Duration Calculation**: Computed platform occupancy duration (`Departure - Arrival`); imputed missing time intervals using default durations (`10` mins for Antarkota, `8` mins for Commuter Line, `1` min for pass-through/*Langsung*).
- **Template Format**: Standardized on `Time,Train,Train_Id,Type,Route,Duration,Platform` (matching `template.xlsx`), with auto-detection for comma- and semicolon-delimited CSVs.

**Data collected from**: https://168railway.com/jadwal-stasiun

## MOCKUP

<img width="790" height="468" alt="image" src="https://github.com/user-attachments/assets/9712d4f5-7f4f-45e9-a890-7b44d72af998" />

## HOW TO RUN
1. Run `pip install streamlit plotly pandas` in the terminal
2. Run directly in VS Code or:
   ```bash
   python railway_platform_app.py
   ```

## SAMPLE CASES
- **Case 1 — Auto-Assign Across 6 Platforms (Equal Distribution)**
  - **Input:** `pasarturi_template.csv` (69 trains), `Use existing Platform column` = Unticked, `Number of platforms` = `6`, `Current Time` = `08:00`, `Turnaround Buffer` = `5 min`.
  - **Output:** Optimal platforms needed = **3**; assigned equally across **6 platforms** for the **53** present & upcoming trains (`A`: 12, `B`: 10, `C`: 9, `D`: 8, `E`: 7, `F`: 7; `16` already departed), plus downloadable `download.csv`.

- **Case 2 — Insufficient Platforms ("Not Possible")**
  - **Input:** `pasarturi_template.csv` (69 trains), `Use existing Platform column` = Unticked, `Number of platforms` = `1`, `Current Time` = `08:00`, `Turnaround Buffer` = `5 min`.
  - **Output:** `Not Possible — 1 platform(s) is below the optimal requirement of 3 platform(s).`

- **Case 3 — Existing Platforms & Delay Repair**
  - **Input:** Filled schedule (3 platforms `A–C`), `Use existing Platform column` = Ticked, `Current Time` = `08:00`, `Delay` = `Jayabaya (92/93)` `+10 min`, `Turnaround Buffer` = `5 min` *(if any `Platform` cell is blank, it returns `"Blank platform detected"`)*.
  - **Output:** Locks departed/in-station trains and repairs only conflicting upcoming trains:
    - `Change: Argo Anjasmoro (38B) moves from Platform B to Platform A`
    - `Change: CL Arjonegoro (447) moves from Platform A to Platform B`
    - `Change: Mutiara Timur (209A) moves from Platform B to Platform A`

## AI Disclosure
- Forming idea & implementation:
  - Claude:
    - https://claude.ai/share/6f3a9383-4651-4725-8847-1e77ee074e4b
    - https://claude.ai/share/00cad102-11bf-4e05-b3cd-429a1926feea
  - Antigravity: [Antigravity Chat Transcript](./antigravity.md)
