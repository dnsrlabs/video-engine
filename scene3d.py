"""Adegan Blender 3D (Cycles CPU): model GLB atau pesawat contoh, kamera bergerak."""
import json
import math
import os
import sys
import traceback
from pathlib import Path

import bpy  # harus diimpor sebelum bmesh dan mathutils
import bmesh
from mathutils import Matrix, Vector

SIZE = 10.0  # panjang terbesar model setelah dinormalkan


def material(name, color, rough=0.5, metal=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    node = mat.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = (*color, 1)
    node.inputs["Roughness"].default_value = rough
    node.inputs["Metallic"].default_value = metal
    return mat


def link(obj, parent=None):
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = parent
    return obj


def mesh(name, bm, mat, parent=None, location=(0, 0, 0), scale=(1, 1, 1), smooth=False):
    data = bpy.data.meshes.new(name)
    bm.to_mesh(data)
    bm.free()
    data.materials.append(mat)
    for polygon in data.polygons:
        polygon.use_smooth = smooth
    obj = link(bpy.data.objects.new(name, data), parent)
    obj.location = location
    obj.scale = scale
    return obj


def box(size, location, mat, parent):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    obj = mesh("box", bm, mat, parent, location, size)
    bevel = obj.modifiers.new("bevel", "BEVEL")
    bevel.width = 0.08
    return obj


def ellipsoid(size, location, mat, parent):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=0.5)
    return mesh("ball", bm, mat, parent, location, size, smooth=True)


def demo_plane(rig):
    grey = material("grey", (0.32, 0.36, 0.4), 0.35, 0.3)
    dark = material("dark", (0.02, 0.03, 0.05), 0.3, 0.4)
    accent = material("accent", (0.8, 0.25, 0.03), 0.4)
    ellipsoid((1.3, 9.0, 1.3), (0, 0, 0), grey, rig)
    ellipsoid((0.8, 1.4, 0.55), (0, -2.9, 0.42), dark, rig)
    box((10.0, 1.3, 0.12), (0, -0.3, 0.35), grey, rig)
    box((3.8, 0.8, 0.1), (0, 3.9, 0.25), grey, rig)
    for x in (-1.9, -0.65, 0.65, 1.9):
        box((0.1, 0.8, 1.1), (x, 4.0, 0.75), accent if abs(x) > 1 else grey, rig)
    box((0.18, 0.8, 1.2), (0, 0.7, 1.05), grey, rig)
    ellipsoid((4.2, 4.2, 0.42), (0, 0.7, 1.8), grey, rig)
    ellipsoid((1.5, 1.5, 0.5), (0, 0.7, 1.82), dark, rig)
    props = []
    for x in (-2.4, 2.4):
        ellipsoid((0.65, 2.3, 0.65), (x, -0.7, 0.2), grey, rig)
        hub = link(bpy.data.objects.new("hub", None), rig)
        hub.location = (x, -1.95, 0.2)
        ellipsoid((0.3, 0.45, 0.3), (0, 0, 0), accent, hub)
        for k in range(4):
            arm = link(bpy.data.objects.new("arm", None), hub)
            arm.rotation_euler.y = k * math.pi / 2
            box((0.16, 0.04, 1.0), (0, 0, 0.55), dark, arm)
        props.append(hub)
    return props


def import_model(path, rig, yaw):
    bpy.ops.import_scene.gltf(filepath=path)
    bpy.context.view_layer.update()
    objects = list(bpy.context.scene.objects)
    points = [o.matrix_world @ Vector(c) for o in objects if o.type == "MESH" for c in o.bound_box]
    low = Vector([min(p[i] for p in points) for i in range(3)])
    high = Vector([max(p[i] for p in points) for i in range(3)])
    scale = SIZE / max(high - low)
    adjust = Matrix.Rotation(math.radians(yaw), 4, "Z") @ Matrix.Scale(scale, 4) @ Matrix.Translation(-(low + high) / 2)
    holder = link(bpy.data.objects.new("model", None), rig)
    for obj in objects:
        if obj.parent is None and obj is not rig:
            obj.parent = holder
    holder.matrix_basis = adjust


def sky(scene, studio):
    world = bpy.data.worlds.new("sky")
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coords.outputs["Generated"], split.inputs[0])

    def ramp(source, low, high):
        node = nodes.new("ShaderNodeMapRange")
        node.inputs[1].default_value = low
        node.inputs[2].default_value = high
        links.new(source, node.inputs[0])
        return node.outputs[0]

    def mix(factor, first, second):
        node = nodes.new("ShaderNodeMix")
        node.data_type = "RGBA"
        links.new(factor, node.inputs[0])
        for index, value in ((6, first), (7, second)):
            if isinstance(value, tuple):
                node.inputs[index].default_value = (*value, 1)
            else:
                links.new(value, node.inputs[index])
        return node.outputs[2]

    horizon = (0.45, 0.45, 0.47) if studio else (0.4, 0.47, 0.54)
    zenith = (0.08, 0.09, 0.11) if studio else (0.08, 0.16, 0.3)
    color = mix(ramp(split.outputs["Z"], 0.0, 0.5), horizon, zenith)
    if not studio:
        stretch = nodes.new("ShaderNodeMapping")
        stretch.inputs["Scale"].default_value = (1, 1, 3.5)
        links.new(coords.outputs["Generated"], stretch.inputs[0])
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 2.2
        noise.inputs["Detail"].default_value = 8
        links.new(stretch.outputs[0], noise.inputs["Vector"])
        color = mix(ramp(noise.outputs["Fac"], 0.45, 0.72), color, (0.68, 0.71, 0.74))
    background = nodes["Background"]
    links.new(color, background.inputs[0])


def ocean():
    water = material("water", (0.005, 0.03, 0.05), 0.15)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=3000)
    mesh("far", bm, water, location=(0, 0, -9.5))
    obj = link(bpy.data.objects.new("ocean", bpy.data.meshes.new("ocean")))
    obj.data.materials.append(water)
    mod = obj.modifiers.new("ocean", "OCEAN")
    mod.geometry_mode = "GENERATE"
    mod.resolution = mod.viewport_resolution = 9
    mod.spatial_size = 60
    mod.repeat_x = mod.repeat_y = 6
    mod.wave_scale = 0.9
    mod.choppiness = 0.8
    mod.use_normals = True
    obj.location = (-180, -180, -8)
    return mod


def main():
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    spec = job["scene"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    rig = link(bpy.data.objects.new("rig", None))
    props = []
    if spec.get("model"):
        import_model(spec["model"], rig, spec.get("model_yaw", 0))
    else:
        props = demo_plane(rig)

    studio = spec.get("environment") == "studio"
    sky(scene, studio)
    waves = None if studio else ocean()
    sun_data = bpy.data.lights.new("sun", "SUN")
    sun_data.energy = 3.2
    sun_data.color = (1, 0.93, 0.84)
    sun_data.angle = 0.05
    sun = link(bpy.data.objects.new("sun", sun_data))
    sun.rotation_euler = (math.radians(45), 0, math.radians(35))

    camera_spec = spec.get("camera", {})
    start = camera_spec.get("from", [35, 12, 1.15])
    end = camera_spec.get("to", [65, 18, 1.0])
    lens = camera_spec.get("lens", 55)
    camera_data = bpy.data.cameras.new("camera")
    camera_data.lens = lens
    camera_data.sensor_fit = "AUTO"
    camera_data.clip_end = 20000
    camera = link(bpy.data.objects.new("camera", camera_data))
    scene.camera = camera
    narrow = min(job["width"], job["height"]) / job["height"] if job["height"] > job["width"] else 1.0
    fit = SIZE * lens / 36 / narrow

    render = scene.render
    render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = job["samples"]
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    render.use_persistent_data = True
    render.resolution_x, render.resolution_y = job["width"], job["height"]
    render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "AgX"

    fps = job["fps"]
    frames = max(1, round(spec["duration"] * fps))
    for index in range(frames):
        second = index / fps
        t = index / max(frames - 1, 1)
        t = t * t * (3 - 2 * t)
        azimuth, elevation, distance = [a + (b - a) * t for a, b in zip(start, end)]
        az, el, d = math.radians(azimuth), math.radians(elevation), distance * fit
        camera.location = (d * math.cos(el) * math.sin(az), -d * math.cos(el) * math.cos(az), d * math.sin(el))
        camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
        rig.location.z = 0.18 * math.sin(second * 2.1)
        rig.rotation_euler.y = math.radians(2.5) * math.sin(second * 1.4)
        for hub in props:
            hub.rotation_euler.y = second * 17.0
        if waves:
            waves.time = 1 + second
        render.filepath = str(Path(job["out"]) / f"f_{index + 1:05d}.png")
        bpy.ops.render.render(write_still=True)
        print(f"  frame {index + 1}/{frames}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    code = 0
    try:
        main()
    except Exception:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # hindari crash modul bpy saat keluar
