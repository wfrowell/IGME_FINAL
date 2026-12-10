from load import *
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

    # extract rows as iterator, then use python to find second best route to neighbor for each row using A*
    rows = con.execute(f"""

    """)