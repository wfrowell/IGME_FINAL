import heapq
import shapely
from math import cos, sin, asin, radians, sqrt

class Node:
    def __init__(self):
        self.parent_id = 0

        self.f = float('inf')
        self.g = float('inf')
        self.h = 0


# Calculate distance between 2 connectors (A -> B) on map using haversine formula
# * 0.995 to adjust for difference between WGS84 and spherical measures
def calc_h(idA, idB, coords:list):
    lonA, latA = map(radians, coords[idA])
    lonB, latB = map(radians, coords[idB])

    deltaLat = latB - latA
    deltaLon = lonB - lonA
    
    a = sin(deltaLat / 2) ** 2 + cos(latA) * cos(latB) * ( sin(deltaLon / 2) ** 2 )

    return 0.995 * 6_371_008.8 * 2 * asin(sqrt(a))

# the SB stands for second-best; this algorithm skips over the best route, which in this case is taking the road from intersections src to dst.
def astarSB(adjList, coords, src_id: str, dst_id: str) -> list:
    if src_id == dst_id:
        return None

    # list of visited IDs. Will not initially include the source ID in case a loopback is the best route.
    visited = list()

    # info about nodes; key is id, value is Node
    nodes = dict(str, Node)

    nodes[src_id] = Node()

    nodes[src_id].f = 0
    nodes[src_id].g = 0
    nodes[src_id].h = 0
    nodes