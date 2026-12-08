"""Bangunan Garasi Malam bertekstur (lantai aspal, dinding beton, plafon, pilar, dinding grafiti, genangan).
Satuan = studs. X = kanan layar, Y = ke belakang (menjauhi kamera), Z = atas. Penanda Ref_O/Ref_B/Ref_R
dipakai game untuk menempatkan & menskala model hasil impor dengan tepat.
Pakai: python3 build_world.py -- /tmp/gw/GarageWorld.fbx"""
import bpy, bmesh, math, sys, random
from mathutils import Vector, Matrix

OUT = sys.argv[sys.argv.index("--") + 1]
TEX = "/tmp/gw/tex"
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
random.seed(3)


def pbr(name, prefix):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    def img(kind, non_color=False):
        i = bpy.data.images.load(f"{TEX}/{prefix}_{kind}.png")
        if non_color:
            i.colorspace_settings.name = 'Non-Color'
        i.pack()
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = i
        return t
    c = img("color"); nt.links.new(c.outputs[0], b.inputs["Base Color"])
    r = img("rough", True); nt.links.new(r.outputs[0], b.inputs["Roughness"])
    n = img("normal", True); nm = nt.nodes.new("ShaderNodeNormalMap")
    nt.links.new(n.outputs[0], nm.inputs["Color"]); nt.links.new(nm.outputs[0], b.inputs["Normal"])
    b.inputs["Metallic"].default_value = 0
    return m


def flat(name, rgb, rough=0.5):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1)
    return m


M = {
    "Floor": pbr("Asphalt", "asphalt"), "Wall": pbr("Concrete", "concrete"), "Ceiling": pbr("CeilingConcrete", "ceiling"),
    "Pillar": pbr("PillarConcrete", "pillar"),
    "Wet": flat("WetSpot", (0.03, 0.03, 0.035), 0.05), "Ref": flat("Ref", (1, 0, 1)),
}


def obj(name, bm, mat):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    ob.data.materials.append(mat)
    return ob


def box_tiled(bm, uvl, x0, x1, y0, y1, z0, z1, tile=12.0, pillar=False):
    """kotak dengan UV planar per sisi (diulang tiap `tile` studs). pillar=True: v = tinggi 0..1, u = lebar sisi 0..1."""
    v = {}
    for ix, x in enumerate((x0, x1)):
        for iy, y in enumerate((y0, y1)):
            for iz, z in enumerate((z0, z1)):
                v[(ix, iy, iz)] = (x, y, z)
    faces = [  # (4 sudut, sumbu u, sumbu v)
        ([(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)], 0, 2),   # depan (y0) menghadap kamera
        ([(1, 1, 0), (0, 1, 0), (0, 1, 1), (1, 1, 1)], 0, 2),   # belakang
        ([(0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 1, 1)], 1, 2),   # kiri
        ([(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)], 1, 2),   # kanan
        ([(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], 0, 1),   # atas
        ([(0, 1, 0), (1, 1, 0), (1, 0, 0), (0, 0, 0)], 0, 1),   # bawah
    ]
    lo = [x0, y0, z0]; hi = [x1, y1, z1]
    for corners, ua, va in faces:
        verts = [bm.verts.new(v[c]) for c in corners]
        f = bm.faces.new(verts)
        for loop, c in zip(f.loops, corners):
            p = v[c]
            if pillar:
                u = (p[ua] - lo[ua]) / max(hi[ua] - lo[ua], 1e-3)
                vv = (p[va] - lo[va]) / max(hi[va] - lo[va], 1e-3)
            else:
                u, vv = p[ua] / tile, p[va] / tile
            loop[uvl].uv = (u, vv)


def plane_uv(name, mat, x0, x1, z0, z1, y):
    bm = bmesh.new(); uvl = bm.loops.layers.uv.new()
    vs = [bm.verts.new(p) for p in ((x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1))]
    f = bm.faces.new(vs)
    for loop, uv in zip(f.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
        loop[uvl].uv = uv
    return obj(name, bm, mat)


# lantai aspal (diulang tiap 12 studs)
bm = bmesh.new(); uvl = bm.loops.layers.uv.new()
X0, X1, Y0, Y1 = -70, 70, -40, 70
step = 20
for xi in range(X0, X1, step):
    for yi in range(Y0, Y1, step):
        vs = [bm.verts.new((x, y, 0)) for x, y in ((xi, yi), (xi + step, yi), (xi + step, yi + step), (xi, yi + step))]
        f = bm.faces.new(vs)
        for loop, vt in zip(f.loops, vs):
            loop[uvl].uv = (vt.co.x / 12, vt.co.y / 12)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
obj("World_Floor", bm, M["Floor"])

# dinding & balok beton
bm = bmesh.new(); uvl = bm.loops.layers.uv.new()
box_tiled(bm, uvl, -40, -12, 24, 25.5, 0, 16)      # dinding belakang kiri (tinggi, beratap)
box_tiled(bm, uvl, -12, 44, 24, 25.5, 0, 12)       # dinding belakang tengah-kanan (pagar di atas)
box_tiled(bm, uvl, -12.2, 44, 23.8, 25.7, 12, 12.5) # tutup atas dinding
box_tiled(bm, uvl, -41.5, -40, -12, 25.5, 0, 16)   # dinding samping kiri
box_tiled(bm, uvl, -41.5, -12, 2, 3.4, 14.6, 16)   # balok depan plafon
box_tiled(bm, uvl, -41.5, -12, 12.5, 13.5, 15.0, 16) # balok tengah
obj("World_Wall", bm, M["Wall"])

bm = bmesh.new(); uvl = bm.loops.layers.uv.new()
box_tiled(bm, uvl, -41.5, -11.5, 2, 25.5, 16, 17.6)
obj("World_Ceiling", bm, M["Ceiling"])

bm = bmesh.new(); uvl = bm.loops.layers.uv.new()
for cx, cy in ((-27, 3.6), (-12.8, 22.8)):
    box_tiled(bm, uvl, cx - 1.2, cx + 1.2, cy - 1.2, cy + 1.2, 0, 16, pillar=True)
obj("World_Pillar", bm, M["Pillar"])

import json
spec = json.load(open("/tmp/gw/panels.json"))
for k, nm in (("g_orna", "World_GraffitiOrna"), ("g_skull", "World_GraffitiSkull"), ("g_tiger", "World_GraffitiTiger"), ("g_phoenix", "World_GraffitiPhoenix")):
    sp = spec[k]
    plane_uv(nm, pbr(nm, k), sp["x0"], sp["x1"], sp["z0"], sp["z1"], 23.94)
# latar kota (hanya warna; game menampilkannya tanpa terpengaruh gelapnya malam)
cm = bpy.data.materials.new("City"); cm.use_nodes = True
ci = bpy.data.images.load(f"{TEX}/city_color.png"); ci.pack()
ct = cm.node_tree.nodes.new("ShaderNodeTexImage"); ct.image = ci
cm.node_tree.links.new(ct.outputs[0], cm.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
CW = 300; CH = CW / spec["city"]["aspect"]
plane_uv("World_City", cm, -CW / 2, CW / 2, 4, 4 + CH, 150)

# genangan: bentuk tak beraturan (bukan kotak), tipis di atas aspal
WET = [(-8, -8, 2.4), (9, -4, 3.0), (-18, 0, 3.4), (17, 4, 3.4), (0, 19, 2.6), (-24, 18, 2.8), (26, -10, 4.5), (-32, -6, 3.4), (25, 20, 2.6)]
for i, (cx, cy, r) in enumerate(WET):
    bm = bmesh.new()
    n = 28
    ph = [random.uniform(0, 6.28) for _ in range(3)]
    center = bm.verts.new((cx, cy, 0.03))
    ring = []
    sx, sy = random.uniform(0.7, 1.4), random.uniform(0.6, 1.2)
    for k in range(n):
        a = 2 * math.pi * k / n
        rr = r * (1 + 0.25 * math.sin(3 * a + ph[0]) + 0.15 * math.sin(5 * a + ph[1]) + 0.08 * math.sin(9 * a + ph[2]))
        ring.append(bm.verts.new((cx + math.cos(a) * rr * sx, cy + math.sin(a) * rr * sy, 0.03)))
    for k in range(n):
        bm.faces.new((center, ring[k], ring[(k + 1) % n]))
    obj(f"Wet_{i + 1}", bm, M["Wet"])

for name, p in (("Ref_O", (0, 0, 0)), ("Ref_B", (0, 10, 0)), ("Ref_R", (10, 0, 0))):
    bm = bmesh.new()
    r = bmesh.ops.create_cube(bm, size=0.3)
    bmesh.ops.translate(bm, vec=Vector(p), verts=r["verts"])
    obj(name, bm, M["Ref"])

bpy.ops.wm.save_as_mainfile(filepath=OUT.replace(".fbx", ".blend"))
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.fbx(filepath=OUT, use_selection=True, object_types={'MESH'}, apply_unit_scale=True,
                         apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y', mesh_smooth_type='FACE',
                         path_mode='COPY', embed_textures=True)
print("DONE", [o.name for o in scene.objects][:8])
