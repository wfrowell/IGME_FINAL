import geopandas as gpd
import duckdb
from load import *
from astar import *
from collections import defaultdict
from shapely.geometry import LineString

# -gemini; turns the list of cids into a geopandas path
def fetchRouteLine(con: duckdb.DuckDBPyConnection, region: str, connector_path: list[str], connRoads: list[str]) -> LineString:
    if len(connector_path) < 2:
        raise ValueError("Path must contain at least two connectors.")

    steps = list(range(len(connector_path) - 1))
    from_ids = connector_path[:-1]
    to_ids = connector_path[1:]

    rows = con.execute(f"""
        WITH path_steps AS (
            SELECT
                UNNEST(?) AS step,
                UNNEST(?) AS from_id,
                UNNEST(?) AS to_id,
                UNNEST(?) AS road_id
        ),
        matched_edges AS (
            SELECT
                p.step,
                p.road_id,
                i.geometry AS from_geom,
            FROM path_steps AS p
            JOIN intersections_{region} AS i
                ON i.id = p.from_id
               AND i.neighbor_id = p.to_id
        )
        SELECT
            m.step,
            r.id,
            ST_AsWKB(
                CASE
                    WHEN ST_Distance(ST_EndPoint(r.geometry), m.from_geom)
                       < ST_Distance(ST_StartPoint(r.geometry), m.from_geom)
                    THEN ST_Reverse(r.geometry)
                    ELSE r.geometry
                END
            ) AS wkb
        FROM matched_edges AS m
        JOIN roads_{region} AS r
            ON r.id = m.road_id
        ORDER BY m.step
    """, [steps, from_ids, to_ids, connRoads]).fetchall()

    # Stitch ordered segments into one continuous LineString
    coords = []
    for _, _, wkb in rows:
        pts = list(shapely.from_wkb(bytes(wkb)).coords)
        if coords and coords[-1] == pts[0]:
            coords.extend(pts[1:])  # avoid duplicate junction vertex
        else:
            coords.extend(pts)

    return LineString(coords)

def createGPDVisual(routeLine: LineString, region: str):
    m = gpd.GeoSeries([routeLine], crs="EPSG:4326").explore(
        color="#2563eb",
        style_kwds={"weight": 5},
        tiles='Esri.WorldStreetMap'
    )
    m.save(f"{region}_route.html")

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

    path, connRoads = astarSB(adjDict, coordsDict, src_id='4f5ff324-af00-4138-8abf-0ddc23b882ac', dst_id='00787657-d952-404a-b042-aa0d095c5033', avoid_rid='019de1e3-72b4-422a-90dd-929e8b95a2ca')

    if path is None or connRoads is None:
        return

    
    createGPDVisual(fetchRouteLine(con, region, path, connRoads), region)


if __name__ == '__main__':
    findWorstMissedTurn('Maryland')