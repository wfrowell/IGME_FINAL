from load import *
from astar import *
from collections import defaultdict
import duckdb

def findWorstMissedTurn(region: str):
    con = duckdb.connect('local.ddb') 

    con.execute("""
        INSTALL spatial; LOAD spatial;
        INSTALL httpfs;  LOAD httpfs;
        
        SET geometry_always_xy = true;
    """)

    # make sure data is loaded
    isDataLoaded = con.sql(f"""
        SELECT EXISTS (SELECT 1 FROM intersections_{region})
    """).materialize().fetchall()[0]

    if not isDataLoaded:
        load(region)

    # extract coords for each intersection
    coords = con.sql(f"""
        SELECT DISTINCT id, ST_X(geometry), ST_Y(geometry) FROM intersections_{region}
    """).fetchall()

    # extract intersection-neighbor pairs
    edges = con.sql(f"""
        SELECT id AS from_id, neighbor_id, length_m, connecting_road_id AS road_id FROM intersections_{region}
            WHERE neightbor_id IS NOT NULL
    """).fetchall()

    # transform to adjacency list for lookup (roughly verbatim from gemini)
    adjList = defaultdict(list)
    for from_id, neighbor_id, length_m, road_id in edges:
        adjList[from_id].append((neighbor_id, length_m, road_id))

    



        