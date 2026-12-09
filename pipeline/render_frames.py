"""Render the animated rig to PNG frames with Blender Workbench (runs as its own process).

Uses the rig's own test texture (FRONT / BACK / R / L / F ... in colours) so it is easy to see
which side of the body faces the camera, on a dark background with a floor and soft shadow.
"""
from __future__ import annotations

import argparse
import os
import math
import sys
from pathlib import Path

import bpy


def setup_scene(width: int, height: int, angle: float = 0.0, transparent: bool = False, tight: bool = False):
    sc = bpy.context.scene
    for o in bpy.data.objects:
        if o.name.startswith("WGT") or o.type == "ARMATURE":
            o.hide_render = True
    # camera: front view, character fills ~60% of the frame height
    cam = bpy.data.objects.new("PreviewCam", bpy.data.cameras.new("PreviewCam"))
    sc.collection.objects.link(cam)
    dist, cz = (14.5, 2.65) if tight else (21.0, 3.3)
    # taller bodies (Rthro) get a camera further away, so every rig fills the frame the same way
    body = [o for o in bpy.data.objects if o.type == "MESH" and o.parent is not None and o.parent.type == "ARMATURE"]
    top = max((max((o.matrix_world @ v.co).z for v in o.data.vertices) for o in body), default=5.1)
    k = max(0.8, top / 5.1)
    dist, cz = dist * k, cz * k
    a = math.radians(angle)                      # 0 = front, 180 = back, around the character
    cam.location = (dist * math.sin(a), dist * math.cos(a), cz)
    cam.rotation_euler = (math.radians(90), 0, math.radians(180) - a)
    cam.data.lens = 50
    cam.data.sensor_fit = "VERTICAL"
    sc.camera = cam
    if not transparent:  # floor with a soft colour
        bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 0))
        floor = bpy.context.active_object
        floor.name = "PreviewFloor"
        mat = bpy.data.materials.new("PreviewFloorMat")
        mat.diffuse_color = (0.16, 0.17, 0.2, 1.0)
        floor.data.materials.append(mat)
    # workbench look
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = width; sc.render.resolution_y = height
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = transparent
    sh = sc.display.shading
    sh.light = "STUDIO"
    textured = any(n.type == "TEX_IMAGE" for m in bpy.data.materials if m.use_nodes and m.node_tree
                   for n in m.node_tree.nodes)
    sh.color_type = "TEXTURE" if textured else "MATERIAL"   # blocky: FRONT/BACK/R/L texture; Rthro: side colours
    try:
        sh.show_shadows = True
        sh.shadow_intensity = 0.35
        sh.show_cavity = True
    except AttributeError:
        pass
    if sc.world is None:
        sc.world = bpy.data.worlds.new("PreviewWorld")
    sc.world.color = (0.055, 0.06, 0.075)
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
    return sc


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend", type=Path)
    ap.add_argument("outdir", type=Path)
    ap.add_argument("--width", type=int, default=360)
    ap.add_argument("--height", type=int, default=640)
    ap.add_argument("--angle", type=float, default=0.0, help="camera angle around the character, 0 = front")
    ap.add_argument("--transparent", action="store_true")
    ap.add_argument("--tight", action="store_true", help="closer framing (promo video)")
    a = ap.parse_args(argv)
    a.outdir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(a.blend))
    sc = setup_scene(a.width, a.height, a.angle, a.transparent, a.tight)
    if os.environ.get("ORNA_RENDER_PER_FRAME") == "1":
        for f in range(sc.frame_start, sc.frame_end + 1):
            sc.frame_set(f)
            sc.render.filepath = str(a.outdir / f"r_{f:04d}.png")
            bpy.ops.render.render(write_still=True)
    else:
        # one animation render: far less per-frame overhead than one render call per frame
        sc.render.filepath = str(a.outdir / "r_####")
        sc.render.use_file_extension = True
        bpy.ops.render.render(animation=True)
    print("rendered", sc.frame_end - sc.frame_start + 1)


if __name__ == "__main__":
    sys.exit(main())
