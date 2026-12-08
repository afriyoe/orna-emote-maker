"""Pisahkan bodi bercat dari detail bertekstur (kaca, roda, gril, lampu) berdasarkan bentuk mobil.
Bodi -> CarX_Body (cat rata mengkilap, warnanya diatur game), detail -> CarX_Detail (tekstur asli Tripo).
Tekstur AI sering 'memanggang' pantulan gelap/terang di cat sehingga belang; bodi rata menghilangkannya.
Pakai: python3 split_paint.py -- in.blend out.fbx"""
import bpy, bmesh, sys, math, colorsys
import numpy as np
from mathutils import Matrix

a = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=a[0])
PAINT = {"CarA": (0.16, 0.005, 0.015), "CarB": (0.36, 0.37, 0.40)}

# buang salinan cermin lama; dibuat ulang di akhir
for o in list(bpy.data.objects):
    if o.name.startswith("Refl_"):
        bpy.data.objects.remove(o)


def base_image(mat):
    b = mat.node_tree.nodes["Principled BSDF"]
    if not b.inputs["Base Color"].is_linked:
        return None
    n = b.inputs["Base Color"].links[0].from_node
    return n.image if n.type == 'TEX_IMAGE' else None


for prefix, paint in PAINT.items():
    ob = bpy.data.objects.get(prefix + "_Body")
    if not ob:
        continue
    me = ob.data
    img = base_image(me.materials[0])
    W, H = img.size
    px = np.array(img.pixels[:], dtype=np.float32).reshape(H, W, 4)
    vs = me.vertices
    Hc = max(v.co.z for v in vs)
    hx = max(v.co.x for v in vs)
    hw = max(abs(v.co.y) for v in vs)
    L = 2 * hx
    wheel_x = [hx - 0.235 * L, -hx + 0.235 * L]
    R = 0.25 * Hc
    uv = me.uv_layers.active.data

    def tex_color(p):
        u = sum(uv[li].uv[0] for li in p.loop_indices) / p.loop_total
        v = sum(uv[li].uv[1] for li in p.loop_indices) / p.loop_total
        x = min(W - 1, max(0, int(u * W)))
        y = min(H - 1, max(0, int(v * H)))
        return px[y, x, :3]

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    body_idx = set()
    for p in me.polygons:
        c, n = p.center, p.normal
        body = True
        if c.z < 0.16 * Hc:
            body = False
        if any(math.hypot(c.x - wx, c.z - R) < R * 1.22 for wx in wheel_x) and abs(c.y) > hw - 0.42:
            body = False
        # kaca: di atas garis pinggang, permukaan miring/tegak, dan teksturnya gelap
        r, g, bcol = tex_color(p)
        h, l, s = colorsys.rgb_to_hls(float(r), float(g), float(bcol))
        dark = l < 0.12
        if c.z > 0.60 * Hc and abs(n.z) < 0.90 and c.z < 0.985 * Hc and abs(c.x) < hx - 0.5 and dark:
            body = False
        if c.z > 0.68 * Hc and abs(n.z) < 0.88 and c.z < 0.975 * Hc and abs(c.x) < hx - 0.45:
            body = False                                    # semua kaca kabin (tekstur kaca sering ikut belang)
        if c.x > hx - 0.28 and c.z < 0.60 * Hc and abs(c.y) < hw * 0.88:
            body = False
        if c.x < -hx + 0.16 and c.z < 0.72 * Hc:
            body = False
        # spoiler & spion tetap bercat; lampu kecil oranye/merah di tekstur -> detail
        if s > 0.5 and l > 0.25 and (h < 0.12 or h > 0.9) and prefix == "CarB":
            body = False
        if s > 0.6 and 0.05 < h < 0.13 and l > 0.3:
            body = False
        if body:
            body_idx.add(p.index)
    print(prefix, "bodi:", len(body_idx), "detail:", len(me.polygons) - len(body_idx))

    # bodi -> objek baru dengan cat rata
    paint_mat = bpy.data.materials.new(prefix + "Paint")
    paint_mat.use_nodes = True
    pb = paint_mat.node_tree.nodes["Principled BSDF"]
    pb.inputs["Base Color"].default_value = (*paint, 1)
    pb.inputs["Metallic"].default_value = 0.6
    pb.inputs["Roughness"].default_value = 0.18
    try:
        pb.inputs["Coat Weight"].default_value = 1.0
    except Exception:
        pass
    paint_mat.diffuse_color = (*paint, 1)
    me.materials.append(paint_mat)
    for p in me.polygons:
        p.material_index = 1 if p.index in body_idx else 0
    bpy.ops.object.select_all(action='DESELECT')
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    ob.active_material_index = 1
    bpy.ops.object.material_slot_select()
    bpy.ops.mesh.separate(type='SELECTED')
    bpy.ops.object.mode_set(mode='OBJECT')
    new = [o for o in bpy.context.selected_objects if o is not ob][0]
    ob.name = ob.data.name = prefix + "_Detail"
    new.name = new.data.name = prefix + "_Body"
    # rapikan slot material
    while len(new.data.materials) > 1:
        new.data.materials.pop(index=0)
    while len(ob.data.materials) > 1:
        ob.data.materials.pop(index=1)

final = [o for o in bpy.data.objects if o.type == 'MESH']
for o in final:
    c = o.copy()
    c.data = o.data.copy()
    c.name = c.data.name = "Refl_" + o.name
    bpy.context.scene.collection.objects.link(c)
    c.data.transform(Matrix.Scale(-1, 4, (0, 0, 1)))
    c.data.flip_normals()
out = a[1]
bpy.ops.wm.save_as_mainfile(filepath=out.replace(".fbx", ".blend"))
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.fbx(filepath=out, use_selection=True, object_types={'MESH'}, apply_unit_scale=True,
                         apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y', mesh_smooth_type='FACE',
                         path_mode='COPY', embed_textures=True)
print("DONE")
