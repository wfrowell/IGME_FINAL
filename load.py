# Loads the OvertureMaps data into a local .ddb file
import time
import duckdb
import math
import os

CONUS_BBOX = (-125.0, 24.4, -66.9, 49.4)  # (xmin, ymin, xmax, ymax)
# -partially gemini; limits the HTTP requests by filtering to only the bounds of the region and the necessary schemas
def attach_overture_bbox(con, region: str='United_States', superRegion: str=None, bbox=CONUS_BBOX, collections=("segment", "connector")):
    release = con.execute(
        "SELECT latest FROM 'https://stac.overturemaps.org/catalog.json'"
    ).fetchone()[0]

    print('rel:', release)
    
    if bbox is None:
        # get division
        if superRegion is None:
            division_id, = con.execute(f"""
                SELECT id FROM read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=divisions/type=division/*', filename=true, hive_partitioning=1) AS pq
                    WHERE pq."names".primary = ?
                    AND (subtype = 'region' OR subtype = 'country')
                    LIMIT 1
            """, [region.replace('_', ' ')] ).fetchall()[0]
        else:
            parent_division_id, = con.execute(f"""
                SELECT id FROM read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=divisions/type=division/*', filename=true, hive_partitioning=1) AS pq
                    WHERE pq."names".primary = ?
                    AND (subtype = 'region' OR subtype = 'country')
                    LIMIT 1
            """, [superRegion.replace('_', ' ')] ).fetchall()[0]

            division_id, = con.execute(f"""
                SELECT id FROM read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=divisions/type=division/*', filename=true, hive_partitioning=1) AS pq
                    WHERE pq."names".primary = ?
                    AND   (parent_division_id IS NULL OR parent_division_id = '{parent_division_id}')
                    LIMIT 1
            """, [region.replace('_', ' ')] ).fetchall()[0]
        
        if division_id is None:
            print(f'Failed to get division {region}')
            return

        print(division_id)

        # create bounds
        con.execute(f"""
            CREATE OR REPLACE TABLE {region}_bounds AS (
                SELECT  division_id, names.primary, geometry, bbox
                FROM    read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=divisions/type=division_area/*')
                WHERE   division_id = '{division_id}'
                AND     is_land = true
            );
        """)

        xmin, ymin, xmax, ymax = con.execute(f"""
            SELECT bbox.xmin, bbox.ymin, bbox.xmax, bbox.ymax FROM {region}_bounds
                LIMIT 1
        """).fetchall()[0]
    else:
        xmin, ymin, xmax, ymax = bbox

    rows = con.execute(f"""
        SELECT collection, list(assets.aws.href) AS files
        FROM read_parquet('https://stac.overturemaps.org/{release}/collections.parquet')
        WHERE collection IN {tuple(collections) if len(collections) > 1 else f"('{collections[0]}')"}
          AND bbox.xmin <= ?::DOUBLE AND bbox.xmax >= ?::DOUBLE
          AND bbox.ymin <= ?::DOUBLE AND bbox.ymax >= ?::DOUBLE
        GROUP BY collection
    """, [xmax, xmin, ymax, ymin]).fetchall()

    # Attach once; subsequent calls just overwrite the views for a new bbox
    attached = {r[0] for r in con.execute("SELECT database_name FROM duckdb_databases()").fetchall()}
    if "overture" not in attached:
        con.execute("ATTACH ':memory:' AS overture")

    for collection, files in rows:
        urls_sql = ", ".join(f"'{u}'" for u in files)
        con.execute(f"""
            CREATE OR REPLACE VIEW overture.{collection} AS
            SELECT * FROM read_parquet([{urls_sql}])
        """)

    print('Saved overture parquets')

# load function adapted for continental US
# -gemini mostly
# def downloadUSParquets():
#     region = 'United_States'
#     con = duckdb.connect("local.ddb")

#     # load extensions/setup
#     con.execute("""
#         INSTALL spatial; LOAD spatial;
#         INSTALL httpfs;  LOAD httpfs;
        
#         SET geometry_always_xy = true;

#         SET threads = 4; SET http_retries = 10; SET http_timeout = 120;
#     """)

#     os.makedirs("local_conus", exist_ok=True)

#     release = con.execute("SELECT latest FROM 'https://stac.overturemaps.org/catalog.json'").fetchone()[0]

#     # slice US into 6 vertical strips and download them into seperate parquet files locally
#     for i, lon_min in enumerate(range(CONUS_BBOX[0], -65, 10)):
#         lon_max = lon_min + 10
#         segments_out = f'local_conus/segments_{i}.parquet'
#         connectors_out = f'local_conus/connectors_{i}.parquet'

#         if os.path.exists(segments_out) and os.path.exists(connectors_out):
#             continue  # already downloaded -> makes this script resumable
        
#         # read urls contained in each strip
#         seg_files = con.execute(f"""
#             SELECT list(assets.aws.href)
#             FROM read_parquet('https://stac.overturemaps.org/{release}/collections.parquet')
#                 WHERE collection = 'segment'
#                 -- ensure it falls within vertical strip
#                   AND bbox.xmin <= {lon_max} AND bbox.xmax >= {lon_min}
#                   AND bbox.ymin <= 49.4      AND bbox.ymax >= 24.4
#         """).fetchone()[0]

#         con_files = con.execute(f"""
#             SELECT list(assets.aws.href)
#             FROM read_parquet('https://stac.overturemaps.org/{release}/collections.parquet')
#             WHERE collection = 'connector'
#             AND bbox.xmin <= {lon_max} AND bbox.xmax >= {lon_min}
#             AND bbox.ymin <= 49.4      AND bbox.ymax >= 24.4
#         """).fetchone()[0]

#         # filter to required columns and save locally
#         con.execute(f"""
#             COPY (
#                 SELECT id, class, connectors, road_flags,
#                     access_restrictions, prohibited_transitions,
#                     bbox, geometry
#                 FROM read_parquet($files)
#                 WHERE subtype = 'road'
#                 AND bbox.xmin >= {lon_min} AND bbox.xmin < {lon_max}
#                 AND bbox.ymin >= 24.4      AND bbox.ymin <= 49.4
#             ) TO '{segments_out}' (FORMAT PARQUET)
#         """, {"files": seg_files})

#         con.execute(f"""
#             COPY (
#                 SELECT id, ST_X(geometry) AS lon, ST_Y(geometry) AS lat, bbox
#                 FROM read_parquet($files)
#                 WHERE bbox.xmin >= {lon_min} AND bbox.xmin < {lon_max}
#                 AND bbox.ymin >= 24.4      AND bbox.ymin <= 49.4
#             ) TO '{connectors_out}' (FORMAT PARQUET)
#         """, {"files": con_files})

#     print('Saved overture parquets for CONUS')

"""
    - Can only have one region with the same name loaded at a time (whatever who cares)
"""
def load(region: str, superRegion: str=None):
    region = region.replace(' ', '_')
    if superRegion is not None: 
        superRegion = superRegion.replace(' ', '_')

    con = duckdb.connect("local.ddb")

    # load extensions/setup
    con.execute("""
        INSTALL spatial; LOAD spatial;
        INSTALL httpfs;  LOAD httpfs;
        
        SET geometry_always_xy = true;
    """)

    if region == 'United_States':
        attach_overture_bbox(con)
    else:
        attach_overture_bbox(con, region, superRegion, bbox=None)

    # get region geometry
    con.execute(f"""
        SET variable boundary = (SELECT geometry FROM {region}_bounds LIMIT 1);

        SET variable xmin = (SELECT bbox.xmin FROM {region}_bounds LIMIT 1);
        SET variable ymin = (SELECT bbox.ymin FROM {region}_bounds LIMIT 1);
        SET variable xmax = (SELECT bbox.xmax FROM {region}_bounds LIMIT 1);
        SET variable ymax = (SELECT bbox.ymax FROM {region}_bounds LIMIT 1);
    """)

    pre = time.time_ns()

    # generate roads
    con.execute(f"""
        CREATE OR REPLACE TABLE roads_{region} AS
            SELECT
                id,
                class,
                subclass,
                type,
                names.primary AS name,
                bbox,
                geometry,
                connectors,
                speed_limits,
                access_restrictions
            FROM overture.segment
              WHERE     bbox.xmin > getvariable('xmin')
                AND     bbox.ymin > getvariable('ymin')
                AND     bbox.xmax < getvariable('xmax')
                AND     bbox.ymax < getvariable('ymax')
                AND     subtype = 'road'
                AND     class IN ('motorway', 'primary', 'secondary', 'tertiary', 'trunk', 'residential', 'unclassified', 'unknown')
                -- AND     (ST_Length_Spheroid(geometry) > 300 OR class = 'trunk' OR subclass = 'link')
                AND     ST_Intersects(geometry, getvariable('boundary'))
            ORDER BY ST_Hilbert(
                geometry,
                ST_Extent(ST_MakeEnvelope( getvariable('xmin'), getvariable('ymin'), getvariable('xmax'), getvariable('ymax') ))
            );

        CREATE INDEX roads_{region}_geom_idx ON roads_{region} USING RTREE (geometry);
        CREATE INDEX roads_{region}_id_idx ON roads_{region} (id);
    """)

    post = time.time_ns()

    print(f'Generated roads_{region} in {(post - pre) / 1_000_000_000} s')

    # generate intersections / edge table

    pre = time.time_ns()

    con.execute(f"""
        CREATE OR REPLACE TABLE intersections_{region} AS
        WITH road_endpoints AS (
            SELECT
                id AS r_id,
                class,
                access_restrictions AS access,
                ST_Length_Spheroid(geometry) AS length_m,
                speed_limits,
                list_filter(connectors, lambda c : c.at = 0)[1].connector_id AS start_connector_id,
                list_filter(connectors, lambda c : c.at = 1)[1].connector_id AS end_connector_id,

        --  Flag if this is a start node of the road

                len(list_filter(
                        COALESCE(access_restrictions, []),
                        lambda ar : ar.access_type = 'denied'
                            AND (ar."when".heading = 'forward' OR ar."when".heading IS NULL)
                            AND (ar."when".mode IS NULL OR list_contains(ar."when".mode, 'motor_vehicle'))
                    )) = 0 AS forward_allowed,

        --  Flag if this is an end node of the road

                len(list_filter(
                        COALESCE(access_restrictions, []),
                        lambda ar : ar.access_type = 'denied'
                            AND (ar."when".heading = 'backward' OR ar."when".heading IS NULL)
                            AND (ar."when".mode IS NULL OR list_contains(ar."when".mode, 'motor_vehicle'))
                    )) = 0 AS backward_allowed,
            
        --  Get speed limits for time cost calculation

                list_filter(
                    COALESCE(speed_limits, []),
                    lambda sl : sl.max_speed.value > 0
                        AND (sl."when".heading = 'forward' OR sl."when".heading IS NULL)
                        AND (sl."when".mode IS NULL OR list_has_any(sl."when".mode, ['car', 'motor_vehicle', 'vehicle']))
                        AND sl."when".during IS NULL
                        AND sl."when".vehicle IS NULL
                )[-1].max_speed AS forward_max_speed,
                list_filter(
                        COALESCE(speed_limits, []),
                        lambda sl : sl.max_speed.value > 0
                            AND (sl."when".heading = 'backward' OR sl."when".heading IS NULL)
                            AND (sl."when".mode IS NULL OR list_has_any(sl."when".mode, ['car', 'motor_vehicle', 'vehicle']))
                            AND sl."when".during IS NULL
                            AND sl."when".vehicle IS NULL
                )[-1].max_speed AS backward_max_speed

            FROM roads_{region}
        ),
        directed_edges AS (
            -- Enter at 0, travel toward 1
            SELECT
                start_connector_id AS from_connector_id,
                end_connector_id   AS to_connector_id,
                r_id,
                class,
                access,
                length_m,
                forward_max_speed AS max_speed
            FROM road_endpoints
            WHERE forward_allowed
              AND start_connector_id IS NOT NULL

            UNION ALL

            -- Enter at 1, travel toward 0
            SELECT
                end_connector_id   AS from_connector_id,
                start_connector_id AS to_connector_id,
                r_id,
                class,
                access,
                length_m,
                backward_max_speed AS max_speed
            FROM road_endpoints
            WHERE backward_allowed
              AND end_connector_id IS NOT NULL
        )
        SELECT
            c.id,
            c.bbox,
            c.geometry,
            e.class,
            e.r_id AS connecting_road_id,
            e.access,
            e.length_m,                             -- in meters
            e.to_connector_id AS neighbor_id,
            e.max_speed,                            -- contains speed limit and unit
            CASE e.max_speed.unit                   -- convert to mps to calculate with length in meters
                WHEN 'mph'  THEN e.max_speed.value * 0.44704
                WHEN 'km/h' THEN e.max_speed.value / 3.6
                ELSE CASE e.class
                    WHEN 'motorway'     THEN 29.1 -- ~65 mph
                    WHEN 'trunk'        THEN 24.6 -- ~55 mph
                    WHEN 'primary'      THEN 20.1 -- ~45 mph
                    WHEN 'secondary'    THEN 15.6 -- ~35 mph
                    WHEN 'tertiary'     THEN 13.4 -- ~30 mph
                    WHEN 'residential'  THEN 11.2 -- ~25 mph
                    WHEN 'unclassified' THEN 11.2 -- ~25 mph
                    ELSE 8.9                      -- ~20 mph fallback
                END
            END AS max_speed_mps,
        FROM directed_edges AS e
            JOIN (
                SELECT id, bbox, geometry
                FROM overture.connector
                    WHERE   bbox.xmin >= getvariable('xmin')
                    AND     bbox.ymin >= getvariable('ymin')
                    AND     bbox.xmax <= getvariable('xmax')
                    AND     bbox.ymax <= getvariable('ymax')
                    AND     ST_Intersects(geometry, getvariable('boundary'))
            ) AS c 
            ON c.id = e.from_connector_id
        ORDER BY ST_Hilbert(
            c.geometry,
            ST_Extent(ST_MakeEnvelope( getvariable('xmin'), getvariable('ymin'), getvariable('xmax'), getvariable('ymax') ))
        );

        CREATE INDEX intersections_{region}_geom_idx ON intersections_{region} USING RTREE(geometry);
        CREATE INDEX intersections_{region}_id_idx ON intersections_{region} (id);
    """)

    post = time.time_ns()

    print(f'Generated intersections_{region} in {(post - pre) / 1_000_000_000} s')

    con.close()

if __name__ == '__main__':
    load('United States')