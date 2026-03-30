def find_adjacent_seats(available_seats, group_size):
    """Find consecutive seat numbers for group booking"""
    if not available_seats or len(available_seats) < group_size:
        return None
    
    available_seats.sort()
    
    for i in range(len(available_seats) - group_size + 1):
        block = available_seats[i:i + group_size]
        # Check if seats are consecutive
        if block[-1] - block[0] == group_size - 1:
            return block
    
    return None

def find_adjacent_clusters_for_map(available_seats, group_size):
    """Find all available clusters for interactive map display"""
    if not available_seats or len(available_seats) < group_size:
        return []
    
    available_seats.sort()
    clusters = []
    i = 0
    
    while i <= len(available_seats) - group_size:
        block = available_seats[i:i + group_size]
        if block[-1] - block[0] == group_size - 1:
            clusters.append({
                'seats': block,
                'start': block[0],
                'end': block[-1],
                'count': len(block)
            })
            i += group_size
        else:
            i += 1
    
    return clusters

def find_best_adjacent_seats(available_seats, group_size, preference='center'):
    """Find best adjacent seats based on preference"""
    clusters = find_adjacent_clusters_for_map(available_seats, group_size)
    if not clusters:
        return None
    
    if preference == 'center':
        # Find cluster closest to middle
        middle = max(available_seats) / 2
        return min(clusters, key=lambda c: abs((c['start'] + c['end']) / 2 - middle))
    elif preference == 'aisle':
        # Prefer seats near edges (lower numbers or higher numbers)
        edge_clusters = [c for c in clusters if c['start'] <= 5 or c['end'] >= max(available_seats) - 5]
        return edge_clusters[0] if edge_clusters else clusters[0]
    else:
        return clusters[0]