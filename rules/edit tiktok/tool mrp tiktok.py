# -*- coding: utf-8 -*-
"""FFmpeg Video Modifier (VN) — Single File Edition (v2.4.5)

ĐÃ SỬA THEO PHẢN HỒI:
1) Fix lỗi "No such filter: ''" khi bật nhiều tính năng:
   - Khi combo tạo ra chỉ 1 đoạn => KHÔNG dùng concat, chỉ trim/setpts trực tiếp.
2) UI:
   - Dời Output folder + Parallel jobs + FFmpeg -threads lên hàng trên (cùng hàng với nút Xóa danh sách)
   - Nút "Xuất hàng loạt" + "Dừng" dời lên vị trí cũ của cụm output (trên panel phải)
   - Thêm Select All / Unselect All cho CHỨC NĂNG
   - Bảng list video: ẩn row-header trắng + thêm Select All / Unselect All cho VIDEO (chọn video nào sẽ xử lý)
   - Khu vực kéo thả: 1 khối nổi bật, chỉ 1 dòng chữ to; bỏ dòng "Hỗ trợ..."
   - Bỏ nút "Thêm video" (drop-card click để chọn video)

Yêu cầu:
  - Python 3.9+
  - pip install PySide6
  - FFmpeg installed and ffmpeg/ffprobe in PATH

Chạy:
  python ffmpeg_video_modifier_single_v2.py
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import time
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QThread, Signal, QUrl
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtGui import QFont, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QDialog,
    QDialogButtonBox,
    QFileDialog, QPlainTextEdit, QProgressBar, QComboBox, QCheckBox,
    QLineEdit, QMessageBox, QGroupBox, QFormLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QDoubleSpinBox, QSpinBox, QFrame, QSplitter, QScrollArea,
    QListWidget,
    QListWidgetItem,
)

# =========================
# Theme (Dark QSS)
# =========================

DARK_QSS = r"""
QWidget { background: #101010; color: #EAEAEA; font-size: 11pt; }
QLabel { color: #EAEAEA; }
QGroupBox {
  border: 1px solid #2A2A2A;
  border-radius: 10px;
  margin-top: 10px;
  padding: 8px;
}
QGroupBox::title {
  subcontrol-origin: margin;
  left: 12px;
  padding: 0 6px;
  color: #CFCFCF;
}
QFrame#Card { background: #171717; border: 1px solid #2A2A2A; border-radius: 14px; }
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
  background: #161616;
  border: 1px solid #2F2F2F;
  border-radius: 8px;
  padding: 6px;
  selection-background-color: #3DAEE9;
}
QPlainTextEdit { padding: 10px; font-family: Consolas, "Courier New", monospace; font-size: 10pt; }
QPushButton {
  background: #1B1B1B;
  border: 1px solid #2F2F2F;
  border-radius: 10px;
  padding: 8px 12px;
}
QPushButton:hover { border-color: #3DAEE9; }
QPushButton:pressed { background: #141414; }
QPushButton:disabled { color: #777777; border-color: #2B2B2B; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; }
QProgressBar {
  background: #151515;
  border: 1px solid #2F2F2F;
  border-radius: 10px;
  text-align: center;
}
QProgressBar::chunk { background: #3DAEE9; border-radius: 10px; }
QHeaderView::section {
  background: #151515;
  color: #CFCFCF;
  border: 1px solid #2A2A2A;
  padding: 6px;
}
QTableWidget {
  background: #101010;
  border: 1px solid #2A2A2A;
  border-radius: 12px;
  gridline-color: #2A2A2A;
}
QTableWidget::item:selected { background: #243B4A; }
"""

APP_NAME = "MrP tool reup tiktok - v1.0"
DEFAULT_CONFIG_NAME = "video_modifier_settings.json"

# =========================
# Config persistence
# =========================

def config_path() -> Path:
    return Path(__file__).resolve().parent / DEFAULT_CONFIG_NAME

def load_settings() -> Dict[str, Any]:
    p = config_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def save_settings(data: Dict[str, Any]) -> None:
    config_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

# =========================
# FFmpeg helpers
# =========================

FFMPEG = which("ffmpeg") or "ffmpeg"
FFPROBE = which("ffprobe") or "ffprobe"
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}

# ----------------------------
# Random thông số nhẹ (khó nhận ra)
# ----------------------------
LIGHT_RANDOM_FIELDS = [
    ("speed", "Speed"),
    ("rotate", "Độ nghiêng (Rotate)"),
    ("brightness", "Độ sáng"),
    ("contrast", "Tương phản"),
    ("saturation", "Bão hòa"),
    ("gamma", "Gamma"),
    ("hue", "Hue"),
    ("scale", "Phóng/thu (%)"),
    ("crop", "Cắt viền (px)"),
    ("volume", "Âm lượng"),
]


# =========================
# Transition effects (xfade)
# =========================
# Lưu ý: tên effect phải là transition hợp lệ của filter xfade trong FFmpeg.
DEFAULT_TRANSITION_EFFECTS = [
    "fade", "wipeleft", "wiperight", "wipeup", "wipedown",
    "slideleft", "slideright", "slideup", "slidedown",
    "circleopen", "circleclose",
    "horzopen", "horzclose", "vertopen", "vertclose",
    "diagtl", "diagtr", "diagbl", "diagbr",
    "hlslice", "hrslice", "vuslice", "vdslice",
]

def _randomize_light_values(rng: random.Random, enabled: Dict[str, bool]) -> Dict[str, float]:
    """Sinh thông số 'nhẹ' để khó nhận ra, ưu tiên không phá chất lượng."""
    v: Dict[str, float] = {}
    if enabled.get("speed", False):
        sp = 1.0 * rng.uniform(0.985, 1.015)
        v["speed"] = max(0.97, min(1.03, sp))
    if enabled.get("rotate", False):
        v["rotate_deg"] = rng.uniform(-0.25, 0.25)
    if enabled.get("brightness", False):
        v["brightness"] = rng.uniform(-0.015, 0.015)
    if enabled.get("contrast", False):
        v["contrast"] = rng.uniform(0.992, 1.008)
    if enabled.get("saturation", False):
        v["saturation"] = rng.uniform(0.992, 1.008)
    if enabled.get("gamma", False):
        v["gamma"] = rng.uniform(0.995, 1.005)
    if enabled.get("hue", False):
        v["hue"] = rng.uniform(-0.3, 0.3)
    if enabled.get("scale", False):
        v["scale_mul"] = rng.uniform(0.997, 1.003)
    if enabled.get("crop", False):
        v["crop_px"] = float(rng.choice([0, 1, 2]))
    if enabled.get("volume", False):
        v["volume"] = rng.uniform(0.992, 1.008)
    return v

def is_video_file(p: str) -> bool:
    try:
        return Path(p).suffix.lower() in VIDEO_EXTS
    except Exception:
        return False

def ffprobe_info(path: str) -> Dict[str, Any]:
    cmd = [
        FFPROBE, "-v", "error",
        "-show_entries", "format=duration,format_name",
        "-show_entries", "stream=index,codec_type,avg_frame_rate,width,height",
        "-of", "json",
        path
    ]
    out = subprocess.check_output(cmd, stderr=subprocess.STDOUT).decode("utf-8", errors="ignore")
    data = json.loads(out)

    duration = None
    try:
        duration = float(data.get("format", {}).get("duration", "0"))
    except Exception:
        duration = None

    fps = None
    width = None
    height = None
    has_audio = False

    for st in (data.get("streams") or []):
        if st.get("codec_type") == "video" and width is None:
            try:
                afr = st.get("avg_frame_rate", "0/0")
                num, den = afr.split("/")
                num = float(num); den = float(den)
                fps = (num / den) if den != 0 else None
            except Exception:
                fps = None
            try:
                width = int(st.get("width")) if st.get("width") is not None else None
                height = int(st.get("height")) if st.get("height") is not None else None
            except Exception:
                width = None; height = None
        if st.get("codec_type") == "audio":
            has_audio = True

    return {
        "duration": duration,
        "format": data.get("format", {}).get("format_name"),
        "fps": fps,
        "width": width,
        "height": height,
        "has_audio": has_audio,
    }

def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))

def atempo_filter(tempo: float) -> str:
    parts: List[str] = []
    t = float(tempo)
    while t > 2.0:
        parts.append("atempo=2.0")
        t /= 2.0
    while t < 0.5:
        parts.append("atempo=0.5")
        t /= 0.5
    parts.append(f"atempo={t:.6f}")
    return ",".join(parts)

def rotation_cover_scale(w: int, h: int, deg: float, margin: float = 1.015) -> float:
    if w <= 0 or h <= 0:
        return 1.0
    a = abs(deg) * math.pi / 180.0
    c = abs(math.cos(a))
    s = abs(math.sin(a))
    Wb = w * c + h * s
    Hb = w * s + h * c
    req = max(Wb / w, Hb / h)
    return max(1.0, req * margin)

def popen_ffmpeg_hidden(cmd: List[str]) -> subprocess.Popen:
    """Run FFmpeg and stream combined stdout/stderr safely.

    Fix lỗi Windows: 'charmap' codec can't decode... khi FFmpeg in ra byte lạ.
    - Bắt buộc mở text-mode với encoding UTF-8 và errors='replace' để không crash.
    - Dù FFmpeg không xuất UTF-8 hoàn hảo, log vẫn đọc được (ký tự lạ sẽ được thay thế).
    """

    # Ensure we never crash on undecodable bytes from FFmpeg.
    common_kwargs = dict(
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    if os.name == "nt":
        CREATE_NO_WINDOW = 0x08000000
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        return subprocess.Popen(
            cmd,
            startupinfo=si,
            creationflags=CREATE_NO_WINDOW,
            **common_kwargs,
        )

    return subprocess.Popen(cmd, **common_kwargs)


def quote_cmd(cmd: List[str]) -> str:
    return " ".join(shlex.quote(x) for x in cmd)

def open_folder(path: str) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))

# =========================
# Model
# =========================

class WheelLockFilter(QtCore.QObject):
    """Block mouse-wheel from changing combobox/spinbox unless user clicked that widget.

    - Hover + wheel: scroll page only (forward to nearest scroll area if possible)
    - Click widget (focus) + wheel: change value
    """
    def eventFilter(self, obj, event):
        try:
            if isinstance(obj, (QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox)):
                et = event.type()

                # arm on click
                if et == QtCore.QEvent.Type.MouseButtonPress:
                    obj.setProperty("_wheel_armed", True)
                    return False

                # disarm when leaving / losing focus
                if et in (QtCore.QEvent.Type.Leave, QtCore.QEvent.Type.FocusOut):
                    obj.setProperty("_wheel_armed", False)
                    return False

                if et == QtCore.QEvent.Type.Wheel:
                    armed = bool(obj.property("_wheel_armed"))
                    if armed and obj.hasFocus():
                        return False  # allow normal wheel behaviour

                    # not armed: forward wheel to nearest scroll area (so it scrolls the page)
                    scroll = obj.parent()
                    while scroll is not None and not isinstance(scroll, QtWidgets.QAbstractScrollArea):
                        scroll = scroll.parent()
                    if scroll is not None:
                        vp = scroll.viewport()
                        # recreate wheel event for viewport
                        e = QtGui.QWheelEvent(
                            event.position(), event.globalPosition(),
                            event.pixelDelta(), event.angleDelta(),
                            event.buttons(), event.modifiers(),
                            event.phase(), event.inverted(), event.source()
                        )
                        QtWidgets.QApplication.sendEvent(vp, e)
                    return True  # swallow wheel for the control
        except Exception:
            # never break UI due to wheel filter
            return False
        return super().eventFilter(obj, event)

@dataclass
class VideoMeta:
    duration: Optional[float]
    width: Optional[int]
    height: Optional[int]
    fps: Optional[float]
    has_audio: bool

@dataclass
class VideoSettings:
    preset: str
    keep_fps: bool
    fps_out: Optional[float]
    mute_audio: bool
    max_quality: bool

    # NEW: HQ upscale / sharpen
    hq_mode: str          # off | supersample2x | 1080 | 4k
    hq_strength: int      # 0..100

    # Random thông số nhẹ (áp dụng thêm, mỗi lần bấm Xuất sẽ random khác)
    light_random: bool
    lr_speed: float
    lr_rotate_deg: float
    lr_brightness: float
    lr_contrast: float
    lr_saturation: float
    lr_gamma: float
    lr_hue: float
    lr_scale_mul: float
    lr_crop_px: int
    lr_volume: float

    reverse: bool
    mirror: bool

    # NEW: Overlay / Sparkle / Skin
    overlay_enable: bool
    overlay_path: str
    overlay_opacity: int   # 0..100

    sparkle_enable: bool
    sparkle_size: int      # 1..30
    sparkle_amount: int    # 0..100

    skin_enable: bool
    skin_intensity: int    # 0..100

    # NEW: Look preset (màu tươi sáng) + Frame
    look_preset: str      # off | food_bright | food_warm | pop | clean
    frame_enable: bool

    rotate_enable: bool
    rotate_deg: float
    zoom_enable: bool
    zoom_scale: float

    stabilize: bool
    enhance: bool
    denoise: bool
    optical_flow: bool
    optical_fps: float

    combo_enable: bool
    combo_cut_enable: bool
    combo_speed_enable: bool
    combo_shuffle_enable: bool

    # Chuyển tiếp giữa các đoạn (áp dụng khi Combo tạo nhiều segment)
    transitions_enable: bool
    transitions_prob: float          # 0..1, tỉ lệ điểm nối có transition
    transitions_max_ratio: float     # tối đa bao nhiêu % so với đoạn ngắn hơn
    transitions_max_sec: float       # tối đa bao nhiêu giây
    transitions_effects: List[str]   # danh sách effect được phép random
    cut_min_s: float
    cut_max_s: float
    seg_speed_min: float
    seg_speed_max: float

    planned_segments: Optional[List[Tuple[float, float]]]
    planned_speeds: Optional[List[float]]
    planned_order: Optional[List[int]]

    def to_pretty_dict(self) -> Dict[str, Any]:
        return {
            "Preset": self.preset,
            "Giữ FPS gốc": self.keep_fps,
            "FPS xuất": self.fps_out,
            "Tắt âm thanh": self.mute_audio,
            "Chất lượng tối đa": self.max_quality,
            "HQ (nét/4K)": {"mode": getattr(self, "hq_mode", "off"), "strength": int(getattr(self, "hq_strength", 60) or 60)},
            "Đảo ngược": self.reverse,
            "Gương": self.mirror,
            "Overlay": self.overlay_enable,
            "Overlay opacity": self.overlay_opacity,
            "Look": self.look_preset,
            "Frame": self.frame_enable,
            "Skin": self.skin_enable,
            "Xoay (deg)": self.rotate_deg if self.rotate_enable else 0.0,
            "Zoom (scale)": self.zoom_scale if self.zoom_enable else 1.0,
            "Stabilize": self.stabilize,
            "Enhance": self.enhance,
            "Denoise": self.denoise,
            "Optical flow": self.optical_flow,
            "Optical fps": self.optical_fps,
            "Combo": self.combo_enable,
        }

    def get(self, key: str, default=None):
        """Compatibility helper: allow dict-like access (older code paths)."""
        # Direct attribute
        if hasattr(self, key):
            return getattr(self, key)
        mapping = {
            'Preset': 'preset',
            'Giữ FPS gốc': 'keep_fps',
            'FPS xuất': 'fps_out',
            'Tắt âm thanh': 'mute_audio',
            'Chất lượng tối đa': 'quality_max',
            'Đảo ngược': 'reverse',
            'Gương': 'mirror',
            'Xoay (deg)': 'rotate_deg',
            'Zoom (scale)': 'zoom_scale',
            'Stabilize': 'stabilize',
            'Enhance': 'enhance',
            'Denoise': 'denoise',
            'Optical flow': 'optical_flow',
            'Optical fps': 'optical_fps',
            'Combo': 'combo_enable',
        }
        attr = mapping.get(key)
        if attr and hasattr(self, attr):
            return getattr(self, attr)
        return default

def _should_fallback_encoder(chosen_encoder: str, combined_log: str) -> bool:
    """Detect HW encoder init failures that warrant trying the next encoder candidate."""
    if (not chosen_encoder) or (chosen_encoder == "__cpu__"):
        return False
    if not _is_hw_encoder(chosen_encoder):
        return False
    s = combined_log.lower()

    # Generic open/init failures
    needles = [
        "error while opening encoder",
        "could not open encoder",
        "error initializing output stream",
        "function not implemented",
        "no capable devices found",
        "device failed",
        "device is busy",
    ]

    # NVENC-specific driver/API mismatch
    needles += [
        "does not support the required nvenc api version",
        "minimum required nvidia driver",
        "cannot load nvcuda.dll",
        "nvenc api version",
    ]

    # QSV/AMF common failures
    needles += [
        "qsv: mfx session failed",
        "mfxerr",
        "amf init failed",
        "amf encoder initialization failed",
    ]

    return any(n in s for n in needles)
@dataclass
class Job:
    input_path: str
    output_path: str
    meta: VideoMeta
    row: int
    settings: VideoSettings

# =========================
# Processing pipeline
# =========================

def plan_segments(duration: float, cut_min: float, cut_max: float, rng: random.Random) -> List[Tuple[float, float]]:
    segs: List[Tuple[float, float]] = []
    if duration <= 0:
        return [(0.0, 0.0)]
    cut_min = max(0.05, float(cut_min))
    cut_max = max(cut_min, float(cut_max))
    t = 0.0
    guard = 0
    while t < duration - 0.02 and guard < 10000:
        guard += 1
        ln = rng.uniform(cut_min, cut_max)
        end = min(duration, t + ln)
        if end - t < 0.05:
            break
        segs.append((t, end))
        t = end
    if not segs:
        segs.append((0.0, duration))
    return segs

def precompute_combo_plan(settings: VideoSettings, duration: float, rng: random.Random) -> None:
    """Precompute deterministic combo plan (segments, shuffle order, per-segment speed).

    This is used both for (1) building FFmpeg filtergraph and (2) estimating output duration.
    Speed convention:
      - 1.0 = keep original speed
      - >1.0 = faster (shorter duration)
      - <1.0 = slower (longer duration)
    """
    if (not settings.combo_enable) or (not duration) or duration <= 0:
        settings.planned_segments = None
        settings.planned_speeds = None
        settings.planned_order = None
        return

    # 1) split into segments
    if settings.combo_cut_enable:
        segs = plan_segments(duration, settings.cut_min_s, settings.cut_max_s, rng=rng)
    else:
        segs = [(0.0, float(duration))]

    # 2) shuffle order (optional)
    order = list(range(len(segs)))
    if settings.combo_shuffle_enable and len(order) > 1:
        rng.shuffle(order)

    # 3) per-segment speed (optional)
    speeds = [1.0] * len(segs)
    if settings.combo_speed_enable and len(segs) > 0:
        mn = float(getattr(settings, "seg_speed_min", 1.0))
        mx = float(getattr(settings, "seg_speed_max", 1.0))
        # sanitize
        if mn <= 0: mn = 0.10
        if mx <= 0: mx = 0.10
        if mx < mn:
            mn, mx = mx, mn
        for i in range(len(segs)):
            sp = rng.uniform(mn, mx)
            speeds[i] = clamp(sp, 0.1, 10.0)

    settings.planned_segments = segs
    settings.planned_order = order
    settings.planned_speeds = speeds

def build_vf(settings: VideoSettings, w: Optional[int], h: Optional[int], apply_reverse_mirror: bool = True) -> List[str]:
    """Build video filtergraph.
    - Trả về list filter để join bằng ',' trong -vf hoặc chèn vào -filter_complex.
    - Nếu bật Sparkle, trả về 1 chuỗi filter_complex (có ';' & label) => bắt buộc dùng -filter_complex ở tầng gọi.
    - apply_reverse_mirror=False dùng khi reverse/mirror đã xử lý theo từng segment trong combo.
    """
    vf_simple: List[str] = []

    # Reverse/Mirror (nhẹ)
    if apply_reverse_mirror:
        if settings.reverse:
            vf_simple.append("reverse")
        if settings.mirror:
            vf_simple.append("hflip")

    rotate_deg = settings.rotate_deg if settings.rotate_enable else 0.0
    if abs(rotate_deg) > 1e-6:
        rad = rotate_deg * math.pi / 180.0
        vf_simple.append(f"rotate={rad:.10f}:c=black")

    # Zoom: scale lên rồi crop về kích thước gốc
    base = 1.0
    if abs(rotate_deg) > 1e-6 and w and h:
        base = rotation_cover_scale(int(w), int(h), rotate_deg, margin=1.015)

    z_total = max(1.0, base * (settings.zoom_scale if settings.zoom_enable else 1.0) * float(getattr(settings, "lr_scale_mul", 1.0) or 1.0))

    if z_total > 1.000001 and w and h:
        vf_simple.append(f"scale=trunc(iw*{z_total:.8f}/2)*2:trunc(ih*{z_total:.8f}/2)*2")
        vf_simple.append(f"crop={int(w)}:{int(h)}:(iw-{int(w)})/2:(ih-{int(h)})/2")

    # Random nhẹ: crop viền
    crop_px = int(getattr(settings, "lr_crop_px", 0) or 0)
    if crop_px and crop_px > 0:
        vf_simple.append(f"crop=iw-{2*crop_px}:ih-{2*crop_px}:{crop_px}:{crop_px}")
        if w and h:
            vf_simple.append(f"scale={int(w)}:{int(h)}")

    # Eq/hue random nhẹ
    br = float(getattr(settings, "lr_brightness", 0.0) or 0.0)
    ct = float(getattr(settings, "lr_contrast", 1.0) or 1.0)
    sat = float(getattr(settings, "lr_saturation", 1.0) or 1.0)
    gm = float(getattr(settings, "lr_gamma", 1.0) or 1.0)
    if (abs(br) > 1e-6) or (abs(ct - 1.0) > 1e-6) or (abs(sat - 1.0) > 1e-6) or (abs(gm - 1.0) > 1e-6):
        vf_simple.append(f"eq=brightness={br:.6f}:contrast={ct:.6f}:saturation={sat:.6f}:gamma={gm:.6f}")
    hue = float(getattr(settings, "lr_hue", 0.0) or 0.0)
    if abs(hue) > 1e-6:
        vf_simple.append(f"hue=h={hue:.6f}")

    # (nặng) ổn định
    if settings.stabilize:
        vf_simple.append("deshake")

    # tăng nét (vừa)
    if settings.enhance:
        vf_simple.append("unsharp=5:5:0.8:3:3:0.4")

    # (nặng) giảm nhiễu
    if settings.denoise:
        vf_simple.append("hqdn3d=2:2:6:6")

    # Skin (nặng vừa)
    if settings.skin_enable:
        intensity = max(0.0, min(100.0, float(settings.skin_intensity)))
        dn = 0.8 + 3.2 * (intensity / 100.0)
        br2 = 0.00 + 0.10 * (intensity / 100.0)
        ct2 = 1.00 + 0.18 * (intensity / 100.0)
        sat2 = 1.00 + 0.10 * (intensity / 100.0)
        vf_simple.append(f"hqdn3d={dn:.3f}:{dn:.3f}:{dn*2:.3f}:{dn*2:.3f}")
        vf_simple.append(f"eq=brightness={br2:.4f}:contrast={ct2:.4f}:saturation={sat2:.4f}")

    # (rất nặng) optical flow
    if settings.optical_flow:
        fps = float(settings.optical_fps or 60.0)
        vf_simple.append(f"minterpolate=fps={fps:.0f}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1")



    # (nhẹ) Look preset — tăng độ tươi & bắt mắt (đặc biệt hợp đồ ăn)
    lp = (settings.look_preset or "off").strip().lower()
    if lp != "off":
        if lp == "food_bright":
            vf_simple.append("eq=brightness=0.035:contrast=1.12:saturation=1.28:gamma=0.98")
            vf_simple.append("unsharp=5:5:0.6:3:3:0.2")
        elif lp == "food_warm":
            vf_simple.append("eq=brightness=0.030:contrast=1.10:saturation=1.32:gamma=0.98")
            vf_simple.append("colorbalance=rs=0.03:gs=0.01:bs=-0.02:rm=0.01:gm=0.00:bm=-0.01")
            vf_simple.append("unsharp=5:5:0.55:3:3:0.15")
        elif lp == "pop":
            vf_simple.append("eq=brightness=0.020:contrast=1.14:saturation=1.40:gamma=0.99")
            vf_simple.append("unsharp=5:5:0.50:3:3:0.10")
        elif lp == "clean":
            vf_simple.append("eq=brightness=0.015:contrast=1.08:saturation=1.18:gamma=1.00")
            vf_simple.append("unsharp=5:5:0.45:3:3:0.10")


    # (HQ) Upscale/Sharpen: tăng độ nét + màu sắc (không tạo "chi tiết thật", nhưng nhìn rõ hơn)
    hq_mode = str(getattr(settings, "hq_mode", "off") or "off").strip().lower()
    hq_strength = float(max(0, min(100, int(getattr(settings, "hq_strength", 60) or 60)))) / 100.0
    if w and h and hq_mode in ("supersample2x", "1080", "4k"):
        # Strength maps
        ua = 0.40 + 0.90 * hq_strength   # luma amount
        uc = 0.12 + 0.35 * hq_strength   # chroma amount
        sat_boost = 1.05 + 0.25 * hq_strength
        ct_boost  = 1.02 + 0.06 * hq_strength

        if hq_mode == "supersample2x":
            # 2x supersample -> sharpen -> downsample (giữ nguyên độ phân giải output)
            vf_simple.append("scale=trunc(iw*2/2)*2:trunc(ih*2/2)*2:flags=lanczos")
            vf_simple.append(f"unsharp=5:5:{ua:.3f}:3:3:{uc:.3f}")
            vf_simple.append(f"eq=contrast={ct_boost:.3f}:saturation={sat_boost:.3f}")
            vf_simple.append(f"scale={int(w)}:{int(h)}:flags=lanczos")
        else:
            tw, th = (1080, 1920) if hq_mode == "1080" else (2160, 3840)
            # Fill target without black bars
            vf_simple.append(f"scale={tw}:{th}:flags=lanczos:force_original_aspect_ratio=increase")
            vf_simple.append(f"crop={tw}:{th}:(iw-{tw})/2:(ih-{th})/2")
            vf_simple.append(f"unsharp=5:5:{ua:.3f}:3:3:{uc:.3f}")
            vf_simple.append(f"eq=contrast={ct_boost:.3f}:saturation={sat_boost:.3f}")

    # (nhẹ) Khung viền (frame) — tạo cảm giác nổi bật (không bo góc)
    if settings.frame_enable:
        vf_simple.append("drawbox=x=0:y=0:w=iw:h=ih:color=white@0.70:t=24")
        vf_simple.append("drawbox=x=12:y=12:w=iw-24:h=ih-24:color=black@0.18:t=5")

    return vf_simple

def build_af(settings: VideoSettings) -> List[str]:
    af: List[str] = []
    if settings.reverse:
        af.append("areverse")
    vol = float(getattr(settings, "lr_volume", 1.0))
    if vol and abs(vol - 1.0) > 1e-6:
        af.append(f"volume={vol:.6f}")
    return af


def build_filter_complex_combo(settings: VideoSettings, duration: float, has_audio: bool, fps_in: float) -> Tuple[str, str, Optional[str]]:
    """Combo pipeline:
    - Cắt -> (reverse/mirror per segment) -> speed per segment -> nối (transition theo tỉ lệ K điểm nối).
    - Giữ audio (nếu có) với concat hoặc acrossfade khi dùng transition.
    """
    segs = settings.planned_segments or [(0.0, duration)]
    order = settings.planned_order or list(range(len(segs)))
    speeds = settings.planned_speeds or [1.0] * len(segs)

    
    # Consistent FPS/timebase for xfade
    # - Nếu bật optical_flow: dùng optical_fps
    # - Nếu giữ FPS gốc: dùng fps_in (fps của video đầu vào)
    # - Nếu user set fps_out: dùng fps_out
    # - Fallback: fps_in
    if getattr(settings, "optical_flow", False):
        fps_target = float(getattr(settings, "optical_fps", 60.0) or 60.0)
    else:
        if getattr(settings, "keep_fps", True):
            fps_target = float(fps_in or 30.0)
        else:
            fps_target = float(getattr(settings, "fps_out", None) or (fps_in or 30.0))
    fps_target = max(1.0, fps_target)

    # Build per-segment chains
    lines: List[str] = []
    vouts: List[str] = []
    aouts: List[str] = []

    for idx, seg_i in enumerate(order):
        st, ed = segs[seg_i]
        sp = float(speeds[seg_i]) if seg_i < len(speeds) else 1.0
        if sp <= 0: sp = 1.0

        vlabel = f"v{idx}"
        v_chain = [f"trim=start={st:.6f}:end={ed:.6f}", "setpts=PTS-STARTPTS"]

        # reverse/mirror per segment (đúng yêu cầu)
        if getattr(settings, "reverse", False):
            v_chain += ["reverse", "setpts=PTS-STARTPTS"]
        if getattr(settings, "mirror", False):
            v_chain.append("hflip")

        if getattr(settings, "combo_speed_enable", False) and abs(sp - 1.0) > 1e-6:
            v_chain.append(f"setpts=PTS/{sp:.8f}")

        v_chain.append(f"fps={fps_target:.3f}")
        v_chain.append("settb=1/1000000")
        lines.append("[0:v:0]" + ",".join(v_chain) + f"[{vlabel}]")
        vouts.append(f"[{vlabel}]")

        if has_audio and (not getattr(settings, "mute_audio", False)):
            alabel = f"a{idx}"
            a_chain = [f"atrim=start={st:.6f}:end={ed:.6f}", "asetpts=PTS-STARTPTS"]
            if getattr(settings, "reverse", False):
                a_chain += ["areverse", "asetpts=PTS-STARTPTS"]
            if getattr(settings, "combo_speed_enable", False) and abs(sp - 1.0) > 1e-6:
                a_chain.append(atempo_filter(sp))
            a_chain.append("aformat=sample_fmts=fltp")
            lines.append("[0:a:0]" + ",".join(a_chain) + f"[{alabel}]")
            aouts.append(f"[{alabel}]")

    n = len(vouts)
    if n == 0:
        raise ValueError("No segments to concat")
    if n == 1:
        lines.append(f"{vouts[0]}copy[vcat]")
        if aouts:
            lines.append(f"{aouts[0]}acopy[acat]")
            return ";".join(lines), "[vcat]", "[acat]"
        return ";".join(lines), "[vcat]", None

    # durations after speed
    seg_durs: List[float] = []
    for seg_i in order:
        st, ed = segs[seg_i]
        sp = float(speeds[seg_i]) if seg_i < len(speeds) else 1.0
        if sp <= 0: sp = 1.0
        seg_durs.append(max(0.0, (ed - st) / sp))

    # Choose EXACT ~K transition positions based on ratio
    trans_enabled = bool(getattr(settings, "transitions_enable", False))
    trans_ratio = float(getattr(settings, "transitions_prob", 0.0) or 0.0)
    trans_ratio = max(0.0, min(1.0, trans_ratio))
    trans_max_ratio = float(getattr(settings, "transitions_max_ratio", 0.0) or 0.0)
    trans_max_ratio = max(0.0, min(1.0, trans_max_ratio))
    trans_max_sec = float(getattr(settings, "transitions_max_sec", 0.0) or 0.0)
    trans_max_sec = max(0.0, trans_max_sec)
    transitions = list(getattr(settings, "transitions_effects", []) or [])

    joins = n - 1
    trans_pos: set[int] = set()
    if trans_enabled and transitions and trans_ratio > 0 and joins > 0:
        desired = trans_ratio * joins
        k = int(math.floor(desired))
        if random.random() < (desired - k):
            k += 1
        k = max(0, min(joins, k))
        if k > 0:
            # positions are i in [1..n-1] joining i-1 with i
            trans_pos = set(random.sample(list(range(1, n)), k))

    def _norm_v(label_in: str, label_out: str) -> str:
        return f"{label_in}fps={fps_target:.3f},settb=1/1000000{label_out}"

    def _norm_a(label_in: str, label_out: str) -> str:
        return f"{label_in}aresample=async=1:first_pts=0{label_out}"

    cur_v = vouts[0]
    cur_a = aouts[0] if aouts else None
    cur_dur = seg_durs[0]

    for i in range(1, n):
        outv = f"[vx{i}]"
        outa = f"[ax{i}]" if cur_a else None
        use_trans = (i in trans_pos)

        if use_trans:
            prev_d = seg_durs[i-1]
            next_d = seg_durs[i]

            caps: List[float] = []
            if trans_max_sec > 0: caps.append(trans_max_sec)
            if trans_max_ratio > 0: caps.append(trans_max_ratio * min(prev_d, next_d))
            cap = min(caps) if caps else 0.0

            max_allowed = min(prev_d, next_d) - 0.02
            dur = max(0.0, min(cap, max_allowed))

            if dur >= 0.02:
                tr = random.choice(transitions)
                offset = max(0.0, cur_dur - dur)
                lines.append(f"{cur_v}{vouts[i]}xfade=transition={tr}:duration={dur:.3f}:offset={offset:.3f}{outv}")
                lines.append(_norm_v(outv, outv))
                if cur_a and outa:
                    lines.append(f"{cur_a}{aouts[i]}acrossfade=d={dur:.3f}:c1=tri:c2=tri{outa}")
                    lines.append(_norm_a(outa, outa))
                    cur_a = outa
                cur_dur = cur_dur + next_d - dur
                cur_v = outv
                continue

        # concat
        lines.append(f"{cur_v}{vouts[i]}concat=n=2:v=1:a=0{outv}")
        lines.append(_norm_v(outv, outv))
        cur_v = outv
        cur_dur = cur_dur + seg_durs[i]

        if cur_a and outa:
            lines.append(f"{cur_a}{aouts[i]}concat=n=2:v=0:a=1{outa}")
            lines.append(_norm_a(outa, outa))
            cur_a = outa

    lines.append(f"{cur_v}copy[vcat]")
    if cur_a:
        lines.append(f"{cur_a}acopy[acat]")
        return ";".join(lines), "[vcat]", "[acat]"
    return ";".join(lines), "[vcat]", None


def _detect_hw_encoder(prefer_hevc: bool = False) -> Optional[str]:
    """Return best available HW encoder name (h264/hevc) among NVENC/QSV/AMF, else None."""
    # cache on function
    if not hasattr(_detect_hw_encoder, "_cache"):
        _detect_hw_encoder._cache = {}  # type: ignore[attr-defined]
    cache = _detect_hw_encoder._cache  # type: ignore[attr-defined]
    key = "hevc" if prefer_hevc else "h264"
    if key in cache:
        return cache[key]
    try:
        import subprocess, re as _re
        p = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True, check=False)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        encs = set(_re.findall(r"\b(h264_nvenc|hevc_nvenc|h264_qsv|hevc_qsv|h264_amf|hevc_amf)\b", out))
    except Exception:
        encs = set()
    order = ["hevc_nvenc","hevc_qsv","hevc_amf"] if prefer_hevc else ["h264_nvenc","h264_qsv","h264_amf"]
    for e in order:
        if e in encs:
            cache[key] = e
            return e
    cache[key] = None
    return None


def _hw_encoder_candidates(prefer_hevc: bool = False) -> List[str]:
    """Ordered encoder candidates to try.
    Includes HW encoders detected in this FFmpeg build and finally '__cpu__' as a safe fallback.
    Runtime will retry with next candidate if encoder init fails (e.g., NVENC driver mismatch).
    """
    try:
        import subprocess, re as _re
        p = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True, check=False)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        encs = set(_re.findall(r"\b(h264_nvenc|hevc_nvenc|h264_qsv|hevc_qsv|h264_amf|hevc_amf)\b", out))
    except Exception:
        encs = set()

    order = ["hevc_nvenc", "hevc_qsv", "hevc_amf"] if prefer_hevc else ["h264_nvenc", "h264_qsv", "h264_amf"]
    cands: List[str] = [e for e in order if e in encs]
    cands.append("__cpu__")
    return cands


def _is_hw_encoder(name: str) -> bool:
    return name in ("h264_nvenc","hevc_nvenc","h264_qsv","hevc_qsv","h264_amf","hevc_amf")
def build_ffmpeg_cmd(job: Job, threads_per_job: int = 0, vcodec_override: Optional[str] = None) -> List[str]:
    inp = job.input_path
    outp = job.output_path
    s = job.settings
    meta = job.meta

    # Output size may differ when HQ mode outputs 1080/4K
    out_w = int(meta.width or 0)
    out_h = int(meta.height or 0)
    hq_mode = str(getattr(s, 'hq_mode', 'off') or 'off').strip().lower()
    if hq_mode == '1080':
        out_w, out_h = 1080, 1920
    elif hq_mode == '4k':
        out_w, out_h = 2160, 3840

    overlay_on = bool(getattr(s, "overlay_enable", False)) and bool(getattr(s, "overlay_path", "") or "")
    overlay_path = str(getattr(s, "overlay_path", "") or "").strip()
    overlay_opacity = float(max(0, min(100, int(getattr(s, "overlay_opacity", 40))))) / 100.0

    cmd: List[str] = [FFMPEG, "-y", "-hide_banner", "-nostdin", "-i", inp]

    # Overlay needs an extra input
    if overlay_on and overlay_path:
        cmd += ["-loop", "1", "-i", overlay_path]

    if threads_per_job and threads_per_job > 0:
        cmd += ["-threads", str(int(threads_per_job))]

    # Keep fps: prefer filter fps (more stable with filter_complex)
    if s.mute_audio:
        cmd += ["-an"]

    has_audio = bool(meta.has_audio) and (not s.mute_audio)

    # =========================
    # FILTER GRAPH
    # =========================
    sparkle_on = bool(getattr(s, "sparkle_enable", False))

    if s.combo_enable and meta.duration and meta.duration > 0:
        # Combo creates vcat/acat; reverse/mirror per segment already done
        fc, vcat, acat = build_filter_complex_combo(s, float(meta.duration), has_audio=has_audio, fps_in=float(meta.fps or 30.0))

        vf_post = build_vf(s, meta.width, meta.height, apply_reverse_mirror=False) or ["null"]
        lines = [fc, f"{vcat}" + ",".join(vf_post) + "[vbase]"]

        a_map = None
        if acat and has_audio:
            af_post = build_af(s)
            if af_post:
                lines.append(f"{acat}" + ",".join(af_post) + "[abase]")
                a_map = "[abase]"
            else:
                a_map = acat

        # Overlay after all filters
        if overlay_on and overlay_path:
            lines.append(
                f"[1:v]scale={out_w}:{out_h},format=rgba,colorchannelmixer=aa={overlay_opacity:.4f}[ov]"
            )
            lines.append("[vbase][ov]overlay=0:0:format=auto:shortest=1[vout]")
            v_map = "[vout]"
        else:
            v_map = "[vbase]"

        cmd += ["-filter_complex", ";".join(lines), "-map", v_map]
        if has_audio and a_map:
            cmd += ["-map", a_map]
        elif has_audio:
            cmd += ["-map", "0:a?"]

    else:
        # Non-combo
        vf = build_vf(s, meta.width, meta.height, apply_reverse_mirror=True) or []
        af = build_af(s) if has_audio else []

        # Determine whether vf contains complex graph (sparkle) => must use filter_complex
        vf_chain = ",".join(vf) if vf else "null"
        needs_fc = overlay_on or sparkle_on or (";" in vf_chain)

        if (not s.keep_fps) and s.fps_out:
            # apply fps as filter for stability
            vf_chain = f"{vf_chain},fps={float(s.fps_out):.3f}"
        elif s.keep_fps and meta.fps:
            pass

        if needs_fc:
            lines: List[str] = []
            lines.append(f"[0:v]{vf_chain}[vbase]")

            if overlay_on and overlay_path:
                lines.append(f"[1:v]scale={out_w}:{out_h},format=rgba,colorchannelmixer=aa={overlay_opacity:.4f}[ov]")
                lines.append("[vbase][ov]overlay=0:0:format=auto:shortest=1[vout]")
                v_map = "[vout]"
            else:
                v_map = "[vbase]"

            if has_audio:
                if af:
                    lines.append(f"[0:a]{','.join(af)}[aout]")
                    cmd += ["-filter_complex", ";".join(lines), "-map", v_map, "-map", "[aout]"]
                else:
                    cmd += ["-filter_complex", ";".join(lines), "-map", v_map, "-map", "0:a?"]
            else:
                cmd += ["-filter_complex", ";".join(lines), "-map", v_map]
        else:
            if vf and vf_chain != "null":
                cmd += ["-vf", vf_chain]
            if has_audio and af:
                cmd += ["-af", ",".join(af)]

    # =========================
    # ENCODE (auto HW encode)
    # =========================
    prefer_hevc = (s.preset == "h265")
    max_q = bool(getattr(s, "max_quality", False))

    chosen = vcodec_override if vcodec_override else (_detect_hw_encoder(prefer_hevc=prefer_hevc) or "__cpu__")

    if chosen != "__cpu__" and _is_hw_encoder(chosen):
        hw = chosen
        # HW encoder settings (fast)
        cmd += ["-c:v", hw, "-pix_fmt", "yuv420p"]
        if "nvenc" in hw:
            # NVENC: CQ (vbr)
            if max_q:
                cmd += ["-preset", "p6", "-rc", "vbr", "-cq", "14", "-b:v", "0"]
            else:
                cmd += ["-preset", "p4", "-rc", "vbr", "-cq", "18", "-b:v", "0"]
        elif "qsv" in hw:
            # QSV: global_quality (lower is better). 16~22 usually good.
            if max_q:
                cmd += ["-preset", "veryfast", "-global_quality", "16"]
            else:
                cmd += ["-preset", "veryfast", "-global_quality", "20"]
        elif "amf" in hw:
            # AMF: use CQP-like knobs when available
            if max_q:
                cmd += ["-quality", "balanced", "-rc", "cqp", "-qp_i", "16", "-qp_p", "16", "-qp_b", "16"]
            else:
                cmd += ["-quality", "balanced", "-rc", "cqp", "-qp_i", "18", "-qp_p", "18", "-qp_b", "18"]
    else:
        # CPU fallback
        if s.preset == "h265":
            crf = "16" if max_q else "18"
            preset = "fast" if max_q else "medium"
            cmd += ["-c:v", "libx265", "-crf", crf, "-preset", preset, "-pix_fmt", "yuv420p"]
        else:
            crf = "14" if max_q else "18"
            preset = "veryfast" if max_q else "medium"
            cmd += ["-c:v", "libx264", "-crf", crf, "-preset", preset, "-pix_fmt", "yuv420p"]


    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k"]

    # mp4 faststart
    if str(outp).lower().endswith((".mp4", ".m4v", ".mov")):
        cmd += ["-movflags", "+faststart"]

    # Ensure output ends with the main video (overlay input is looped)
    if overlay_on and overlay_path:
        cmd += ["-shortest"]
    cmd += ["-progress", "pipe:1", "-nostats", outp]
    return cmd

class ExportWorker(QThread):
    log = Signal(str)
    job_started = Signal(int, str)
    job_progress = Signal(int, int)
    job_done = Signal(int, bool, str)
    all_done = Signal()

    def __init__(self, jobs: List[Job], max_workers: int = 1, threads_per_job: int = 0):
        super().__init__()
        self.jobs = jobs
        self.max_workers = max(1, int(max_workers))
        self.threads_per_job = int(threads_per_job) if threads_per_job else 0
        self._stop = False

    def stop(self):
        self._stop = True


    def _run_one(self, job: Job) -> Tuple[int, bool, str]:

        row = job.row

        try:

            self.job_started.emit(row, "Đang xử lý…")


            prefer_hevc = (job.settings.preset == "h265")

            candidates = _hw_encoder_candidates(prefer_hevc=prefer_hevc)


            # Try encoders in order (NVENC -> QSV -> AMF -> CPU)

            last_tail: List[str] = []

            for attempt, enc in enumerate(candidates, start=1):

                if self._stop:

                    return (row, False, "Đã dừng")


                cmd = build_ffmpeg_cmd(job, threads_per_job=self.threads_per_job, vcodec_override=enc)

                self.log.emit(f"[ENC] Attempt {attempt}/{len(candidates)}: {enc}")

                self.log.emit("[CMD] " + quote_cmd(cmd))


                proc = popen_ffmpeg_hidden(cmd)

                out_time_ms = 0

                tail: List[str] = []


                for line in proc.stdout:

                    if self._stop:

                        try:

                            proc.kill()

                        except Exception:

                            pass

                        return (row, False, "Đã dừng")


                    line = (line or "").rstrip("\n")

                    if line:

                        tail.append(line)

                        if len(tail) > 120:

                            tail = tail[-120:]


                    # progress parser (ffmpeg -progress)

                    stripped = (line or "").strip()

                    if stripped and "=" in stripped:

                        k, v = stripped.split("=", 1)

                        if k == "out_time_ms":

                            try:

                                out_time_ms = int(v)

                                if job.meta.duration and job.meta.duration > 0:

                                    pct = int(min(100, max(0, (out_time_ms / 1_000_000) / job.meta.duration * 100)))

                                    self.job_progress.emit(row, pct)

                            except Exception:

                                pass

                        elif k == "progress" and v == "end":

                            self.job_progress.emit(row, 100)


                    # emit log (throttle a bit: only emit non-progress lines or periodic)

                    if stripped and (not stripped.startswith("frame=")) and (not stripped.startswith("fps=")):

                        self.log.emit(stripped)


                code = proc.wait()

                last_tail = tail


                if code == 0:

                    return (row, True, "Hoàn thành")


                # If HW encoder fails, try next candidate

                combined = "\n".join(tail[-80:])

                if _should_fallback_encoder(enc, combined):

                    self.log.emit(f"[WARN] Encoder {enc} failed. Falling back to next candidate…")

                    continue


                # Non-encoder error: stop and report tail for debugging

                tail_msg = "\n".join(tail[-25:]) if tail else ""

                return (row, False, f"FFmpeg lỗi (code={code})\n{tail_msg}")


            # All candidates failed

            tail_msg = "\n".join(last_tail[-25:]) if last_tail else ""

            return (row, False, f"FFmpeg lỗi: tất cả encoder đều thất bại.\n{tail_msg}")


        except Exception as e:

            return (row, False, f"Lỗi: {e}")


    def run(self):
        with ThreadPoolExecutor(max_workers=self.max_workers) as ex:
            futures = []
            for job in self.jobs:
                if self._stop:
                    break
                futures.append(ex.submit(self._run_one, job))

            for fut in as_completed(futures):
                row, ok, msg = fut.result()
                self.job_done.emit(row, ok, msg)

        self.all_done.emit()

# =========================
# Drop card
# =========================

class DropCard(QFrame):
    files_dropped = Signal(list)
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(96)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)

        self.title = QLabel("KÉO THẢ VIDEO VÀO ĐÂY (hoặc bấm để chọn)")
        self.title.setAlignment(Qt.AlignCenter)

        f = QFont()
        f.setPointSize(15)
        f.setBold(True)
        self.title.setFont(f)
        self.title.setStyleSheet("color: #FFFFFF;")

        lay.addWidget(self.title)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        paths = []
        for u in urls:
            p = u.toLocalFile()
            if p:
                paths.append(p)
        if paths:
            self.files_dropped.emit(paths)

# =========================
# Main window
# =========================
def _seed_for_file(global_seed: int, path: str) -> int:
    h = hashlib.sha256((str(global_seed) + "|" + path).encode("utf-8", errors="ignore")).hexdigest()
    return int(h[:16], 16)

class RandomOptionsDialog(QDialog):
    saved = Signal(dict)

    def __init__(self, parent: QWidget, current_enabled: Dict[str, bool]):
        super().__init__(parent)
        self.setWindowTitle("Tùy chọn Random thông số (nhẹ)")
        self.resize(420, 480)

        v = QVBoxLayout(self)

        info = QLabel("Chọn các thông số sẽ được random nhẹ (chỉ áp dụng khi bật Random nhẹ).")
        info.setWordWrap(True)
        v.addWidget(info)

        self.listw = QListWidget()
        self._items: Dict[str, QListWidgetItem] = {}
        for key, label in LIGHT_RANDOM_FIELDS:
            it = QListWidgetItem(label)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if current_enabled.get(key, False) else Qt.Unchecked)
            self.listw.addItem(it)
            self._items[key] = it
        v.addWidget(self.listw, 1)

        btn_row = QHBoxLayout()
        btn_all = QPushButton("Chọn tất cả")
        btn_none = QPushButton("Bỏ chọn tất cả")
        btn_row.addWidget(btn_all)
        btn_row.addWidget(btn_none)
        btn_row.addStretch(1)
        v.addLayout(btn_row)

        btn_all.clicked.connect(lambda: self._set_all(True))
        btn_none.clicked.connect(lambda: self._set_all(False))

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _set_all(self, checked: bool):
        for item in self._items.values():
            item.setCheckState(Qt.Checked if checked else Qt.Unchecked)

    def _on_save(self):
        enabled: Dict[str, bool] = {}
        for key, item in self._items.items():
            enabled[key] = (item.checkState() == Qt.Checked)
        self.saved.emit(enabled)
        self.accept()


class TransitionEffectsDialog(QDialog):
    saved = Signal(list)

    def __init__(self, parent: QWidget, enabled_effects: List[str]):
        super().__init__(parent)
        self.setWindowTitle("Chọn hiệu ứng chuyển tiếp (xfade)")
        self.resize(420, 520)

        v = QVBoxLayout(self)
        info = QLabel("Chọn các hiệu ứng được phép random khi nối đoạn.\n(Hiệu ứng dùng filter xfade của FFmpeg)")
        info.setWordWrap(True)
        v.addWidget(info)

        self.listw = QListWidget()
        self.listw.setSelectionMode(QAbstractItemView.NoSelection)
        v.addWidget(self.listw, 1)

        enabled_set = set(enabled_effects or [])
        for eff in DEFAULT_TRANSITION_EFFECTS:
            it = QListWidgetItem(eff)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if eff in enabled_set else Qt.Unchecked)
            self.listw.addItem(it)

        row = QHBoxLayout()
        btn_all = QPushButton("Chọn tất cả")
        btn_none = QPushButton("Bỏ chọn tất cả")
        row.addWidget(btn_all); row.addWidget(btn_none)
        row.addStretch(1)
        v.addLayout(row)

        def _set_all(state: bool):
            for i in range(self.listw.count()):
                it = self.listw.item(i)
                it.setCheckState(Qt.Checked if state else Qt.Unchecked)

        btn_all.clicked.connect(lambda: _set_all(True))
        btn_none.clicked.connect(lambda: _set_all(False))

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        v.addWidget(buttons)

        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)

    def _on_save(self):
        effs: List[str] = []
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            if it.checkState() == Qt.Checked:
                effs.append(it.text())
        # fallback để tránh rỗng
        if not effs:
            effs = ["fade"]
        self.saved.emit(effs)
        self.accept()


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        # Lock mouse-wheel on inputs unless clicked (prevents accidental value changes)
        self._wheel_lock_filter = WheelLockFilter(self)
        QtWidgets.QApplication.instance().installEventFilter(self._wheel_lock_filter)
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 820)
        # Random thông số nhẹ: mặc định bật các thông số 'an toàn'
        self._light_enabled_fields: Dict[str, bool] = {
            "speed": False,
            "rotate": True,
            "brightness": True,
            "contrast": True,
            "saturation": True,
            "gamma": True,
            "hue": False,
            "scale": True,
            "crop": True,
            "volume": False,
        }

        # Transition effects allowed
        self._trans_effects: List[str] = list(DEFAULT_TRANSITION_EFFECTS)

        self._rows: List[Dict[str, Any]] = []
        self._jobs: List[Job] = []
        self._worker: Optional[ExportWorker] = None

        self._build_ui()
        self._load_ui_state()
        self._check_tools()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        self.drop = DropCard()
        self.drop.files_dropped.connect(self._on_drop)
        self.drop.clicked.connect(self._pick_files)
        root.addWidget(self.drop)

        top = QHBoxLayout()
        self.btn_clear = QPushButton("Xóa danh sách")
        top.addWidget(self.btn_clear)

        top.addSpacing(12)
        top.addWidget(QLabel("Output folder"))
        self.txt_outdir = QLineEdit()
        self.btn_outdir = QPushButton("Chọn…")
        self.btn_open_out = QPushButton("Mở")
        top.addWidget(self.txt_outdir, 1)
        top.addWidget(self.btn_outdir)
        top.addWidget(self.btn_open_out)

        top.addSpacing(12)
        top.addWidget(QLabel("sl video xử lý/1 lần"))
        self.spin_workers = QSpinBox(); self.spin_workers.setRange(1, 8); self.spin_workers.setValue(1)
        top.addWidget(self.spin_workers)

        top.addSpacing(8)
        top.addWidget(QLabel("số luồng FFmpeg (0-auto)"))
        self.spin_threads = QSpinBox(); self.spin_threads.setRange(0, 32); self.spin_threads.setValue(0)
        top.addWidget(self.spin_threads)

        root.addLayout(top)

        self.btn_clear.clicked.connect(self._clear_list)
        self.btn_outdir.clicked.connect(self._pick_outdir)
        self.btn_open_out.clicked.connect(lambda: open_folder(self.txt_outdir.text().strip() or "."))

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter, 1)

        left = QWidget()
        llay = QVBoxLayout(left)
        llay.setContentsMargins(0, 0, 0, 0)
        llay.setSpacing(8)

        vid_btns = QHBoxLayout()
        self.chk_all_video = QCheckBox("All video")
        self.chk_all_video.setToolTip("Bật = chọn tất cả video. Tắt = bỏ chọn tất cả.")
        self.chk_all_video.stateChanged.connect(self._on_all_video_toggled)
        vid_btns.addWidget(self.chk_all_video)
        vid_btns.addStretch(1)
        llay.addLayout(vid_btns)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Use", "#", "File", "Dur(s)", "Progress", "Status", "Output"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        llay.addWidget(self.table, 1)

        splitter.addWidget(left)

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(10)

        act_card = QFrame()
        act_card.setObjectName("Card")
        act_lay = QHBoxLayout(act_card)
        act_lay.setContentsMargins(12, 12, 12, 12)
        self.btn_start = QPushButton("Xuất Video")
        self.btn_stop = QPushButton("Dừng")
        self.btn_start.setObjectName("BtnStart")
        self.btn_stop.setObjectName("BtnStop")
        self.btn_start.setStyleSheet("QPushButton#BtnStart{background:#1F6F3D;border:1px solid #2F2F2F;border-radius:12px;padding:10px 14px;font-weight:600;}QPushButton#BtnStart:hover{border-color:#6EE7B7;}QPushButton#BtnStart:pressed{background:#175732;}")
        self.btn_stop.setStyleSheet("QPushButton#BtnStop{background:#7A2323;border:1px solid #2F2F2F;border-radius:12px;padding:10px 14px;font-weight:600;}QPushButton#BtnStop:hover{border-color:#FCA5A5;}QPushButton#BtnStop:pressed{background:#5E1B1B;}")
        self.btn_stop.setEnabled(False)
        act_lay.addWidget(self.btn_start, 1)
        act_lay.addWidget(self.btn_stop, 1)
        rlay.addWidget(act_card)

        self.overall = QProgressBar()
        self.overall.setValue(0)
        rlay.addWidget(self.overall)

        self.btn_start.clicked.connect(self._start)
        self.btn_stop.clicked.connect(self._stop)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        settings_wrap = QWidget()
        sroot = QVBoxLayout(settings_wrap)
        sroot.setContentsMargins(0, 0, 0, 0)
        sroot.setSpacing(10)

        g_export = QGroupBox("Cài đặt xuất")
        form = QFormLayout(g_export)
        self.cbo_preset = QComboBox()
        self.cbo_preset.addItem("H.264 (khuyên dùng)", "h264")
        self.cbo_preset.addItem("H.265", "h265")
        form.addRow("Preset", self.cbo_preset)

        self.chk_max_quality = QCheckBox("Chất lượng tối đa (file có thể nặng)")
        self.chk_max_quality.setToolTip("Giảm CRF + preset chậm hơn để ưu tiên chất lượng. Dung lượng có thể tăng.")
        form.addRow("Quality", self.chk_max_quality)

        # HQ Upscale/Sharpen (tăng nét, màu sắc)
        hq_row = QHBoxLayout()
        self.cbo_hq = QComboBox()
        self.cbo_hq.addItem("Tắt", "off")
        self.cbo_hq.addItem("Siêu nét (2x supersample)", "supersample2x")
        self.cbo_hq.addItem("Xuất 1080x1920", "1080")
        self.cbo_hq.addItem("Xuất 4K dọc (2160x3840)", "4k")
        self.cbo_hq.setToolTip("Tăng độ nét & màu.\n- 2x supersample: nét hơn nhưng vẫn giữ đúng độ phân giải gốc (ít nặng).\n- 1080/4K: tăng độ phân giải output (file nặng hơn).")
        self.spin_hq_strength = QSpinBox(); self.spin_hq_strength.setRange(0, 100); self.spin_hq_strength.setValue(60)
        hq_row.addWidget(self.cbo_hq, 1)
        hq_row.addSpacing(10)
        hq_row.addWidget(QLabel("Cường độ %"))
        hq_row.addWidget(self.spin_hq_strength)
        form.addRow("Nét/4K", hq_row)

        fps_row = QHBoxLayout()
        self.chk_keep_fps = QCheckBox("Giữ FPS gốc")
        self.chk_keep_fps.setChecked(True)
        self.txt_fps = QLineEdit(); self.txt_fps.setPlaceholderText("vd: 60"); self.txt_fps.setEnabled(False)
        self.chk_keep_fps.toggled.connect(lambda v: self.txt_fps.setEnabled(not v))
        fps_row.addWidget(self.chk_keep_fps)
        fps_row.addSpacing(10)
        fps_row.addWidget(QLabel("FPS xuất"))
        fps_row.addWidget(self.txt_fps, 1)
        form.addRow("FPS", fps_row)

        self.chk_mute = QCheckBox("Tắt âm thanh")
        form.addRow("Audio", self.chk_mute)
        sroot.addWidget(g_export)

        g_feat = QGroupBox("Chức năng (tùy chỉnh nằm ngay cạnh)")
        feat = QVBoxLayout(g_feat)

        feat_btns = QHBoxLayout()
        self.btn_feat_all = QPushButton("Select all")
        self.btn_feat_none = QPushButton("Unselect all")
        feat_btns.addWidget(self.btn_feat_all)
        feat_btns.addWidget(self.btn_feat_none)
        feat_btns.addStretch(1)
        feat.addLayout(feat_btns)
        self.btn_feat_all.clicked.connect(lambda: self._set_all_features(True))
        self.btn_feat_none.clicked.connect(lambda: self._set_all_features(False))

        self.chk_reverse = QCheckBox("Đảo ngược")
        self.chk_mirror  = QCheckBox("Phản chiếu (gương)")
        feat.addWidget(self.chk_reverse)
        feat.addWidget(self.chk_mirror)

        # ===== NEW: Overlay / Sparkle / Skin (nằm dưới Phản chiếu) =====
        overlay_row = QHBoxLayout()
        self.chk_overlay = QCheckBox("Lớp phủ (Overlay ảnh)")
        self.txt_overlay = QLineEdit(); self.txt_overlay.setPlaceholderText("Chọn ảnh PNG/JPG để phủ lên video...")
        self.btn_overlay = QPushButton("Chọn ảnh...")
        self.spin_overlay_opacity = QSpinBox(); self.spin_overlay_opacity.setRange(0, 100); self.spin_overlay_opacity.setValue(40)
        overlay_row.addWidget(self.chk_overlay)
        overlay_row.addStretch(1)
        overlay_row.addWidget(QLabel("Trong suốt %"))
        overlay_row.addWidget(self.spin_overlay_opacity)
        feat.addLayout(overlay_row)

        overlay_path_row = QHBoxLayout()
        overlay_path_row.addWidget(self.txt_overlay, 1)
        overlay_path_row.addWidget(self.btn_overlay)
        feat.addLayout(overlay_path_row)


        skin_row = QHBoxLayout()
        self.chk_skin = QCheckBox("Trẻ hóa da (Skin)")
        self.spin_skin_intensity = QSpinBox(); self.spin_skin_intensity.setRange(0, 100); self.spin_skin_intensity.setValue(50)
        skin_row.addWidget(self.chk_skin)
        skin_row.addStretch(1)
        skin_row.addWidget(QLabel("Cường độ %"))
        skin_row.addWidget(self.spin_skin_intensity)
        feat.addLayout(skin_row)
        # Look preset (nhẹ) + Frame (nhẹ) — thay thế Sparkle
        look_row = QHBoxLayout()
        look_row.addWidget(QLabel("Màu sắc (nhẹ):"))
        self.cbo_look = QComboBox()
        self.cbo_look.addItem("Tắt", "off")
        self.cbo_look.addItem("Đồ ăn: sáng & bắt mắt", "food_bright")
        self.cbo_look.addItem("Đồ ăn: ấm & pop", "food_warm")
        self.cbo_look.addItem("Tươi vui (pop)", "pop")
        self.cbo_look.addItem("Trong trẻo (clean)", "clean")
        self.cbo_look.setToolTip("Tăng độ tươi & bắt mắt. Hợp video đồ ăn.")
        look_row.addWidget(self.cbo_look, 1)
        self.chk_frame = QCheckBox("Khung viền (nhẹ)")
        look_row.addWidget(self.chk_frame)
        feat.addLayout(look_row)



        def _pick_overlay():
            fp, _ = QFileDialog.getOpenFileName(self, "Chọn ảnh lớp phủ", "", "Images (*.png *.jpg *.jpeg *.webp);;All Files (*)")
            if fp:
                self.txt_overlay.setText(fp)
                self.chk_overlay.setChecked(True)

        self.btn_overlay.clicked.connect(_pick_overlay)
        # ===== END NEW =====


        rot_row = QHBoxLayout()
        self.chk_rotate = QCheckBox("Xoay ngẫu nhiên")
        self.rot_min = QDoubleSpinBox(); self.rot_min.setRange(0, 30); self.rot_min.setDecimals(1); self.rot_min.setValue(3.0)
        self.rot_max = QDoubleSpinBox(); self.rot_max.setRange(0, 30); self.rot_max.setDecimals(1); self.rot_max.setValue(4.0)
        self.cbo_rot_dir = QComboBox()
        self.cbo_rot_dir.addItem("Trái", "left")
        self.cbo_rot_dir.addItem("Phải", "right")
        rot_row.addWidget(self.chk_rotate)
        rot_row.addStretch(1)
        rot_row.addWidget(QLabel("từ"))
        rot_row.addWidget(self.rot_min)
        rot_row.addWidget(QLabel("đến"))
        rot_row.addWidget(self.rot_max)
        rot_row.addWidget(QLabel("hướng"))
        rot_row.addWidget(self.cbo_rot_dir)
        feat.addLayout(rot_row)

        zoom_row = QHBoxLayout()
        self.chk_zoom = QCheckBox("Zoom ngẫu nhiên")
        self.zoom_min = QDoubleSpinBox(); self.zoom_min.setRange(100, 400); self.zoom_min.setDecimals(0); self.zoom_min.setValue(118)
        self.zoom_max = QDoubleSpinBox(); self.zoom_max.setRange(100, 400); self.zoom_max.setDecimals(0); self.zoom_max.setValue(127)
        zoom_row.addWidget(self.chk_zoom)
        zoom_row.addStretch(1)
        zoom_row.addWidget(QLabel("từ %"))
        zoom_row.addWidget(self.zoom_min)
        zoom_row.addWidget(QLabel("đến %"))
        zoom_row.addWidget(self.zoom_max)
        feat.addLayout(zoom_row)

        self.chk_stabilize = QCheckBox("Ổn định (deshake)")
        self.chk_enhance   = QCheckBox("Tăng nét nhẹ (unsharp)")
        self.chk_denoise   = QCheckBox("Giảm nhiễu (hqdn3d)")
        feat.addWidget(self.chk_stabilize)
        feat.addWidget(self.chk_enhance)
        feat.addWidget(self.chk_denoise)

        of_row = QHBoxLayout()
        self.chk_optflow = QCheckBox("Optical flow (minterpolate)")
        self.opt_fps = QDoubleSpinBox(); self.opt_fps.setRange(1, 240); self.opt_fps.setDecimals(0); self.opt_fps.setValue(60)
        of_row.addWidget(self.chk_optflow)
        of_row.addStretch(1)
        of_row.addWidget(QLabel("FPS"))
        of_row.addWidget(self.opt_fps)
        feat.addLayout(of_row)

        g_combo = QGroupBox("Combo (random 1 lần rồi khóa)")
        cl = QVBoxLayout(g_combo)
        self.chk_combo = QCheckBox("Bật combo")
        cl.addWidget(self.chk_combo)

        row1 = QHBoxLayout()
        self.chk_combo_cut = QCheckBox("Cắt")
        self.chk_combo_speed = QCheckBox("Speed")
        self.chk_combo_shuffle = QCheckBox("Xáo trộn")
        self.chk_combo_cut.setChecked(True)
        self.chk_combo_speed.setChecked(True)
        self.chk_combo_shuffle.setChecked(True)
        row1.addWidget(self.chk_combo_cut)
        row1.addWidget(self.chk_combo_speed)
        row1.addWidget(self.chk_combo_shuffle)
        row1.addStretch(1)
        cl.addLayout(row1)

        row2 = QHBoxLayout()
        self.cut_min = QDoubleSpinBox(); self.cut_min.setRange(0.1, 60); self.cut_min.setDecimals(2); self.cut_min.setValue(2.0)
        self.cut_max = QDoubleSpinBox(); self.cut_max.setRange(0.1, 60); self.cut_max.setDecimals(2); self.cut_max.setValue(3.0)
        row2.addWidget(QLabel("Cắt từ (s)")); row2.addWidget(self.cut_min)
        row2.addWidget(QLabel("đến (s)")); row2.addWidget(self.cut_max)
        row2.addStretch(1)
        cl.addLayout(row2)

        row3 = QHBoxLayout()
        # Speed range UI (x factor): x1 = giữ nguyên; >1 nhanh hơn; <1 chậm hơn
        row3 = QHBoxLayout()
        self.seg_sp_min = QDoubleSpinBox(); self.seg_sp_min.setDecimals(2); self.seg_sp_min.setRange(0.10, 10.0); self.seg_sp_min.setValue(0.80)
        self.seg_sp_max = QDoubleSpinBox(); self.seg_sp_max.setDecimals(2); self.seg_sp_max.setRange(0.10, 10.0); self.seg_sp_max.setValue(0.90)
        row3.addWidget(QLabel('Speed từ'))
        row3.addWidget(self.seg_sp_min)
        row3.addWidget(QLabel('đến'))
        row3.addWidget(self.seg_sp_max)
        row3.addWidget(QLabel('x'))
        cl.addLayout(row3)
        def _sync_speed_widgets():
            en = self.chk_combo_speed.isChecked()
            self.seg_sp_min.setEnabled(en)
            self.seg_sp_max.setEnabled(en)
        self.chk_combo_speed.stateChanged.connect(lambda _=None: _sync_speed_widgets())
        _sync_speed_widgets()

# Transition UI (widgets are created below; state loaded in _load_ui_state)

        self.chk_trans = QCheckBox("Chuyển tiếp ngẫu nhiên")
        self.chk_trans.setChecked(False)
        cl.addWidget(self.chk_trans)

        trans_row = QHBoxLayout()
        trans_row.addWidget(QLabel("Tỉ lệ %"))
        self.trans_prob = QSpinBox(); self.trans_prob.setRange(0, 100); self.trans_prob.setValue(70)
        trans_row.addWidget(self.trans_prob)

        trans_row.addSpacing(10)
        trans_row.addWidget(QLabel("Max giây"))
        self.trans_max_sec = QDoubleSpinBox(); self.trans_max_sec.setRange(0.01, 2.0); self.trans_max_sec.setDecimals(2); self.trans_max_sec.setValue(0.25)
        trans_row.addWidget(self.trans_max_sec)

        trans_row.addSpacing(10)
        trans_row.addWidget(QLabel("Max %/đoạn"))
        self.trans_max_ratio = QSpinBox(); self.trans_max_ratio.setRange(1, 100); self.trans_max_ratio.setValue(40)
        trans_row.addWidget(self.trans_max_ratio)

        trans_row.addStretch(1)
        self.btn_trans_effects = QPushButton("Chọn hiệu ứng...")
        trans_row.addWidget(self.btn_trans_effects)
        cl.addLayout(trans_row)

        feat.addWidget(g_combo)
        sroot.addWidget(g_feat)
        # Random thông số nhẹ
        g_light = QGroupBox("Random thông số nhẹ (khó nhận ra)")
        gl = QHBoxLayout(g_light)
        self.chk_light_random = QCheckBox("Bật Random nhẹ")
        self.btn_light_opts = QPushButton("Tùy chọn...")
        gl.addWidget(self.chk_light_random)
        gl.addStretch(1)
        gl.addWidget(self.btn_light_opts)
        sroot.addWidget(g_light)

        self.btn_light_opts.clicked.connect(self._open_light_random_options)
        self.btn_trans_effects.clicked.connect(self._open_transition_effects)


        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(6000)
        sroot.addWidget(self.log, 1)

        scroll.setWidget(settings_wrap)
        rlay.addWidget(scroll, 1)

        splitter.addWidget(right)
        splitter.setSizes([820, 460])

    def _ui_state(self) -> Dict[str, Any]:
        return {
            "output_dir": self.txt_outdir.text().strip(),
            "preset": self.cbo_preset.currentData(),
            "keep_fps": self.chk_keep_fps.isChecked(),
            "fps_out": self.txt_fps.text().strip(),
            "workers": self.spin_workers.value(),
            "threads": self.spin_threads.value(),
            "features": {
                "light_random": self.chk_light_random.isChecked(),
                "light_random_fields": dict(self._light_enabled_fields),
                "reverse": self.chk_reverse.isChecked(),
                "mirror": self.chk_mirror.isChecked(),
                "hq_mode": getattr(self, "cbo_hq", QComboBox()).currentData() if hasattr(self, "cbo_hq") else "off",
                "hq_strength": int(getattr(self, "spin_hq_strength", QSpinBox()).value()) if hasattr(self, "spin_hq_strength") else 60,
            "overlay_enable": getattr(self, "chk_overlay", QCheckBox()).isChecked(),
            "overlay_path": getattr(self, "txt_overlay", QLineEdit()).text().strip() if hasattr(self, "txt_overlay") else "",
            "overlay_opacity": int(getattr(self, "spin_overlay_opacity", QSpinBox()).value()) if hasattr(self, "spin_overlay_opacity") else 40,
            "sparkle_enable": getattr(self, "chk_sparkle", QCheckBox()).isChecked(),
            "sparkle_size": int(getattr(self, "spin_sparkle_size", QSpinBox()).value()) if hasattr(self, "spin_sparkle_size") else 6,
            "sparkle_amount": int(getattr(self, "spin_sparkle_amount", QSpinBox()).value()) if hasattr(self, "spin_sparkle_amount") else 50,
            "skin_enable": getattr(self, "chk_skin", QCheckBox()).isChecked(),
            "skin_intensity": int(getattr(self, "spin_skin_intensity", QSpinBox()).value()) if hasattr(self, "spin_skin_intensity") else 50,

                "overlay_enable": getattr(self, "chk_overlay", QCheckBox()).isChecked(),
                "overlay_path": getattr(self, "txt_overlay", QLineEdit()).text().strip() if hasattr(self, "txt_overlay") else "",
                "overlay_opacity": int(getattr(self, "spin_overlay_opacity", QSpinBox()).value()) if hasattr(self, "spin_overlay_opacity") else 40,

                "sparkle_enable": getattr(self, "chk_sparkle", QCheckBox()).isChecked(),
                "sparkle_size": int(getattr(self, "spin_sparkle_size", QSpinBox()).value()) if hasattr(self, "spin_sparkle_size") else 6,
                "sparkle_amount": int(getattr(self, "spin_sparkle_amount", QSpinBox()).value()) if hasattr(self, "spin_sparkle_amount") else 50,

                "skin_enable": getattr(self, "chk_skin", QCheckBox()).isChecked(),
                "skin_intensity": int(getattr(self, "spin_skin_intensity", QSpinBox()).value()) if hasattr(self, "spin_skin_intensity") else 50,
                "mute": self.chk_mute.isChecked(),
                "max_quality": getattr(self, "chk_max_quality", QCheckBox()).isChecked(),
                "rotate": self.chk_rotate.isChecked(),
                "rot_min": float(self.rot_min.value()),
                "rot_max": float(self.rot_max.value()),
                "rot_dir": self.cbo_rot_dir.currentData(),
                "zoom": self.chk_zoom.isChecked(),
                "zoom_min": float(self.zoom_min.value()),
                "zoom_max": float(self.zoom_max.value()),
                "stabilize": self.chk_stabilize.isChecked(),
                "enhance": self.chk_enhance.isChecked(),
                "denoise": self.chk_denoise.isChecked(),
                "optflow": self.chk_optflow.isChecked(),
                "opt_fps": float(self.opt_fps.value()),
                "combo": self.chk_combo.isChecked(),
                "combo_cut": self.chk_combo_cut.isChecked(),
                "combo_speed": self.chk_combo_speed.isChecked(),
                "combo_shuffle": self.chk_combo_shuffle.isChecked(),
                "cut_min": float(self.cut_min.value()),
                "cut_max": float(self.cut_max.value()),
                "seg_sp_min": float(self.seg_sp_min.value()),
                "seg_sp_max": float(self.seg_sp_max.value()),
                "trans_enable": self.chk_trans.isChecked() if hasattr(self, "chk_trans") else False,
                "trans_prob": int(self.trans_prob.value()) if hasattr(self, "trans_prob") else 70,
                "trans_max_sec": float(self.trans_max_sec.value()) if hasattr(self, "trans_max_sec") else 0.25,
                "trans_max_ratio": int(self.trans_max_ratio.value()) if hasattr(self, "trans_max_ratio") else 40,
                "trans_effects": list(self._trans_effects) if hasattr(self, "_trans_effects") else [],
            },
            "geometry": [int(self.x()), int(self.y()), int(self.width()), int(self.height())],
        }

    def _load_ui_state(self):
        s = load_settings() or {}

        # Apply default profile (chỉ lần đầu, sau đó dùng config đã lưu)
        if not s or not bool(s.get("profile_v10_applied", False)):
            # Fixed defaults theo yêu cầu
            try:
                self.chk_reverse.setChecked(True)
                self.chk_mirror.setChecked(True)
                if hasattr(self, "chk_overlay"):
                    self.chk_overlay.setChecked(True)
                if hasattr(self, "spin_overlay_opacity"):
                    self.spin_overlay_opacity.setValue(50)
                if hasattr(self, "chk_sparkle"):
                    self.chk_sparkle.setChecked(True)
                if hasattr(self, "spin_sparkle_size"):
                    self.spin_sparkle_size.setValue(6)
                if hasattr(self, "spin_sparkle_amount"):
                    self.spin_sparkle_amount.setValue(100)
                if hasattr(self, "chk_skin"):
                    self.chk_skin.setChecked(True)
                if hasattr(self, "spin_skin_intensity"):
                    self.spin_skin_intensity.setValue(100)

                if hasattr(self, "cbo_look"):
                    idx = self.cbo_look.findData("food_bright")
                    if idx >= 0:
                        self.cbo_look.setCurrentIndex(idx)
                if hasattr(self, "chk_frame"):
                    self.chk_frame.setChecked(False)

                self.chk_rotate.setChecked(True)
                self.rot_min.setValue(3.0)
                self.rot_max.setValue(4.0)
                self.cbo_rot_dir.setCurrentIndex(0)  # left by default

                self.chk_zoom.setChecked(True)
                self.zoom_min.setValue(130.0)
                self.zoom_max.setValue(140.0)

                self.chk_combo.setChecked(True)
                self.chk_combo_cut.setChecked(True)
                self.chk_combo_speed.setChecked(True)
                self.chk_combo_shuffle.setChecked(True)
                self.cut_min.setValue(2.0)
                self.cut_max.setValue(3.0)
                self.seg_sp_min.setValue(0.75)
                self.seg_sp_max.setValue(0.90)

                self.chk_trans.setChecked(True)
                self.trans_prob.setValue(40)
            except Exception:
                pass
            # Mark applied and save immediately so lần sau giữ nguyên
            s["profile_v10_applied"] = True
            s.setdefault("features", {})
            if isinstance(s["features"], dict):
                s["features"].update({
                    "reverse": True, "mirror": True,
                    "overlay_enable": True,
                    "overlay_opacity": 50,
                    "sparkle_enable": True, "sparkle_size": 6, "sparkle_amount": 100,
                    "skin_enable": True, "skin_intensity": 100,
                    "look_preset": "food_bright",
                    "frame_enable": False,
                    "rotate_enable": True, "rot_min": 3.0, "rot_max": 4.0, "rot_dir": "left",
                    "zoom_enable": True, "zoom_min": 130.0, "zoom_max": 140.0,
                    "combo_enable": True, "combo_cut_enable": True, "combo_speed_enable": True, "combo_shuffle_enable": True,
                    "cut_min_s": 2.0, "cut_max_s": 3.0,
                    "seg_speed_min": 0.75, "seg_speed_max": 0.90,
                    "trans_enable": True, "trans_prob": 40
                })
            save_settings(s)
        try:
            if s.get("output_dir"):
                self.txt_outdir.setText(str(s["output_dir"]))
            preset = s.get("preset", "h264")
            for i in range(self.cbo_preset.count()):
                if self.cbo_preset.itemData(i) == preset:
                    self.cbo_preset.setCurrentIndex(i); break
            self.chk_keep_fps.setChecked(bool(s.get("keep_fps", True)))
            self.txt_fps.setText(str(s.get("fps_out", "")))
            self.txt_fps.setEnabled(not self.chk_keep_fps.isChecked())
            self.spin_workers.setValue(int(s.get("workers", 1)))
            self.spin_threads.setValue(int(s.get("threads", 0)))

            f = s.get("features") or {}
            if isinstance(f, dict):
                try:
                    self.chk_light_random.setChecked(bool(f.get("light_random", False)))
                except Exception:
                    pass
                lr = f.get("light_random_fields")
                if isinstance(lr, dict):
                    for k, _ in LIGHT_RANDOM_FIELDS:
                        if k in lr:
                            self._light_enabled_fields[k] = bool(lr[k])
            self.chk_reverse.setChecked(bool(f.get("reverse", False)))
            self.chk_mirror.setChecked(bool(f.get("mirror", False)))
            # HQ upscale/sharpen
            if hasattr(self, "cbo_hq"):
                try:
                    mode = str(f.get("hq_mode", "off") or "off")
                    idx2 = self.cbo_hq.findData(mode)
                    if idx2 >= 0:
                        self.cbo_hq.setCurrentIndex(idx2)
                except Exception:
                    pass
            if hasattr(self, "spin_hq_strength"):
                try:
                    self.spin_hq_strength.setValue(int(f.get("hq_strength", 60)))
                except Exception:
                    pass

            # New effects
            if hasattr(self, "chk_overlay"):
                self.chk_overlay.setChecked(bool(f.get("overlay_enable", False)))
            if hasattr(self, "txt_overlay"):
                self.txt_overlay.setText(str(f.get("overlay_path", "") or ""))
            if hasattr(self, "spin_overlay_opacity"):
                try:
                    self.spin_overlay_opacity.setValue(int(f.get("overlay_opacity", 40)))
                except Exception:
                    pass

            if hasattr(self, "cbo_look"):
                try:
                    val = str(f.get("look_preset", "off") or "off")
                    idx = self.cbo_look.findData(val)
                    if idx >= 0:
                        self.cbo_look.setCurrentIndex(idx)
                except Exception:
                    pass
            if hasattr(self, "chk_frame"):
                self.chk_frame.setChecked(bool(f.get("frame_enable", False)))

            if hasattr(self, "chk_sparkle"):
                self.chk_sparkle.setChecked(bool(f.get("sparkle_enable", False)))
            if hasattr(self, "spin_sparkle_size"):
                try:
                    self.spin_sparkle_size.setValue(int(f.get("sparkle_size", 6)))
                except Exception:
                    pass
            if hasattr(self, "spin_sparkle_amount"):
                try:
                    self.spin_sparkle_amount.setValue(int(f.get("sparkle_amount", 50)))
                except Exception:
                    pass

            if hasattr(self, "chk_skin"):
                self.chk_skin.setChecked(bool(f.get("skin_enable", False)))
            if hasattr(self, "spin_skin_intensity"):
                try:
                    self.spin_skin_intensity.setValue(int(f.get("skin_intensity", 50)))
                except Exception:
                    pass
            self.chk_mute.setChecked(bool(f.get("mute", False)))
            if hasattr(self, "chk_max_quality"):
                self.chk_max_quality.setChecked(bool(f.get("max_quality", False)))
            self.chk_rotate.setChecked(bool(f.get("rotate", False)))
            self.rot_min.setValue(float(f.get("rot_min", 3.0)))
            self.rot_max.setValue(float(f.get("rot_max", 4.0)))
            rot_dir = f.get("rot_dir", "left")
            self.cbo_rot_dir.setCurrentIndex(0 if rot_dir != "right" else 1)

            self.chk_zoom.setChecked(bool(f.get("zoom", False)))
            self.zoom_min.setValue(float(f.get("zoom_min", 118)))
            self.zoom_max.setValue(float(f.get("zoom_max", 127)))

            self.chk_stabilize.setChecked(bool(f.get("stabilize", False)))
            self.chk_enhance.setChecked(bool(f.get("enhance", False)))
            self.chk_denoise.setChecked(bool(f.get("denoise", False)))

            self.chk_optflow.setChecked(bool(f.get("optflow", False)))
            self.opt_fps.setValue(float(f.get("opt_fps", 60)))

            self.chk_combo.setChecked(bool(f.get("combo", False)))
            self.chk_combo_cut.setChecked(bool(f.get("combo_cut", True)))
            self.chk_combo_speed.setChecked(bool(f.get("combo_speed", True)))
            self.chk_combo_shuffle.setChecked(bool(f.get("combo_shuffle", True)))
            self.cut_min.setValue(float(f.get("cut_min", 2.0)))
            self.cut_max.setValue(float(f.get("cut_max", 3.0)))
            self.seg_sp_min.setValue(float(f.get("seg_sp_min", 0.8)))
            self.seg_sp_max.setValue(float(f.get("seg_sp_max", 0.9)))

            # Transition (chuyển tiếp ngẫu nhiên)
            if hasattr(self, "chk_trans"):
                try:
                    self.chk_trans.setChecked(bool(f.get("trans_enable", False)))
                    self.trans_prob.setValue(int(f.get("trans_prob", 70)))
                    self.trans_max_sec.setValue(float(f.get("trans_max_sec", 0.25)))
                    self.trans_max_ratio.setValue(int(f.get("trans_max_ratio", 40)))
                    effs = f.get("trans_effects")
                    if isinstance(effs, list) and effs:
                        self._trans_effects = [str(x) for x in effs]
                except Exception:
                    pass

            geo = s.get("geometry")
            if isinstance(geo, list) and len(geo) == 4:
                self.setGeometry(int(geo[0]), int(geo[1]), int(geo[2]), int(geo[3]))

            self.append_log("[Cấu hình] Đã tải cấu hình.")
        except Exception:
            pass



    def closeEvent(self, event):
        try:
            save_settings(self._ui_state())
        except Exception:
            pass
        super().closeEvent(event)

    def append_log(self, text: str):
        self.log.appendPlainText(text)


    def _on_all_video_toggled(self, state: int):
        """Master checkbox: bật = chọn tất cả video, tắt = bỏ chọn tất cả."""
        self._set_all_video_enabled(state == Qt.Checked)

    def _check_tools(self):
        if which("ffmpeg") is None or which("ffprobe") is None:
            QMessageBox.warning(self, "Thiếu công cụ",
                                "Không tìm thấy ffmpeg/ffprobe trong PATH.\nHãy cài FFmpeg và thêm vào PATH để tool chạy.")

    def _pick_outdir(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục output", str(Path.home()))
        if d:
            self.txt_outdir.setText(d)

    def _pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Chọn video", str(Path.home()),
            "Video (*.mp4 *.mov *.mkv *.avi *.webm *.m4v);;Tất cả (*.*)"
        )
        if files:
            self._add_videos(files)

    def _on_drop(self, paths: List[str]):
        vids = [p for p in paths if is_video_file(p)]
        if vids:
            self._add_videos(vids)

    def _clear_list(self):
        if self._worker and self._worker.isRunning():
            QMessageBox.information(self, "Đang chạy", "Đang xuất, không thể xóa.")
            return
        self.table.setRowCount(0)
        self._rows.clear()
        self._jobs.clear()
        self.overall.setValue(0)
        self.append_log("Đã xóa danh sách video.")



    def _set_all_video_enabled(self, enabled: bool):
        # tránh loop signal khi tick master
        if hasattr(self, 'chk_all_video'):
            self.chk_all_video.blockSignals(True)
            self.chk_all_video.setChecked(enabled)
            self.chk_all_video.blockSignals(False)
        for r in range(self.table.rowCount()):
            w = self.table.cellWidget(r, 0)
            if isinstance(w, QCheckBox):
                w.setChecked(enabled)
            if r < len(self._rows):
                self._rows[r]["enabled"] = enabled

    def _set_all_features(self, enabled: bool):
        for cb in [
            self.chk_reverse,
            self.chk_mirror,
            getattr(self, 'chk_overlay', self.chk_mirror),
            getattr(self, 'chk_sparkle', self.chk_mirror),
            getattr(self, 'chk_skin', self.chk_mirror),
            self.chk_rotate,
            self.chk_zoom,
            self.chk_stabilize,
            self.chk_enhance,
            self.chk_denoise,
            self.chk_optflow,
            self.chk_combo,
            self.chk_combo_cut,
            self.chk_combo_speed,
            self.chk_combo_shuffle,
        ]:
            cb.setChecked(enabled)

    def _open_light_random_options(self):
        dlg = RandomOptionsDialog(self, dict(self._light_enabled_fields))
        def _saved(d: dict):
            if isinstance(d, dict):
                for k, _ in LIGHT_RANDOM_FIELDS:
                    if k in d:
                        self._light_enabled_fields[k] = bool(d[k])
        dlg.saved.connect(_saved)
        dlg.exec()
    def _open_transition_effects(self):
        dlg = TransitionEffectsDialog(self, list(self._trans_effects))
        def _saved(effs: list):
            if isinstance(effs, list) and effs:
                self._trans_effects = list(effs)
                self._log("[Transition] Đã lưu danh sách hiệu ứng: " + ", ".join(self._trans_effects[:12]) + ("..." if len(self._trans_effects) > 12 else ""))
                self._save_config()
        dlg.saved.connect(_saved)
        dlg.exec()


    def _add_table_row(self, path: str, meta: VideoMeta):
        row = self.table.rowCount()
        self.table.insertRow(row)
        use_cb = QCheckBox()
        use_cb.setChecked(True)
        use_cb.stateChanged.connect(lambda state, rr=row: self._on_row_enabled_changed(rr, state))
        self.table.setCellWidget(row, 0, use_cb)

        self.table.setItem(row, 1, QTableWidgetItem(str(row + 1)))
        self.table.setItem(row, 2, QTableWidgetItem(path))
        self.table.setItem(row, 3, QTableWidgetItem("" if meta.duration is None else f"{meta.duration:.2f}"))

        pb = QProgressBar()
        pb.setRange(0, 100)
        pb.setValue(0)
        pb.setTextVisible(True)
        pb.setFormat("%p%")
        pb.setFixedWidth(120)
        self.table.setCellWidget(row, 4, pb)

        self.table.setItem(row, 5, QTableWidgetItem("Chờ…"))
        self.table.setItem(row, 6, QTableWidgetItem(""))

    def _on_row_enabled_changed(self, row: int, state: int):
        enabled = (state == Qt.Checked)
        if 0 <= row < len(self._rows):
            self._rows[row]["enabled"] = enabled
        # update master checkbox
        if hasattr(self, 'chk_all_video'):
            all_enabled = all(it.get('enabled', True) for it in self._rows) if self._rows else False
            self.chk_all_video.blockSignals(True)
            self.chk_all_video.setChecked(all_enabled)
            self.chk_all_video.blockSignals(False)
        # cập nhật master checkbox
        if hasattr(self, 'chk_all_video'):
            all_enabled = all(it.get('enabled', True) for it in self._rows) if self._rows else False
            self.chk_all_video.blockSignals(True)
            self.chk_all_video.setChecked(all_enabled)
            self.chk_all_video.blockSignals(False)

    def _add_videos(self, paths: List[str]):
        added = 0
        for p in paths:
            pp = Path(p)
            if not pp.exists():
                continue
            try:
                info = ffprobe_info(str(pp))
                meta = VideoMeta(
                    duration=info.get("duration"),
                    width=info.get("width"),
                    height=info.get("height"),
                    fps=info.get("fps"),
                    has_audio=bool(info.get("has_audio")),
                )
                self._rows.append({"input": str(pp), "meta": meta, "enabled": True})
                self._add_table_row(str(pp), meta)
                self.append_log("[ffprobe] " + str(pp))
                self.append_log(json.dumps(info, ensure_ascii=False, indent=2))
                added += 1
            except Exception as e:
                self.append_log(f"Lỗi ffprobe: {pp} -> {e}")
        if added:
            self.append_log(f"Đã thêm {added} video.")
            if hasattr(self, "chk_all_video"):
                self.chk_all_video.blockSignals(True)
                self.chk_all_video.setChecked(True)
                self.chk_all_video.blockSignals(False)
            if hasattr(self, 'chk_all_video'):
                self.chk_all_video.blockSignals(True)
                self.chk_all_video.setChecked(True)
                self.chk_all_video.blockSignals(False)

    def _read_fps(self) -> Optional[float]:
        t = self.txt_fps.text().strip()
        if not t:
            return None
        try:
            v = float(t)
            return v if v > 0 else None
        except Exception:
            return None


    def _make_template(self) -> Dict[str, Any]:

        return {

            "preset": self.cbo_preset.currentData(),

            "keep_fps": self.chk_keep_fps.isChecked(),

            "fps_out": self._read_fps(),

            "mute_audio": self.chk_mute.isChecked(),

            "max_quality": self.chk_max_quality.isChecked() if hasattr(self, "chk_max_quality") else False,
            "hq_mode": (self.cbo_hq.currentData() if hasattr(self, "cbo_hq") else "off"),
            "hq_strength": int(self.spin_hq_strength.value()) if hasattr(self, "spin_hq_strength") else 60,



            # Random nhẹ

            "light_random_enable": self.chk_light_random.isChecked(),

            "light_random_fields": dict(self._light_enabled_fields),


            "reverse": self.chk_reverse.isChecked(),

            "mirror": self.chk_mirror.isChecked(),


            # Overlay / Sparkle / Skin (FIX: trước đây không truyền vào)

            "overlay_enable": self.chk_overlay.isChecked() if hasattr(self, "chk_overlay") else False,

            "overlay_path": self.txt_overlay.text().strip() if hasattr(self, "txt_overlay") else "",

            "overlay_opacity": int(self.spin_overlay_opacity.value()) if hasattr(self, "spin_overlay_opacity") else 40,

            "look_preset": self.cbo_look.currentData() if hasattr(self, "cbo_look") else "off",
            "frame_enable": self.chk_frame.isChecked() if hasattr(self, "chk_frame") else False,


            "sparkle_enable": self.chk_sparkle.isChecked() if hasattr(self, "chk_sparkle") else False,

            "sparkle_size": int(self.spin_sparkle_size.value()) if hasattr(self, "spin_sparkle_size") else 6,

            "sparkle_amount": int(self.spin_sparkle_amount.value()) if hasattr(self, "spin_sparkle_amount") else 50,


            "skin_enable": self.chk_skin.isChecked() if hasattr(self, "chk_skin") else False,

            "skin_intensity": int(self.spin_skin_intensity.value()) if hasattr(self, "spin_skin_intensity") else 50,


            "rotate_enable": self.chk_rotate.isChecked(),

            "rot_min": float(self.rot_min.value()),

            "rot_max": float(self.rot_max.value()),

            "rot_dir": self.cbo_rot_dir.currentData(),

            "zoom_enable": self.chk_zoom.isChecked(),

            "zoom_min": float(self.zoom_min.value()),

            "zoom_max": float(self.zoom_max.value()),

            "stabilize": self.chk_stabilize.isChecked(),

            "enhance": self.chk_enhance.isChecked(),

            "denoise": self.chk_denoise.isChecked(),

            "optflow": self.chk_optflow.isChecked(),

            "opt_fps": float(self.opt_fps.value()),


            "combo_enable": self.chk_combo.isChecked(),

            "combo_cut_enable": self.chk_combo_cut.isChecked(),

            "combo_speed_enable": self.chk_combo_speed.isChecked(),

            "combo_shuffle_enable": self.chk_combo_shuffle.isChecked(),

            "cut_min_s": float(self.cut_min.value()),

            "cut_max_s": float(self.cut_max.value()),

            "seg_speed_min": float(self.seg_sp_min.value()),

            "seg_speed_max": float(self.seg_sp_max.value()),


            "trans_enable": self.chk_trans.isChecked(),

            "trans_prob": int(self.trans_prob.value()),

            "trans_max_sec": float(self.trans_max_sec.value()),

            "trans_max_ratio": int(self.trans_max_ratio.value()),

            "trans_effects": list(self._trans_effects),

        }


    def _randomize_lock_for_job(self, tpl: Dict[str, Any], meta: VideoMeta, input_path: str, global_seed: int) -> VideoSettings:
        rng = random.Random((_seed_for_file(global_seed, input_path) ^ (time.time_ns() & 0xFFFFFFFFFFFFFFFF)) & 0xFFFFFFFFFFFFFFFF)

        rot_deg = 0.0
        if tpl["rotate_enable"]:
            lo = min(tpl["rot_min"], tpl["rot_max"])
            hi = max(tpl["rot_min"], tpl["rot_max"])
            deg = rng.uniform(lo, hi)
            deg = -abs(deg) if tpl["rot_dir"] == "left" else abs(deg)
            rot_deg = deg

        zoom_scale = 1.0
        if tpl["zoom_enable"]:
            lo = min(tpl["zoom_min"], tpl["zoom_max"]) / 100.0
            hi = max(tpl["zoom_min"], tpl["zoom_max"]) / 100.0
            zoom_scale = rng.uniform(lo, hi)

        # Normalize combo ranges (avoid inverted min/max from UI)
        try:
            if tpl['seg_len_min'] > tpl['seg_len_max']:
                tpl['seg_len_min'], tpl['seg_len_max'] = tpl['seg_len_max'], tpl['seg_len_min']
            if tpl['seg_speed_min'] > tpl['seg_speed_max']:
                tpl['seg_speed_min'], tpl['seg_speed_max'] = tpl['seg_speed_max'], tpl['seg_speed_min']
            if tpl['transitions_max_sec'] < 0: tpl['transitions_max_sec'] = 0.0
            if tpl['transitions_max_ratio'] < 0: tpl['transitions_max_ratio'] = 0.0
            if tpl['transitions_max_ratio'] > 1: tpl['transitions_max_ratio'] = 1.0
        except Exception:
            pass
        s = VideoSettings(
            preset=tpl["preset"],
            keep_fps=tpl["keep_fps"],
            fps_out=tpl["fps_out"],
            mute_audio=tpl["mute_audio"],
            max_quality=bool(tpl.get("max_quality", False)),
            hq_mode=str(tpl.get("hq_mode", "off") or "off"),
            hq_strength=int(tpl.get("hq_strength", 60) or 60),
            light_random=bool(tpl.get("light_random_enable", False)),
            lr_speed=1.0,
            lr_rotate_deg=0.0,
            lr_brightness=0.0,
            lr_contrast=1.0,
            lr_saturation=1.0,
            lr_gamma=1.0,
            lr_hue=0.0,
            lr_scale_mul=1.0,
            lr_crop_px=0,
            lr_volume=1.0,
            reverse=tpl["reverse"],
            mirror=tpl["mirror"],
            overlay_enable=bool(tpl.get("overlay_enable", False)),
            overlay_path=str(tpl.get("overlay_path", "") or ""),
            overlay_opacity=int(tpl.get("overlay_opacity", 40) or 40),
            sparkle_enable=False,
            sparkle_size=int(tpl.get("sparkle_size", 6) or 6),
            sparkle_amount=0,
            skin_enable=bool(tpl.get("skin_enable", False)),
            skin_intensity=int(tpl.get("skin_intensity", 50) or 50),
            look_preset=str(tpl.get("look_preset", "off") or "off"),
            frame_enable=bool(tpl.get("frame_enable", False)),
            rotate_enable=tpl["rotate_enable"],
            rotate_deg=rot_deg,
            zoom_enable=tpl["zoom_enable"],
            zoom_scale=zoom_scale,
            stabilize=tpl["stabilize"],
            enhance=tpl["enhance"],
            denoise=tpl["denoise"],
            optical_flow=tpl["optflow"],
            optical_fps=tpl["opt_fps"],
            combo_enable=tpl["combo_enable"],
            combo_cut_enable=tpl["combo_cut_enable"],
            combo_speed_enable=tpl["combo_speed_enable"],
            combo_shuffle_enable=tpl["combo_shuffle_enable"],
            cut_min_s=tpl["cut_min_s"],
            cut_max_s=tpl["cut_max_s"],
            seg_speed_min=tpl["seg_speed_min"],
            seg_speed_max=tpl["seg_speed_max"],
            planned_segments=None,
            transitions_enable=bool(tpl.get("trans_enable", False)),
            transitions_prob=float(tpl.get("trans_prob", 70))/100.0,
            transitions_max_ratio=float(tpl.get("trans_max_ratio", 40))/100.0,
            transitions_max_sec=float(tpl.get("trans_max_sec", 0.25)),
            transitions_effects=list(tpl.get("trans_effects") or DEFAULT_TRANSITION_EFFECTS),

            planned_speeds=None,
            planned_order=None,
        )

        # Apply random 'nhẹ' mỗi lần bấm Xuất (không khóa theo video)
        if bool(tpl.get("light_random_enable", False)):
            enabled = tpl.get("light_random_fields")
            if not isinstance(enabled, dict):
                enabled = {}
            lr = _randomize_light_values(rng, enabled)
            s.lr_speed = float(lr.get("speed", 1.0))
            s.lr_rotate_deg = float(lr.get("rotate_deg", 0.0))
            s.lr_brightness = float(lr.get("brightness", 0.0))
            s.lr_contrast = float(lr.get("contrast", 1.0))
            s.lr_saturation = float(lr.get("saturation", 1.0))
            s.lr_gamma = float(lr.get("gamma", 1.0))
            s.lr_hue = float(lr.get("hue", 0.0))
            s.lr_scale_mul = float(lr.get("scale_mul", 1.0))
            s.lr_crop_px = int(lr.get("crop_px", 0))
            s.lr_volume = float(lr.get("volume", 1.0))
        if meta.duration:
            precompute_combo_plan(s, float(meta.duration), rng=rng)
        return s

    def _start(self):
        if self._worker and self._worker.isRunning():
            QMessageBox.information(self, "Đang chạy", "Đang xuất, hãy chờ hoặc bấm Dừng.")
            return

        outdir = self.txt_outdir.text().strip()
        if not outdir:
            QMessageBox.warning(self, "Thiếu output", "Hãy chọn thư mục output.")
            return
        Path(outdir).mkdir(parents=True, exist_ok=True)

        enabled_items = [(i, it) for i, it in enumerate(self._rows) if it.get("enabled", True)]
        if not enabled_items:
            QMessageBox.information(self, "Chưa chọn video", "Bạn chưa chọn video nào để xử lý.")
            return

        self._jobs.clear()
        self.overall.setValue(0)

        global_seed = random.randint(1, 2**31 - 1)
        tpl = self._make_template()
        used = set()

        for idx_in_table, item in enabled_items:
            inp = item["input"]
            meta: VideoMeta = item["meta"]
            in_path = Path(inp)
            stem = in_path.stem
            ext = in_path.suffix

            out_candidate = Path(outdir) / f"{stem}_out{ext}"
            outp = out_candidate
            n = 1
            while outp.exists() or str(outp) in used:
                outp = Path(outdir) / f"{stem}_out_{n:03d}{ext}"
                n += 1
            used.add(str(outp))

            s = self._randomize_lock_for_job(tpl, meta, inp, global_seed)

            self.table.setItem(idx_in_table, 6, QTableWidgetItem(str(outp)))
            self._jobs.append(Job(input_path=inp, output_path=str(outp), meta=meta, row=idx_in_table, settings=s))

        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

        workers = int(self.spin_workers.value())
        threads_ui = int(self.spin_threads.value())
        if threads_ui <= 0:
            cpu = os.cpu_count() or 4
            threads_ui = max(1, cpu // max(1, workers))
        self._worker = ExportWorker(self._jobs, max_workers=workers, threads_per_job=threads_ui)
        self._worker.log.connect(self.append_log)
        self._worker.job_started.connect(self._on_job_started)
        self._worker.job_progress.connect(self._on_job_progress)
        self._worker.job_done.connect(self._on_job_done)
        self._worker.all_done.connect(self._on_all_done)
        self._worker.start()

        self.append_log(f"==> Bắt đầu xuất {len(self._jobs)} video (jobs={self.spin_workers.value()}, threads={self.spin_threads.value()})")
        if self._jobs:
            self.append_log("[Thiết lập mẫu] " + json.dumps(self._jobs[0].settings.to_pretty_dict(), ensure_ascii=False))



    def _stop(self):
        if self._worker and self._worker.isRunning():
            self._worker.stop()
            self.append_log("==> Đang dừng…")
            self.btn_stop.setEnabled(False)

    def _on_job_started(self, row: int, msg: str):
        it = self.table.item(row, 5)
        if it:
            it.setText(msg)

    def _on_job_progress(self, row: int, pct: int):
        pb = self.table.cellWidget(row, 4)
        if isinstance(pb, QProgressBar):
            pb.setValue(int(pct))
        enabled_rows = [i for i, it in enumerate(self._rows) if it.get("enabled", True)]
        if not enabled_rows:
            self.overall.setValue(0)
            return
        ssum = 0
        for r in enabled_rows:
            pb2 = self.table.cellWidget(r, 4)
            if isinstance(pb2, QProgressBar):
                ssum += pb2.value()
        self.overall.setValue(int(ssum / len(enabled_rows)))

    def _on_job_done(self, row: int, ok: bool, msg: str):
        it = self.table.item(row, 5)
        if it:
            it.setText("OK" if ok else f"ERR: {msg}")
        pb = self.table.cellWidget(row, 4)
        if isinstance(pb, QProgressBar) and ok:
            pb.setValue(100)

    def _on_all_done(self):
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.overall.setValue(100)
        outdir = self.txt_outdir.text().strip() or "."
        self.append_log("==> Hoàn tất.")
        QMessageBox.information(self, "Hoàn tất", f"Xử lý xong.\nOutput: {outdir}")

def main():
    import os
    print('[Tool] Running:', os.path.abspath(__file__))
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()