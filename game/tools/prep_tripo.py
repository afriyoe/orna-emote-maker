"""Rapikan mobil hasil Tripo untuk Garasi ORNA:
- putar (depan ke +X), ukuran asli ±4.6 m, roda tepat di lantai (z=0), di tengah
- tambahkan lampu: depan (LED putih), belakang (merah), lampu bawah neon (underglow)
- salinan cermin Refl_ untuk pantulan aspal basah, tekstur ditanam di FBX (kalau tersedia)
Pakai: python3 prep_tripo.py -- out.fbx  CarA src.fbx texdir  [CarB src.fbx texdir ...]"""
import bpy, bmesh, math, sys, os
from mathutils import Vector, Matrix

args = sys.argv[sys.argv.index("--") + 1:]
OUT = args[0]
jobs = [args[i:i + 3] for i in range(1, len(args), 3)]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
LENGTH = 4.6
GLOW = {"CarA": (1, 0.05, 0.12), "CarB": (0.55, 0.12, 1)}


def emis(name, rgb, strength):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Emission Color"].default_value = (*rgb, 1)
    b.inputs["Emission Strength"].default_value = strength
    m.diffuse_color = (*rgb, 1)
    return m


def relink_textures(ob, texdir):
    if not texdir or not os.path.isdir(texdir):
        return 0
    files = {f.lower(): os.path.join(texdir, f) for f in os.listdir(texdir)}
    n = 0
    for m in ob.data.materials:
        if not (m and m.use_nodes):
            continue
        for node in m.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image:
                base = node.image.name.lower()
                cand = [p for k, p in files.items() if k.startswith(base) or os.path.splitext(k)[0] == base]
                if not cand:
                    key = base.split("_")[-1]  # basecolor / normal / roughness / metallic
                    cand = [p for k, p in files.items() if key in k]
                if cand:
                    node.image = bpy.data.images.load(cand[0])
                    node.image.pack()
                    n += 1
    return n


final = []
for prefix, src, texdir in jobs:
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=src)
    ob = [o for o in bpy.data.objects if o not in before and o.type == 'MESH'][0]
    for o in [o for o in bpy.data.objects if o not in before and o is not ob]:
        bpy.data.objects.remove(o)
    print(prefix, "tekstur:", relink_textures(ob, texdir))
    ob.data.transform(ob.matrix_world)
    ob.matrix_world = Matrix.Identity(4)
    ob.data.transform(Matrix.Rotation(math.pi / 2, 4, 'Z'))       # depan (-Y) -> +X
    vs = [v.co for v in ob.data.vertices]
    mn = Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs)))
    mx = Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs)))
    s = LENGTH / (mx.x - mn.x)
    ob.data.transform(Matrix.Scale(s, 4) @ Matrix.Translation(-Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z))))
    for p in ob.data.polygons:
        p.use_smooth = True
    ob.name = ob.data.name = prefix + "_Body"
    vs = [v.co.copy() for v in ob.data.vertices]
    hx = max(v.x for v in vs)
    hw = max(v.y for v in vs)
    H = max(v.z for v in vs)

    def front_x(y, z0, z1, sign=1):
        band = [v.x * sign for v in vs if abs(v.y - y) < 0.07 and z0 < v.z < z1]
        return sign * max(band) if band else sign * hx

    # lampu depan: cari permukaan paling depan di ketinggian lampu
    hb = bmesh.new()
    for side in (-1, 1):
        y = side * hw * 0.68
        zb = [v.z for v in vs if v.x > hx - 0.45 and abs(v.y - y) < 0.08]
        z = 0.48 * H if not zb else min(max(zb) - 0.12, 0.62 * H)
        x = front_x(y, z - 0.05, z + 0.05)
        for k, dy in enumerate((-0.09, 0.09)):
            r = bmesh.ops.create_uvsphere(hb, u_segments=12, v_segments=8, radius=1)
            bmesh.ops.transform(hb, matrix=Matrix.Translation((x - 0.03, y + dy, z)) @ Matrix.Diagonal((0.035, 0.065, 0.05, 1)), verts=r["verts"])
    head = bpy.data.objects.new(prefix + "_Head", bpy.data.meshes.new(prefix + "_Head"))
    hb.to_mesh(head.data); hb.free()
    head.data.materials.append(emis(prefix + "LED", (1, 0.96, 0.88), 12))
    # lampu belakang
    tb = bmesh.new()
    for side in (-1, 1):
        y = side * hw * 0.70
        zb = [v.z for v in vs if v.x < -hx + 0.45 and abs(v.y - y) < 0.08]
        z = 0.55 * H if not zb else min(max(zb) - 0.13, 0.66 * H)
        x = front_x(y, z - 0.05, z + 0.05, sign=-1)
        r = bmesh.ops.create_cube(tb, size=1)
        bmesh.ops.transform(tb, matrix=Matrix.Translation((x + 0.02, y, z)) @ Matrix.Diagonal((0.03, 0.30, 0.06, 1)), verts=r["verts"])
    tail = bpy.data.objects.new(prefix + "_Tail", bpy.data.meshes.new(prefix + "_Tail"))
    tb.to_mesh(tail.data); tb.free()
    tail.data.materials.append(emis(prefix + "Tail", (1, 0.03, 0.05), 10))
    # neon bawah: strip samping + depan + belakang (sedikit di dalam bodi, dekat lantai)
    gb = bmesh.new()
    for side in (-1, 1):
        r = bmesh.ops.create_cube(gb, size=1)
        bmesh.ops.transform(gb, matrix=Matrix.Translation((0, side * (hw - 0.10), 0.09)) @ Matrix.Diagonal((LENGTH * 0.62, 0.03, 0.015, 1)), verts=r["verts"])
    for x in (hx - 0.35, -hx + 0.35):
        r = bmesh.ops.create_cube(gb, size=1)
        bmesh.ops.transform(gb, matrix=Matrix.Translation((x, 0, 0.09)) @ Matrix.Diagonal((0.03, hw * 1.5, 0.015, 1)), verts=r["verts"])
    glow = bpy.data.objects.new(prefix + "_Glow", bpy.data.meshes.new(prefix + "_Glow"))
    gb.to_mesh(glow.data); gb.free()
    glow.data.materials.append(emis(prefix + "Under", GLOW.get(prefix, (1, 0.1, 0.2)), 10))
    for o in (head, tail, glow):
        scene.collection.objects.link(o)
    tris = sum(len(p.vertices) - 2 for p in ob.data.polygons)
    if tris > 19500:   # batas Roblox 20.000 segitiga per mesh
        m = ob.modifiers.new("dec", 'DECIMATE'); m.ratio = 19000 / tris
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.modifier_apply(modifier=m.name)
    print(prefix, "segitiga:", sum(len(p.vertices) - 2 for p in ob.data.polygons), "ukuran:", round(LENGTH, 2), round(2 * hw, 2), round(H, 2))
    final += [ob, head, tail, glow]

for ob in list(final):
    c = ob.copy(); c.data = ob.data.copy()
    c.name = c.data.name = "Refl_" + ob.name
    scene.collection.objects.link(c)
    c.data.transform(Matrix.Scale(-1, 4, (0, 0, 1)))
    c.data.flip_normals()

bpy.ops.wm.save_as_mainfile(filepath=os.path.splitext(OUT)[0] + ".blend")
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.fbx(filepath=OUT, use_selection=True, object_types={'MESH'}, apply_unit_scale=True,
                         apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y', mesh_smooth_type='FACE',
                         path_mode='COPY', embed_textures=True)
print("DONE")
