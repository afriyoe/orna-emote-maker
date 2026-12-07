"""Ambil daftar emote dari komunitas Roblox ORNA EMOTE -> video/emotes.json (untuk dropdown dashboard).

Emote yang belum pernah terlihat diberi tanggal "firstSeen" supaya dashboard bisa menandainya BARU.
Game di Roblox membaca toko yang sama secara langsung, jadi dashboard dan game selalu sinkron.
"""
import json, os, pathlib, time, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "video" / "emotes.json"
GROUP_ID = os.environ.get("EMOTE_GROUP_ID", "595972265")        # komunitas ORNA EMOTE
CREATOR_TYPE = os.environ.get("EMOTE_CREATOR_TYPE", "2")         # 2 = komunitas/grup, 1 = user


def get(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "orna-emote-bot", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            if i == tries - 1:
                raise
            print("ulang:", e, flush=True)
            time.sleep(3 * (i + 1))


def main():
    items, cursor = [], ""
    for _ in range(20):
        q = {"Category": "12", "CreatorType": CREATOR_TYPE, "CreatorTargetId": GROUP_ID, "Limit": "30",
             "SortType": "3", "IncludeNotForSale": "true"}
        if cursor:
            q["Cursor"] = cursor
        res = get("https://catalog.roblox.com/v1/search/items/details?" + urllib.parse.urlencode(q))
        for it in res.get("data") or []:
            if it.get("itemType") == "Asset" and it.get("assetType") == 61:
                items.append({"id": it["id"], "name": it.get("name") or f"Emote {it['id']}", "price": it.get("price")})
        cursor = res.get("nextPageCursor") or ""
        if not cursor:
            break
        time.sleep(1)

    if items:  # gambar kecil
        for i in range(0, len(items), 50):
            chunk = items[i:i + 50]
            ids = ",".join(str(x["id"]) for x in chunk)
            th = get(f"https://thumbnails.roblox.com/v1/assets?assetIds={ids}&size=150x150&format=Png&isCircular=false")
            urls = {t["targetId"]: t.get("imageUrl") for t in th.get("data") or []}
            for x in chunk:
                x["thumb"] = urls.get(x["id"])

    old = {}
    if OUT.exists():
        try:
            old = {x["id"]: x for x in json.loads(OUT.read_text()).get("items", [])}
        except Exception:
            pass
    today = time.strftime("%Y-%m-%d", time.gmtime())
    for x in items:
        x["firstSeen"] = old.get(x["id"], {}).get("firstSeen") or today
    items.sort(key=lambda x: (x["firstSeen"], x["id"]), reverse=True)
    new_ids = [x["id"] for x in items if x["id"] not in old]

    if old and {k: {kk: vv for kk, vv in v.items() if kk != "thumb"} for k, v in old.items()} == \
            {x["id"]: {kk: vv for kk, vv in x.items() if kk != "thumb"} for x in items}:
        print(f"Tidak ada perubahan ({len(items)} emote).")
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"group": int(GROUP_ID), "checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "items": items}, indent=1, ensure_ascii=False))
    print(f"{len(items)} emote, baru: {new_ids}")


if __name__ == "__main__":
    main()
