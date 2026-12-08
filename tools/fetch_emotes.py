"""Download popular Roblox marketplace emotes (their animation data) as learning material.
Saves <out>/<emoteId>.rbxm plus index.json (id, name, creator, animation id, class)."""
import json, re, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import rbxm

UA = {"User-Agent": "Mozilla/5.0"}


def get(url, binary=False, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                d = r.read()
                if d[:2] == b"\x1f\x8b":
                    import gzip
                    d = gzip.decompress(d)
                return d if binary else json.loads(d)
        except Exception as e:  # noqa: BLE001
            err = e; time.sleep(1.5 * (i + 1))
    raise err


def search(sort, limit=120, creator=""):
    ids, cursor = [], ""
    while len(ids) < limit:
        u = (f"https://catalog.roblox.com/v1/search/items?category=AvatarAnimations&subcategory=EmoteAnimations&limit=120&sortType={sort}"
             + (f"&CreatorName={creator}&CreatorType=User" if creator else "") + (f"&cursor={cursor}" if cursor else ""))
        d = get(u)
        ids += [x["id"] for x in d.get("data", []) if x.get("itemType") == "Asset"]
        cursor = d.get("nextPageCursor")
        if not cursor:
            break
    return ids[:limit]


def anim_ids(insts):
    out = []
    for i in insts:
        a = i.props.get("AnimationId")
        if isinstance(a, str):
            m = re.search(r"(\d{5,})", a)
            if m:
                out.append(int(m.group(1)))
    return out


def main(out, n=80):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    idx_p = out / "index.json"
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else {}
    ids = []
    for sort, cr in ((1, ""), (2, ""), (0, ""), (1, "Roblox"), (2, "Roblox"), (3, "Roblox")):
        for x in search(sort, n if not cr else 240, cr):
            if x not in ids:
                ids.append(x)
    print(len(ids), "emote ids")
    for eid in ids:
        if str(eid) in idx and ("error" not in idx[str(eid)] or "401" in idx[str(eid)]["error"]):
            continue
        try:
            info = get(f"https://economy.roblox.com/v2/assets/{eid}/details")
            ins = rbxm.read(get(f"https://assetdelivery.roblox.com/v1/asset/?id={eid}", binary=True))
            aids = anim_ids(ins)
            if not aids:
                idx[str(eid)] = {"name": info.get("Name"), "error": "no AnimationId"}; continue
            raw = get(f"https://assetdelivery.roblox.com/v1/asset/?id={aids[0]}", binary=True)
            (out / f"{eid}.rbxm").write_bytes(raw)
            a = rbxm.read(raw)
            root = [i for i in a if i.parent is None]
            idx[str(eid)] = {"name": info.get("Name"), "creator": (info.get("Creator") or {}).get("Name"),
                             "sales": info.get("Sales"), "anim": aids[0], "class": root[0].cls if root else None,
                             "created": info.get("Created")}
            print(eid, idx[str(eid)]["name"], "|", idx[str(eid)]["creator"], "|", idx[str(eid)]["class"], flush=True)
        except Exception as e:  # noqa: BLE001
            idx[str(eid)] = {"error": str(e)[:120]}
            print(eid, "ERR", str(e)[:100], flush=True)
        idx_p.write_text(json.dumps(idx, indent=1))
        time.sleep(0.3)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 80)
