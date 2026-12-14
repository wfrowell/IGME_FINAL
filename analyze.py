import geopandas as gpd
import duckdb
import os
from load import *
from astar import *
from collections import defaultdict, Counter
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

def createGPDVisual(routeLine: LineString, region: str, from_id: str=None, to_id: str=None):
    m = gpd.GeoSeries([routeLine], crs="EPSG:4326").explore(
        color="#2563eb",
        style_kwds={"weight": 5},
        tiles='Esri.WorldStreetMap'
    )

    if (not from_id is None and not to_id is None):
        m.save(f"./routes/{region}_{from_id}_{to_id}_route.html")
    else:
        m.save(f"./routes/{region}_route.html")

# shamefully gemini-generated
def find_undirected_bridges(undir_adj: dict) -> set[tuple]:
    """Iterative Tarjan's bridge-finding algorithm on a simple undirected graph."""
    disc = {} # first time nodes are visited in DFS traversal
    low = {} # 
    bridges = set()
    timer = 0

    for start in undir_adj:
        if start in disc:
            continue

        disc[start] = low[start] = timer
        timer += 1
        # Stack frame: (node, parent, iterator over neighbors)
        stack = [(start, None, iter(undir_adj[start]))]

        while stack:
            u, parent, it = stack[-1]
            try:
                v = next(it)
                if v == parent:
                    continue
                if v in disc:
                    if disc[v] < low[u]:
                        low[u] = disc[v]
                else:
                    disc[v] = low[v] = timer
                    timer += 1
                    stack.append((v, u, iter(undir_adj[v])))
            except StopIteration:
                stack.pop()
                if parent is not None:
                    if low[u] < low[parent]:
                        low[parent] = low[u]
                    if low[u] > disc[parent]:
                        bridges.add((parent, u) if parent < u else (u, parent))

    return bridges

def findWorstMissedTurn(region: str, superRegion: str=None):
    # format region to not mess up sql
    # superRegion used to specify, e.g., all the different Washington counties
    region = region.replace(' ', '_')
    if superRegion is not None: 
        superRegion = superRegion.replace(' ', '_')

    con = duckdb.connect('local.ddb')

    con.execute("""
        INSTALL spatial; LOAD spatial;
        INSTALL httpfs;  LOAD httpfs;
        
        SET geometry_always_xy = true;
    """)

    # make sure data is loaded
    try:
        isDataLoaded = con.sql(f"""
            SELECT EXISTS (SELECT 1 FROM intersections_{region})
        """).materialize().fetchall()[0]

        print('loaded:', isDataLoaded)

        if not isDataLoaded:
            load(region, superRegion=superRegion)
    except:
        load(region, superRegion=superRegion)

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

    # keep track of in/out degrees for dead end trimming
    out_degree = Counter()
    in_degree = Counter()

    # keep undirected adjacency dict and directed edge counter for tarjan's bridge filtering (huge optimization)
    undirAdjDict = defaultdict(set)
    dirEdgeCount = Counter()

    # transform to adjacency dict for lookup (roughly verbatim from gemini)
    adjDict = defaultdict(list)
    for u, v, max_speed_mps, length_m, road_id in edges:
        adjDict[u].append((v, max_speed_mps, length_m, road_id))

        out_degree[u] += 1
        in_degree[v] += 1
        dirEdgeCount[(u, v)] += 1

        if u != v:
            undirAdjDict[u].add(v)
            undirAdjDict[v].add(u)

    bridges = find_undirected_bridges(undirAdjDict)

    # create folder for routes HTML
    if not os.path.exists('./routes'):
        os.mkdir('./routes')

    # init max cost diff: The biggest difference between time taken to take the best road and the second best route
    maxCostDiff = 0
    worstMissedTurn = (None, None, None, None)  # from_id, to_id, path, connRoads

    # explore all neighbors.
    for from_id, neighbor_id, max_speed_mps, length_m, road_id in edges:
        if out_degree[from_id] < 2 or in_degree[neighbor_id] < 2:
            print('No alternate route')
            continue
        
        # check against bridges
        pair = (from_id, neighbor_id) if from_id < neighbor_id else (neighbor_id, from_id)
        if pair in bridges and dirEdgeCount[(from_id, neighbor_id)] == 1:
            return False

        path, connRoads, cost = astarSB(adjDict, coordsDict, src_id=from_id, dst_id=neighbor_id, avoid_rid=road_id)

        if path is None or connRoads is None or cost is None:
            continue

        print()

        costDiff = cost # - (length_m / max_speed_mps)
        if costDiff > maxCostDiff:
            maxCostDiff = costDiff
            worstMissedTurn = (from_id, neighbor_id, path, connRoads)
    
    createGPDVisual(fetchRouteLine(con, region, worstMissedTurn[2], worstMissedTurn[3]), region, worstMissedTurn[0], worstMissedTurn[1])
        
    # path, connRoads = astarSB(adjDict, coordsDict, src_id='4f5ff324-af00-4138-8abf-0ddc23b882ac', dst_id='00787657-d952-404a-b042-aa0d095c5033', avoid_rid='019de1e3-72b4-422a-90dd-929e8b95a2ca')
    # createGPDVisual(fetchRouteLine(con, region, path, connRoads), region)


if __name__ == '__main__':
    findWorstMissedTurn('Maryland')