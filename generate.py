#!/usr/bin/env python3
"""
Annual Footprint Wrapped Toolkit (年度足迹报告 & 一图流生成工具)
Supports GPX exports from 一生足迹 (StepOfMyWorld), Fog of World, and standard GPX 1.1 files.
Zero third-party dependencies required for HTML generation; uses local Chrome/Edge + optional Pillow for 2x PNG poster.
"""
import argparse
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DIR = os.path.join(SCRIPT_DIR, "templates")


def haversine(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(a)))


def parse_iso_time(t_str, tz_target):
    t_str = t_str.strip()
    if t_str.endswith("Z"):
        t_str = t_str[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(t_str)
    except ValueError:
        # Fallback strip fractional seconds
        t_str = re.sub(r"\.\d+", "", t_str)
        dt = datetime.fromisoformat(t_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz_target)


def parse_gpx(gpx_path, tz_offset=8):
    tz_target = timezone(timedelta(hours=tz_offset))
    print(f"[1/5] 正在解析 GPX 文件: {gpx_path}")
    with open(gpx_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()

    # Fast regex parser compatible with StepOfMyWorld and generic GPX 1.1
    trkpt_pat = re.compile(r'<trkpt\s+[^>]*?lat="([^"]+)"[^>]*?lon="([^"]+)"[^>]*?>(.*?)</trkpt>', re.S)
    trkpt_pat_alt = re.compile(r'<trkpt\s+[^>]*?lon="([^"]+)"[^>]*?lat="([^"]+)"[^>]*?>(.*?)</trkpt>', re.S)
    ele_pat = re.compile(r"<ele>([^<]+)</ele>")
    time_pat = re.compile(r"<time>([^<]+)</time>")
    spd_pat = re.compile(r"<speed>([^<]+)</speed>")

    pts = []
    matches = list(trkpt_pat.finditer(text))
    swapped = False
    if not matches:
        matches = list(trkpt_pat_alt.finditer(text))
        swapped = True

    for m in matches:
        lat = float(m.group(2) if swapped else m.group(1))
        lon = float(m.group(1) if swapped else m.group(2))
        body = m.group(3)
        tm = time_pat.search(body)
        if not tm:
            continue
        dt = parse_iso_time(tm.group(1), tz_target)
        em = ele_pat.search(body)
        ele = float(em.group(1)) if em else 0.0
        sm = spd_pat.search(body)
        spd = float(sm.group(1)) if sm else -1.0
        pts.append((dt, lat, lon, ele, spd))

    pts.sort(key=lambda x: x[0])
    if not pts:
        raise RuntimeError("未在 GPX 文件中解析到有效轨迹点（需包含 lat/lon/time）。")
    print(f"      共解析 {len(pts):,} 个原始轨迹点 ({pts[0][0].strftime('%Y-%m-%d')} ~ {pts[-1][0].strftime('%Y-%m-%d')})")
    return pts


def clean_glitches(raw_pts):
    cleaned = []
    removed = 0
    n = len(raw_pts)
    for i, curr in enumerate(raw_pts):
        if not cleaned:
            cleaned.append(curr)
            continue
        prev = cleaned[-1]
        d = haversine(prev[1], prev[2], curr[1], curr[2])
        dt_s = (curr[0] - prev[0]).total_seconds()
        kmh = (d / (dt_s / 3600.0)) if dt_s > 0 else (99999.0 if d > 0.05 else 0.0)
        is_glitch = False
        if d > 1.5 and kmh > 1050.0 and dt_s < 600:
            is_glitch = True
        elif d > 5.0 and kmh > 400.0 and curr[3] < 1500 and prev[3] < 1500:
            for j in range(i + 1, min(n, i + 30)):
                if (raw_pts[j][0] - prev[0]).total_seconds() > 900:
                    break
                if haversine(prev[1], prev[2], raw_pts[j][1], raw_pts[j][2]) < 3.0:
                    is_glitch = True
                    break
        if is_glitch:
            removed += 1
            continue
        cleaned.append(curr)
    print(f"[2/5] 轨迹清洗完成：保留 {len(cleaned):,} 点，自动过滤 {removed} 个 GPS 漂移跳变点")
    return cleaned, removed


def rev_geocode_nominatim(lat, lon, cache):
    key = f"{lat:.2f},{lon:.2f}"
    if key in cache:
        return cache[key]
    url = (
        f"https://nominatim.openstreetmap.org/reverse?format=jsonv2"
        f"&lat={lat:.5f}&lon={lon:.5f}&zoom=10&accept-language=zh-CN"
    )
    req = urllib.request.Request(
        url, headers={"User-Agent": "AnnualFootprintToolkit/1.0 (personal GPX summary)"}
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            j = json.loads(resp.read().decode("utf-8"))
            addr = j.get("address", {})
            country = addr.get("country", "") or "未知"
            # Clean bilingual names like "冲绳县 / 沖繩縣"
            country = country.split("/")[0].strip()
            state = (addr.get("state") or addr.get("province") or addr.get("region") or "").split("/")[0].strip()
            city = (
                addr.get("city")
                or addr.get("municipality")
                or addr.get("prefecture")
                or addr.get("county")
                or addr.get("town")
                or state
                or country
            ).split("/")[0].strip()
            county = (addr.get("county") or addr.get("city_district") or addr.get("suburb") or "").split("/")[0].strip()
            # Handle Chinese municipalities & SARs cleanly
            if country == "中国":
                for muni in ("北京市", "上海市", "天津市", "重庆市"):
                    if muni in j.get("display_name", ""):
                        state = muni
                        city = muni
                        break
                if "香港" in j.get("display_name", ""):
                    state = "香港特别行政区"
                    city = "香港"
                elif "澳门" in j.get("display_name", "") or "澳門" in j.get("display_name", ""):
                    state = "澳门特别行政区"
                    city = "澳门"
                elif not city or city.endswith(("区", "镇", "街道")):
                    # Try pulling 地级市 from display_name
                    parts = [p.strip() for p in j.get("display_name", "").split(",")]
                    for p in parts:
                        if p.endswith(("市", "自治州", "地区", "盟")) and len(p) <= 10:
                            city = p
                            break
            res = {"country": country, "province": state or country, "city": city or country, "county": county}
            cache[key] = res
            time.sleep(1.05)
            return res
    except Exception:
        return {"country": "未知", "province": "未知", "city": f"{lat:.2f},{lon:.2f}", "county": ""}


def dp_simplify(pts_list, eps=0.00018):
    if len(pts_list) <= 2:
        return pts_list
    keep = [False] * len(pts_list)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(pts_list) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a <= 1:
            continue
        x1, y1 = pts_list[a]
        x2, y2 = pts_list[b]
        dx, dy = x2 - x1, y2 - y1
        norm2 = dx * dx + dy * dy
        max_d = -1.0
        idx = -1
        for k in range(a + 1, b):
            px, py = pts_list[k]
            if norm2 == 0:
                dist = math.hypot(px - x1, py - y1)
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / norm2))
                dist = math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
            if dist > max_d:
                max_d = dist
                idx = k
        if max_d > eps and idx != -1:
            keep[idx] = True
            stack.append((a, idx))
            stack.append((idx, b))
    return [pts_list[i] for i in range(len(pts_list)) if keep[i]]


def analyze_footprint(cleaned, raw_cnt, removed_cnt, year, cache_path, offline=False, privacy=False):
    cache = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    # 1. Detect stay segments (>= 1.2h within 22km, ground)
    stays = []
    cur_start = 0
    anchor_lat, anchor_lon = cleaned[0][1], cleaned[0][2]
    for i in range(1, len(cleaned)):
        dt, lat, lon, ele, spd = cleaned[i]
        if ele > 2500 or haversine(anchor_lat, anchor_lon, lat, lon) > 22.0:
            seg = cleaned[cur_start:i]
            stays.append({
                "t0": seg[0][0], "t1": seg[-1][0],
                "dur_h": (seg[-1][0] - seg[0][0]).total_seconds() / 3600.0,
                "lat": sorted(p[1] for p in seg)[len(seg) // 2],
                "lon": sorted(p[2] for p in seg)[len(seg) // 2],
                "max_ele": max(p[3] for p in seg),
            })
            cur_start = i
            anchor_lat, anchor_lon = lat, lon
    seg = cleaned[cur_start:]
    stays.append({
        "t0": seg[0][0], "t1": seg[-1][0],
        "dur_h": (seg[-1][0] - seg[0][0]).total_seconds() / 3600.0,
        "lat": sorted(p[1] for p in seg)[len(seg) // 2],
        "lon": sorted(p[2] for p in seg)[len(seg) // 2],
        "max_ele": max(p[3] for p in seg),
    })

    sig_stays = [s for s in stays if s["dur_h"] >= 1.2 and s["max_ele"] < 2500]
    if not sig_stays:
        sig_stays = stays[:1]

    # Spatial pre-clustering at 32km before geocoding (minimizes API requests)
    raw_clusters = []
    for s in sig_stays:
        placed = False
        for c in raw_clusters:
            if haversine(c["lat"], c["lon"], s["lat"], s["lon"]) < 32.0:
                w = s["dur_h"]
                c["total_h"] += w
                c["wlat"] += s["lat"] * w
                c["wlon"] += s["lon"] * w
                c["lat"] = c["wlat"] / c["total_h"]
                c["lon"] = c["wlon"] / c["total_h"]
                c["stays"].append(s)
                placed = True
                break
        if not placed:
            raw_clusters.append({
                "lat": s["lat"], "lon": s["lon"],
                "wlat": s["lat"] * s["dur_h"], "wlon": s["lon"] * s["dur_h"],
                "total_h": s["dur_h"], "stays": [s]
            })

    print(f"[3/5] 正在逆地理编码 {len(raw_clusters)} 个停留区域（已缓存会自动跳过）...")
    cluster_geo = []
    for idx, c in enumerate(raw_clusters):
        if offline:
            g = {"country": "本地模式", "province": "", "city": f"区域{idx+1}", "county": ""}
        else:
            g = rev_geocode_nominatim(c["lat"], c["lon"], cache)
        cluster_geo.append(g)

    # Merge clusters with the same canonical city name
    city_stats = {}
    city_lookup_table = []
    for c, g in zip(raw_clusters, cluster_geo):
        cname = g["city"]
        prov = g["province"]
        country = g["country"]
        city_lookup_table.append((c["lat"], c["lon"], cname, prov, country))
        if cname not in city_stats:
            city_stats[cname] = {
                "name": cname, "province": prov, "country": country,
                "lat": c["lat"], "lon": c["lon"], "wlat": 0.0, "wlon": 0.0,
                "hours": 0.0, "visits": 0, "days_set": set()
            }
        st = city_stats[cname]
        for s in c["stays"]:
            st["hours"] += s["dur_h"]
            st["wlat"] += s["lat"] * s["dur_h"]
            st["wlon"] += s["lon"] * s["dur_h"]
            st["visits"] += 1
            cur_d, end_d = s["t0"].date(), s["t1"].date()
            while cur_d <= end_d:
                st["days_set"].add(cur_d.strftime("%Y-%m-%d"))
                cur_d += timedelta(days=1)
        if st["hours"] > 0:
            st["lat"] = st["wlat"] / st["hours"]
            st["lon"] = st["wlon"] / st["hours"]

    cities_list = []
    for cname, st in city_stats.items():
        ds = sorted(st["days_set"])
        cities_list.append({
            "name": st["name"], "province": st["province"], "country": st["country"],
            "lat": round(st["lat"], 4), "lon": round(st["lon"], 4),
            "days": len(ds), "hours": round(st["hours"], 1), "visits": st["visits"],
            "first_date": ds[0], "last_date": ds[-1],
        })
    cities_list.sort(key=lambda x: (x["days"], x["hours"]), reverse=True)

    def lookup_city(lat, lon):
        best, best_d = None, 1e9
        for clat, clon, cname, prov, country in city_lookup_table:
            d = haversine(lat, lon, clat, clon)
            if d < best_d:
                best_d = d
                best = (cname, prov, country, clat, clon)
        if best and best_d < 55.0:
            return best
        return ("途经/其他", "", "", lat, lon)

    # Inter-city journeys
    journeys = []
    for i in range(1, len(sig_stays)):
        s0, s1 = sig_stays[i - 1], sig_stays[i]
        c0 = lookup_city(s0["lat"], s0["lon"])
        c1 = lookup_city(s1["lat"], s1["lon"])
        if c0[0] == c1[0] or c0[0] == "途经/其他" or c1[0] == "途经/其他":
            continue
        dist_direct = haversine(s0["lat"], s0["lon"], s1["lat"], s1["lon"])
        if dist_direct < 25.0:
            continue
        dt_h = (s1["t0"] - s0["t1"]).total_seconds() / 3600.0
        mid_pts = [p for p in cleaned if s0["t1"] <= p[0] <= s1["t0"]]
        max_ele = max((p[3] for p in mid_pts), default=0)
        path_d, max_gap_km, max_seg_kmh = 0.0, 0.0, 0.0
        for k in range(1, len(mid_pts)):
            d = haversine(mid_pts[k - 1][1], mid_pts[k - 1][2], mid_pts[k][1], mid_pts[k][2])
            dt_s = (mid_pts[k][0] - mid_pts[k - 1][0]).total_seconds()
            path_d += d
            if d > max_gap_km:
                max_gap_km = d
            if dt_s > 60 and d > 5:
                kmh = d / (dt_s / 3600.0)
                if kmh > max_seg_kmh:
                    max_seg_kmh = kmh
        avg_kmh = dist_direct / dt_h if dt_h > 0 else 0

        if max_ele > 2800 or dist_direct > 1500 or max_gap_km > 350 or (dist_direct > 400 and avg_kmh > 340) or (c0[2] != c1[2] and dist_direct > 300):
            mode = "flight"
        elif max_seg_kmh > 165 or (dist_direct > 150 and avg_kmh > 130) or (dist_direct > 400 and max_gap_km > 25):
            mode = "hsr"
        else:
            mode = "road"

        est_km = max(dist_direct, path_d)
        if mode == "flight":
            est_km = max(dist_direct * 1.03, path_d) if max_gap_km > 200 else path_d
        elif mode == "hsr" and max_gap_km > 80:
            est_km = max(path_d, dist_direct * 1.15)

        journeys.append({
            "date": s0["t1"].strftime("%Y-%m-%d"),
            "month": s0["t1"].month,
            "t0": s0["t1"].strftime("%Y-%m-%d %H:%M"),
            "t1": s1["t0"].strftime("%Y-%m-%d %H:%M"),
            "from": c0[0], "to": c1[0],
            "from_coord": [round(s0["lat"], 4), round(s0["lon"], 4)],
            "to_coord": [round(s1["lat"], 4), round(s1["lon"], 4)],
            "dist_km": round(est_km, 1),
            "direct_km": round(dist_direct, 1),
            "dur_h": round(dt_h, 1),
            "max_ele": round(max_ele, 0),
            "max_gap_km": round(max_gap_km, 1),
            "has_gap": max_gap_km > 30.0,
            "mode": mode,
        })

    tz_ref = cleaned[0][0].tzinfo
    flight_windows = [
        (
            datetime.strptime(j["t0"], "%Y-%m-%d %H:%M").replace(tzinfo=tz_ref) - timedelta(minutes=15),
            datetime.strptime(j["t1"], "%Y-%m-%d %H:%M").replace(tzinfo=tz_ref) + timedelta(minutes=15),
        )
        for j in journeys if j["mode"] == "flight"
    ]
    hsr_windows = [
        (
            datetime.strptime(j["t0"], "%Y-%m-%d %H:%M").replace(tzinfo=tz_ref) - timedelta(minutes=15),
            datetime.strptime(j["t1"], "%Y-%m-%d %H:%M").replace(tzinfo=tz_ref) + timedelta(minutes=15),
        )
        for j in journeys if j["mode"] == "hsr"
    ]

    def in_wins(dt, wins):
        for a, b in wins:
            if a <= dt <= b:
                return True
        return False

    daily_dist = defaultdict(float)
    daily_pts = Counter()
    daily_city_votes = defaultdict(Counter)
    monthly_mode_dist = defaultdict(lambda: {"flight": 0.0, "hsr": 0.0, "ground": 0.0})
    hourly_pts = Counter()
    hourly_dist = defaultdict(float)

    ground_segments = []
    cur_seg = []
    cur_month = None
    total_flight_km = total_hsr_km = total_ground_km = 0.0

    for i, p in enumerate(cleaned):
        dt, lat, lon, ele, spd = p
        dstr = dt.strftime("%Y-%m-%d")
        m_int = dt.month
        daily_pts[dstr] += 1
        hourly_pts[dt.hour] += 1

        is_fl = (ele > 2500) or in_wins(dt, flight_windows)
        if not is_fl:
            cn = lookup_city(lat, lon)[0]
            if cn != "途经/其他":
                daily_city_votes[dstr][cn] += 1

        if i > 0:
            p0 = cleaned[i - 1]
            d = haversine(p0[1], p0[2], lat, lon)
            dt_s = (dt - p0[0]).total_seconds()
            step_fl = is_fl or (p0[3] > 2500) or in_wins(p0[0], flight_windows) or (d > 400 and dt_s < 14400)
            step_hsr = (not step_fl) and (in_wins(dt, hsr_windows) or (d > 20 and dt_s > 0 and (d / (dt_s / 3600.0)) > 155))

            daily_dist[dstr] += d
            hourly_dist[dt.hour] += d
            if step_fl:
                monthly_mode_dist[m_int]["flight"] += d
                total_flight_km += d
            elif step_hsr:
                monthly_mode_dist[m_int]["hsr"] += d
                total_hsr_km += d
            else:
                monthly_mode_dist[m_int]["ground"] += d
                total_ground_km += d

            if step_fl or d > 12.0 or (dt_s > 3600 and d > 2.0) or (cur_month is not None and m_int != cur_month):
                if len(cur_seg) >= 2:
                    ground_segments.append((cur_month, cur_seg))
                cur_seg = []
                cur_month = None

        if not is_fl:
            if not cur_seg:
                cur_month = m_int
            cur_seg.append((lat, lon))

    if len(cur_seg) >= 2:
        ground_segments.append((cur_month, cur_seg))

    # Privacy mode: skip fine street-level tracks (or heavily coarsen)
    simplified_tracks = []
    if not privacy:
        for m_int, seg in ground_segments:
            s = dp_simplify(seg, 0.00018)
            if len(s) >= 2:
                simplified_tracks.append({"m": m_int, "p": [[round(x[0], 5), round(x[1], 5)] for x in s]})

    # Calendar for target year
    is_leap = (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0))
    total_days_in_year = 366 if is_leap else 365
    calendar_days = []
    last_known_city = cities_list[0]["name"] if cities_list else "未知"
    for day_offset in range(total_days_in_year):
        d = date(year, 1, 1) + timedelta(days=day_offset)
        dstr = d.strftime("%Y-%m-%d")
        votes = daily_city_votes.get(dstr)
        if votes:
            primary_city = votes.most_common(1)[0][0]
            last_known_city = primary_city
        else:
            primary_city = last_known_city if daily_pts.get(dstr, 0) > 0 else "无记录"
        calendar_days.append({
            "d": dstr, "m": d.month, "wd": d.weekday(),
            "c": primary_city,
            "km": round(daily_dist.get(dstr, 0.0), 1),
            "pts": daily_pts.get(dstr, 0),
        })

    # Ground extremes
    ground_only = [p for p in cleaned if p[3] < 2500 and not in_wins(p[0], flight_windows)]
    if not ground_only:
        ground_only = cleaned
    north = max(ground_only, key=lambda p: p[1])
    south = min(ground_only, key=lambda p: p[1])
    east = max(ground_only, key=lambda p: p[2])
    west = min(ground_only, key=lambda p: p[2])
    hg_cands = [p for p in ground_only if p[4] < 45] or ground_only
    high_ground = max(hg_cands, key=lambda p: p[3])
    high_flight = max(cleaned, key=lambda p: p[3])
    longest_day = max(calendar_days, key=lambda x: x["km"])

    def label_ext(p):
        if offline:
            return lookup_city(p[1], p[2])[0]
        g = rev_geocode_nominatim(p[1], p[2], cache)
        parts = [x for x in (g["province"], g["city"], g["county"]) if x and x != g["country"]]
        # Deduplicate adjacent identical names
        uniq = []
        for x in parts:
            if not uniq or uniq[-1] != x:
                uniq.append(x)
        if g["country"] != "中国":
            return f"{g['country']} · {g['city']}" if g["city"] != g["country"] else g["country"]
        return " · ".join(uniq[:2]) if uniq else g["city"]

    # Save geocode cache
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    countries = sorted(set(c["country"] for c in cities_list if c["country"] and c["country"] != "未知"))
    provinces = sorted(set(c["province"] for c in cities_list if c["country"] == "中国" and c["province"]))

    # Heatmap
    heat_grid = Counter()
    for p in ground_only:
        k = (round(p[1], 3), round(p[2], 3))
        heat_grid[k] += 1
    max_h = max(heat_grid.values(), default=1)
    heat_pts = [] if privacy else [
        [k[0], k[1], round(min(1.0, math.log1p(v) / math.log1p(max_h)), 3)]
        for k, v in heat_grid.most_common(3000)
    ]

    # Auto Top 6 highlight journeys for poster (diverse months / longest inter-city)
    top_journeys = sorted(journeys, key=lambda j: j["dist_km"], reverse=True)
    poster_highlights = []
    seen_pairs = set()
    for j in top_journeys:
        pair = tuple(sorted([j["from"], j["to"]]))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        poster_highlights.append(j)
        if len(poster_highlights) >= 6:
            break
    poster_highlights.sort(key=lambda j: j["date"])

    active_days = sum(1 for x in calendar_days if x["pts"] > 0)
    return {
        "meta": {
            "year": year,
            "total_days_in_year": total_days_in_year,
            "date_start": cleaned[0][0].strftime("%Y.%m.%d"),
            "date_end": cleaned[-1][0].strftime("%Y.%m.%d"),
            "raw_points": raw_cnt,
            "cleaned_points": len(cleaned),
            "removed_glitches": removed_cnt,
            "active_days": active_days,
            "total_km": round(total_flight_km + total_hsr_km + total_ground_km, 1),
            "flight_km": round(total_flight_km, 1),
            "hsr_km": round(total_hsr_km, 1),
            "ground_km": round(total_ground_km, 1),
            "countries_count": max(1, len(countries)),
            "countries": countries,
            "provinces_count": len(provinces),
            "provinces": provinces,
            "cities_count": len(cities_list),
            "lat_span": round(north[1] - south[1], 2),
            "lon_span": round(east[2] - west[2], 2),
            "bounds": [[round(south[1], 4), round(west[2], 4)], [round(north[1], 4), round(east[2], 4)]],
            "flights_count": sum(1 for j in journeys if j["mode"] == "flight"),
            "hsr_count": sum(1 for j in journeys if j["mode"] == "hsr"),
            "privacy": privacy,
        },
        "extremes": {
            "north": {"label": "最北足迹", "place": label_ext(north), "lat": round(north[1], 5), "lon": round(north[2], 5), "date": north[0].strftime("%Y-%m-%d"), "val": f"{north[1]:.3f}°N"},
            "south": {"label": "最南足迹", "place": label_ext(south), "lat": round(south[1], 5), "lon": round(south[2], 5), "date": south[0].strftime("%Y-%m-%d"), "val": f"{south[1]:.3f}°N"},
            "east": {"label": "最东足迹", "place": label_ext(east), "lat": round(east[1], 5), "lon": round(east[2], 5), "date": east[0].strftime("%Y-%m-%d"), "val": f"{east[2]:.3f}°E"},
            "west": {"label": "最西足迹", "place": label_ext(west), "lat": round(west[1], 5), "lon": round(west[2], 5), "date": west[0].strftime("%Y-%m-%d"), "val": f"{west[2]:.3f}°E"},
            "high_ground": {"label": "最高地面海拔", "place": label_ext(high_ground), "lat": round(high_ground[1], 5), "lon": round(high_ground[2], 5), "date": high_ground[0].strftime("%Y-%m-%d"), "val": f"{high_ground[3]:.0f} m"},
            "high_flight": {"label": "最高巡航高度", "place": "高空巡航记录", "lat": round(high_flight[1], 5), "lon": round(high_flight[2], 5), "date": high_flight[0].strftime("%Y-%m-%d"), "val": f"{high_flight[3]:.0f} m"},
            "longest_day": {"label": "单日最长移动", "place": longest_day["c"], "date": longest_day["d"], "val": f"{longest_day['km']:,.0f} km"},
        },
        "cities": cities_list,
        "journeys": journeys,
        "poster_highlights": poster_highlights,
        "calendar": calendar_days,
        "monthly": [
            {
                "m": m,
                "flight": round(monthly_mode_dist[m]["flight"], 1),
                "hsr": round(monthly_mode_dist[m]["hsr"], 1),
                "ground": round(monthly_mode_dist[m]["ground"], 1),
                "total": round(monthly_mode_dist[m]["flight"] + monthly_mode_dist[m]["hsr"] + monthly_mode_dist[m]["ground"], 1),
            }
            for m in range(1, 13)
        ],
        "hourly": [{"h": h, "pts": hourly_pts[h], "km": round(hourly_dist[h], 1)} for h in range(24)],
        "tracks": simplified_tracks,
        "heat": heat_pts,
    }


def find_browser():
    sys_name = platform.system()
    candidates = []
    if sys_name == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ]
    elif sys_name == "Windows":
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env, "")
            if base:
                candidates.extend([
                    os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                    os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                ])
    else:
        candidates = ["google-chrome", "chromium", "chromium-browser", "microsoft-edge"]
    for c in candidates:
        if os.path.exists(c) or shutil.which(c):
            return c
    return None


def render_poster_png(poster_html_path, out_png_path):
    browser = find_browser()
    if not browser:
        print("      [提示] 未检测到 Chrome/Edge，已保留 poster.html，可手动打开截图导出。")
        return False
    raw_png = out_png_path + ".raw.png"
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        "--force-device-scale-factor=2",
        "--window-size=1080,2520",
        "--virtual-time-budget=12000",
        f"--screenshot={raw_png}",
        f"file://{os.path.abspath(poster_html_path)}",
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # Optional Pillow auto-crop
    try:
        from PIL import Image
        im = Image.open(raw_png).convert("RGB")
        w, h = im.size
        px = im.load()
        bg_r, bg_g, bg_b = px[0, h - 1]
        last_y = h - 1
        for y in range(h - 1, 0, -1):
            for x in range(40, w - 40, 8):
                r, g, b = px[x, y]
                if abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b) > 20:
                    last_y = y
                    break
            if last_y == y:
                break
        crop_h = min(h, last_y + 80)
        im.crop((0, 0, w, crop_h)).save(out_png_path, "PNG", optimize=True)
        os.remove(raw_png)
    except Exception:
        shutil.move(raw_png, out_png_path)
    return True


def main():
    parser = argparse.ArgumentParser(description="从 GPX 生成年度足迹交互报告与超清一图流海报")
    parser.add_argument("gpx", help="GPX 文件路径（如 2026.01.01-2026.12.31.gpx）")
    parser.add_argument("-o", "--out", default=None, help="输出目录（默认在 GPX 同级创建 footprint_output）")
    parser.add_argument("--year", type=int, default=None, help="报告年份（默认自动从数据识别）")
    parser.add_argument("--title", default=None, help="自定义主标题（默认：<年份> 年度足迹）")
    parser.add_argument("--tz", type=float, default=8.0, help="目标时区 UTC 偏移小时（默认 +8）")
    parser.add_argument("--privacy", action="store_true", help="隐私模式：隐藏街道级轨迹与热力图，仅展示城市与跨城航线")
    parser.add_argument("--offline", action="store_true", help="离线模式：跳过逆地理编码请求")
    parser.add_argument("--no-poster", action="store_true", help="仅生成交互式网页，不渲染 PNG 一图流")
    args = parser.parse_args()

    gpx_path = os.path.abspath(args.gpx)
    if not os.path.exists(gpx_path):
        print(f"错误：找不到文件 {gpx_path}")
        sys.exit(1)

    out_dir = os.path.abspath(args.out) if args.out else os.path.join(os.path.dirname(gpx_path), "footprint_output")
    os.makedirs(out_dir, exist_ok=True)

    raw_pts = parse_gpx(gpx_path, tz_offset=args.tz)
    cleaned, removed_cnt = clean_glitches(raw_pts)

    # Infer dominant year
    year = args.year or Counter(p[0].year for p in cleaned).most_common(1)[0][0]
    title = args.title or f"{year} 年度足迹"

    cache_path = os.path.join(out_dir, "geocode_cache.json")
    report_data = analyze_footprint(
        cleaned, len(raw_pts), removed_cnt, year, cache_path, offline=args.offline, privacy=args.privacy
    )
    report_data["meta"]["title"] = title
    data_str = json.dumps(report_data, ensure_ascii=False, separators=(",", ":"))

    print("[4/5] 正在生成单文件交互式年度报告...")
    with open(os.path.join(TEMPLATE_DIR, "report_template.html"), "r", encoding="utf-8") as f:
        rep_tpl = f.read()
    rep_out = os.path.join(out_dir, f"{year}-年度足迹报告.html")
    with open(rep_out, "w", encoding="utf-8") as f:
        f.write(rep_tpl.replace("__REPORT_DATA__", data_str))
    print(f"      已生成：{rep_out} ({os.path.getsize(rep_out)/1024/1024:.2f} MB)")

    if not args.no_poster:
        print("[5/5] 正在渲染 2× 超清一图流海报...")
        with open(os.path.join(TEMPLATE_DIR, "poster_template.html"), "r", encoding="utf-8") as f:
            pos_tpl = f.read()
        pos_html = os.path.join(out_dir, ".poster_tmp.html")
        with open(pos_html, "w", encoding="utf-8") as f:
            f.write(pos_tpl.replace("__REPORT_DATA__", data_str))
        pos_png = os.path.join(out_dir, f"{year}-年度足迹一图流.png")
        ok = render_poster_png(pos_html, pos_png)
        if ok:
            try:
                os.remove(pos_html)
            except OSError:
                pass
            print(f"      已生成：{pos_png} ({os.path.getsize(pos_png)/1024/1024:.2f} MB)")

    print("\n✅ 全部完成！输出目录：", out_dir)


if __name__ == "__main__":
    main()
