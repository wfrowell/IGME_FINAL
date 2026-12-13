import geopandas as gpd
import duckdb
from load import *
from astar import *
from collections import defaultdict
from shapely.geometry import LineString

# roughly from gemini; turns the list of cids into a geopandas path
def fetchRouteLine(con, path) -> LineString:
    if len(path) < 2:
        raise ValueError("Path must contain at least two connectors.")

    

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

    print('loaded:', isDataLoaded)

    if not isDataLoaded:
        load(region)

    # extract coords for each intersection
    coords = con.sql(f"""
        SELECT DISTINCT id, ST_X(geometry), ST_Y(geometry) FROM intersections_{region}
    """).fetchall()

    # transform to dict for id lookup
    coordsDict = {cid: (x, y) for cid, x, y in coords}

    # extract intersection-neighbor pairs
    edges = con.sql(f"""
        SELECT id AS from_id, neighbor_id, max_speed_mps, length_m, connecting_road_id AS road_id FROM intersections_{region}
            WHERE neighbor_id IS NOT NULL
    """).fetchall()

    # transform to adjacency dict for lookup (roughly verbatim from gemini)
    adjDict = defaultdict(list)
    for from_id, neighbor_id, max_speed_mps, length_m, road_id in edges:
        adjDict[from_id].append((neighbor_id, max_speed_mps, length_m, road_id))

    path = astarSB(adjDict, coordsDict, src_id='ea0aafb0-e1f9-46cd-b2e6-70da7b7f941d', dst_id='d1d1d6bd-f46f-4ab0-95cc-6405e9c505c7')

    if path is None:
        return

    


if __name__ == '__main__':
    findWorstMissedTurn('Maryland')