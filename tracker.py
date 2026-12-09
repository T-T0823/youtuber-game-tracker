"""YouTuberの動画とSteamゲームの同時プレイ人数を1時間ごとに記録する。

GitHub Actions から1時間ごとに動く。使うのは公開されている情報だけ:
  - YouTube の各チャンネルの RSS（最新15本の公開日時と再生数）
  - Steam ストア検索（動画タイトルからゲームを探す）
  - Steam 公式 API の GetNumberOfCurrentPlayers（今の同時プレイ人数）
  - Steam ストア検索の「新作で人気」「売上上位(日本)」一覧（見張るゲームの候補）

動画が出る前の人数も比べられるように、紹介されそうな新作ゲームを前もって広く見張っておく。
"""
import csv, json, os, re, time, unicodedata, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
UA = {"User-Agent": "youtuber-game-tracker/1.0 (personal research)", "Accept-Language": "ja"}


def load(name, default):
    p = os.path.join(DATA, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)


def fetch(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read().decode("utf-8")
        except Exception:
            time.sleep(2 * (i + 1))
    return None


def append_csv(name, header, rows):
    if not rows:
        return
    p = os.path.join(DATA, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    new = not os.path.exists(p)
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerows(rows)


# ---------- 1. 動画（RSS）と再生数 ----------
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}


def read_channel(name, cid):
    xml = fetch(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}")
    if not xml:
        return []
    out = []
    for e in ET.fromstring(xml).findall("a:entry", NS):
        st = e.find("media:group/media:community/media:statistics", NS)
        out.append({"video_id": e.findtext("yt:videoId", namespaces=NS), "channel": name,
                    "title": e.findtext("a:title", namespaces=NS),
                    "published": e.findtext("a:published", namespaces=NS),
                    "views": int(st.get("views")) if st is not None else None})
    return out


# ---------- 2. 動画タイトルからゲームを探す ----------
SKIP_WORDS = re.compile(r"ピックアップ|実況|ネタバレ|製品版|再アップ|切り抜き|#\d|Part\s*\d", re.I)


def norm(s):
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[\s\-:：・!！?？.,、。'’\"“”/|()（）\[\]~〜]", "", s)


def find_game(title, overrides):
    for key, appid in overrides.items():
        if key in title:
            return appid
    cands = [c for pair in re.findall(r"【([^】]+)】|『([^』]+)』|「([^」]+)」", title) for c in pair if c]
    cands = [c.strip() for c in cands if not SKIP_WORDS.search(c)]
    for c in cands:
        for part in [c] + [p.strip() for p in re.split(r"[/|｜]", c)]:
            if len(norm(part)) < 2:
                continue
            r = fetch("https://store.steampowered.com/api/storesearch/?" +
                      urllib.parse.urlencode({"term": part, "l": "japanese", "cc": "JP"}))
            time.sleep(0.5)
            for it in (json.loads(r)["items"] if r else [])[:5]:
                a, b = norm(it["name"]), norm(part)
                if re.search(r"demo|体験版|soundtrack|サウンドトラック", it["name"], re.I):
                    continue
                if a == b or (len(b) >= 4 and (b in a or a in b)):
                    return str(it["id"])
    return None


# ---------- 3. 見張るゲームの候補（新作で人気・日本の売上上位） ----------
def store_list(filter_name, pages=4):
    ids = []
    for p in range(pages):
        r = fetch("https://store.steampowered.com/search/results/?" + urllib.parse.urlencode(
            {"filter": filter_name, "cc": "JP", "l": "japanese", "category1": "998", "json": "1",
             "start": p * 100, "count": 100, "infinite": "1"}))
        if not r:
            break
        try:
            html = json.loads(r).get("results_html", "")
        except Exception:
            break
        found = re.findall(r'data-ds-appid="(\d+)"', html)
        if not found:
            break
        ids += found
        time.sleep(1)
    return ids


def players(appid):
    r = fetch(f"https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid={appid}", tries=2)
    try:
        return appid, json.loads(r)["response"].get("player_count")
    except Exception:
        return appid, None


def main():
    cfg = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
    videos = load("videos.json", {})
    pool = load("pool.json", {})  # appid -> 最後に候補一覧で見た日 or "covered"

    # 動画と再生数
    view_rows = []
    for name, cid in cfg["channels"].items():
        for v in read_channel(name, cid):
            vid = v["video_id"]
            if vid not in videos:
                v["appid"] = find_game(v["title"], cfg.get("overrides", {}))
                v["found_at"] = NOW.isoformat()
                videos[vid] = {k: v[k] for k in ("channel", "title", "published", "appid", "found_at")}
            if v["views"] is not None:
                view_rows.append([NOW.isoformat(), vid, name, v["views"]])
            if videos[vid].get("appid"):
                pool[videos[vid]["appid"]] = "covered"
    append_csv(f"views/{NOW:%Y-%m}.csv", ["time_utc", "video_id", "channel", "views"], view_rows)

    # 候補一覧は1日1回だけ更新（日本時間 6時台）
    if NOW.hour == 21 or not any(d != "covered" for d in pool.values()):
        today = (NOW + timedelta(hours=9)).date().isoformat()
        for a in store_list("popularnew") + store_list("topsellers"):
            if pool.get(a) != "covered":
                pool[a] = today
        cutoff = ((NOW + timedelta(hours=9)).date() - timedelta(days=cfg.get("pool_keep_days", 60))).isoformat()
        pool = {a: d for a, d in pool.items() if d == "covered" or d >= cutoff}

    # 同時プレイ人数
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(players, sorted(pool)))
    # 1日1ファイル・1ゲーム1行・UTCの時刻ごとに1列（h00〜h23）にして、ファイルを小さく保つ
    p = os.path.join(DATA, "players", f"{NOW:%Y-%m-%d}.csv")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    cols = ["appid"] + [f"h{h:02d}" for h in range(24)]
    table = {}
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding="utf-8")):
            table[r["appid"]] = r
    rows = 0
    for a, n in res:
        if n is None:
            continue
        table.setdefault(a, {"appid": a})[f"h{NOW.hour:02d}"] = n
        rows += 1
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for a in sorted(table, key=int):
            w.writerow({c: table[a].get(c, "") for c in cols})

    save("videos.json", videos)
    save("pool.json", pool)
    print(f"{NOW.isoformat()} videos={len(videos)} pool={len(pool)} players_rows={rows} views_rows={len(view_rows)}")


if __name__ == "__main__":
    main()
