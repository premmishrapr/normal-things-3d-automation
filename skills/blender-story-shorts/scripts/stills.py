"""Render chosen moments of a built story at half the final size for checking.
Usage: blender -b out/<name>.blend -P stills.py -- OUT_DIR t1 t2 ...   (times in seconds)"""
import bpy, sys, os
a = sys.argv[sys.argv.index("--")+1:]
out = os.path.abspath(a[0]); times = [float(x) for x in a[1:]]
os.makedirs(out, exist_ok=True)
sc = bpy.context.scene
# the .blend keeps the aspect chosen in kit.setup(); stills use half of the final size, capped at 960 px on the long side
w, h = sc.render.resolution_x, sc.render.resolution_y
s = min(1.0, 960 / max(w, h)) if max(w, h) > 960 else 1.0
sc.render.resolution_x, sc.render.resolution_y = max(2, int(w * s) // 2 * 2), max(2, int(h * s) // 2 * 2)
sc.render.use_overwrite = True; sc.render.use_placeholder = False
sc.eevee.taa_render_samples = 8
fps = sc.render.fps / sc.render.fps_base
for t in sorted(times):
    f = int(round(t * fps)) + 1
    sc.frame_set(f)
    sc.render.filepath = os.path.join(out, f"s_{t:06.2f}.jpg")
    bpy.ops.render.render(write_still=True)
    print("STILL", t)
