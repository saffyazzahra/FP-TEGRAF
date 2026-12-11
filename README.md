# GROUP 4 - Railway Station Platform Assignment and Delay Repair

|Name|NRP|
|---|---|
|Naura Rizky Ameira|5025251001|
|Farras Al Ghifari|5025251006|
|Nisrina Zahralilla|5025251013|
|Safiya Nadira Az-zahra|5025251268|

## OVERVIEW

Train stations have a limited number of platforms, and no two trains can use the same platform at the same time. This project uses graph coloring to assign train visits to platforms without overlap, and to repair the assignment with minimal changes when a train is late. 

The tool works with any station's timetable and platform count, and we test it on a real timetable from Surabaya Pasar Turi.

## PROBLEMS

- **The problem**: Timetables indicate when trains arrive and depart, but not which platform each train uses. This matters because trains that are at the station at the same time need different platforms.
- **For whom**: Station staff who assign platforms and re-plan when a train is late. Passengers also benefit indirectly.
- **Why it matters**: Platforms are limited, so one late train can turn a plan that worked on paper into a clash. Staff must re-check every overlapping train, and may have to move trains to other platforms, or find that none is free.

## CONCEPTS

- **Graph Coloring**: Assigns a platform (color) to each train visit so no two overlapping trains share a platform.
  - **Vertices**: Train visits at Pasar Turi (no pre-assigned platforms).
  - **Time Windows and Edges**: Each vertex has a platform window built from duration times. Edges connect two visits whose platform time windows overlap.
  - **Undirected and Unweighted**: Time overlap is mutual (no direction) and binary (conflict vs. no conflict).
- **Gantt <-> Graph Translation**: Each horizontal bar is a vertex, each platform row is a color, and the Gantt chart shows the conflict-free schedule rather than the raw conflicts.
- **DSATUR Algorithm**: Colors the vertex with the most distinct already-used neighbor colors first (ties by highest degree, then earliest start time), picking the lowest conflict-free platform.

## PRACTICAL BENEFITS

- **Prevents Platform Clashes**: Turns messy timetable overlaps into a clear conflict graph, ensuring no two simultaneous trains are sent to the same platform.
- **Tests Capacity Limits**: Shows whether a given number of platforms is enough during peak hours or where bottlenecks occur.
- **Supports Delay Recovery**: When a train is delayed, updating edges and recoloring with minimal changes keeps disruptions low by moving only the trains that need a new platform instead of reshuffling everything.

## DATA PROCESSING

- **Type Filtering**: Filtered raw schedules to include only Antarkota (Intercity) and Commuter Line services.
- **Physical Train Merging**: Merged consecutive entries sharing the same physical trainset and timestamp (where only KA_NO and Route change) to prevent assigning one physical train to two different platforms.
- **Platform Duration Calculation**: Computed platform occupancy duration (Departure - Arrival); imputed missing time intervals using default durations (10 mins for Antarkota, 8 mins for Commuter Line).

## MOCKUP

<img width="790" height="468" alt="image" src="https://github.com/user-attachments/assets/9712d4f5-7f4f-45e9-a890-7b44d72af998" />

## HOW TO RUN
1. Run `pip install streamlit plotly pandas` in the terminal
2. Run directly in VS Code or python railway_platform_app.py

## SAMPLE CASES
- Case 1 
  Input:

  Output:

- Case 2
  Input:

  Output:

- Case 3
  Input:

  Output:
