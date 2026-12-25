"""Render project.json menjadi preview.mp4 / final.mp4.

  --count      cetak daftar nomor adegan (untuk matrix GitHub Actions)
  --only N     render satu adegan menjadi <out>/seg_000N.mov
  --assemble   gabungkan semua potongan
  (tanpa ketiganya) render semua lalu gabungkan

Tingkat atas project.json boleh berisi:
  subtitles  file SRT
  audio      satu file audio utama untuk seluruh video (menggantikan audio adegan)
  overlay    script Python milik proyek: draw(gambar_PIL, detik) -> gambar_PIL

Dengan --private tidak ada nama file, teks, atau pesan kesalahan rinci di log
publik; semua rincian ditulis ke <out>/log.txt yang nanti dienkripsi.
"""
import argparse
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent

# short: sisi pendek output; short3d/fps3d/samples: ukuran render Blender (hemat waktu)
PROFILES = {
    "preview": dict(short=360, fps=12, short3d=270, fps3d=6, samples=6, crf=28, preset="veryfast"),
    "1080p": dict(short=1080, fps=30, short3d=720, fps3d=15, samples=24, crf=19, preset="medium"),
    "4k": dict(short=2160, fps=30, short3d=1080, fps3d=15, samples=32, crf=20, preset="medium"),
}


class Log:
    def __init__(self, path: Path, private: bool):
        self.private = private
        self.file = open(path, "w", encoding="utf-8")

    def say(self, message: str) -> None:
        """Pesan aman (tanpa data proyek)."""
        print(message, flush=True)
        self.file.write(message + "\n")
        self.file.flush()

    def detail(self, message: str) -> None:
        self.file.write(message + "\n")
        self.file.flush()
        if not self.private:
            print(message, flush=True)


def frame_size(aspect: str, short: int) -> tuple:
    long = short * 16 // 9
    long += long % 2
    return (short, long) if aspect == "9:16" else (long, short)


def asset(root: Path, rel: str) -> Path:
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Path di luar folder proyek: {rel}")
    if not path.is_file():
        raise ValueError(f"File tidak ditemukan: {rel} (huruf besar/kecil harus sama)")
    if path.stat().st_size < 200 and path.read_bytes().startswith(b"version https://git-lfs"):
        raise ValueError(f"File masih pointer Git LFS: {rel}")
    return path


def audio_seconds(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def load_project(folder: Path) -> dict:
    root = folder.resolve()
    data = json.loads((root / "project.json").read_text(encoding="utf-8-sig"))
    if data.get("aspect", "9:16") not in ("9:16", "16:9"):
        raise ValueError("aspect harus 9:16 atau 16:9")
    if not data.get("scenes"):
        raise ValueError("scenes kosong")
    for number, scene in enumerate(data["scenes"], 1):
        if scene.get("type") not in ("2d", "3d"):
            raise ValueError(f"Adegan {number}: type harus 2d atau 3d")
        duration = float(scene.get("duration", 0))
        if scene.get("audio"):
            scene["audio"] = asset(root, scene["audio"])
            duration = max(duration, audio_seconds(scene["audio"]) + 0.35)
        if duration <= 0:
            raise ValueError(f"Adegan {number}: isi duration atau audio")
        scene["duration"] = duration
        if scene.get("model"):
            scene["model"] = str(asset(root, scene["model"]))
        if scene.get("script"):
            scene["script"] = str(asset(root, scene["script"]))
        if scene.get("background_image"):
            scene["background_image"] = str(asset(root, scene["background_image"]))
        for layer in scene.get("layers", []):
            if layer.get("type") == "image":
                layer["path"] = str(asset(root, layer["path"]))
    for key in ("subtitles", "audio", "overlay"):
        if data.get(key):
            data[key] = asset(root, data[key])
    data.setdefault("aspect", "9:16")
    return data


def run(args: list, log: Log, cwd=None) -> None:
    result = subprocess.run([str(a) for a in args], cwd=cwd, stdout=log.file, stderr=subprocess.STDOUT)
    if result.returncode != 0:
        raise RuntimeError(f"{Path(str(args[0])).name} gagal (kode {result.returncode})")


def encode_args(profile: dict, crf: int) -> list:
    return ["-r", profile["fps"], "-c:v", "libx264", "-preset", profile["preset"],
            "-crf", crf, "-pix_fmt", "yuv420p"]


def audio_args(scene: dict) -> list:
    if scene.get("audio"):
        return ["-i", scene["audio"]]
    return ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]


def make_segment(video_input: list, scene: dict, target: Path, profile: dict,
                 crf: int, scale: str, log: Log) -> None:
    frames = max(1, round(scene["duration"] * profile["fps"]))
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *video_input, *audio_args(scene),
         "-filter_complex",
         f"[0:v]{scale}fps={profile['fps']},setsar=1,tpad=stop_mode=clone:stop_duration=1[v];"
         "[1:a]aresample=48000,aformat=channel_layouts=stereo,apad[a]",
         "-map", "[v]", "-map", "[a]", "-frames:v", frames,
         "-t", f"{frames / profile['fps']:.6f}",
         *encode_args(profile, crf), "-c:a", "pcm_s16le", target], log)


def render_scene(project: dict, number: int, profile: dict, out: Path, log: Log) -> None:
    width, height = frame_size(project["aspect"], profile["short"])
    scene = project["scenes"][number - 1]
    log.say(f"Adegan {number}/{len(project['scenes'])}: {scene['type'].upper()}")
    crf = 12  # potongan berkualitas tinggi; encode akhir dilakukan saat digabung
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        segment = out / f"seg_{number:04d}.mov"
        frames_dir = work / f"frames_{number:04d}"
        frames_dir.mkdir()
        job = {"scene": {k: v for k, v in scene.items() if k != "audio"}, "out": str(frames_dir)}
        if scene["type"] == "3d":
            w3, h3 = frame_size(project["aspect"], profile["short3d"])
            job.update(width=w3, height=h3, fps=profile["fps3d"], samples=profile["samples"])
            engine, fps = scene.get("script", "scene3d.py"), profile["fps3d"]
            if scene.get("native"):  # skrip ringan: render di ukuran dan fps penuh
                job.update(width=width, height=height, fps=profile["fps"])
                fps = profile["fps"]
        else:
            job.update(width=width, height=height, fps=profile["fps"])
            engine, fps = "scene2d.py", profile["fps"]
        job_file = work / f"job_{number:04d}.json"
        job_file.write_text(json.dumps(job), encoding="utf-8")

        # Keluaran Blender sangat panjang: stdout dibuang, progres/kesalahan lewat stderr.
        result = subprocess.run([sys.executable, str(HERE / engine), str(job_file)],
                                stdout=subprocess.DEVNULL, stderr=log.file if log.private else None)
        if result.returncode != 0:
            raise RuntimeError(f"{Path(engine).name} gagal (kode {result.returncode})")

        make_segment(["-framerate", fps, "-i", frames_dir / "f_%05d.png"], scene, segment, profile, crf,
                     f"scale={width}:{height}:flags=lanczos,", log)
        shutil.rmtree(frames_dir)


def load_overlay(path: Path):
    spec = importlib.util.spec_from_file_location("project_overlay", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.draw


def assemble(project: dict, profile: dict, out: Path, output: Path, log: Log) -> None:
    count = len(project["scenes"])
    segments = [out / f"seg_{n:04d}.mov" for n in range(1, count + 1)]
    missing = [s.name for s in segments if not s.is_file()]
    if missing:
        raise RuntimeError(f"Potongan belum ada: {', '.join(missing)}")
    log.say("Menggabungkan video")
    width, height = frame_size(project["aspect"], profile["short"])
    fps = profile["fps"]
    total = sum(max(1, round(s["duration"] * fps)) for s in project["scenes"])
    master = project.get("audio")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        (work / "list.txt").write_text("".join(f"file '{s.resolve()}'\n" for s in segments), encoding="utf-8")
        source = ["-f", "concat", "-safe", "0", "-i", "list.txt"]
        filters = []
        if project.get("subtitles"):
            shutil.copy(project["subtitles"], work / "subs.srt")
            style = "FontName=DejaVu Sans,FontSize=11,Bold=1,Outline=1.2,Shadow=0,MarginV=55"
            filters = ["-vf", f"subtitles=subs.srt:force_style='{style}'"]
        sound = []
        if master:
            sound = ["-af", "apad"]     # audio utama sudah dicampur di proyek
        elif any(s.get("audio") for s in project["scenes"]):
            sound = ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
        end = [*filters, *sound, "-t", f"{total / fps:.6f}", *encode_args(profile, profile["crf"]),
               "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", output.resolve()]
        head = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]

        if not project.get("overlay"):
            audio_in = ["-i", master] if master else []
            audio_map = "1:a" if master else "0:a"
            run([*head, *source, *audio_in, "-map", "0:v", "-map", audio_map, *end], log, cwd=work)
            return

        from PIL import Image
        draw = load_overlay(project["overlay"])
        reader = subprocess.Popen([*head, *source, "-map", "0:v", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                  cwd=work, stdout=subprocess.PIPE, stderr=log.file)
        audio_in = ["-i", master] if master else source
        writer = subprocess.Popen(
            [str(a) for a in [*head, "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
                              "-r", fps, "-i", "-", *audio_in, "-map", "0:v", "-map", "1:a", *end]],
            cwd=work, stdin=subprocess.PIPE, stderr=log.file)
        index, size = 0, width * height * 3
        while True:
            raw = reader.stdout.read(size)
            if len(raw) < size:
                break
            writer.stdin.write(draw(Image.frombytes("RGB", (width, height), raw), index / fps).tobytes())
            index += 1
        writer.stdin.close()
        if reader.wait() != 0 or writer.wait() != 0:
            raise RuntimeError("Penggabungan gagal")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--mode", choices=("preview", "final"), default="preview")
    parser.add_argument("--resolution", choices=("1080p", "4k"), default="1080p")
    parser.add_argument("--out", default="out")
    parser.add_argument("--private", action="store_true")
    parser.add_argument("--count", action="store_true")
    parser.add_argument("--only", type=int)
    parser.add_argument("--assemble", action="store_true")
    args = parser.parse_args()

    if args.count:  # hanya membaca JSON, tidak memerlukan ffmpeg atau Pillow
        data = json.loads((Path(args.project) / "project.json").read_text(encoding="utf-8-sig"))
        print(json.dumps(list(range(1, len(data["scenes"]) + 1))))
        return 0

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    log = Log(out / "log.txt", args.private)
    try:
        project = load_project(Path(args.project))
        profile = dict(PROFILES["preview" if args.mode == "preview" else args.resolution])
        if args.mode == "preview" and project.get("overlay"):
            profile["fps"] = 24     # agar animasi subtitle halus
        if args.only:
            render_scene(project, args.only, profile, out, log)
        else:
            if not args.assemble:
                for number in range(1, len(project["scenes"]) + 1):
                    render_scene(project, number, profile, out, log)
            assemble(project, profile, out, out / f"{args.mode}.mp4", log)
        log.say("Selesai")
        return 0
    except Exception:
        log.detail(traceback.format_exc())
        log.say("::error::Render gagal. Rincian ada di log.txt." if args.private else "::error::Render gagal.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
