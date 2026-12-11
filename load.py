# Loads the OvertureMaps data into a local .ddb file
import duckdb

"""
    - Only works with countries and regions/states
"""
def load(region: str):
    con = duckdb.connect("local.ddb")

    # load extensions/setup
    con.execute("""
        INSTALL spatial; LOAD spatial;
        INSTALL httpfs;  LOAD httpfs;
        ATTACH 'https://stac.overturemaps.org/latest.ddb' AS overture (READ_ONLY)

        SET geometry_always_xy = true;
    """)

    # get division
    division_id, = con.sql(f"""
        SELECT id FROM overture.division
            WHERE names.primary = '{region}'
            AND (subtype = 'region' OR subtype = 'country')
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
                WHERE   subtype = 'road'
                AND     class IN ('motorway', 'primary', 'secondary', 'tertiary', 'trunk', 'unclassified', 'unknown')
                AND     (ST_Length_Spheroid(geometry) > 300 OR class = 'trunk' OR subclass = 'link')
                AND     bbox.xmin > {xmin}
                AND     bbox.ymin > {ymin}
                AND     bbox.xmax < {xmax}
                AND     bbox.ymax < {ymax}
                AND     ST_Intersects(geometry, {boundary})
            ORDER BY ST_Hilbert(
                geometry,
                ST_Extent(ST_MakeEnvelope( {xmin}, {ymin}, {xmax}, {ymax} ))
            );

        CREATE INDEX roads_{region}_geom_idx ON roads_{region} USING RTREE (geometry);
        CREATE INDEX intersections_{region}_id_idx ON intersections_{region} (id);
    """)

    # generate intersections / edge table

    con.execute(f"""
        CREATE OR REPLACE TABLE intersections_{region} AS
        WITH road_endpoints AS (
            SELECT
                id AS r_id,
                access_restrictions AS access,
                ST_Length_Spheroid(geometry) AS length_m,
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
                    )) = 0 AS backward_allowed
            FROM roads_{region}
        ),
        directed_edges AS (
            -- Enter at 0, travel toward 1
            SELECT
                start_connector_id AS from_connector_id,
                end_connector_id   AS to_connector_id,
                r_id,
                access,
                length_m
            FROM road_endpoints
            WHERE forward_allowed
            AND start_connector_id IS NOT NULL

            UNION ALL

            -- Enter at 1, travel toward 0
            SELECT
                end_connector_id   AS from_connector_id,
                start_connector_id AS to_connector_id,
                r_id,
                access,
                length_m
            FROM road_endpoints
            WHERE backward_allowed
            AND end_connector_id IS NOT NULL
        )
        SELECT
            c.id,
            c.bbox,
            c.geometry,
            e.r_id AS connecting_road_id,
            e.access,
            e.length_m,
            e.to_connector_id AS neighbor_id
        FROM directed_edges AS e
            JOIN (
                SELECT id, bbox, geometry
                FROM connector
                    WHERE   bbox.xmin >= {xmin}
                    AND     bbox.ymin >= {ymin}
                    AND     bbox.xmax <= {xmax}
                    AND     bbox.ymax <= {ymax}
                    AND     ST_Intersects(geometry, {boundary})
            ) AS c 
            ON c.id = e.from_connector_id
        ORDER BY ST_Hilbert(
            c.geometry,
            ST_Extent(ST_MakeEnvelope( {xmin}, {ymin}, {xmax}, {ymax} ))
        );

        CREATE INDEX intersections_{region}_geom_idx ON intersections_{region} USING RTREE(geometry)
        CREATE INDEX roads_{region}_id_idx ON roads_{region} (id);
    """)

    con.close()

if __name__ == '__main__':
    load('Maryland')