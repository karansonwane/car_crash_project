"""Polyhaven (CC0, free) se assets download karta hai. Blender ki zaroorat nahi.
   python scripts/01_download_assets.py
"""
import json, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "assets.json").read_text())
RES = CFG.get("resolution", "2k")
API = "https://api.polyhaven.com/"
HEADERS = {"User-Agent": "car-crash-project/2.0"}
_listing = {}


def get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def download(url, dest: Path):
    if dest.exists() and dest.stat().st_size > 0:
        print("  skip:", dest.name)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 16):
            f.write(chunk)
    print("  ok:", dest.relative_to(ROOT))


def pick_res(d):
    if RES in d:
        return d[RES]
    return d[sorted(d, key=lambda s: int(s[:-1]))[-1]]


def resolve(kind, aid):
    """ID polyhaven pe hai to wahi, warna pehle word se milta-julta sabse popular asset."""
    if kind not in _listing:
        try:
            _listing[kind] = get_json(f"{API}assets?t={kind}")
        except Exception as e:
            print("  (listing fail, ID as-is use kar raha hoon):", e)
            _listing[kind] = {}
    lst = _listing[kind]
    if not lst or aid in lst:
        return aid
    token = aid.split("_")[0]
    cands = [k for k in lst if token in k]
    if not cands:
        return aid
    cands.sort(key=lambda k: -lst[k].get("download_count", 0))
    print(f"  '{aid}' nahi mila -> '{cands[0]}' use kar raha hoon")
    return cands[0]


def get_hdri(aid):
    aid = resolve("hdris", aid)
    data = get_json(f"{API}files/{aid}")
    download(pick_res(data["hdri"])["hdr"]["url"], ROOT / "assets/hdri" / f"{aid}.hdr")


def get_texture(aid):
    aid = resolve("textures", aid)
    data = get_json(f"{API}files/{aid}")
    for key in ("Diffuse", "nor_gl", "Rough", "Displacement"):
        if key in data:
            fmt = pick_res(data[key])
            ext = "jpg" if "jpg" in fmt else ("png" if "png" in fmt else list(fmt)[0])
            download(fmt[ext]["url"], ROOT / "assets/textures" / aid / f"{aid}_{key}.{ext}")


def get_model(aid):
    aid = resolve("models", aid)
    data = get_json(f"{API}files/{aid}")
    fmt = pick_res(data["gltf"])["gltf"]
    base = ROOT / "assets/models" / aid
    download(fmt["url"], base / Path(fmt["url"]).name)
    for rel, info in fmt.get("include", {}).items():
        download(info["url"], base / rel)


def safe(fn, aid):
    print(f"[{fn.__name__}] {aid}")
    try:
        fn(aid)
    except Exception as e:
        print(f"  !! fail: {e}")


if __name__ == "__main__":
    for a in CFG["hdris"]:
        safe(get_hdri, a)
    for a in CFG["textures"].values():
        safe(get_texture, a)
    for group in CFG["models"].values():
        for a in group:
            safe(get_model, a)
    print("\nDone. Ab: python run.py build")
