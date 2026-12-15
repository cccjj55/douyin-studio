"""Offline portrait-video rendering for the Douyin adapter."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


FILTERS = {
    "original": "原色",
    "warm": "暖色调，略提红色",
    "cool": "冷色调，略提蓝色",
    "mono": "黑白",
}
TEMPLATES = {
    "portrait": "竖屏全屏，居中裁切",
    "fit": "保留完整画面，背景模糊填充",
    "magazine": "杂志版式，米白留边",
}
_LOOKS = {
    "original": "null",
    "warm": "colorbalance=rs=0.04:rm=0.06:bm=-0.04:rh=0.03",
    "cool": "colorbalance=bs=0.05:rm=-0.04:bm=0.06:bh=0.03",
    "mono": "hue=s=0",
}
_FILL = "scale=720:1280:force_original_aspect_ratio=increase:force_divisible_by=2,crop=720:1280,setsar=1"
_FRAMES = {
    "portrait": _FILL,
    "fit": (
        "split[bg][fg];[bg]" + _FILL + ",gblur=sigma=24,eq=brightness=-0.1[blur];"
        "[fg]scale=720:1280:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "setsar=1[front];[blur][front]overlay=(W-w)/2:(H-h)/2:shortest=1"
    ),
    "magazine": (
        "scale=628:1120:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "setsar=1,pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=0xf7f3e9"
    ),
}
_ENCODE = ["-c:v", "libx264", "-threads:v", "2", "-preset", "veryfast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart+use_metadata_tags"]


def get_ffmpeg() -> str:
    binary = shutil.which("ffmpeg")
    if binary:
        return binary
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, OSError, RuntimeError) as exc:
        raise ValueError("未找到 FFmpeg，请安装 FFmpeg 或 imageio-ffmpeg") from exc


def _local(path: Path) -> Path:
    name = os.fspath(path)
    if not name or name.replace("\\", "/").startswith("//") or re.match(r"^[a-zA-Z][\w+.-]+:", name):
        raise ValueError("只支持本地文件路径")
    resolved = Path(name).expanduser().resolve()
    if resolved.as_posix().startswith("//"):
        raise ValueError("只支持本地文件路径")
    return resolved


def _input(path: Path) -> list[str]:
    local = _local(path)
    if not local.is_file():
        raise ValueError(f"素材文件不存在或不是普通文件 {local.name}")
    return ["-protocol_whitelist", "file", "-i", str(local)]


def _run(args: list[str], *, probe: bool = False) -> str:
    command = [get_ffmpeg(), "-nostdin", "-hide_banner", "-n", "-loglevel",
               "info" if probe else "error", *args]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=30 if probe else 1800)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("无法运行 FFmpeg 或处理超时") from exc
    log = result.stderr.decode("utf-8", errors="replace")
    # A header-only invocation has no output file and normally exits with status 1.
    if result.returncode and not probe:
        raise ValueError("FFmpeg 处理失败 " + log.strip()[-800:])
    return log


def render(source: Path, dest: Path, template: str, look: str,
           music: Path | None = None, volume: float = 0.18) -> None:
    """Render a new 720x1280 MP4. Volume is a linear gain for the music only."""
    if not isinstance(template, str) or template not in _FRAMES:
        raise ValueError("未知模板")
    if not isinstance(look, str) or look not in _LOOKS:
        raise ValueError("未知滤镜")
    if type(volume) not in (float, int) or not 0 <= volume <= 1:
        raise ValueError("音乐音量必须在 0 到 1 之间")
    try:
        output = _local(dest)
        if output.suffix.lower() != ".mp4" or os.path.lexists(dest) or output.exists():
            raise ValueError("输出必须为尚不存在的 .mp4 文件")
        args = _input(source)
        track = _input(music) if music is not None else None
        sound = re.search(r"Stream #0:[^\n]*?: Audio: (\w+)", _run(args, probe=True))
        # Only the built-in graphs are executable. No file name enters a filter expression.
        graph = f"[0:V:0]{_LOOKS[look]},{_FRAMES[template]},format=yuv420p[v]"
        audio = []
        if track:
            args += ["-stream_loop", "-1", *track]
            graph += f";[1:a:0]volume={volume}"
            if sound:
                graph += "[bgm];[0:a:0][bgm]amix=inputs=2:duration=longest:normalize=0"
            graph += "[a]"
            audio = ["-map", "[a]", "-shortest", "-c:a", "aac", "-b:a", "192k"]
        elif sound:
            codec = ["copy"] if sound.group(1) in ("aac", "alac") else ["aac", "-b:a", "192k"]
            audio = ["-map", "0:a:0", "-c:a", *codec]
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".dy-") as folder:
            staged = Path(folder) / "render.mp4"
            _run([*args, "-filter_complex_threads", "2", "-filter_complex", graph,
                  "-map", "[v]", *audio, "-map_metadata", "0", "-fps_mode:v", "passthrough",
                  *_ENCODE, str(staged)])
            # Exclusive creation also protects a destination created while rendering.
            with staged.open("rb") as src, output.open("xb") as target:
                shutil.copyfileobj(src, target)
    except (OSError, RuntimeError, TypeError) as exc:
        raise ValueError(f"本地视频处理失败 {exc}") from exc


def make_demo(folder: Path) -> tuple[Path, Path]:
    """Create a three-second test chart with a 220 Hz tone and an original WAV loop."""
    try:
        folder = _local(folder)
        folder.mkdir(parents=True, exist_ok=True)
        if any(folder.iterdir()):
            raise ValueError("演示目录必须为空")
        source, music = folder / "sample.mp4", folder / "music.wav"
        _run([
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=3",
            "-f", "lavfi", "-i",
            "aevalsrc=0.15*(1-cos(4*PI*t))*(sin(2*PI*440*t)+0.6*sin(2*PI*660*t)):s=48000:d=1.5",
            "-map", "0:v", "-map", "1:a", *_ENCODE, "-c:a", "aac",
            "-metadata", "comment=dy_media synthetic demo", str(source),
            "-map", "2:a", "-c:a", "pcm_s16le", str(music),
        ])
        return source, music
    except (OSError, RuntimeError, TypeError) as exc:
        raise ValueError(f"演示素材创建失败 {exc}") from exc
