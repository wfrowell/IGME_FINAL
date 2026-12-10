import load
import duckdb

def findWorstMissedTurn():
    con = duckdb.connect('local.ddb')

    con.execute("""
        INSTALL spatial; LOAD spatial;
        INSTALL httpfs;  LOAD httpfs;
        ATTACH 'https://stac.overturemaps.org/latest.ddb' AS overture (READ_ONLY)

        SET geometry_always_xy = true;
    """)