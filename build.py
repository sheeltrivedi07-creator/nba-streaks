"""Builds site/index.html from the latest box scores and (optionally) sportsbook lines."""
import csv, io, json, os, re, unicodedata, datetime as dt, urllib.request

BOX = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_nba_player_boxscores/player_box_2027.csv"
API = "https://api.the-odds-api.com/v4/sports/basketball_nba/events"
KEY = os.environ.get("ODDS_API_KEY")
BOOK = os.environ.get("BOOKMAKER", "draftkings")
MARKETS = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST",
           "player_points_rebounds_assists": "PRA", "player_blocks": "BLK",
           "player_steals": "STL", "player_threes": "3PM"}
SKIP_GAMES = {"401909456"}  # NBA Cup final
STATS = ["points", "rebounds", "assists", "blocks", "steals", "three_point_field_goals_made"]

def get(url):
    with urllib.request.urlopen(url, timeout=90) as r:
        return r.read().decode()

def fold(name):
    plain = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]", "", plain.lower())

def players():
    rows = sorted(csv.DictReader(io.StringIO(get(BOX))), key=lambda r: r["game_date_time"])
    out, thru = {}, ""
    for r in rows:
        if r["season_type"] != "2" or r["game_id"] in SKIP_GAMES:
            continue
        p = out.setdefault(r["athlete_id"], {"i": r["athlete_id"], "g": []})
        p["n"], p["t"] = r["athlete_display_name"], r["team_abbreviation"]
        if r["did_not_play"].lower() != "true" and r["minutes"] and r["points"]:
            d = r["game_date"]
            p["g"].append([d[5:].replace("-", "/"), r["opponent_team_abbreviation"]] + [int(float(r[s])) for s in STATS])
            thru = d
    return list(out.values()), thru

def defense():
    allowed, games = {}, {}
    for r in csv.DictReader(io.StringIO(get(BOX))):
        if r["season_type"] != "2" or r["game_id"] in SKIP_GAMES or not r["points"]:
            continue
        team, pos = r["opponent_team_abbreviation"], r["athlete_position_abbreviation"][-1:]
        games.setdefault(team, set()).add(r["game_id"])
        if pos not in "GFC" or r["did_not_play"].lower() == "true":
            continue
        v = [float(r[s] or 0) for s in STATS]
        row = [v[0], v[1], v[2], v[0] + v[1] + v[2], v[3], v[4], v[5]]
        t = allowed.setdefault(team, {p: [0] * 7 for p in "GFC"})
        t[pos] = [a + b for a, b in zip(t[pos], row)]
    return {t: {p: [round(x / len(games[t]), 1) for x in v] for p, v in d.items()} for t, d in allowed.items()}

def lines():
    if not KEY:
        return {}
    found = {}
    now = dt.datetime.now(dt.timezone.utc)
    end = (now + dt.timedelta(hours=18)).strftime("%Y-%m-%dT%H:%M:%SZ")
    markets = ",".join(list(MARKETS) + [m + "_alternate" for m in MARKETS])
    try:
        events = json.loads(get(f"{API}?apiKey={KEY}&commenceTimeTo={end}"))
    except Exception as e:
        print("Could not list games:", getattr(e, "code", type(e).__name__))
        return {}
    for ev in events:
        try:
            odds = json.loads(get(f"{API}/{ev['id']}/odds?apiKey={KEY}&bookmakers={BOOK}&markets={markets}"))
        except Exception as e:
            print("Skipped a game:", getattr(e, "code", type(e).__name__))
            continue
        for book in odds.get("bookmakers", []):
            for m in book["markets"]:
                stat = MARKETS.get(m["key"].replace("_alternate", ""))
                for o in m["outcomes"]:
                    if stat and o["name"] == "Over" and "point" in o:
                        d = found.setdefault(fold(o["description"]), {}).setdefault(stat, {})
                        d[o["point"]] = max(d.get(o["point"], 0), 0 if m["key"].endswith("_alternate") else 1)
    return {n: {s: sorted(v.items()) for s, v in x.items()} for n, x in found.items()}

def dump(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")

data, thru = players()
odds = lines()
day = dt.date.fromisoformat(thru)
stamp = dt.datetime.now(dt.timezone.utc).strftime("%b %d, %H:%M UTC")
page = open("template.html", encoding="utf-8").read()
page = page.replace("__THRU__", f"{day:%B} {day.day}, {day.year}").replace("__STAMP__", stamp)
page = page.replace("__LINES__", dump(odds)).replace("__DATA__", dump(data)).replace("__DEF__", dump(defense()))
os.makedirs("site", exist_ok=True)
open("site/index.html", "w", encoding="utf-8").write(page)
print(len(data), "players,", len(odds), "with lines, through", thru)
