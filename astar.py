import heapq
import shapely
from collections import defaultdict
from math import cos, sin, asin, radians, sqrt

class Node:
    def __init__(self):
        self.parent_id = 0
        self.connected_road_id = None      # the road the node was connected from

        self.f = float('inf')
        self.g = float('inf')
        self.h = 0

def getPath(nodes: dict, dst_id):
    path = []
    connRoads = []  # same order as path
    cur_id = dst_id

    # only home/src connector has itself as its parent
    while not (nodes[cur_id].parent_id == cur_id):
        path.append(cur_id)
        connRoads.append(nodes[cur_id].connected_road_id)
        
        cur_id = nodes[cur_id].parent_id

    path.append(cur_id)
    path.reverse()

    connRoads.reverse()

    return path, connRoads

def printPathTrace(path: list):
    print("Path: ")
    for cell in path:
        print("->", cell, end=" ")

    print()

# Calculate distance between 2 connectors (A -> B) on map using haversine formula (sphere distance)
# * 0.995 to adjust for difference between WGS84 and spherical measures
def calc_haversine(idA, idB, coords):
    lonA, latA = map(radians, coords[idA])
    lonB, latB = map(radians, coords[idB])

    deltaLat = latB - latA
    deltaLon = lonB - lonA
    
    a = sin(deltaLat / 2) ** 2 + cos(latA) * cos(latB) * ( sin(deltaLon / 2) ** 2 )

    return 0.995 * 6_371_008.8 * 2 * asin(sqrt(a))

# the SB stands for second-best; this algorithm skips over the best route, which in this case is taking the road from intersections src to dst.
def astarSB(adjDict, coords, src_id: str, dst_id: str, avoid_rid: str=None):
    if src_id == dst_id:
        return None

    if not coords.get(dst_id):
        print('Invalid dest')
        return None, None, None

    # bool dict of visited IDs. Will not initially include the source ID in case a loopback is the best route.
    visited = defaultdict()

    # info about nodes; key is id, value is Node
    nodes = defaultdict()

    nodes[src_id] = Node()

    nodes[src_id].f = 0
    nodes[src_id].g = 0
    nodes[src_id].h = 0
    nodes[src_id].parent_id = src_id

    # list of visitable intersections
    openConns = []
    heapq.heappush(openConns, (0.0, src_id))

    while openConns:
        _, conn_id = heapq.heappop(openConns)
        
        # get neighbors
        adj = adjDict[conn_id]
        
        if visited.get(conn_id):
            continue
        
        visited[conn_id] = True

        # neighbor id is the connector we are currently looking at
        for neighbor_id, max_speed_mps, length_m, road_id in adj:
            # THIS IS THE SECOND BEST PART
            if road_id == avoid_rid:
                continue

            if visited.get(neighbor_id) or not coords.get(neighbor_id):
                continue

            # initialize entry in dict
            nodes.setdefault(neighbor_id, Node())

            if neighbor_id == dst_id:
                nodes[neighbor_id].parent_id = conn_id
                nodes[neighbor_id].connected_road_id = road_id

                print('dest found')
                
                path, connRoads = getPath(nodes, dst_id)

                printPathTrace(path)

                return path, connRoads, nodes[neighbor_id].g

            # calc costs
            g = nodes[conn_id].g + ( length_m / max_speed_mps )     # time cost
            h = calc_haversine(neighbor_id, dst_id, coords) / 29.06  # divided by 65mph in m/s to normalize with g value
            f = g + h

            if nodes[neighbor_id].f > f:
                nodes[neighbor_id].f = f
                nodes[neighbor_id].g = g
                nodes[neighbor_id].h = h
                
                nodes[neighbor_id].parent_id = conn_id
                nodes[neighbor_id].connected_road_id = road_id

                heapq.heappush(
                    openConns,
                    (f, neighbor_id)
                )
    
    # tracePath(nodes, dst_id)
    print('no path found')
    return None, None, None

def bi_AStarSB(adjDict, coords, src_id: str, dst_id: str, avoid_rid: str=None):
    pass