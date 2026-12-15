import heapq
import shapely
from collections import defaultdict
from math import cos, sin, asin, radians, sqrt

INF = float('inf')

class Node:
    def __init__(self):
        self.parent_id = 0
        self.connected_road_id = None      # the road the node was connected from

        self.f = INF
        self.g = INF
        self.h = 0

def getPath(nodes: dict, dst_id, reverse=True) -> (list, list):
    path = []
    connRoads = []  # same order as path
    cur_id = dst_id

    # only home/src connector has itself as its parent
    while not (nodes[cur_id].parent_id == cur_id):
        path.append(cur_id)
        connRoads.append(nodes[cur_id].connected_road_id)
        
        cur_id = nodes[cur_id].parent_id

    path.append(cur_id)

    if reverse:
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
# / 40.0 to normalize to time and ensure "admissability"
def calc_h(idA, idB, coords):
    lonA, latA = map(radians, coords[idA])
    lonB, latB = map(radians, coords[idB])

    deltaLat = latB - latA
    deltaLon = lonB - lonA
    
    a = sin(deltaLat / 2) ** 2 + cos(latA) * cos(latB) * ( sin(deltaLon / 2) ** 2 )

    return 0.995 * 6_371_008.8 * 2 * asin(sqrt(a)) / 40.0

# DO NOT USE
# the SB stands for second-best; this algorithm skips over the best route, which in this case is taking the road from intersections src to dst.
# returns -> (Status, touched_border, full path, roads of path, cost of best path)
def astarSB(adjDict, coords, src_id: str, dst_id: str, avoid_rid: str=None) -> (str, bool, list, list, float):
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
            h = calc_h(neighbor_id, dst_id, coords)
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

# bidirectional A* for second-best route
def bi_AStarSB(adjDict, revAdjDict, coords, borderNodes: set, src_id: str, dst_id: str, avoid_rid: str=None, max_cost: float=None) -> (list, list, float):
    if src_id == dst_id or not coords.get(dst_id) or not coords.get(src_id):
        # print('Invalid dest')
        return 'UNREACHABLE', False, None, None, None
        
    bestPathCost = INF
    meetNode = None
    touchedBorder = False  # check if we need to defer the path because it exceeds the border

    # initial h
    h0 = calc_h(src_id, dst_id, coords)

    # info about nodes; key is id, value is Node
    # Also functions as visited nodes
    # front vs back nodes
    fnodes = defaultdict(Node)
    fnodes[src_id] = Node()
    fnodes[src_id].g = 0
    fnodes[src_id].parent_id = src_id

    bnodes = defaultdict(Node)
    bnodes[dst_id] = Node()
    bnodes[dst_id].g = 0
    bnodes[dst_id].parent_id = dst_id

    # prio queues of visitable intersections (f score, g score, id)
    src_openConns = []
    heapq.heappush(src_openConns, (h0, 0.0, src_id))

    dst_openConns = []
    heapq.heappush(dst_openConns, (h0, 0.0, dst_id))

    # iterate through both, evaluating whichever is cheaper
    while src_openConns and dst_openConns:
        # strip all stale nodes at once, preventing stalling when one side hits a dead end
        while src_openConns and src_openConns[0][1] > fnodes[src_openConns[0][2]].g:
            heapq.heappop(src_openConns)
        while dst_openConns and dst_openConns[0][1] > bnodes[dst_openConns[0][2]].g:
            heapq.heappop(dst_openConns)

        if not src_openConns or not dst_openConns:
            break

        fcost = src_openConns[0][0]
        bcost = dst_openConns[0][0]

        # get lower bound of best possible path
        lowerBound = max(fcost, bcost)

        # break on either cost being greater than the best path cost (impossible because the best path is twice as long as either path)
        # or the lower bound exceeds direct_cost + max_detour_sec
        if lowerBound >= bestPathCost:
            break

        # defer on exceedingly long paths
        if max_cost is not None and lowerBound > max_cost:
            return 'DEFERRED', touchedBorder, None, None, bestPathCost

        # eval front; else eval back
        # eval the side with less nodes to expand to
        if len(src_openConns) <= len(dst_openConns):
            _, cur_g, cur_id = heapq.heappop(src_openConns)
            
            # get neighbors
            adj = adjDict.get(cur_id, ())

            # neighbor id is the connector we are currently looking at
            for neighbor_id, road_cost, road_id in adj:
                # THIS IS THE SECOND BEST PART
                if road_id == avoid_rid and (
                    (cur_id == src_id and neighbor_id == dst_id)
                    or (cur_id == dst_id and neighbor_id == src_id)
                ):
                    continue

                # Defer paths that exit coords
                if neighbor_id in borderNodes:
                    touchedBorder = True

                if neighbor_id not in coords:
                    continue

                # calc tentative g cost of current node
                tent_g = cur_g + road_cost
                
                # check if current path is better than previous path to neighbor (or inf if none exists yet)
                tmp_nei = fnodes.get(neighbor_id)
                if tmp_nei is None or tent_g < tmp_nei.g:
                    fnodes[neighbor_id].g = tent_g
                    fnodes[neighbor_id].parent_id = cur_id
                    fnodes[neighbor_id].connected_road_id = road_id

                    # check if neighbor has been visited by the back search (found meeting point)
                    if neighbor_id in bnodes:
                        # ignore h and f because this path is technically complete now, so just add up the g scores
                        total_g = tent_g + bnodes[neighbor_id].g

                        if total_g < bestPathCost:
                            bestPathCost = total_g
                            meetNode = neighbor_id

                    # calc f cost
                    f = tent_g + calc_h(neighbor_id, dst_id, coords)

                    # instead of only pushing if the new path to the current node beats its old path,
                    # only push if the new path could beat the best path.
                    if f < bestPathCost:
                        heapq.heappush(src_openConns, (f, tent_g, neighbor_id))
        else:
            _, cur_g, cur_id = heapq.heappop(dst_openConns)

            adj = revAdjDict.get(cur_id, ())

            # anti-neighbor is a word i just invented to describe the id of a node which has the current node as a neighbor.
            # aka a backwards neighbor
            for antiNeighbor_id, road_cost, road_id in adj:
                # THIS IS THE SECOND BEST PART
                if road_id == avoid_rid and (
                    (antiNeighbor_id == src_id and cur_id == dst_id)
                    or (antiNeighbor_id == dst_id and cur_id == src_id)
                ):
                    continue
                
                # Defer paths that exit coords
                if antiNeighbor_id in borderNodes:
                    touchedBorder = True

                if antiNeighbor_id not in coords:
                    continue

                tent_g = cur_g + road_cost

                tmp_nei = bnodes.get(antiNeighbor_id)
                if tmp_nei is None or tent_g < tmp_nei.g:
                    bnodes[antiNeighbor_id].g = tent_g
                    bnodes[antiNeighbor_id].parent_id = cur_id  # parent_id is a slight misnomer; technically it's the child node of the path.
                    bnodes[antiNeighbor_id].connected_road_id = road_id
                    
                    # meeting point
                    if antiNeighbor_id in fnodes:
                        total_g = fnodes[antiNeighbor_id].g + tent_g
                        if total_g < bestPathCost:
                            bestPathCost = total_g
                            meetNode = antiNeighbor_id

                    f = tent_g + calc_h(src_id, antiNeighbor_id, coords)

                    if f < bestPathCost:
                        heapq.heappush(dst_openConns, (f, tent_g, antiNeighbor_id))

    if meetNode is None:
        # print('No path found')
        return 'UNREACHABLE', touchedBorder, None, None, None


    fwdPath, fwdRoads = getPath(fnodes, meetNode)
    bwdPath, bwdRoads = getPath(bnodes, meetNode, reverse=False)

    fullPath = fwdPath + bwdPath[1:]  # elim duplicate meetnode
    fullRoads = fwdRoads + bwdRoads
    
    # print('Path:')
    # printPathTrace(fullPath)

    return 'FOUND', touchedBorder, fullPath, fullRoads, bestPathCost
