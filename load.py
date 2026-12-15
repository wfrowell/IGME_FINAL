# Loads the OvertureMaps data into a local .ddb file
import time
import duckdb
import math
import os

CONUS_BBOX = (-125.0, 24.4, -66.9, 49.4)  # (xmin, ymin, xmax, ymax)
MAX_SPEED_MPS_CAP = 40.0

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

        # -gemini verbatim fix
        con.execute(
            f"""
            CREATE OR REPLACE TABLE {region}_bounds AS
            SELECT
                NULL::VARCHAR AS division_id,
                ? AS primary_name,
                ST_MakeEnvelope(?::DOUBLE, ?::DOUBLE, ?::DOUBLE, ?::DOUBLE) AS geometry,
                {{
                    'xmin': ?::DOUBLE,
                    'ymin': ?::DOUBLE,
                    'xmax': ?::DOUBLE,
                    'ymax': ?::DOUBLE
                }} AS bbox
            """,
            [region.replace("_", " "), xmin, ymin, xmax, ymax, xmin, ymin, xmax, ymax],
        )

    rows = con.execute(f"""
        SELECT collection, list(assets.aws.href) AS files
        FROM read_parquet('https://stac.overturemaps.org/{release}/collections.parquet')
        WHERE collection IN {tuple(collections) if len(collections) > 1 else f"('{collections[0]}')"}
          AND bbox.xmin <= ?::DOUBLE AND bbox.xmax >= ?::DOUBLE
          AND bbox.ymin <= ?::DOUBLE AND bbox.ymax >= ?::DOUBLE
        GROUP BY collection
    """, [xmax, xmin, ymax, ymin]).fetchall()

    # Attach once; subsequent calls just overwrite the views for a new bbox
    # gemini of course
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

        -- verbatim gemini
        SET memory_limit = '16GB';
        SET temp_directory = './duckdb_tmp';
        SET preserve_insertion_order = false;
        SET http_retries = 10;
        SET http_timeout = 120;
    """)

    if region == 'United_States':
        attach_overture_bbox(con, region=region, bbox=CONUS_BBOX)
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
              WHERE     bbox.xmin >= getvariable('xmin')
                AND     bbox.ymin >= getvariable('ymin')
                AND     bbox.xmax <= getvariable('xmax')
                AND     bbox.ymax <= getvariable('ymax')
                AND     subtype = 'road'
                AND     class IN ('motorway', 'primary', 'secondary', 'tertiary', 'trunk', 'residential', 'unclassified', 'unknown')
                AND     len(connectors) >= 2
                AND     ST_Intersects(geometry, getvariable('boundary'))
            ORDER BY ST_Hilbert(
                geometry,
                ST_Extent(ST_MakeEnvelope( getvariable('xmin'), getvariable('ymin'), getvariable('xmax'), getvariable('ymax') ))
            );

        CREATE INDEX roads_{region}_id_idx ON roads_{region} (id);
    """)

    post = time.time_ns()

    print(f'Generated roads_{region} in {(post - pre) / 1_000_000_000} s')

    # generate intersections / edge table

    pre = time.time_ns()

    # partially me, also a lot of gemini here. I'm not even that ashamed though because it's a behemoth of a query that
    # I would never have been able to come up with on my own.
    # It evaluates every connector, turning every pair of connectors into a directed edge.
    con.execute(f"""
        CREATE OR REPLACE TABLE intersections_{region} AS
        WITH sub_edges AS (
            -- FIX 2: Split multi-connector segments into consecutive (idx, idx + 1) hops
            SELECT
                r_id,
                class,
                access_restrictions,
                speed_limits,
                connectors[idx].connector_id     AS start_connector_id,
                connectors[idx + 1].connector_id AS end_connector_id,
                connectors[idx].at               AS at_start,
                connectors[idx + 1].at           AS at_end,
                total_length_m * (connectors[idx + 1].at - connectors[idx].at) AS length_m
            FROM (
                SELECT
                    id AS r_id,
                    class,
                    access_restrictions,
                    speed_limits,
                    ST_Length_Spheroid(geometry) AS total_length_m,
                    connectors,
                    UNNEST(generate_series(1, len(connectors) - 1)) AS idx
                FROM roads_{region}
                WHERE len(connectors) >= 2
            )
        ),
        evaluated_edges AS (
            SELECT
                r_id,
                class,
                access_restrictions AS access,
                start_connector_id,
                end_connector_id,
                at_start,
                at_end,
                length_m,

                -- FIX 3a: Scope access denials to unconditional car bans overlapping [at_start, at_end]
                len(list_filter(
                    COALESCE(access_restrictions, []),
                    lambda ar : ar.access_type = 'denied'
                        AND ar."when".during IS NULL
                        AND ar."when".vehicle IS NULL
                        AND ar."when".recognized IS NULL
                        AND (ar."when".heading = 'forward' OR ar."when".heading IS NULL)
                        AND (ar."when".mode IS NULL
                             OR list_has_any(ar."when".mode, ['car', 'motor_vehicle', 'vehicle']))
                        AND (ar.between IS NULL
                             OR (ar.between[1] < at_end AND ar.between[2] > at_start))
                )) = 0 AS forward_allowed,

                len(list_filter(
                    COALESCE(access_restrictions, []),
                    lambda ar : ar.access_type = 'denied'
                        AND ar."when".during IS NULL
                        AND ar."when".vehicle IS NULL
                        AND ar."when".recognized IS NULL
                        AND (ar."when".heading = 'backward' OR ar."when".heading IS NULL)
                        AND (ar."when".mode IS NULL
                             OR list_has_any(ar."when".mode, ['car', 'motor_vehicle', 'vehicle']))
                        AND (ar.between IS NULL
                             OR (ar.between[1] < at_end AND ar.between[2] > at_start))
                )) = 0 AS backward_allowed,

                -- FIX 3b: Scope speed limits to [at_start, at_end]
                list_filter(
                    COALESCE(speed_limits, []),
                    lambda sl : sl.max_speed.value > 0
                        AND (sl."when".heading = 'forward' OR sl."when".heading IS NULL)
                        AND (sl."when".mode IS NULL
                             OR list_has_any(sl."when".mode, ['car', 'motor_vehicle', 'vehicle']))
                        AND sl."when".during IS NULL
                        AND sl."when".vehicle IS NULL
                        AND (sl.between IS NULL
                             OR (sl.between[1] < at_end AND sl.between[2] > at_start))
                )[-1].max_speed AS forward_max_speed,

                list_filter(
                    COALESCE(speed_limits, []),
                    lambda sl : sl.max_speed.value > 0
                        AND (sl."when".heading = 'backward' OR sl."when".heading IS NULL)
                        AND (sl."when".mode IS NULL
                             OR list_has_any(sl."when".mode, ['car', 'motor_vehicle', 'vehicle']))
                        AND sl."when".during IS NULL
                        AND sl."when".vehicle IS NULL
                        AND (sl.between IS NULL
                             OR (sl.between[1] < at_end AND sl.between[2] > at_start))
                )[-1].max_speed AS backward_max_speed
            FROM sub_edges
            WHERE length_m > 0
              AND start_connector_id IS NOT NULL
              AND end_connector_id IS NOT NULL
              AND start_connector_id != end_connector_id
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
            FROM evaluated_edges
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
            FROM evaluated_edges
            WHERE backward_allowed
              AND end_connector_id IS NOT NULL
        )
        SELECT
            c.id,
            c.bbox,
            ST_X(c.geometry) AS lon,
            ST_Y(c.geometry) AS lat,
            e.class,
            e.r_id AS connecting_road_id,
            e.access,
            e.length_m,                             -- in meters
            e.to_connector_id AS neighbor_id,
            e.max_speed,                            -- contains speed limit and unit
            LEAST(
                GREATEST(
                    CASE e.max_speed.unit
                        WHEN 'mph'  THEN e.max_speed.value * 0.44704
                        WHEN 'km/h' THEN e.max_speed.value / 3.6
                        ELSE CASE e.class
                            WHEN 'motorway'     THEN 29.1
                            WHEN 'trunk'        THEN 24.6
                            WHEN 'primary'      THEN 20.1
                            WHEN 'secondary'    THEN 15.6
                            WHEN 'tertiary'     THEN 13.4
                            WHEN 'residential'  THEN 11.2
                            WHEN 'unclassified' THEN 11.2
                            ELSE 8.9
                        END
                    END,
                    2.2
                ),
                {MAX_SPEED_MPS_CAP}
            ) AS max_speed_mps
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
        ORDER BY 
        floor(lon / 5), lat,
        ST_Hilbert(
            c.geometry,
            ST_Extent(ST_MakeEnvelope( getvariable('xmin'), getvariable('ymin'), getvariable('xmax'), getvariable('ymax') ))
        );

        -- CREATE INDEX intersections_{region}_geom_idx ON intersections_{region} USING RTREE(geometry);
        -- CREATE INDEX intersections_{region}_id_idx ON intersections_{region} (id);
    """)

    post = time.time_ns()

    print(f'Generated intersections_{region} in {(post - pre) / 1_000_000_000} s')

    con.close()

if __name__ == '__main__':
    load('United States')