import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import sys
import os
import threading
import asyncio
import io
import time
import json
import re
import urllib.request
import urllib.parse
from collections import deque
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor

# Add 'src' to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.dirname(__file__))

from gpm_controller import GPMController
from tiktok_uploader import TikTokUploader

# Set Appearance Mode
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# ── Thư mục gốc (cạnh file .exe hoặc thư mục project) ──
if getattr(sys, 'frozen', False):
    _APP_BASE_DIR = os.path.dirname(sys.executable)
else:
    _APP_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── File log cache ──
_CACHE_FILE = os.path.join(_APP_BASE_DIR, 'upload_log_cache.json')
_CACHE_LOCK = threading.Lock()


def log_to_cache(group_name, profile_name, video_name, status, message):
    """Ghi kết quả upload vào file JSON cache."""
    entry = {
        "group": group_name,
        "profile": profile_name,
        "video": video_name,
        "status": status,
        "message": message,
        "time": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    with _CACHE_LOCK:
        try:
            cache_path = os.path.normpath(_CACHE_FILE)
            if os.path.exists(cache_path):
                with open(cache_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            else:
                data = []
            data.append(entry)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[Cache] Lỗi ghi cache: {e}")


def load_cache_for_group(group_name):
    """Đọc log cache của một nhóm từ file JSON."""
    with _CACHE_LOCK:
        try:
            cache_path = os.path.normpath(_CACHE_FILE)
            if not os.path.exists(cache_path):
                return []
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return [e for e in data if e.get("group") == group_name]
        except:
            return []


# ── File History lưu 30 lần đăng ──
_HISTORY_FILE = os.path.join(_APP_BASE_DIR, 'upload_history_runs.json')
_HISTORY_LOCK = threading.Lock()

def get_recent_uploaded_videos(limit=30):
    with _HISTORY_LOCK:
        try:
            path = os.path.normpath(_HISTORY_FILE)
            if not os.path.exists(path):
                return set()
            with open(path, "r", encoding="utf-8") as f:
                history = json.load(f)
            
            recent_videos = set()
            recent_runs = history[-limit:]
            for run in recent_runs:
                for vid in run.get("videos", []):
                    recent_videos.add(vid)
            return recent_videos
        except Exception as e:
            print(f"[History] Lỗi đọc lịch sử: {e}")
            return set()

def start_new_history_run():
    with _HISTORY_LOCK:
        try:
            path = os.path.normpath(_HISTORY_FILE)
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    history = json.load(f)
            else:
                history = []
                
            history.append({
                "run_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "videos": []
            })
            
            if len(history) > 30:
                history = history[-30:]
                
            with open(path, "w", encoding="utf-8") as f:
                json.dump(history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[History] Lỗi tạo lịch sử mới: {e}")

def add_video_to_current_run(video_name):
    with _HISTORY_LOCK:
        try:
            path = os.path.normpath(_HISTORY_FILE)
            if not os.path.exists(path):
                return
            with open(path, "r", encoding="utf-8") as f:
                history = json.load(f)
                
            if history:
                if video_name not in history[-1]["videos"]:
                    history[-1]["videos"].append(video_name)
                    
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[History] Lỗi thêm video vào lịch sử: {e}")


# ════════════════════════════════════════
# Google Sheet – Lấy tên sản phẩm theo nick
# ════════════════════════════════════════
# Sau khi deploy Google Apps Script, thay URL dưới đây:
APPS_SCRIPT_URL = 'https://script.google.com/macros/s/AKfycbzM4PX3GNzh9f-Tz-o8C195TdWLZU8WNKWHnjSGLI1Oo7PiKT4ZEdNCfjvktaR1FHjP/exec'

def fetch_sheet_data():
    """
    Lấy danh sách dữ liệu từ Google Sheet (Report).
    Trả về dict {nick_name: [{'videoName': '...', 'product': '...'}, ...]}
    """
    try:
        url = APPS_SCRIPT_URL + '?action=getReport'
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        
        if data.get('success') and data.get('data'):
            result = {}
            for entry in data['data']:
                nick = entry.get('nick', '').strip()
                video = entry.get('videoName', '').strip()
                product = entry.get('product', '').strip()
                if nick:
                    if nick not in result:
                        result[nick] = []
                    result[nick].append({'videoName': video, 'product': product})
            print(f"[Product] Đã tải dữ liệu {len(result)} nick từ Google Sheet.")
            for n, items in result.items():
                print(f"  + {n}: {items}")
            return result
        else:
            print(f"[Product] Lỗi tải dữ liệu: {data.get('error', 'Unknown')}")
            return {}
    except Exception as e:
        print(f"[Product] Lỗi kết nối Google Sheet: {e}")
        return {}


# ════════════════════════════════════════════════
# GlobalVideoPool – phân bổ video không trùng lặp
# ════════════════════════════════════════════════
class GlobalVideoPool:
    """
    Pool video dùng chung theo folder.
    Đảm bảo khi nhiều nhóm cùng dùng một folder,
    mỗi video chỉ được cấp cho một profile.
    """
    def __init__(self):
        self._pools = {}  # {folder_path: deque([video_paths...])}
        self._lock = threading.Lock()

    def has_pool(self, folder_path):
        with self._lock:
            key = os.path.normpath(folder_path)
            return key in self._pools

    def initialize(self, folder_path, sorted_videos):
        """Khởi tạo pool với danh sách video đã sort. Chỉ gọi nếu chưa có pool cho folder này."""
        with self._lock:
            key = os.path.normpath(folder_path)
            if key not in self._pools:
                self._pools[key] = deque(sorted_videos)

    def reset(self):
        """Reset toàn bộ pool (dùng khi bắt đầu vòng lặp mới)."""
        with self._lock:
            self._pools.clear()

    def pop_videos(self, folder_path, qty):
        """Lấy `qty` video từ pool của folder. Thread-safe."""
        with self._lock:
            key = os.path.normpath(folder_path)
            pool = self._pools.get(key, deque())
            result = []
            for _ in range(qty):
                if pool:
                    result.append(pool.popleft())
                else:
                    break
            return result

    def remaining(self, folder_path):
        with self._lock:
            key = os.path.normpath(folder_path)
            return len(self._pools.get(key, []))


# ════════════════════════════════════════════════
# GridAllocator – Cấp phát vị trí cửa sổ
# ════════════════════════════════════════════════
class GridAllocator:
    """Quản lý cấp phát slot cho các tab đang chạy."""
    def __init__(self, max_slots=4):
        self.max_slots = max_slots
        self.available_slots = list(range(max_slots))  # vd: [0, 1, 2, 3] cho 4 slot
        self._lock = threading.Lock()

    def set_max_slots(self, max_slots):
        with self._lock:
            self.max_slots = max_slots
            self.available_slots = list(range(max_slots))

    def list_available(self):
        with self._lock:
            return sorted(self.available_slots)

    def acquire_slot(self):
        with self._lock:
            if self.available_slots:
                # Lấy slot có số nhỏ nhất (vd: 0, 1, 2, 3)
                self.available_slots.sort()
                return self.available_slots.pop(0)
            return 0  # Fallback: nếu hết vẫn trả về 0

    def release_slot(self, slot_id):
        with self._lock:
            if slot_id not in self.available_slots and 0 <= slot_id < self.max_slots:
                self.available_slots.append(slot_id)


# ════════════════════════════════════════════════
# RedirectText
# ════════════════════════════════════════════════
class RedirectText(io.StringIO):
    def __init__(self, text_widget):
        super().__init__()
        self.text_widget = text_widget

    def write(self, string):
        try:
            self.text_widget.configure(state="normal")
            self.text_widget.insert("end", string)
            self.text_widget.see("end")
            self.text_widget.configure(state="disabled")
            self.text_widget.update_idletasks()
        except:
            pass

    def flush(self):
        pass


# ════════════════════════════════════════════════
# GroupLogWindow – Cửa sổ chi tiết nhóm
# ════════════════════════════════════════════════
class GroupLogWindow(ctk.CTkToplevel):
    """Cửa sổ log chi tiết: hiển thị tổng thành công/thất bại, list video theo màu."""
    def __init__(self, master, group_name):
        super().__init__(master)
        self.title(f"Chi tiết: {group_name}")
        self.geometry("820x600")
        self.group_name = group_name

        # ── TOOLBAR ──
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=10, pady=(8, 4))
        ctk.CTkButton(toolbar, text="🔄 Làm mới", width=100, command=self.refresh_from_cache).pack(side="left", padx=5)
        ctk.CTkButton(toolbar, text="🗑️ Xóa log nhóm này", width=140, fg_color="#C62828",
                      command=self.clear_group_cache).pack(side="left", padx=5)

        # ── SUMMARY BAR ──
        summary_frame = ctk.CTkFrame(self, fg_color="#1A237E", corner_radius=6)
        summary_frame.pack(fill="x", padx=10, pady=(0, 6))
        self.lbl_success = ctk.CTkLabel(summary_frame, text="✅ 0 thành công",
                                        font=("Arial", 13, "bold"), text_color="#A5D6A7")
        self.lbl_success.pack(side="left", padx=20, pady=6)
        ctk.CTkLabel(summary_frame, text="|", font=("Arial", 13), text_color="gray").pack(side="left")
        self.lbl_fail = ctk.CTkLabel(summary_frame, text="❌ 0 thất bại",
                                      font=("Arial", 13, "bold"), text_color="#FFCDD2")
        self.lbl_fail.pack(side="left", padx=20, pady=6)

        # ── SCROLL CONTENT ──
        self.scroll_content = ctk.CTkScrollableFrame(self, fg_color="#1C1C2E")
        self.scroll_content.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        # Load data
        self.refresh_from_cache()

    def refresh_from_cache(self):
        """Tải lại log từ file cache và vẽ lại nội dung. Chỉ hiển thị kết quả cuối (SUCCESS/FAIL)."""
        # Xóa nội dung cũ
        for w in self.scroll_content.winfo_children():
            w.destroy()

        all_entries = load_cache_for_group(self.group_name)

        # Chỉ lấy các entry có kết quả rõ ràng, bỏ log trung gian
        FINAL_STATUSES = {"SUCCESS", "FAIL", "ERROR", "COPYRIGHT_FAIL"}
        entries = [e for e in all_entries if e.get("status", "") in FINAL_STATUSES]

        total_success = 0
        total_fail = 0

        # Nhóm theo profile
        profiles_order = []
        profiles_data = {}  # {profile_name: [entry, ...]}
        for e in entries:
            profile = e.get("profile", "Unknown")
            if profile not in profiles_data:
                profiles_data[profile] = []
                profiles_order.append(profile)
            profiles_data[profile].append(e)

        # Vẽ từng profile
        for profile in profiles_order:
            p_entries = profiles_data[profile]
            p_success = sum(1 for e in p_entries if e.get("status") == "SUCCESS")
            p_fail    = sum(1 for e in p_entries if e.get("status") in ("FAIL", "ERROR", "COPYRIGHT_FAIL"))
            total_success += p_success
            total_fail    += p_fail

            # Header profile
            hdr = ctk.CTkFrame(self.scroll_content, fg_color="#283593", corner_radius=5)
            hdr.pack(fill="x", padx=4, pady=(8, 2))
            ctk.CTkLabel(
                hdr,
                text=f"👤  {profile}    ✅ {p_success}  |  ❌ {p_fail}",
                font=("Arial", 12, "bold"),
                text_color="#E8EAF6",
                anchor="w"
            ).pack(fill="x", padx=10, pady=5)

            # Các video — mỗi video 1 dòng ngắn gọn
            for e in p_entries:
                video   = e.get("video", "?")
                status  = e.get("status", "")
                message = e.get("message", "")
                ts      = e.get("time", "")

                is_success = (status == "SUCCESS")
                is_fail    = status in ("FAIL", "ERROR", "COPYRIGHT_FAIL")

                if is_success:
                    bg = "#1B5E20"; fg = "#A5D6A7"
                else:
                    bg = "#7F0000"; fg = "#FFCDD2"

                row = ctk.CTkFrame(self.scroll_content, fg_color=bg, corner_radius=4)
                row.pack(fill="x", padx=4, pady=1)

                # Label chính: "37.mp4 — 2026-03-06 15:50:31"
                lbl = ctk.CTkLabel(row, text=f"{video}  —  {ts}",
                                   font=("Consolas", 11), text_color=fg, anchor="w")
                lbl.pack(side="left", fill="x", expand=True, padx=10, pady=4)

                # Nếu thất bại: hiện label ghi chú bước fail bên phải
                if is_fail:
                    # Rút gọn message nếu quá dài (tối đa 60 ký tự)
                    short_msg = message.strip().splitlines()[0] if message else status
                    if len(short_msg) > 60:
                        short_msg = short_msg[:57] + "..."
                    fail_lbl = ctk.CTkLabel(
                        row, text=f"⚠ {short_msg}",
                        font=("Arial", 10), text_color="#FF8A80", anchor="e"
                    )
                    fail_lbl.pack(side="right", padx=8, pady=4)

                    # Click cả row → popup chi tiết đầy đủ
                    def make_handler(vid=video, msg=message, st=status):
                        def _show():
                            messagebox.showinfo(
                                f"Chi tiết lỗi: {vid}",
                                f"Trạng thái: {st}\n\nLỗi xảy ra tại bước:\n{msg}"
                            )
                        return _show
                    row.bind("<Button-1>",   lambda ev, h=make_handler(): h())
                    lbl.bind("<Button-1>",   lambda ev, h=make_handler(): h())
                    fail_lbl.bind("<Button-1>", lambda ev, h=make_handler(): h())

        # Update summary bar
        self.lbl_success.configure(text=f"✅ {total_success} thành công")
        self.lbl_fail.configure(text=f"❌ {total_fail} thất bại")

        if not profiles_order:
            ctk.CTkLabel(
                self.scroll_content,
                text="Chưa có dữ liệu. Hãy chạy upload trước.",
                font=("Arial", 12),
                text_color="gray"
            ).pack(pady=40)

    def add_log(self, profile, video, status, message):
        """Thêm log realtime (gọi từ worker thread)."""
        self.refresh_from_cache()

    def clear_group_cache(self):
        """Xóa log của nhóm này khỏi cache file."""
        with _CACHE_LOCK:
            try:
                cache_path = os.path.normpath(_CACHE_FILE)
                if os.path.exists(cache_path):
                    with open(cache_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    data = [e for e in data if e.get("group") != self.group_name]
                    with open(cache_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
            except:
                pass
        self.refresh_from_cache()


# ════════════════════════════════════════════════
# ProfileSelectionWindow
# ════════════════════════════════════════════════
class ProfileSelectionWindow(ctk.CTkToplevel):
    """Cửa sổ chọn profile chi tiết"""
    def __init__(self, master, profiles, selected_profiles, callback):
        super().__init__(master)
        self.title("Chọn Profile để chạy")
        self.geometry("400x500")
        self.callback = callback

        ctk.CTkLabel(self, text="Danh sách Profile:", font=("Arial", 14, "bold")).pack(pady=10)

        self.scroll = ctk.CTkScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True, padx=10, pady=5)

        self.vars = []
        self.btn_frame = ctk.CTkFrame(self)
        self.btn_frame.pack(fill="x", padx=10, pady=5)
        ctk.CTkButton(self.btn_frame, text="Tất cả", width=60, command=self.select_all).pack(side="left", padx=5)
        ctk.CTkButton(self.btn_frame, text="Bỏ chọn", width=60, fg_color="gray", command=self.deselect_all).pack(side="left", padx=5)
        ctk.CTkButton(self.btn_frame, text="Lưu & Đóng", fg_color="green", command=self.save_close).pack(side="right", padx=5)

        for p in profiles:
            var = ctk.BooleanVar(value=(p in selected_profiles))
            chk = ctk.CTkCheckBox(self.scroll, text=f"{p.get('name')}", variable=var)
            chk.pack(anchor="w", padx=5, pady=2)
            self.vars.append({"data": p, "var": var})

    def select_all(self):
        for item in self.vars: item["var"].set(True)

    def deselect_all(self):
        for item in self.vars: item["var"].set(False)

    def save_close(self):
        selected = [item["data"] for item in self.vars if item["var"].get()]
        self.callback(selected)
        self.destroy()


# ════════════════════════════════════════════════
# GroupFrame
# ════════════════════════════════════════════════
class GroupFrame(ctk.CTkFrame):
    """UI Component quản lý một nhóm profile"""
    def __init__(self, master, group_name, profiles, remove_callback):
        super().__init__(master, border_width=2, border_color="gray")
        self.group_name = group_name
        self.profiles = profiles
        self.remove_callback = remove_callback

        self.log_window = None
        self.status = "waiting"
        self.selected_profiles = profiles.copy()

        # --- HEADER ---
        self.header_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.header_frame.pack(fill="x", padx=5, pady=5)

        self.lbl_info = ctk.CTkLabel(self.header_frame, text=f"{group_name} ({len(profiles)} profiles)", font=("Arial", 12, "bold"))
        self.lbl_info.pack(side="left")

        self.btn_select = ctk.CTkButton(self.header_frame, text="Chọn Profile", width=80, height=24, fg_color="#455A64", command=self.open_selection)
        self.btn_select.pack(side="left", padx=10)

        self.lbl_count = ctk.CTkLabel(self.header_frame, text=f"Đã chọn: {len(self.selected_profiles)}")
        self.lbl_count.pack(side="left", padx=5)

        ctk.CTkButton(self.header_frame, text="X", width=30, height=24, fg_color="#C62828", command=lambda: remove_callback(self)).pack(side="right")

        # --- CONFIG BODY ---
        self.body_frame = ctk.CTkFrame(self)
        self.body_frame.pack(fill="x", padx=5, pady=5)

        # Row 1: Caption
        ctk.CTkLabel(self.body_frame, text="Mô tả (.txt):").grid(row=0, column=0, padx=5, sticky="w")
        self.caption_var = ctk.StringVar()
        ctk.CTkEntry(self.body_frame, textvariable=self.caption_var, width=200).grid(row=0, column=1, padx=5)
        ctk.CTkButton(self.body_frame, text="Chọn", width=50, command=self.browse_caption).grid(row=0, column=2, padx=5)

        # Row 2: Video Folder
        ctk.CTkLabel(self.body_frame, text="Folder Video:").grid(row=1, column=0, padx=5, sticky="w")
        self.video_var = ctk.StringVar()
        ctk.CTkEntry(self.body_frame, textvariable=self.video_var, width=200).grid(row=1, column=1, padx=5)
        ctk.CTkButton(self.body_frame, text="Chọn", width=50, command=self.browse_video).grid(row=1, column=2, padx=5)

        # Row 3: Qty + Delete (giây)
        row3 = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        row3.grid(row=2, column=0, columnspan=3, sticky="w", pady=5)

        ctk.CTkLabel(row3, text="Số video up/acc:").pack(side="left", padx=5)
        self.qty_var = ctk.StringVar(value="1")
        ctk.CTkEntry(row3, textvariable=self.qty_var, width=50).pack(side="left", padx=5)

        self.del_video_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(row3, text="Xóa sau khi đăng", variable=self.del_video_var).pack(side="left", padx=10)

        ctk.CTkLabel(row3, text="Giây:").pack(side="left")  # ← đổi từ Phút sang Giây
        self.del_secs_var = ctk.StringVar(value="60")
        ctk.CTkEntry(row3, textvariable=self.del_secs_var, width=55).pack(side="left", padx=5)

        # --- FOOTER ---
        self.footer_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.footer_frame.pack(fill="x", padx=5, pady=5)

        self.status_indicator = ctk.CTkLabel(self.footer_frame, text="⚪ Chờ chạy", text_color="gray")
        self.status_indicator.pack(side="left", padx=5)

        self.btn_detail = ctk.CTkButton(self.footer_frame, text="Chi tiết", width=80, command=self.open_detail)
        self.btn_detail.pack(side="right", padx=5)

    def open_selection(self):
        ProfileSelectionWindow(self, self.profiles, self.selected_profiles, self.on_profiles_selected)

    def on_profiles_selected(self, new_selection):
        self.selected_profiles = new_selection
        self.lbl_count.configure(text=f"Đã chọn: {len(self.selected_profiles)}")

    def browse_caption(self):
        f = filedialog.askopenfilename(filetypes=[("Text Files", "*.txt")])
        if f: self.caption_var.set(f)

    def browse_video(self):
        d = filedialog.askdirectory()
        if d: self.video_var.set(d)

    def open_detail(self):
        if self.log_window is None or not self.log_window.winfo_exists():
            self.log_window = GroupLogWindow(self, self.group_name)
        else:
            self.log_window.lift()
            self.log_window.refresh_from_cache()

    def set_status(self, status):
        self.status = status
        if status == "waiting":
            self.status_indicator.configure(text="⚪ Chờ chạy", text_color="gray")
            self.configure(border_color="gray")
        elif status == "running":
            self.status_indicator.configure(text="🟡 Đang chạy...", text_color="orange")
            self.configure(border_color="orange")
        elif status == "done":
            self.status_indicator.configure(text="🟢 Hoàn thành", text_color="green")
            self.configure(border_color="green")

    def update_log(self, profile_name, video, status, message):
        # Ghi vào cache file
        log_to_cache(self.group_name, profile_name, video, status, message)
        # Update log window nếu đang mở
        if self.log_window and self.log_window.winfo_exists():
            try:
                self.log_window.after(0, self.log_window.refresh_from_cache)
            except:
                pass


# ════════════════════════════════════════════════
# TikTokAppV2 - Main App
# ════════════════════════════════════════════════
class TikTokAppV2(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("TikTok Automation Pro V2 (Multi-Group)")
        self.geometry("1400x900")

        # Data
        self.gpm = GPMController()
        self.all_profiles = []
        self.groups_data = {}
        self.active_group_frames = []
        self.stop_event = threading.Event()
        self.video_pool = GlobalVideoPool()
        self.grid_allocator = GridAllocator(max_slots=4)

        # Layout
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # === 1. TOP BAR ===
        self.top_frame = ctk.CTkFrame(self)
        self.top_frame.grid(row=0, column=0, sticky="ew", padx=10, pady=10)

        ctk.CTkLabel(self.top_frame, text="Quản Lý Nhóm:", font=("Arial", 14, "bold")).pack(side="left", padx=10)

        self.btn_load = ctk.CTkButton(self.top_frame, text="Tải từ GPM", command=self.load_from_gpm)
        self.btn_load.pack(side="left", padx=10)

        self.group_select_var = ctk.StringVar(value="Chọn nhóm để thêm...")
        self.group_menu = ctk.CTkOptionMenu(self.top_frame, variable=self.group_select_var, command=self.add_group_to_view)
        self.group_menu.pack(side="left", padx=10)

        self.btn_add_all_groups = ctk.CTkButton(self.top_frame, text="Thêm tất cả nhóm", command=self.add_all_groups)
        self.btn_add_all_groups.pack(side="left", padx=10)

        # Nút Đổi tên sản phẩm -> Lấy id sản phẩm
        self.btn_resolve_products = ctk.CTkButton(
            self.top_frame, text="Lấy id sản phẩm", 
            command=self.on_resolve_products_clicked, 
            fg_color="#C850C0", hover_color="#4158D0"
        )
        self.btn_resolve_products.pack(side="right", padx=10)

        # === 2. MAIN CONTENT ===
        self.scroll_groups = ctk.CTkScrollableFrame(self, label_text="Danh Sách Nhóm Cấu Hình", orientation="vertical")
        self.scroll_groups.grid(row=1, column=0, sticky="nsew", padx=10, pady=5)

        self.scroll_groups.grid_columnconfigure(0, weight=1)
        self.scroll_groups.grid_columnconfigure(1, weight=1)
        self.scroll_groups.grid_columnconfigure(2, weight=1)

        # === 3. BOTTOM BAR ===
        self.bottom_frame = ctk.CTkFrame(self)
        self.bottom_frame.grid(row=2, column=0, sticky="ew", padx=10, pady=10)

        # Row 1: Layout + Luồng + Vòng lặp
        ctrl_row = ctk.CTkFrame(self.bottom_frame, fg_color="transparent")
        ctrl_row.pack(fill="x", padx=5, pady=3)

        ctk.CTkLabel(ctrl_row, text="Bố cục:").pack(side="left", padx=5)
        self.layout_var = ctk.StringVar(value="4 ô (2x2)")
        layout_values = ["1 ô (Full)", "4 ô (2x2)", "6 ô (3x2)", "8 ô (4x2)", "9 ô (3x3)", "10 ô (5x2)"]
        self.layout_menu = ctk.CTkOptionMenu(ctrl_row, variable=self.layout_var, values=layout_values, width=120)
        self.layout_menu.pack(side="left", padx=5)

        ctk.CTkLabel(ctrl_row, text="Zoom:").pack(side="left", padx=(10, 2))
        self.zoom_var = ctk.StringVar(value="70%")
        zoom_values = [f"{z}%" for z in range(10, 105, 5)]
        self.zoom_menu = ctk.CTkOptionMenu(ctrl_row, variable=self.zoom_var, values=zoom_values, width=80)
        self.zoom_menu.pack(side="left", padx=2)

        ctk.CTkLabel(ctrl_row, text="Số Luồng:").pack(side="left", padx=(15, 5))
        self.threads_var = ctk.StringVar(value="4")
        ctk.CTkEntry(ctrl_row, textvariable=self.threads_var, width=50).pack(side="left", padx=5)

        # Vòng lặp controls
        ctk.CTkLabel(ctrl_row, text="  |  ").pack(side="left")
        self.loop_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(ctrl_row, text="Vòng lặp", variable=self.loop_var,
                        command=self._toggle_loop_ui).pack(side="left", padx=5)

        ctk.CTkLabel(ctrl_row, text="Số vòng:").pack(side="left", padx=(10, 2))
        self.loop_count_var = ctk.StringVar(value="2")
        self.loop_count_entry = ctk.CTkEntry(ctrl_row, textvariable=self.loop_count_var, width=50, state="disabled")
        self.loop_count_entry.pack(side="left", padx=2)

        ctk.CTkLabel(ctrl_row, text="Cách nhau (phút):").pack(side="left", padx=(10, 2))
        self.loop_interval_var = ctk.StringVar(value="15")
        self.loop_interval_entry = ctk.CTkEntry(ctrl_row, textvariable=self.loop_interval_var, width=60, state="disabled")
        self.loop_interval_entry.pack(side="left", padx=2)

        # Row 2: Hẹn giờ + nút chạy
        ctrl_row2 = ctk.CTkFrame(self.bottom_frame, fg_color="transparent")
        ctrl_row2.pack(fill="x", padx=5, pady=3)

        self.delay_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(ctrl_row2, text="⏰ Hẹn giờ: Tool sẽ chạy sau", variable=self.delay_var,
                        command=self._toggle_delay_ui).pack(side="left", padx=5)
        self.delay_mins_var = ctk.StringVar(value="5")
        self.delay_mins_entry = ctk.CTkEntry(ctrl_row2, textvariable=self.delay_mins_var, width=50, state="disabled")
        self.delay_mins_entry.pack(side="left", padx=2)
        ctk.CTkLabel(ctrl_row2, text="phút").pack(side="left", padx=(2, 15))

        self.btn_start = ctk.CTkButton(ctrl_row2, text="BẮT ĐẦU CHẠY (MULTI-GROUP)",
                                       font=("Arial", 14, "bold"), fg_color="green",
                                       height=38, command=self.start_automation)
        self.btn_start.pack(side="left", padx=20, fill="x", expand=True)

        self.btn_stop = ctk.CTkButton(ctrl_row2, text="DỪNG LẠI", font=("Arial", 14, "bold"),
                                      fg_color="red", height=38, command=self.stop_automation, state="disabled")
        self.btn_stop.pack(side="left", padx=10)

        # Row 2: Log
        self.log_text = ctk.CTkTextbox(self.bottom_frame, height=110, font=("Consolas", 10))
        self.log_text.pack(fill="both", expand=True, padx=5, pady=3)

        self.redirector = RedirectText(self.log_text)
        sys.stdout = self.redirector
        sys.stderr = self.redirector

        # Auto Load
        self.load_config()
        self.after(500, self.load_from_gpm)

    def _toggle_loop_ui(self):
        state = "normal" if self.loop_var.get() else "disabled"
        self.loop_count_entry.configure(state=state)
        self.loop_interval_entry.configure(state=state)

    def _toggle_delay_ui(self):
        state = "normal" if self.delay_var.get() else "disabled"
        self.delay_mins_entry.configure(state=state)

    # ── Config ──

    def load_config(self):
        try:
            cfg_path = os.path.join(_APP_BASE_DIR, 'config.json')
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    self.config_data = json.load(f)
                self.threads_var.set(self.config_data.get("threads", "4"))
                self.layout_var.set(self.config_data.get("layout", "4 ô (2x2)"))
                self.zoom_var.set(self.config_data.get("zoom", "70%"))
                self.loop_var.set(self.config_data.get("loop_enabled", False))
                self.loop_count_var.set(str(self.config_data.get("loop_count", "2")))
                self.loop_interval_var.set(str(self.config_data.get("loop_interval_mins", "15")))
                self.delay_var.set(self.config_data.get("delay_enabled", False))
                self.delay_mins_var.set(str(self.config_data.get("delay_mins", "5")))
                self._toggle_loop_ui()
                self._toggle_delay_ui()
            else:
                self.config_data = {}
        except:
            self.config_data = {}

    def save_config(self):
        try:
            cfg_path = os.path.join(_APP_BASE_DIR, 'config.json')
            data = {
                "threads": self.threads_var.get(),
                "layout": self.layout_var.get(),
                "zoom": self.zoom_var.get(),
                "loop_enabled": self.loop_var.get(),
                "loop_count": self.loop_count_var.get(),
                "delay_enabled": self.delay_var.get(),
                "delay_mins": self.delay_mins_var.get(),
                "loop_interval_mins": self.loop_interval_var.get(),
                "groups": {}
            }
            for gf in self.active_group_frames:
                try:
                    data["groups"][gf.group_name] = {
                        "caption": gf.caption_var.get(),
                        "video": gf.video_var.get(),
                        "qty": gf.qty_var.get(),
                        "delete": gf.del_video_var.get(),
                        "delete_secs": gf.del_secs_var.get(),
                        "selected_ids": [p.get("id") for p in gf.selected_profiles]
                    }
                except:
                    pass

            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print("[SYSTEM] Đã lưu cấu hình.")
        except Exception as e:
            print(f"[SYSTEM] Lỗi lưu cấu hình: {e}")

    # ── GPM Load ──

    def load_from_gpm(self):
        print("Đang tải dữ liệu từ GPM...")
        threading.Thread(target=self._load_gpm_thread).start()

    def _load_gpm_thread(self):
        try:
            # Bước 1: Lấy danh sách nhóm thực từ API /api/v3/groups
            group_id_to_name = {}
            try:
                grp_resp = self.gpm.get_groups()
                grp_list = grp_resp.get("data", [])
                if isinstance(grp_list, list):
                    for g in grp_list:
                        gid = g.get("id")
                        gname = g.get("name", "").strip()
                        if gid is not None and gname:
                            group_id_to_name[gid] = gname
                    print(f"Đã tải {len(group_id_to_name)} nhóm từ GPM: {list(group_id_to_name.values())}")
                else:
                    print(f"[WARN] Không parse được danh sách nhóm: {grp_resp}")
            except Exception as eg:
                print(f"[WARN] Không lấy được danh sách nhóm: {eg}")

            # Bước 2: Lấy danh sách profiles
            resp = self.gpm.get_profiles(per_page=1000)
            data = resp.get("data", [])
            profs = data if isinstance(data, list) else data.get("profiles", [])

            if not profs:
                print("Không tìm thấy profile nào!")
                return

            self.all_profiles = profs
            print(f"Đã tải {len(profs)} profiles.")

            # Bước 3: Phân loại profile vào nhóm dựa theo group_id
            self.groups_data = {}
            for p in profs:
                gid = p.get("group_id")
                if gid is not None and gid in group_id_to_name:
                    group_name = group_id_to_name[gid]
                else:
                    # Fallback: nhóm mặc định "All" (id=1) hoặc không có nhóm
                    if gid == 1 and 1 in group_id_to_name:
                        group_name = group_id_to_name[1]
                    else:
                        group_name = "No Group"

                if group_name not in self.groups_data:
                    self.groups_data[group_name] = []
                self.groups_data[group_name].append(p)

            group_names = sorted(list(self.groups_data.keys()))
            self.group_menu.configure(values=group_names)
            if group_names:
                self.group_select_var.set(group_names[0])

            print(f"Phân loại thành {len(group_names)} nhóm.")
        except Exception as e:
            print(f"Lỗi tải GPM: {e}")

    # ── Group Management ──

    def add_group_to_view(self, group_name):
        if group_name not in self.groups_data: return

        for gf in self.active_group_frames:
            if gf.group_name == group_name:
                return

        profs = self.groups_data[group_name]
        gf = GroupFrame(self.scroll_groups, group_name, profs, self.remove_group_frame)

        idx = len(self.active_group_frames)
        row = idx // 3
        col = idx % 3
        gf.grid(row=row, column=col, padx=10, pady=10, sticky="nsew")

        self.active_group_frames.append(gf)

        cfg_path = os.path.join(_APP_BASE_DIR, 'config.json')
        if hasattr(self, 'config_data') and group_name in self.config_data.get("groups", {}):
            g_cfg = self.config_data["groups"][group_name]
            gf.caption_var.set(g_cfg.get("caption", ""))
            gf.video_var.set(g_cfg.get("video", ""))
            gf.qty_var.set(g_cfg.get("qty", "1"))
            gf.del_video_var.set(g_cfg.get("delete", False))
            # Backward compat: đọc cả key cũ "delete_mins" nếu "delete_secs" chưa có
            secs = g_cfg.get("delete_secs", None)
            if secs is None:
                old_mins = g_cfg.get("delete_mins", "1")
                try:
                    secs = str(int(old_mins) * 60)
                except:
                    secs = "60"
            gf.del_secs_var.set(secs)

            saved_ids = g_cfg.get("selected_ids", [])
            if saved_ids:
                restored_profiles = [p for p in gf.profiles if p.get("id") in saved_ids]
                gf.on_profiles_selected(restored_profiles)

    def add_all_groups(self):
        for g in self.groups_data:
            self.add_group_to_view(g)

    def remove_group_frame(self, frame):
        frame.destroy()
        if frame in self.active_group_frames:
            self.active_group_frames.remove(frame)
        self._repack_grid()

    def _repack_grid(self):
        for idx, gf in enumerate(self.active_group_frames):
            row = idx // 3
            col = idx % 3
            gf.grid(row=row, column=col, padx=10, pady=10, sticky="nsew")

    def natural_sort_key(self, s):
        return [int(text) if text.isdigit() else text.lower()
                for text in re.split('([0-9]+)', s)]

    # ── Automation ──

    def _clear_all_group_caches(self):
        """Xóa log của tất cả group đang active khỏi cache (dùng khi bắt đầu chạy mới)."""
        group_names = [gf.group_name for gf in self.active_group_frames]
        with _CACHE_LOCK:
            try:
                cache_path = os.path.normpath(_CACHE_FILE)
                if os.path.exists(cache_path):
                    with open(cache_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    data = [e for e in data if e.get("group") not in group_names]
                    with open(cache_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
            except:
                pass
        print("[SYSTEM] Đã xóa log cũ, bắt đầu lần chạy mới.")

    def start_automation(self):
        if not self.active_group_frames:
            messagebox.showerror("Lỗi", "Chưa chọn nhóm nào!")
            return

        self.save_config()

        # Xóa log cũ trước khi chạy mới
        self._clear_all_group_caches()

        threads = 3
        try: threads = int(self.threads_var.get())
        except: pass

        self.stop_event.clear()
        self.btn_start.configure(state="disabled", text="ĐANG CHẠY...")
        self.btn_stop.configure(state="normal")

        threading.Thread(target=self._orchestrator_thread, args=(threads,)).start()

    def _build_plan(self, group_frames):
        """
        Xây dựng plan upload với GlobalVideoPool để đảm bảo không trùng video (cấp phát theo folder nick).
        """
        final_plan = []
        uploaded_vids_set = get_recent_uploaded_videos(limit=30)

        for gf in group_frames:
            vid_dir = gf.video_var.get()
            if not vid_dir or not os.path.exists(vid_dir):
                print(f"[ERROR] Nhóm {gf.group_name}: Folder video không hợp lệ")
                continue

            qty = 1
            try: qty = int(gf.qty_var.get())
            except: pass

            profiles_to_run = gf.selected_profiles
            if not profiles_to_run:
                print(f"[WARN] Nhóm {gf.group_name}: Không có profile nào được chọn.")
                continue

            gf.set_status("waiting")

            for p in profiles_to_run:
                # Chuẩn hóa tên nick bằng cách bỏ đi phần ' - PHONE'
                raw_name = p.get('name', '').strip()
                if not raw_name: continue
                nick_name = raw_name.split(' - ')[0].strip()
                
                # Thư mục cấp phát video riêng cho nick này
                prof_dir = os.path.join(vid_dir, nick_name)
                if not os.path.isdir(prof_dir):
                    print(f"[WARN] Nhóm {gf.group_name}: Không tìm thấy thư mục con cho {nick_name}")
                    continue
                    
                # Lọc danh sách video hợp lệ từ Google Sheet cho nick này
                sheet_entries = getattr(self, '_sheet_data', {}).get(nick_name, [])
                if not sheet_entries:
                    print(f"[WARN] Nhóm {gf.group_name}: Tuỷ chỉnh cấu hình trên Google Sheet không có cho nick '{nick_name}'. Bỏ qua.")
                    continue
                
                # Sắp xếp từ dài đến ngắn để tránh lỗi prefix (ví dụ: video10 sẽ được ưu tiên hơn video1)
                sheet_entries = sorted(sheet_entries, key=lambda x: len(x.get('videoName', '')), reverse=True)
                
                target_video_names = [entry['videoName'] for entry in sheet_entries if entry['videoName']]
                
                # Nạp video vào pool riêng của thư mục nick (nếu chưa có)
                if not self.video_pool.has_pool(prof_dir):
                    try:
                        all_vids = []
                        for f in os.listdir(prof_dir):
                            if f.lower().endswith(('.mp4', '.mov')):
                                if f.startswith('aaa-video-trung-'): continue
                                
                                # Kiểm tra xem video này có trong Google Sheet không và lấy product
                                is_target = False
                                target_product = None
                                
                                for entry in sheet_entries:
                                    if entry['videoName'] and f.startswith(entry['videoName']):
                                        is_target = True
                                        target_product = entry.get('product', '').strip()
                                        break
                                        
                                if not is_target:
                                    print(f"[Debug] Bỏ qua file {f}: Không khớp tiền tố với bất kỳ 'Tên video' nào trên Sheet ({target_video_names}).")
                                    continue
                                    
                                if target_product and "bỏ qua" in target_product.lower():
                                    filepath = os.path.join(prof_dir, f)
                                    try:
                                        os.remove(filepath)
                                        print(f"[SYSTEM] Đã xóa file video '{f}' vì có đánh dấu 'Bỏ qua' trên Sheet.")
                                    except Exception as e:
                                        print(f"[SYSTEM] Lỗi xóa file '{f}': {e}")
                                    continue
                                    
                                if not target_product:
                                    print(f"[Debug] Bỏ qua file {f}: Sản phẩm rỗng trên Sheet.")
                                    # Không có thông tin sản phẩm -> Không đăng
                                    continue
                                
                                print(f"[Debug] Video hợp lệ: {f} (Sản phẩm: {target_product})")
                                if f in uploaded_vids_set:
                                    old_path = os.path.join(prof_dir, f)
                                    new_name = f"aaa-video-trung-{f}"
                                    new_path = os.path.join(prof_dir, new_name)
                                    try: os.rename(old_path, new_path)
                                    except: pass
                                    continue
                                    
                                all_vids.append(os.path.join(prof_dir, f))
                        
                        all_vids.sort(key=self.natural_sort_key)
                        self.video_pool.initialize(prof_dir, all_vids)
                    except Exception as e:
                        print(f"[ERROR] Lỗi đọc folder {prof_dir}: {e}")
                        continue

                # Lấy video ra khỏi pool riêng của nick
                assigned_vids = self.video_pool.pop_videos(prof_dir, qty)
                if not assigned_vids:
                    print(f"[WARN] Nhóm {gf.group_name}: Hết video hợp lệ cho nick {nick_name}")
                    continue

                # Cấu trúc mapping để tìm sản phẩm cho từng video
                vid_to_product = {}
                for vid_path in assigned_vids:
                    f = os.path.basename(vid_path)
                    for entry in sheet_entries:
                        if f.startswith(entry['videoName']):
                            vid_to_product[f] = entry['product']
                            break

                task = {
                    "profile": p,
                    "nick_name": nick_name,
                    "videos": assigned_vids,
                    "caption_file": gf.caption_var.get(),
                    "delete_video": gf.del_video_var.get(),
                    "delete_secs": gf.del_secs_var.get(),
                    "group_frame": gf,
                    "vid_to_product": vid_to_product
                }
                final_plan.append(task)

        return final_plan

    def _get_grid_position(self, index, layout):
        """Tính vị trí (x, y, w, h) cho window tuỳ thuộc vào layout."""
        try:
            import tkinter as _tk
            _root = _tk.Tk()
            screen_w = _root.winfo_screenwidth()
            screen_h = _root.winfo_screenheight()
            _root.destroy()
        except:
            screen_w, screen_h = 1920, 1080

        if layout == "1 ô (Full)":
            return (0, 0, screen_w, screen_h)

        elif layout == "6 ô (3x2)":
            # 3 cột, 2 hàng
            col_w = screen_w // 3
            row_h = screen_h // 2
            col = index % 3
            row = index // 3
            return (col * col_w, row * row_h, col_w, row_h)

        elif layout == "8 ô (4x2)":
            # 4 cột, 2 hàng
            col_w = screen_w // 4
            row_h = screen_h // 2
            col = index % 4
            row = index // 4
            return (col * col_w, row * row_h, col_w, row_h)

        elif layout == "9 ô (3x3)":
            # 3 cột, 3 hàng
            col_w = screen_w // 3
            row_h = screen_h // 3
            col = index % 3
            row = index // 3
            return (col * col_w, row * row_h, col_w, row_h)

        elif layout == "10 ô (5x2)":
            # 5 cột, 2 hàng
            col_w = screen_w // 5
            row_h = screen_h // 2
            col = index % 5
            row = index // 5
            return (col * col_w, row * row_h, col_w, row_h)

        else:
            # Default: 4 ô (2x2)
            half_w = screen_w // 2
            half_h = screen_h // 2
            col = index % 2
            row = index // 2
            return (col * half_w, row * half_h, half_w, half_h)

    def _orchestrator_thread(self, max_workers):
        """Thread điều phối: hỗ trợ hẹn giờ, vòng lặp và layout."""
        # === HẸN GIỜ: đếm ngược trước khi chạy ===
        if self.delay_var.get():
            try:
                delay_mins = max(1, int(self.delay_mins_var.get()))
            except:
                delay_mins = 5
            delay_secs = delay_mins * 60
            print(f"\n[SYSTEM] ⏰ Hẹn giờ: Tool sẽ chạy sau {delay_mins} phút...")
            for remaining in range(delay_secs, 0, -1):
                if self.stop_event.is_set():
                    print("[SYSTEM] Đã hủy hẹn giờ.")
                    self.btn_start.configure(state="normal", text="BẮT ĐẦU CHẠY (MULTI-GROUP)")
                    self.btn_stop.configure(state="disabled", text="DỪNG LẠI")
                    return
                mins_left = remaining // 60
                secs_left = remaining % 60
                self.btn_start.configure(text=f"⏰ Chạy sau {mins_left:02d}:{secs_left:02d}")
                if remaining % 60 == 0:
                    print(f"[SYSTEM] ⏰ Còn {mins_left} phút...")
                time.sleep(1)
            print(f"[SYSTEM] ⏰ Hết thời gian hẹn giờ → Bắt đầu chạy!")
            self.btn_start.configure(text="ĐANG CHẠY...")

        # Điều chỉnh max_workers dựa trên layout
        layout_val = self.layout_var.get()
        layout_max = {
            "1 ô (Full)": 1,
            "4 ô (2x2)": 4,
            "6 ô (3x2)": 6,
            "8 ô (4x2)": 8,
            "9 ô (3x3)": 9,
            "10 ô (5x2)": 10,
        }
        limit = layout_max.get(layout_val, 4)
        if max_workers > limit:
            print(f"[SYSTEM] Bố cục {layout_val}: Giới hạn luồng từ {max_workers} xuống {limit}")
            max_workers = limit

        # Cập nhật số lượng slot cho GridAllocator
        self.grid_allocator.set_max_slots(max_workers)

        use_loop = self.loop_var.get()
        loop_count = 1
        loop_interval_mins = 15
        try:
            if use_loop:
                loop_count = max(1, int(self.loop_count_var.get()))
                loop_interval_mins = max(0, int(self.loop_interval_var.get()))
        except:
            pass

        print(f"\n[SYSTEM] {'Vòng lặp: ' + str(loop_count) + ' vòng, cách ' + str(loop_interval_mins) + ' phút' if use_loop else 'Chạy 1 lần'}")

        # Bắt đầu một session ghi lịch sử mới
        start_new_history_run()

        # Tải dữ liệu từ cache thay vì từ Google Sheet
        cache_file = os.path.join(_APP_BASE_DIR, 'product_data_cache.json')
        if os.path.exists(cache_file):
            try:
                with open(cache_file, 'r', encoding='utf-8') as f:
                    self._sheet_data = json.load(f)
                print("[Product] Đã tải dữ liệu sản phẩm từ bộ nhớ Cache (Không cào lại).")
            except Exception as e:
                print(f"[Product] Lỗi đọc cache: {e}")
                self._sheet_data = {}
        else:
            print("[Product] Tệp Cache chưa tồn tại. CHÚ Ý: BẠN CẦN BẤM 'Đổi tên sản phẩm' ĐỂ TẢI DỮ LIỆU!")
            self._sheet_data = {}

        for loop_idx in range(loop_count):
            if self.stop_event.is_set():
                break

            print(f"\n[LOOP] ═══ Vòng {loop_idx + 1}/{loop_count} ═══")

            # Reset pool mỗi vòng (lấy video tiếp theo)
            self.video_pool.reset()

            # Build plan
            final_plan = self._build_plan(self.active_group_frames)

            if not final_plan:
                print(f"[LOOP] Không có task hợp lệ ở vòng {loop_idx + 1}!")
                break

            # Run orchestrator
            self.run_orchestrator(final_plan, max_workers)

            # Nếu còn vòng, chờ interval
            if loop_idx < loop_count - 1 and not self.stop_event.is_set():
                wait_secs = loop_interval_mins * 60
                print(f"\n[LOOP] ✅ Vòng {loop_idx + 1}/{loop_count} hoàn thành. Chờ {loop_interval_mins} phút trước vòng tiếp theo...")
                for remaining in range(wait_secs, 0, -1):
                    if self.stop_event.is_set():
                        break
                    if remaining % 60 == 0:
                        print(f"[LOOP] Còn {remaining // 60} phút...")
                    time.sleep(1)

        print(f"\n[SYSTEM] ✅ HOÀN THÀNH TẤT CẢ {'(' + str(loop_count) + ' VÒNG)' if use_loop else ''}!")
        self.btn_start.configure(state="normal", text="BẮT ĐẦU CHẠY (MULTI-GROUP)")
        self.btn_stop.configure(state="disabled", text="DỪNG LẠI")

    def stop_automation(self):
        if messagebox.askyesno("Xác nhận", "Bạn có chắc muốn DỪNG tất cả không?"):
            print("\n[STOP] Đang gửi tín hiệu dừng...")
            self.stop_event.set()
            self.btn_stop.configure(state="disabled", text="ĐANG DỪNG...")
            threading.Thread(target=self.force_close_all).start()

    def force_close_all(self):
        try:
            print("[STOP] Đang đóng tất cả profile GPM...")
            self.gpm.close_all_profiles()
            print("[STOP] Đã đóng xong.")
        except Exception as e:
            print(f"[STOP] Lỗi đóng GPM: {e}")

    def on_resolve_products_clicked(self):
        threading.Thread(target=self._resolve_products_thread, daemon=True).start()

    def on_resolve_products_clicked(self):
        threading.Thread(target=self._resolve_products_thread, daemon=True).start()

    def _resolve_products_thread(self):
        self.btn_resolve_products.configure(state="disabled", text="Đang cào...")
        try:
            print("\n[Product] Bắt đầu cào dữ liệu từ Google Sheet...")
            sheet_data = fetch_sheet_data()
            if not sheet_data:
                print("[Product] Không lấy được dữ liệu từ Google Sheet.")
                messagebox.showerror("Lỗi", "Không có dữ liệu từ Google Sheet")
                return

            print("[Product] Dọn dẹp dữ liệu trùng lặp Tên Video...")
            for nick, entries in sheet_data.items():
                seen = {}
                for e in entries:
                    vname = e.get('videoName', '').strip()
                    if vname:
                        seen[vname] = e
                    else:
                        seen[id(e)] = e
                sheet_data[nick] = list(seen.values())

            print("[Product] Bắt đầu mở link rút gọn thành tên sản phẩm...")
            unique_links = {}
            for nick, entries in sheet_data.items():
                for e in entries:
                    p = e.get('product', '').strip()
                    if p.startswith('http') and p not in unique_links:
                        unique_links[p] = p
                        
            total = len(unique_links)
            if total > 0:
                print(f"[Product] Cần dịch {total} link. Đang xử lý ngầm đa luồng...")
                
                def resolve_single(url):
                    try:
                        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36'})
                        with urllib.request.urlopen(req, timeout=15) as response:
                            final_url = response.url
                            
                            # Tìm ID sản phẩm ngay sau /product/
                            match = re.search(r'/product/(\d+)', final_url)
                            if match:
                                return match.group(1)
                            
                    except Exception as err:
                        print(f"Lỗi: {err}")
                    return url

                with ThreadPoolExecutor(max_workers=5) as executor:
                    future_to_url = {executor.submit(resolve_single, url): url for url in unique_links.keys()}
                    for i, future in enumerate(concurrent.futures.as_completed(future_to_url)):
                        url = future_to_url[future]
                        try:
                            res = future.result()
                            unique_links[url] = res
                            print(f"  [{i+1}/{total}] {res}")
                        except: pass

                # Cập nhật kết quả
                for nick, entries in sheet_data.items():
                    for e in entries:
                        p = e.get('product', '').strip()
                        if p in unique_links:
                            e['product'] = unique_links[p]

            # Lưu cache
            cache_file = os.path.join(_APP_BASE_DIR, 'product_data_cache.json')
            with open(cache_file, 'w', encoding='utf-8') as f:
                json.dump(sheet_data, f, ensure_ascii=False, indent=2)
                
            self._sheet_data = sheet_data
            messagebox.showinfo("Thành công", "Đã tra cứu ID sản phẩm xong!\nKhi bấm KHỞI CHẠY tool sẽ dùng dữ liệu lưu tạm này để nạp sản phẩm.")
            print("\n[Product] ✅ Đã lưu cache thành công vào product_data_cache.json")

        except Exception as e:
            print(f"[Product] Lỗi lấy id sản phẩm: {e}")
            messagebox.showerror("Lỗi", f"Có lỗi xảy ra: {e}")
        finally:
            self.btn_resolve_products.configure(state="normal", text="Lấy id sản phẩm")

    def run_orchestrator(self, plan, max_workers):
        layout_val = self.layout_var.get()
        print(f"[SYSTEM] Chạy {len(plan)} tasks với {max_workers} luồng (Bố cục: {layout_val})...")
        
        # Thêm thông tin layout vào từng task
        for task in plan:
            task["layout"] = layout_val

        running_groups = set()
        for task in plan:
            gf = task["group_frame"]
            if gf not in running_groups:
                gf.set_status("running")
                running_groups.add(gf)

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = []
            for task in plan:
                if self.stop_event.is_set(): break
                futures.append(executor.submit(self.worker_task, task))
                time.sleep(2)

            for f in futures:
                try: f.result()
                except Exception as e: print(f"Lỗi thread: {e}")

        for gf in running_groups:
            status = "done" if not self.stop_event.is_set() else "waiting"
            gf.set_status(status)

    def worker_task(self, task):
        if self.stop_event.is_set(): return

        prof = task["profile"]
        gf = task["group_frame"]
        videos = task["videos"]
        
        # Xin cấp phát grid slot (0-3) từ GridAllocator
        # Cần giữ grid_index này cho tới khi profile xong/lỗi để trả lại
        grid_index = self.grid_allocator.acquire_slot()
        task["grid_index"] = grid_index

        p_name = prof.get("name")
        p_id = prof.get("id")

        gf.update_log(p_name, "---", "STARTING", f"Chuẩn bị chạy {len(videos)} video...")

        try:
            if self.stop_event.is_set(): return

            # Lấy thông tin layout và vị trí
            layout_val = task.get("layout", "4 ô (2x2)")
            gx, gy, gw, gh = self._get_grid_position(grid_index, layout_val)
            print(f"[GRID] {p_name} → Xin được Ô {grid_index} ({gx},{gy} {gw}x{gh})")

            gpm_options = {
                "win_pos": f"{gx},{gy}",
                "win_size": f"{gw},{gh}"
            }
            start_res = self.gpm.start_profile(p_id, automation=True, options=gpm_options)

            if not start_res.get("success"):
                err = start_res.get('error', 'Unknown')
                gf.update_log(p_name, "N/A", "FAIL", f"Lỗi mở profile: {err}")
                return

            ws_url = start_res.get("ws_url")
            
            # Cố gắng đưa cửa sổ lên trên cùng để Puppeteer boundingBox() hoạt động
            # Bắt đầu vòng lặp lấy PID và handle_window
            print(f"[GRID] Đợi cửa sổ {p_name} hiện lên để đưa lên trên cùng...")
            time.sleep(3)
            try:
                from input_manager import InputManager
                im = InputManager.instance()
                
                # Cần lấy PID từ GPM Controller (trong data trả về hoặc query lại)
                # start_res chứa 'raw_data' hoặc các thông tin khác
                process_id = start_res.get("process_id")
                if not process_id and "raw_data" in start_res:
                    process_id = start_res["raw_data"].get("process_id")
                    
                if process_id:
                    # Đợi vài giây để cửa sổ render thực sự
                    for _ in range(5):
                        hwnd = im.find_window_by_pid(process_id)
                        if hwnd:
                            im.bring_window_to_front(hwnd)
                            print(f"[GRID] ✅ Đã đưa cửa sổ {p_name} (PID: {process_id}) lên foreground!")
                            break
                        time.sleep(1)
                else:
                    print(f"[GRID] ⚠️ Không lấy được process_id cho {p_name}")
            except Exception as w_err:
                print(f"[GRID] Lỗi bring to front: {w_err}")

            time.sleep(1)
            asyncio.run(self._async_upload(task, ws_url))

        except Exception as e:
            gf.update_log(p_name, "N/A", "ERROR", f"Lỗi ngoại lệ: {e}")
        finally:
            # Trả lại slot để luồng/profile sau tái sử dụng
            self.grid_allocator.release_slot(grid_index)
            print(f"[GRID] Profile {p_name} đã xong -> Trả lại Ô {grid_index}")
            self.gpm.close_profile(p_id)

    async def _async_upload(self, task, ws_url):
        prof = task["profile"]
        group_frame = task["group_frame"]
        videos = task["videos"]
        prof_name = prof.get("name")
        layout_val = task.get("layout", "4 ô (2x2)")

        zoom_val = self.zoom_var.get().replace("%", "")
        try:
            zoom_percent = int(zoom_val)
        except:
            zoom_percent = 70
        
        # Callback được gọi ngay khi uploader ấn click nút Đăng thành công trên web
        def on_post_click_callback(video_name):
            add_video_to_current_run(video_name)
            
        uploader = TikTokUploader(
            ws_url, 
            caption_file=task["caption_file"], 
            stop_event=self.stop_event, 
            layout_type=layout_val, 
            zoom_percent=zoom_percent,
            on_post_click=on_post_click_callback
        )

        try:
            group_frame.update_log(prof_name, "Browser", "CONNECTING", "Đang kết nối...")
            connected = await uploader.connect_browser()

            if not connected:
                group_frame.update_log(prof_name, "Browser", "FAIL", "Không kết nối được browser")
                return

            for idx, vid_path in enumerate(videos):
                vid_name = os.path.basename(vid_path)
                group_frame.update_log(prof_name, vid_name, "UPLOADING", f"Đang upload ({idx+1}/{len(videos)})...")
                
                # Lấy tên sản phẩm riêng cho video này
                vid_product = task.get("vid_to_product", {}).get(vid_name)
                
                if vid_product:
                    print(f"[Uploader] Sản phẩm cho video {vid_name}: {vid_product}")
                    uploader.product_name = vid_product
                else:
                    uploader.product_name = None

                result = await uploader.upload_video(vid_path)

                # upload_video trả về tuple (status, message)
                if isinstance(result, tuple):
                    status, msg = result
                else:
                    status, msg = result, ""

                if status == "SUCCESS":
                    group_frame.update_log(prof_name, vid_name, "SUCCESS", "Đăng thành công")

                    if task["delete_video"]:
                        try:
                            secs = int(task["delete_secs"])
                            threading.Timer(secs, lambda p=vid_path: self.delete_file_safe(p, group_frame, prof_name)).start()
                            group_frame.update_log(prof_name, vid_name, "INFO", f"Hẹn xóa sau {secs}s")
                        except:
                            pass

                elif status == "STOPPED":
                    group_frame.update_log(prof_name, vid_name, "STOPPED", "Đã dừng")
                    break
                else:
                    group_frame.update_log(prof_name, vid_name, "FAIL", msg or f"Lỗi: {status}")

            group_frame.update_log(prof_name, "---", "FINISH", "Đã chạy xong các video.")

        except Exception as e:
            group_frame.update_log(prof_name, "Error", "ERROR", f"Lỗi: {e}")
        finally:
            await uploader.disconnect()

    def delete_file_safe(self, path, group_frame, prof_name):
        try:
            if os.path.exists(path):
                os.remove(path)
                group_frame.update_log(prof_name, os.path.basename(path), "DELETED", "Đã xóa video gốc")
        except Exception as e:
            print(f"Lỗi xóa file {path}: {e}")


if __name__ == "__main__":
    if sys.platform.startswith('win'):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    try:
        app = TikTokAppV2()
        app.mainloop()
    except Exception as e:
        print(f"[FATAL ERROR] GUI Crash: {e}")
        import traceback
        traceback.print_exc()
        input("Press Enter to exit...")
