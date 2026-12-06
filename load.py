# Loads the OvertureMaps data into a local .ddb file
import duckdb

def main():
    region = 'Maryland'
    
    con = duckdb.connect("local.ddb")

    # load extensions
    con.execute("""
        INSTALL spatial; LOAD spatial;
        INSTALL httpfs;  LOAD httpfs;
        ATTACH 'https://stac.overturemaps.org/latest.ddb' AS overture (READ_ONLY)
    """)

    # get division
    division_id, = con.sql(f"""
        SELECT id FROM overture.division
            WHERE names.primary = '{region}'
            AND subtype = 'region'
            LIMIT 1
    """).materialize().fetchall()[0]

    print(division_id)

    # create bounds
    con.execute(f"""
        CREATE OR REPLACE TABLE {region}_bounds AS (
            SELECT  division_id, names.primary, geometry, bbox
            FROM    overture.division_area
            WHERE   division_id = '{division_id}'
            AND     is_land = true
        );
    """)

    # get region geometry
    xmin, ymin, xmax, ymax, boundary = con.sql(f"""
        SELECT  bbox.xmin,
                bbox.ymin,
                bbox.xmax,
                bbox.ymax,
                geometry
        FROM {region}_bounds;
    """).materialize().fetchall()[0]

    print(xmin, ymin, xmax, ymax)

    # generate 
    con.execute(f"""
        SET geometry_always_xy = true;

        CREATE OR REPLACE TABLE roads_{region} AS
            SELECT
                id,
                class,
                subclass,
                names.primary AS name,
                bbox,
                geometry
            FROM overture.segment
                WHERE   subtype = 'road'
                AND     bbox.xmin > {xmin}
                AND     bbox.ymin > {ymin}
                AND     bbox.xmax < {xmax}
                AND     bbox.ymax < {ymax}
            ORDER BY ST_Hilbert(
                geometry,
                ST_Extent(ST_MakeEnvelope( {xmin}, {ymin}, {xmax}, {ymax} ))
            );

        CREATE INDEX roads_{region}_geom_idx ON roads_{region} USING RTREE (geometry);

        DETACH overture;
    """)

if __name__ == '__main__':
    main()