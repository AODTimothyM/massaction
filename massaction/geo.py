"""Geometry + walk-order helpers (pure Python, no GIS deps needed on the Pi)."""
import json
import math
import re


def point_in_polygon(lng, lat, ring):
    """Ray casting. ring = [[lng, lat], ...]."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def polygon_rings(geojson):
    """Accepts a Feature, Polygon or MultiPolygon (as dict or str); returns outer rings."""
    g = json.loads(geojson) if isinstance(geojson, str) else geojson
    if g.get("type") == "Feature":
        g = g["geometry"]
    if g["type"] == "Polygon":
        return [g["coordinates"][0]]
    if g["type"] == "MultiPolygon":
        return [p[0] for p in g["coordinates"]]
    raise ValueError("Turf must be a polygon")


def bbox(rings):
    xs = [p[0] for r in rings for p in r]
    ys = [p[1] for r in rings for p in r]
    return min(xs), min(ys), max(xs), max(ys)


def in_turf(lng, lat, rings):
    return any(point_in_polygon(lng, lat, r) for r in rings)


def household_key(number, street, city):
    norm = lambda s: re.sub(r"\s+", " ", (s or "").strip().upper())
    return f"{norm(number)} {norm(street)}|{norm(city)}"


def _house_num(s):
    m = re.match(r"\d+", s or "")
    return int(m.group()) if m else 0


def _dist(a, b):
    # equirectangular approximation is plenty at neighborhood scale
    x = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(x, b[1] - a[1])


def walk_order(voters):
    """Order voters the way a canvasser walks: street by street (nearest next street),
    up the odd side and back down the even side, units together.
    `voters` are dict-like with street_name, street_number, unit, lat, lng."""
    streets = {}
    for v in voters:
        key = ((v["street_name"] or "").upper(), (v["city"] or "").upper())
        streets.setdefault(key, []).append(v)

    def centroid(vs):
        pts = [(v["lng"], v["lat"]) for v in vs if v["lat"] is not None]
        if not pts:
            return None
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

    cents = {k: centroid(vs) for k, vs in streets.items()}
    remaining = sorted(streets)
    ordered_keys = []
    located = [k for k in remaining if cents[k]]
    if located:
        # start at the westernmost street, then hop to the nearest unvisited one
        cur = min(located, key=lambda k: cents[k][0])
        while located:
            ordered_keys.append(cur)
            located.remove(cur)
            if located:
                cur = min(located, key=lambda k: _dist(cents[ordered_keys[-1]], cents[k]))
    ordered_keys += [k for k in remaining if not cents[k]]

    out = []
    for k in ordered_keys:
        vs = streets[k]
        unit = lambda v: (v["unit"] or "")
        odd = sorted((v for v in vs if _house_num(v["street_number"]) % 2 == 1),
                     key=lambda v: (_house_num(v["street_number"]), unit(v), v["last_name"] or ""))
        even = sorted((v for v in vs if _house_num(v["street_number"]) % 2 == 0),
                      key=lambda v: (-_house_num(v["street_number"]), unit(v), v["last_name"] or ""))
        out.extend(odd + even)
    return out


def age_from_birth_year(year):
    from datetime import date
    return date.today().year - int(year) if year else None
