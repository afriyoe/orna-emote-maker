"""Minimal reader for Roblox binary model files (.rbxm, what the asset server returns for animations).
Reads instances, their names/classes, parent links and the property types needed for animations:
String, Bool, Int32, Float32, Float64, Enum, Vector3, CFrame, Referent. Other properties are skipped.
Only for learning from animations (KeyframeSequence / CurveAnimation)."""
from __future__ import annotations

import struct
import sys

import numpy as np

try:
    import lz4.block as _lz4
except ImportError:  # pragma: no cover
    _lz4 = None

SPECIAL_ROT = {
    0x02: [1, 0, 0, 0, 1, 0, 0, 0, 1], 0x03: [1, 0, 0, 0, 0, -1, 0, 1, 0], 0x05: [1, 0, 0, 0, -1, 0, 0, 0, -1],
    0x06: [1, 0, 0, 0, 0, 1, 0, -1, 0], 0x07: [0, 1, 0, 1, 0, 0, 0, 0, -1], 0x09: [0, 0, 1, 1, 0, 0, 0, 1, 0],
    0x0a: [0, -1, 0, 1, 0, 0, 0, 0, 1], 0x0c: [0, 0, -1, 1, 0, 0, 0, -1, 0], 0x0d: [0, 1, 0, 0, 0, 1, 1, 0, 0],
    0x0e: [0, 0, -1, 0, 1, 0, 1, 0, 0], 0x10: [0, -1, 0, 0, 0, -1, 1, 0, 0], 0x11: [0, 0, 1, 0, -1, 0, 1, 0, 0],
    0x14: [-1, 0, 0, 0, 1, 0, 0, 0, -1], 0x15: [-1, 0, 0, 0, 0, 1, 0, 1, 0], 0x17: [-1, 0, 0, 0, -1, 0, 0, 0, 1],
    0x18: [-1, 0, 0, 0, 0, -1, 0, -1, 0], 0x19: [0, 1, 0, -1, 0, 0, 0, 0, 1], 0x1b: [0, 0, -1, -1, 0, 0, 0, 1, 0],
    0x1c: [0, -1, 0, -1, 0, 0, 0, 0, -1], 0x1e: [0, 0, 1, -1, 0, 0, 0, -1, 0], 0x1f: [0, 1, 0, 0, 0, -1, -1, 0, 0],
    0x20: [0, 0, 1, 0, 1, 0, -1, 0, 0], 0x22: [0, -1, 0, 0, 0, 1, -1, 0, 0], 0x23: [0, 0, -1, 0, -1, 0, -1, 0, 0],
}


class Inst:
    def __init__(self, ref, cls):
        self.ref, self.cls = ref, cls
        self.props: dict = {}
        self.parent = None
        self.children: list = []

    @property
    def name(self):
        return self.props.get("Name", "")

    def __repr__(self):
        return f"{self.cls}({self.name!r})"


def _deinterleave(b: bytes, n: int, width: int = 4) -> np.ndarray:
    a = np.frombuffer(b[:n * width], np.uint8).reshape(width, n).T.copy()   # byte planes -> rows
    return a.view(">u4" if width == 4 else ">u8").reshape(n)


def _ints(b, n):
    u = _deinterleave(b, n).astype(np.int64)
    return (u >> 1) ^ -(u & 1)


def _floats(b, n):
    u = _deinterleave(b, n).astype(np.uint32)
    u = ((u >> 1) | (u << 31)) & 0xFFFFFFFF
    return u.astype(np.uint32).view(np.float32).astype(float)


def _refs(b, n):
    return np.cumsum(_ints(b, n))


def _strings(b, n):
    out, o = [], 0
    for _ in range(n):
        ln = struct.unpack_from("<I", b, o)[0]; o += 4
        out.append(b[o:o + ln]); o += ln
    return out, o


def read(data: bytes) -> list[Inst]:
    assert data[:8] == b"<roblox!", "not a binary roblox file"
    o = 8 + 6 + 2
    n_cls, n_inst = struct.unpack_from("<ii", data, o); o += 8 + 8
    classes, insts = {}, {}
    while o < len(data):
        name = data[o:o + 4]; clen, ulen = struct.unpack_from("<II", data, o + 4); o += 16
        if clen:
            raw = data[o:o + clen]; o += clen
            if raw[:4] == b"\x28\xb5\x2f\xfd":
                import zstandard
                body = zstandard.ZstdDecompressor().decompress(raw, max_output_size=ulen)
            else:
                body = _lz4.decompress(raw, uncompressed_size=ulen)
        else:
            body = data[o:o + ulen]; o += ulen
        if name == b"INST":
            cid, = struct.unpack_from("<I", body, 0)
            cl = struct.unpack_from("<I", body, 4)[0]; cname = body[8:8 + cl].decode()
            p = 8 + cl + 1; cnt = struct.unpack_from("<I", body, p)[0]; p += 4
            refs = _refs(body[p:], cnt)
            classes[cid] = (cname, list(refs))
            for r in refs:
                insts[int(r)] = Inst(int(r), cname)
        elif name == b"PROP":
            cid, = struct.unpack_from("<I", body, 0)
            pl = struct.unpack_from("<I", body, 4)[0]; pname = body[8:8 + pl].decode(errors="replace")
            t = body[8 + pl]; v = body[9 + pl:]
            cname, refs = classes[cid]; n = len(refs)
            vals = None
            try:
                if t == 0x01:
                    s, _ = _strings(v, n); vals = [x.decode("utf-8", "replace") if pname not in ("ValuesAndTimes", "AttributesSerialize") else x for x in s]
                elif t == 0x02:
                    vals = [bool(x) for x in v[:n]]
                elif t == 0x03:
                    vals = list(_ints(v, n))
                elif t == 0x04:
                    vals = list(_floats(v, n))
                elif t == 0x05:
                    vals = list(struct.unpack_from(f"<{n}d", v, 0))
                elif t == 0x12:
                    vals = list(_deinterleave(v, n).astype(int))
                elif t == 0x0E:
                    x, y, z = _floats(v, n), _floats(v[4 * n:], n), _floats(v[8 * n:], n)
                    vals = [np.array([x[i], y[i], z[i]]) for i in range(n)]
                elif t == 0x10:
                    rots, p = [], 0
                    for _ in range(n):
                        rid = v[p]; p += 1
                        if rid == 0:
                            rots.append(np.array(struct.unpack_from("<9f", v, p)).reshape(3, 3)); p += 36
                        else:
                            rots.append(np.array(SPECIAL_ROT.get(rid, SPECIAL_ROT[2]), float).reshape(3, 3))
                    x, y, z = _floats(v[p:], n), _floats(v[p + 4 * n:], n), _floats(v[p + 8 * n:], n)
                    vals = [(np.array([x[i], y[i], z[i]]), rots[i]) for i in range(n)]
                elif t == 0x13:
                    vals = list(_refs(v, n))
            except Exception:   # noqa: BLE001 - unknown layout: skip this property
                vals = None
            if vals is not None:
                for r, val in zip(refs, vals):
                    insts[int(r)].props[pname] = val
        elif name == b"PRNT":
            cnt = struct.unpack_from("<I", body, 1)[0]
            ch = _refs(body[5:], cnt); pa = _refs(body[5 + 4 * cnt:], cnt)
            for c, p in zip(ch, pa):
                c, p = int(c), int(p)
                if p >= 0 and p in insts and c in insts:
                    insts[c].parent = insts[p]; insts[p].children.append(insts[c])
        elif name == b"END\x00":
            break
    return list(insts.values())


def tree(insts, depth=3):
    roots = [i for i in insts if i.parent is None]
    lines = []
    def walk(i, d):
        if d > depth:
            return
        lines.append("  " * d + repr(i) + " " + ", ".join(f"{k}={v if not isinstance(v,(bytes,tuple,np.ndarray)) else type(v).__name__}" for k, v in i.props.items() if k not in ("Name",))[:160])
        for c in i.children[:12]:
            walk(c, d + 1)
    for r in roots:
        walk(r, 0)
    return "\n".join(lines)


if __name__ == "__main__":
    ins = read(open(sys.argv[1], "rb").read())
    print(len(ins), "instances"); print(tree(ins, int(sys.argv[2]) if len(sys.argv) > 2 else 3))
