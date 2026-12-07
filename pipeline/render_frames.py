"""Render the animated rig to PNG frames with Blender Workbench (runs as its own process)."""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend", type=Path)
    ap.add_argument("outdir", type=Path)
    ap.add_argument("--width", type=int, default=288)
    ap.add_argument("--height", type=int, default=512)
    a = ap.parse_args(argv)
    a.outdir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(a.blend))
    sc = bpy.context.scene
    for o in bpy.data.objects:
        if o.name.startswith("WGT") or o.type == "ARMATURE":
            o.hide_render = True
    cam = bpy.data.objects.new("PreviewCam", bpy.data.cameras.new("PreviewCam"))
    sc.collection.objects.link(cam)
    cam.location = (0, 16, 3)
    cam.rotation_euler = (math.radians(90), 0, math.radians(180))
    cam.data.lens = 40
    sc.camera = cam
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = a.width; sc.render.resolution_y = a.height
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.render.image_settings.file_format = "PNG"
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f)
        sc.render.filepath = str(a.outdir / f"r_{f:04d}.png")
        bpy.ops.render.render(write_still=True)
    print("rendered", sc.frame_end - sc.frame_start + 1)


if __name__ == "__main__":
    sys.exit(main())
