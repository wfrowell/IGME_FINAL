## Realizations:
- There are no connectors at division borders, so segments can continue straight through
- Any segment less than at least 300m is likely skippable
    - not true because of exits/ramps
    - can filter to 300m except ramps which have no length min (MAYBE???????)
- I need to somehow join segments with connectors that have driveways/dead ends
- safe to eliminate residential class roads, if they aren't a dead end they're unlikely to run very far without another connection
    - eliminates dead ends by proxy?
- I can consider directionality of intersections by considering whether they are connected at 0 or 1 to the road they're connected to, BUT only if there is an access restriction listed in the road.
- I can try to join the roads on the intersections at each of their ends.
    - In practice, this would probably be done by querying the connectors where they are at 0 on a road and then joining that on the next valid 1 connector when following each of their connected roads
    - valid means non-residential, and connects to a road in a valid direction
        - i.e. is not a 1 when the road it connects to is denied backwards
    - I would have to sort of recursively select until I find a valid intersection? this may be something to do in python
- Within A*, there is definitely still the possibility of dead ends being calculated, but it's fine to calculate those because it should end up being a loop. At this point, that and other such edge cases should simply be excluded from results during post-analysis.


## Times
- US:
    - Road generation: 15 mins 15 secs
    - Intersection generation: 33 mins 48 secs
    - A* SB search: ~3 hrs
- Maryland:
    - Road generation:
    - Intersection generation:
    - A* SB search: 
- Texas: 
    - Road generation:
    - Intersection generation:
    - A* SB search:

POST-PATCHING
- US:
    - Road generation: 12 mins 18 secs
    - Intersection generation: 47 mins 13 secs
    - A* SB search: 
- Maryland:
    - Road generation: 24.46 secs
    - Intersection generation: 13.686 secs
    - A* SB search: 152.4 + 25.1 secs
- Texas: 
    - Road generation: 67.29 secs
    - Intersection generation: 76 secs
    - A* SB search: 435 + 71 secs