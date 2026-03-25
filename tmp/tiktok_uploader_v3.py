"""
TikTokUploader - Stealth Puppeteer Mode
Mọi thao tác dùng Puppeteer mouse/keyboard tại TỌA ĐỘ (không dùng selector click).
- Click: lấy boundingBox → random offset → mouse.move(steps) → mouse.click(x,y)
- Type: keyboard.type() với delay ngẫu nhiên
- Upload: element.uploadFile() (an toàn, không bị detect)
- Multi-thread: ✅ (mỗi browser riêng biệt)
- Không chiếm chuột: ✅
- STEP_TIMEOUT 150s cho hầu hết bước, UPLOAD_TIMEOUT/COPYRIGHT_TIMEOUT 300s
"""
import asyncio
import os
import time
import random
import glob
from pyppeteer import connect
from pyppeteer.errors import ElementHandleError, TimeoutError


STEP_TIMEOUT = 60         # Timeout mặc định cho các bước chờ element (giây)
UPLOAD_TIMEOUT = 300     # Timeout riêng cho chờ input file và xử lý upload
COPYRIGHT_TIMEOUT = 300  # Timeout riêng cho kiểm tra bản quyền

class StepTimeoutError(Exception):
    """Raised khi một bước chờ vượt quá STEP_TIMEOUT giây."""
    pass


class TikTokUploader:
    def __init__(self, ws_url=None, resource_dir=None, caption_file=None, stop_event=None, layout_type="4 ô (2x2)", zoom_percent=70, on_post_click=None, product_name=None):
        self.ws_url = ws_url
        self.on_post_click = on_post_click
        self.product_name = product_name  # Tên sản phẩm để thêm giỏ hàng
        self.page = None
        self.browser = None
        import sys
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            
        self.resource_dir = resource_dir or os.path.join(base_dir, 'resources')
        self.caption_file = caption_file
        self.stop_event = stop_event
        self.layout_type = layout_type
        self.zoom_percent = zoom_percent
        self.browser_pid = None

    # ══════════════════════ HELPERS ══════════════════════

    def _check_stop(self):
        if self.stop_event and self.stop_event.is_set():
            raise Exception("STOP_REQUESTED")

    async def random_delay(self, min_ms=500, max_ms=2000):
        """Delay ngẫu nhiên giống người thật."""
        self._check_stop()
        await asyncio.sleep(random.randint(min_ms, max_ms) / 1000)

    async def wait_for_condition(self, condition_fn, timeout=STEP_TIMEOUT, step=0.5, error_msg=None):
        """
        Poll condition_fn() mỗi `step` giây, tối đa `timeout` giây.
        condition_fn là async function trả về True/False.
        Nếu timeout → raise StepTimeoutError với error_msg.
        """
        self._check_stop()
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            try:
                result = await condition_fn()
                if result:
                    return result
            except Exception as e:
                if "STOP_REQUESTED" in str(e):
                    raise
                # Tiếp tục poll nếu lỗi không quan trọng
            await asyncio.sleep(step)

        msg = error_msg or f"Timeout {timeout}s chờ điều kiện"
        raise StepTimeoutError(msg)

    async def wait_for_selector_timeout(self, selector, timeout=STEP_TIMEOUT):
        """
        Chờ selector xuất hiện trong DOM (không yêu cầu visible).
        Dùng cho các element ẩn như input[type='file'].
        """
        self._check_stop()

        async def check():
            try:
                els = await self.page.querySelectorAll(selector)
                if els:
                    return els[0]
            except:
                pass
            return None

        return await self.wait_for_condition(
            check,
            timeout=timeout,
            error_msg=f"Timeout {timeout}s chờ selector '{selector}'"
        )

    async def wait_for_visible_selector(self, selector, timeout=STEP_TIMEOUT):
        """
        Chờ selector xuất hiện VÀ có bounding box (visible).
        Dùng cho các element cần hiển thị trước khi click.
        """
        self._check_stop()

        async def check():
            try:
                els = await self.page.querySelectorAll(selector)
                if els:
                    box = await els[0].boundingBox()
                    return els[0] if box else None
            except:
                pass
            return None

        return await self.wait_for_condition(
            check,
            timeout=timeout,
            error_msg=f"Timeout {timeout}s chờ visible selector '{selector}'"
        )

    async def wait_for_xpath_timeout(self, xpath, timeout=STEP_TIMEOUT):
        """Chờ XPath xuất hiện với timeout tùy chỉnh."""
        self._check_stop()

        async def check():
            try:
                els = await self.page.xpath(xpath)
                if els:
                    return els[0]
            except:
                pass
            return None

        return await self.wait_for_condition(
            check,
            timeout=timeout,
            error_msg=f"Timeout {timeout}s chờ xpath '{xpath[:60]}'"
        )

    async def wait_for_visible_xpath(self, xpath, timeout=STEP_TIMEOUT):
        """
        Chờ XPath xuất hiện VÀ có bounding box (visible).
        Tránh bắt nhầm các element bị ẩn (ví dụ: nút Tiếp của popup trước).
        """
        self._check_stop()

        async def check():
            try:
                els = await self.page.xpath(xpath)
                for el in els:
                    box = await el.boundingBox()
                    if box and box['width'] > 0 and box['height'] > 0:
                        return el
            except:
                pass
            return None

        return await self.wait_for_condition(
            check,
            timeout=timeout,
            error_msg=f"Timeout {timeout}s chờ visible xpath '{xpath[:60]}'"
        )

    async def scroll_to_element_xpath(self, xpath):
        """Scroll đến element bằng XPath và chờ element vào trong viewport."""
        self._check_stop()
        try:
            elements = await self.page.xpath(xpath)
            if elements:
                await self.page.evaluate(
                    '(el) => el.scrollIntoView({behavior: "instant", block: "center"})', elements[0]
                )
                await asyncio.sleep(random.uniform(0.6, 1.0))

                in_view = await self.page.evaluate("""
                    (el) => {
                        const r = el.getBoundingClientRect();
                        return r.top >= 0 && r.bottom <= window.innerHeight
                            && r.left >= 0 && r.right <= window.innerWidth;
                    }
                """, elements[0])

                if not in_view:
                    await self.page.evaluate(
                        '(el) => el.scrollIntoView({behavior: "instant", block: "nearest"})', elements[0]
                    )
                    await asyncio.sleep(0.5)

                return True
        except Exception as e:
            if "STOP_REQUESTED" in str(e):
                raise
        return False

    # ══════════════════════ STEALTH INPUT (TỌA ĐỘ) ══════════════════════

    async def stealth_click(self, element_or_xpath, description="element"):
        """
        Click stealth bằng tọa độ:
        1. Lấy boundingBox của element
        2. Tính tọa độ tâm + random offset (±5px)
        3. Di chuột ảo (mouse.move) với 10-25 bước giống đường cong
        4. Dừng ngẫu nhiên 50-150ms
        5. Click tại tọa độ (mouse.click)
        """
        self._check_stop()

        # Resolve element
        element = None
        if isinstance(element_or_xpath, str):
            if element_or_xpath.startswith('//') or element_or_xpath.startswith('('):
                els = await self.page.xpath(element_or_xpath)
                if els:
                    element = els[0]
            else:
                try:
                    element = await self.page.waitForSelector(element_or_xpath, timeout=5000)
                except:
                    pass
        else:
            element = element_or_xpath

        if not element:
            print(f"[Uploader] Không tìm thấy {description}")
            return False

        try:
            try:
                await self.page.evaluate(
                    '(el) => el.scrollIntoView({behavior: "instant", block: "center"})', element
                )
                await asyncio.sleep(random.uniform(0.5, 0.8))

                in_view = await self.page.evaluate("""
                    (el) => {
                        const r = el.getBoundingClientRect();
                        return r.top >= 0 && r.bottom <= window.innerHeight
                            && r.left >= 0 && r.right <= window.innerWidth;
                    }
                """, element)
                if not in_view:
                    await self.page.evaluate(
                        '(el) => el.scrollIntoView({behavior: "instant", block: "nearest"})', element
                    )
                    await asyncio.sleep(0.4)
            except Exception:
                pass

            box = await element.boundingBox()
            if not box:
                print(f"[Uploader] Không lấy được tọa độ {description}")
                return False

            x = box['x'] + box['width'] / 2 + random.randint(-5, 5)
            y = box['y'] + box['height'] / 2 + random.randint(-3, 3)

            x = max(box['x'] + 2, min(x, box['x'] + box['width'] - 2))
            y = max(box['y'] + 2, min(y, box['y'] + box['height'] - 2))

            steps = random.randint(10, 25)
            await self.page.mouse.move(x, y, {'steps': steps})
            await asyncio.sleep(random.uniform(0.05, 0.15))
            await self.page.mouse.click(x, y)

            print(f"[Uploader] ✅ Click {description} tại ({int(x)}, {int(y)})")
            return True

        except Exception as e:
            print(f"[Uploader] Click error ({description}): {e}")
            return False

    async def stealth_type(self, text, delay_min=30, delay_max=120):
        """Gõ text với tốc độ ngẫu nhiên (giống người gõ bàn phím)."""
        self._check_stop()
        for char in text:
            await self.page.keyboard.type(char)
            await asyncio.sleep(random.randint(delay_min, delay_max) / 1000)

    async def stealth_paste(self, text):
        """Paste text vào editor DraftJS bằng CDP Input.insertText."""
        self._check_stop()
        try:
            await self.page._client.send('Input.insertText', {'text': text})
            await asyncio.sleep(random.uniform(0.3, 0.6))
        except Exception as e:
            print(f"[Uploader] CDP insertText failed: {e}, trying keyboard.type()...")
            await self.page.keyboard.type(text, {'delay': random.randint(20, 50)})
            await asyncio.sleep(0.3)

    # ══════════════════════ UNAVAILABLE PAGE HANDLER ══════════════════════

    async def handle_leave_page_popup(self):
        """Xử lý popup 'Rời khỏi trang web?' (native beforeunload)."""
        print("[Uploader] Kiểm tra popup 'Rời khỏi' (5s)...")
        start = time.time()
        while time.time() - start < 5:
            self._check_stop()
            try:
                # Tìm nút 'Rời khỏi' trong các popup native hoặc custom
                btns = await self.page.xpath("//button[contains(., 'Rời khỏi') or contains(., 'Leave')]")
                if btns:
                    for btn in btns:
                        if await btn.boundingBox():
                            print("[Uploader] Click: Rời khỏi")
                            await self.stealth_click(btn, "Rời khỏi")
                            await asyncio.sleep(1)
                            return True
            except:
                pass
            await asyncio.sleep(0.5)
        return False

    async def verify_upload_page_ready(self, timeout=15):
        """Kiểm tra trang đã sẵn sàng bằng cách tìm chữ 'Chọn video để tải lên'."""
        print(f"[Uploader] Kiểm tra 'Chọn video để tải lên' (timeout {timeout}s)...")
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            content = await self.page.content()
            if "Chọn video để tải lên" in content or "Select video to upload" in content:
                print("[Uploader] ✅ Đã thấy chữ 'Chọn video để tải lên'.")
                return True
            await asyncio.sleep(1)
        return False

    async def handle_unavailable_page(self, upload_url, max_retries=5):
        """
        Sau khi navigate tới upload_url, chờ 10s rồi kiểm tra URL.
        Nếu URL chứa '/unavailable' (tức trang 'Tính năng không khả dụng'),
        reload lại link gốc. Thử tối đa max_retries lần.
        Returns True nếu thoát khỏi unavailable, False nếu vẫn bị sau max_retries.
        """
        for retry in range(max_retries):
            self._check_stop()
            print(f"[Uploader] Chờ 10s để trang load ổn định (lần {retry+1}/{max_retries})...")
            for _ in range(10):
                self._check_stop()
                await asyncio.sleep(1)

            try:
                current_url = self.page.url
            except Exception:
                current_url = ""

            if "/unavailable" in current_url:
                print(f"[Uploader] ⚠️ Phát hiện trang 'Tính năng không khả dụng' (URL: {current_url}). Reload lại...")
                try:
                    await self.page.goto(upload_url, waitUntil='domcontentloaded', timeout=60000)
                except Exception:
                    await self.page.reload()
            else:
                print(f"[Uploader] ✅ Trang upload OK (URL: {current_url})")
                return True

        # Kiểm tra lần cuối
        try:
            current_url = self.page.url
        except Exception:
            current_url = ""
        if "/unavailable" in current_url:
            print(f"[Uploader] ❌ Vẫn gặp 'Tính năng không khả dụng' sau {max_retries} lần thử.")
            return False
        return True

    # ══════════════════════ BROWSER CONNECTION ══════════════════════

    async def connect_browser(self):
        """Kết nối tới browser qua WebSocket."""
        self._check_stop()

        if not self.ws_url:
            print("[Uploader] Error: No WebSocket URL")
            return False

        final_ws_url = self.ws_url
        if final_ws_url.endswith("/devtools/browser"):
            print(f"[Uploader] Resolving GPM WebSocket URL...")
            try:
                import requests
                http_url = final_ws_url.replace("ws://", "http://").replace("/devtools/browser", "/json/version")
                for i in range(10):
                    self._check_stop()
                    try:
                        resp = requests.get(http_url, timeout=2)
                        if resp.ok:
                            data = resp.json()
                            if "webSocketDebuggerUrl" in data:
                                final_ws_url = data["webSocketDebuggerUrl"]
                                print(f"[Uploader] ✅ Resolved: {final_ws_url}")
                                break
                    except:
                        pass
                    print(f"[Uploader] Waiting for browser... ({i+1}/10)")
                    await asyncio.sleep(2)
            except Exception as e:
                print(f"[Uploader] URL resolve error: {e}")

        try:
            print(f"[Uploader] Connecting: {final_ws_url}")
            self.browser = await connect(browserWSEndpoint=final_ws_url, defaultViewport=None)
            pages = await self.browser.pages()
            self.page = pages[0] if pages else await self.browser.newPage()

            # Apply zoom 80% để nội dung vừa cửa sổ nhỏ (lưới 2x2)
            await self.apply_zoom()

            print("[Uploader] ✅ Connected to browser (Stealth mode)")
            return True
        except Exception as e:
            print(f"[Uploader] Connection failed: {e}")
            return False

    async def apply_zoom(self):
        """Apply CSS zoom tuỳ thuộc vào cài đặt zoom và layout."""
        try:
            if self.layout_type == "1 ô (Full)":
                zoom_level = "100%"
            else:
                zoom_level = f"{self.zoom_percent}%"
            
            await self.page.evaluate(f'document.body.style.zoom = "{zoom_level}"')
            print(f"[Uploader] ✅ Applied zoom {zoom_level} ({self.layout_type})")
        except Exception as e:
            print(f"[Uploader] Zoom error (có thể page chưa load): {e}")

    # ══════════════════════ MAIN UPLOAD FLOW ══════════════════════

    async def upload_video(self, video_path):
        """
        Upload video lên TikTok - Stealth Puppeteer mode.
        Returns: tuple (status, error_message)
          status: "SUCCESS" | "FAIL" | "COPYRIGHT_FAIL" | "STOPPED" | "FILE_NOT_FOUND"
        """
        self._check_stop()

        if not os.path.exists(video_path):
            print(f"[Uploader] File not found: {video_path}")
            return ("FILE_NOT_FOUND", "File video không tồn tại")

        upload_url = "https://www.tiktok.com/tiktokstudio/upload?from=webapp"
        video_path = os.path.normpath(video_path)
        self._current_video_path = video_path  # Dùng cho check_copyright khi cần xóa file vi phạm

        # Vòng lặp thử mở trang upload (tối đa 3 lần nếu không thấy 'Chọn video để tải lên')
        page_loaded = False
        for nav_attempt in range(3):
            self._check_stop()
            try:
                print(f"[Uploader] Mở trang upload (lần {nav_attempt+1}/3)...")
                # Chấp nhận mọi dialog tự động (cho popup native 'Rời khỏi' nếu hiện sớm)
                self.page.on('dialog', lambda d: asyncio.ensure_future(d.accept()))
                
                try:
                    await self.page.goto(upload_url, waitUntil='domcontentloaded', timeout=45000)
                except:
                    await self.page.reload()

                # Đợi 5s check popup 'Rời khỏi'
                await self.handle_leave_page_popup()

                # Kiểm tra trang "Tính năng không khả dụng"
                page_ok = await self.handle_unavailable_page(upload_url, max_retries=2)
                if not page_ok:
                    continue

                # Verify text 'Chọn video để tải lên' trong 15s
                if await self.verify_upload_page_ready(timeout=15):
                    page_loaded = True
                    break
                else:
                    print(f"[Uploader] ⚠️ Không tìm thấy 'Chọn video để tải lên' ở lần thử {nav_attempt+1}")
            except Exception as e:
                print(f"[Uploader] Lỗi khi mở trang upload: {e}")
            
            await asyncio.sleep(3)

        if not page_loaded:
            print("[Uploader] ❌ Không thể mở trang upload sau 3 lần thử. Đóng profile.")
            return ("FAIL", "Không thể mở trang upload (Lỗi mạng/Proxy hoặc TikTok chặn)")

        # Nếu mở được trang, bắt đầu quá trình upload (chỉ thử 1 lần cho video này, nếu fail thì bỏ qua)
        # Theo yêu cầu: nếu kẹt 150s thì quay lại up video kế tiếp.
        try:
            self._check_stop()
            print(f"\n[Uploader] ═══ Bắt đầu Upload video: {os.path.basename(video_path)} ═══")

            # Apply zoom
            await self.apply_zoom()
            await asyncio.sleep(2)

            # 2. Handle draft popup
            await self.handle_draft_popup()
            await self.random_delay(1500, 2500)

            # 3. Upload File
            print("[Uploader] Đang upload file...")
            try:
                file_input = await self.wait_for_selector_timeout('input[type="file"]', timeout=UPLOAD_TIMEOUT)
                if file_input:
                    await file_input.uploadFile(video_path)
                else:
                    return ("FAIL", "Không tìm thấy nút chọn file")
            except Exception as e:
                return ("FAIL", f"Lỗi upload: {e}")

            # 4. Đợi xử lý (15s)
            print("[Uploader] Đợi xử lý upload (15s)...")
            for _ in range(15):
                self._check_stop()
                await asyncio.sleep(1)

            # 5. Handle popups
            await self.handle_popups()

            # 6. Caption - Nếu fail thì abort video này luôn
            caption_result = await self.handle_caption()
            if caption_result and caption_result[0] == "FAIL":
                print(f"[Uploader] ❌ Caption timeout/fail: {caption_result[1]} → Bỏ qua video này")
                return ("FAIL", caption_result[1])

            # 7. Music - Nếu fail thì abort video này luôn
            music_result = await self.handle_music()
            if music_result and music_result[0] == "FAIL":
                print(f"[Uploader] ❌ Music timeout/fail: {music_result[1]} → Bỏ qua video này")
                return ("FAIL", music_result[1])

            # 7.5. Product Link (Thêm sản phẩm vào giỏ hàng)
            if self.product_name and self.product_name.lower() != 'bỏ qua':
                product_result = await self.handle_product_link()
                if product_result and product_result[0] == "FAIL":
                    print(f"[Uploader] ❌ Thêm sản phẩm thất bại: {product_result[1]} → KHÔNG ĐƯỢC PHÉP ĐĂNG, HỦY VIDEO NÀY")
                    return ("FAIL", product_result[1])

            # 8. Copyright check
            copyright_ok = await self.check_copyright()
            if copyright_ok is False:
                print("[Uploader] ❌ Copyright FAIL → Skip video")
                await self.page.reload()
                return ("COPYRIGHT_FAIL", "Video vi phạm bản quyền")

            # 9. Post
            post_result = await self.post_video(video_path)
            if post_result[0]:
                return ("SUCCESS", "Đăng thành công")
            else:
                return ("FAIL", post_result[1])

        except Exception as e:
            if "STOP_REQUESTED" in str(e):
                return ("STOPPED", "Người dùng dừng tool")
            print(f"[Uploader] Lỗi đột ngột: {e}")
            return ("FAIL", str(e))

    # ══════════════════════ POPUP HANDLING ══════════════════════

    async def handle_popups(self):
        """Tìm và click popup 'Bật', 'Đã hiểu' bằng tọa độ."""
        print("[Uploader] Kiểm tra popup (3s)...")
        start = time.time()
        while time.time() - start < 3:
            try:
                for xpath in ['//button[contains(., "Bật")]', '//button[contains(., "Đã hiểu")]']:
                    btns = await self.page.xpath(xpath)
                    for btn in btns:
                        if await btn.boundingBox():
                            await self.stealth_click(btn, "popup button")
                            await self.random_delay(500, 1000)
            except:
                pass
            await asyncio.sleep(0.5)

    async def handle_draft_popup(self):
        """Xử lý popup 'Hủy bỏ bài đăng này?' / 'Bạn có chắc bạn muốn thoát?'."""
        print("[Uploader] Kiểm tra popup bản nháp (3s)...")
        await asyncio.sleep(3)
        try:
            popup1 = await self.page.xpath("//div[contains(., 'Hủy bỏ bài đăng này?')]")
            popup2 = await self.page.xpath("//div[contains(., 'Bạn có chắc bạn muốn thoát?')]")

            if popup1 or popup2:
                print("[Uploader] Phát hiện popup xác nhận!")
                action_btns = await self.page.xpath("//button[contains(., 'Hủy bỏ') or contains(., 'Thoát')]")
                for btn in action_btns:
                    txt = await self.page.evaluate('(el) => el.innerText', btn)
                    if 'Hủy bỏ' in txt or 'Thoát' in txt:
                        print(f"[Uploader] Click: {txt.strip()}")
                        await self.stealth_click(btn, txt.strip())
                        await asyncio.sleep(2)
                        return True
        except Exception as e:
            print(f"[Uploader] Draft popup error: {e}")
        return False

    # ══════════════════════ CAPTION ══════════════════════

    async def handle_caption(self):
        """
        Nhập mô tả video bằng stealth click + paste.
        Timeout 150s cho từng bước chờ.
        Returns: None nếu OK, ("FAIL", msg) nếu lỗi
        """
        print("[Uploader] Đang xử lý mô tả...")
        await self.random_delay(500, 1000)

        try:
            # Tìm caption text
            caption_text = None
            if self.caption_file and os.path.exists(self.caption_file):
                try:
                    with open(self.caption_file, "r", encoding="utf-8") as f:
                        lines = [l.strip() for l in f if l.strip()]
                    if lines:
                        caption_text = random.choice(lines)
                except Exception as e:
                    print(f"[Uploader] Lỗi đọc caption: {e}")

            if not caption_text:
                txt_files = glob.glob(os.path.join(self.resource_dir, "*.txt"))
                valid_files = [f for f in txt_files if "Nhạc đăng bài" not in f]
                if not valid_files:
                    print("[Uploader] Không tìm thấy file mô tả!")
                    return ("FAIL", "Không tìm thấy file mô tả")
                with open(random.choice(valid_files), "r", encoding="utf-8") as f:
                    lines = [l.strip() for l in f if l.strip()]
                if not lines:
                    return ("FAIL", "File mô tả rỗng")
                caption_text = random.choice(lines)

            print(f"[Uploader] Mô tả: {caption_text[:50]}...")

            # Chờ editor – timeout 150s
            editor_sel = '.public-DraftEditor-content'
            try:
                editor_el = await self.wait_for_selector_timeout(editor_sel, timeout=150)
            except StepTimeoutError as e:
                msg = f"Timeout 150s chờ editor caption"
                print(f"[Uploader] ⏰ {msg}")
                return ("FAIL", msg)

            await self.random_delay(300, 600)

            # Click vào editor
            await self.stealth_click(editor_sel, "caption editor")
            await self.random_delay(200, 400)

            # Xóa text cũ – tối đa 3 lần retry để đảm bảo editor trống
            for clear_attempt in range(3):
                await self.page.keyboard.down('Control')
                await self.page.keyboard.press('KeyA')
                await self.page.keyboard.up('Control')
                await self.random_delay(100, 300)
                await self.page.keyboard.press('Delete')
                await self.random_delay(200, 400)
                await self.page.keyboard.press('Backspace')
                await self.random_delay(200, 400)

                # Verify editor trống
                try:
                    current_text = await self.page.evaluate(
                        f'() => {{ const el = document.querySelector("{editor_sel}"); return el ? el.innerText.trim() : ""; }}'
                    )
                    if not current_text or current_text == "\n":
                        print(f"[Uploader] ✅ Editor đã trống (lần {clear_attempt+1})")
                        break
                    else:
                        print(f"[Uploader] Editor còn nội dung, thử xóa lại (lần {clear_attempt+1})...")
                except:
                    break

            # Paste caption (insertText cho Unicode)
            print("[Uploader] Paste mô tả...")
            await self.stealth_paste(caption_text)
            await asyncio.sleep(1.0)

            # Verify nội dung đã được điền
            paste_ok = False
            for verify_attempt in range(3):
                try:
                    current_text = await self.page.evaluate(
                        f'() => {{ const el = document.querySelector("{editor_sel}"); return el ? el.innerText.trim() : ""; }}'
                    )
                    if current_text and len(current_text) > 5:
                        print(f"[Uploader] ✅ Verify mô tả OK: {current_text[:30]}...")
                        paste_ok = True
                        break
                    else:
                        print(f"[Uploader] Verify mô tả thất bại (lần {verify_attempt+1}), paste lại...")
                        await asyncio.sleep(0.5)
                        await self.stealth_click(editor_sel, "caption editor retry")
                        await asyncio.sleep(0.3)
                        await self.stealth_paste(caption_text)
                        await asyncio.sleep(1.0)
                except:
                    break

            if not paste_ok:
                print("[Uploader] ⚠️ Không verify được mô tả, tiếp tục...")

            # Enter để tắt popup hashtag
            await self.random_delay(300, 500)
            await self.page.keyboard.press('Enter')
            await asyncio.sleep(0.3)
            await self.page.keyboard.press('Enter')

            print("[Uploader] ✅ Đã nhập mô tả.")
            await self.random_delay(500, 1000)
            return None

        except Exception as e:
            if "STOP_REQUESTED" in str(e):
                raise
            msg = f"Lỗi xử lý caption: {e}"
            print(f"[Uploader] ❌ {msg}")
            return ("FAIL", msg)

    # ══════════════════════ MUSIC ══════════════════════

    async def handle_music(self):
        """
        Thêm âm thanh với xác nhận 2 bước:
        1. Sau click nút "Âm thanh", chờ nút "+" (PlusBold) → xác nhận panel đã mở
        2. Sau click "+", chờ AudioClip isSelected → xác nhận nhạc đã được chọn
        Timeout 300s cho mỗi bước.
        Returns: None nếu OK, ("FAIL", msg) nếu lỗi
        """
        print("[Uploader] Đang xử lý âm thanh...")
        music_keyword = None

        try:
            music_paths = []
            import sys
            if getattr(sys, 'frozen', False):
                base_dir = os.path.dirname(sys.executable)
            else:
                base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            music_paths.append(os.path.join(base_dir, "Nhạc đăng bài.txt"))
            
            if self.caption_file:
                music_paths.append(os.path.join(os.path.dirname(self.caption_file), "Nhạc đăng bài.txt"))
            if self.resource_dir:
                music_paths.append(os.path.join(self.resource_dir, "Nhạc đăng bài.txt"))
            music_paths.append("Nhạc đăng bài.txt")

            for p in music_paths:
                if os.path.exists(p):
                    with open(p, "r", encoding="utf-8") as f:
                        lines = [l.strip() for l in f if l.strip()]
                    if lines:
                        music_keyword = random.choice(lines)
                    break
        except Exception as e:
            print(f"[Uploader] Lỗi đọc file nhạc: {e}")

        if not music_keyword:
            print("[Uploader] Không có từ khóa nhạc → Bỏ qua.")
            return None

        print(f"[Uploader] Từ khóa nhạc: {music_keyword}")
        await self.random_delay(1000, 2000)

        # ── BƯỚC 1: Click nút "Âm thanh" ──
        print("[Uploader] Click nút 'Âm thanh'...")
        music_xpath = "//*[@data-default-left-menu='MusicPanel']"
        try:
            await self.scroll_to_element_xpath(music_xpath)
            await self.random_delay(800, 1200)
        except:
            pass

        clicked = False
        try:
            music_els = await self.page.xpath(music_xpath)
            if music_els:
                await self.page.evaluate(
                    '(el) => el.scrollIntoView({behavior: "instant", block: "center"})', music_els[0]
                )
                await asyncio.sleep(random.uniform(0.5, 0.8))

                box = await music_els[0].boundingBox()
                print(f"[Uploader] Âm thanh boundingBox: {box}")

                if box and box['width'] > 0 and box['height'] > 0:
                    clicked = await self.stealth_click(music_els[0], "Âm thanh")
        except Exception as e:
            print(f"[Uploader] Lỗi scroll/click Âm thanh: {e}")

        if not clicked:
            # Fallback: tìm text "Âm thanh"
            try:
                fallback_els = await self.page.xpath(
                    "//div[normalize-space(.)='Âm thanh'] | //span[normalize-space(.)='Âm thanh']"
                )
                for el in fallback_els:
                    await self.page.evaluate(
                        '(el) => el.scrollIntoView({behavior: "instant", block: "center"})', el
                    )
                    await asyncio.sleep(0.5)
                    box = await el.boundingBox()
                    if box and box['width'] > 10:
                        clicked = await self.stealth_click(el, "Âm thanh (fallback)")
                        if clicked:
                            break
            except:
                pass

        if not clicked:
            msg = "Không click được nút Âm thanh"
            print(f"[Uploader] ❌ {msg}")
            return ("FAIL", msg)

        # ── XÁC NHẬN BƯỚC 1: Chờ nút "+" xuất hiện (timeout 300s) ──
        plus_xpath = "//button[descendant::span[@data-icon='PlusBold'] or descendant::svg[@data-icon='plus-bold']]"
        print("[Uploader] Chờ nút '+' xuất hiện (xác nhận panel âm thanh đã mở)...")
        try:
            await self.wait_for_xpath_timeout(plus_xpath, timeout=300)
            print("[Uploader] ✅ Panel âm thanh đã mở (nút '+' xuất hiện)")
        except StepTimeoutError as e:
            msg = "Timeout 300s chờ nút + âm thanh"
            print(f"[Uploader] ⏰ {msg}")
            return ("FAIL", msg)

        # Tìm ô search
        search_xpath = '//input[@placeholder="Tìm kiếm âm thanh"]'
        search_input = None
        try:
            search_input_el = await self.wait_for_xpath_timeout(search_xpath, timeout=300)
            search_input = search_input_el
        except StepTimeoutError:
            print("[Uploader] Không tìm thấy ô tìm kiếm → Bỏ qua")
            return ("FAIL", "Không tìm thấy ô tìm kiếm âm thanh")

        # Click ô search → gõ keyword
        await self.random_delay(500, 800)
        await self.stealth_click(search_input, "search input")
        await self.random_delay(300, 500)

        print(f"[Uploader] Gõ: {music_keyword}")
        await self.stealth_type(music_keyword, delay_min=40, delay_max=100)
        await self.random_delay(300, 500)
        await self.page.keyboard.press('Enter')

        await asyncio.sleep(4)

        # ── BƯỚC 2: Chọn nhạc (random 1-5) ──
        print("[Uploader] Chọn nhạc (Random 1-5)...")
        try:
            # Tìm tất cả nút +
            plus_btns = await self.page.xpath(
                "//button[@role='button' and @aria-disabled='false' and (.//span[@data-icon='PlusBold'] or .//svg[@data-icon='plus-bold'])]"
            )

            if not plus_btns:
                msg = "Không tìm thấy nút thêm nhạc sau khi tìm kiếm"
                print(f"[Uploader] ❌ {msg}")
                return ("FAIL", msg)

            limit = min(len(plus_btns), 5)
            chosen = plus_btns[random.randint(0, limit - 1)]

            await self.page.evaluate('(el) => el.scrollIntoView({block: "center"})', chosen)
            await self.random_delay(300, 600)

            await self.stealth_click(chosen, "nút thêm nhạc")
            print("[Uploader] Đã click nút '+', chờ xác nhận âm thanh được chọn (30s lần 1)...")

            # ── XÁC NHẬN BƯỚC 2: Chờ AudioClip isSelected – 30s, nếu fail thì click + lại ──
            audio_selected_sel = '[class*="AudioClip__root"][class*="isSelected-true"]'

            async def check_audio_selected():
                try:
                    els = await self.page.querySelectorAll(audio_selected_sel)
                    return len(els) > 0
                except:
                    return False

            audio_ok = False
            try:
                await self.wait_for_condition(
                    check_audio_selected,
                    timeout=30,
                    error_msg="Timeout 30s xác nhận audio được chọn (lần 1)"
                )
                print("[Uploader] ✅ Âm thanh đã được chọn thành công!")
                audio_ok = True
            except StepTimeoutError:
                print("[Uploader] ⚠️ Chưa thấy AudioClip sau 30s → click '+' lần 2...")
                # Thử click lại nút + một lần nữa
                try:
                    plus_btns_retry = await self.page.xpath(
                        "//button[@role='button' and @aria-disabled='false' and (.//span[@data-icon='PlusBold'] or .//svg[@data-icon='plus-bold'])]"
                    )
                    if plus_btns_retry:
                        limit2 = min(len(plus_btns_retry), 5)
                        chosen2 = plus_btns_retry[random.randint(0, limit2 - 1)]
                        await self.page.evaluate('(el) => el.scrollIntoView({block: "center"})', chosen2)
                        await asyncio.sleep(0.5)
                        await self.stealth_click(chosen2, "nút thêm nhạc (lần 2)")
                        print("[Uploader] Chờ AudioClip 30s lần 2...")
                        try:
                            await self.wait_for_condition(
                                check_audio_selected,
                                timeout=30,
                                error_msg="Timeout 30s xác nhận audio được chọn (lần 2)"
                            )
                            print("[Uploader] ✅ Âm thanh đã được chọn (lần 2)!")
                            audio_ok = True
                        except StepTimeoutError:
                            pass
                    else:
                        print("[Uploader] Không tìm thấy nút + để retry.")
                except Exception as e_retry:
                    print(f"[Uploader] Lỗi retry click +: {e_retry}")

            if not audio_ok:
                msg = "Không xác nhận được AudioClip sau 2 lần thử (tổng 60s)"
                print(f"[Uploader] ❌ {msg} → chuyển video tiếp theo")
                return ("FAIL", msg)

            await self.random_delay(2000, 3000)

            # Click Lưu/Xong
            save_btns = await self.page.xpath(
                "//button[contains(., 'Lưu') or contains(., 'Xong') or contains(., 'Done')]"
            )
            for btn in save_btns:
                box = await btn.boundingBox()
                if box and box['height'] > 0:
                    await self.stealth_click(btn, "Lưu/Xong")
                    await self.random_delay(2000, 3000)
                    break

            print("[Uploader] ✅ Đã thêm nhạc!")
            return None

        except StepTimeoutError:
            raise
        except Exception as e:
            if "STOP_REQUESTED" in str(e):
                raise
            msg = f"Lỗi xử lý âm thanh: {e}"
            print(f"[Uploader] {msg}")
            return ("FAIL", msg)

    # ══════════════════════ PRODUCT LINK (THÊM GIỎ HÀNG) ══════════════════════

    async def handle_product_link(self):
        """
        Thêm sản phẩm vào video (giỏ hàng).
        Flow: Click '+ Thêm' → 'Tiếp' → Tìm sản phẩm → Chọn radio → 'Tiếp' → Sửa tên → 'Thêm' → Verify
        Returns: None nếu OK, ("FAIL", msg) nếu lỗi
        """
        print(f"[Uploader] Đang thêm sản phẩm: {self.product_name}")
        await self.random_delay(1000, 2000)

        try:
            # ── BƯỚC 1: Scroll tới khu vực "Thêm liên kết" và click nút '+ Thêm' ──
            print("[Uploader] Tìm nút '+ Thêm' (liên kết sản phẩm)... (Chờ tối đa 150s)")
            
            # Button XML struct: <button type="button">...<div><span data-icon="Plus">...</span>Thêm</div></button>
            add_link_xpath = "//button[@type='button' and contains(., 'Thêm') and .//*[@data-icon='Plus' or @data-testid='Plus']]"
            
            try:
                await self.scroll_to_element_xpath(add_link_xpath)
                await self.random_delay(500, 1000)
            except:
                pass

            try:
                add_btn = await self.wait_for_xpath_timeout(add_link_xpath, timeout=150)
                await self.stealth_click(add_btn, "nút + Thêm liên kết")
                print("[Uploader] ✅ Đã click '+ Thêm'")
            except StepTimeoutError:
                msg = "Không thấy nút + Thêm sau 150s"
                print(f"[Uploader] ❌ {msg}")
                return ("FAIL", msg)

            await self.random_delay(1500, 2500)

            # ── BƯỚC 2: Click nút "Tiếp" trong popup "Thêm liên kết" ──
            print("[Uploader] Chờ popup 'Thêm liên kết' → click 'Tiếp'...")
            tiep_xpath = "(//button[@aria-disabled='false' and .//div[normalize-space()='Tiếp']])[last()]"
            
            try:
                tiep_btn = await self.wait_for_visible_xpath(tiep_xpath, timeout=15)
                # Chuyển về click tọa độ (stealth) 100% tự nhiên không scroll (scrollIntoView gây lệch modal)
                box = await tiep_btn.boundingBox()
                if box:
                    x = box['x'] + box['width'] / 2 + random.randint(-5, 5)
                    y = box['y'] + box['height'] / 2 + random.randint(-3, 3)
                    await self.page.mouse.move(x, y, {'steps': random.randint(10, 25)})
                    await asyncio.sleep(random.uniform(0.05, 0.15))
                    await self.page.mouse.down()
                    await asyncio.sleep(random.uniform(0.05, 0.1))
                    await self.page.mouse.up()
                    print("[Uploader] ✅ Đã click 'Tiếp' (Chuột thật)")
                else:
                    print("[Uploader] ⚠️ Không chạm được đích, fallback click...")
                    await tiep_btn.click()
            except StepTimeoutError:
                return ("FAIL", "Không tìm thấy nút 'Tiếp' trong popup Thêm liên kết")

            await self.random_delay(2000, 3000)

            # ── BƯỚC 3: Tìm kiếm sản phẩm ──
            print(f"[Uploader] Tìm kiếm sản phẩm: {self.product_name}")
            search_sel = 'input[placeholder="Tìm kiếm sản phẩm"]'
            
            try:
                search_input = await self.wait_for_visible_selector(search_sel, timeout=30)
                await self.stealth_click(search_input, "ô tìm kiếm sản phẩm")
                await self.random_delay(300, 500)
                await self.stealth_type(self.product_name, delay_min=40, delay_max=100)
                await self.random_delay(300, 500)
                await self.page.keyboard.press('Enter')
                print("[Uploader] ✅ Đã gõ tên sản phẩm và Enter")
            except StepTimeoutError:
                return ("FAIL", "Không tìm thấy ô 'Tìm kiếm sản phẩm'")

            await asyncio.sleep(4)  # Chờ kết quả tìm kiếm

            # ── BƯỚC 4: Chọn sản phẩm đầu tiên (radio button) ──
            print("[Uploader] Chọn sản phẩm đầu tiên...")
            radio_sel = 'input[type="radio"].TUXRadioStandalone-input'
            
            try:
                radio_btn = await self.wait_for_visible_selector(radio_sel, timeout=15)
                await self.stealth_click(radio_btn, "radio chọn sản phẩm")
                print("[Uploader] ✅ Đã chọn sản phẩm đầu tiên")
            except StepTimeoutError:
                return ("FAIL", "Không tìm thấy sản phẩm nào sau khi tìm kiếm")

            await self.random_delay(1000, 1500)

            # ── BƯỚC 5: Click "Tiếp" lần 2 ──
            print("[Uploader] Click 'Tiếp' lần 2 (sau khi chọn sản phẩm)...")
            try:
                tiep_btn2 = await self.wait_for_visible_xpath(tiep_xpath, timeout=15)
                
                # Chuyển về click tọa độ (stealth) 100% tự nhiên không scroll (scrollIntoView gây lệch modal)
                box = await tiep_btn2.boundingBox()
                if box:
                    x = box['x'] + box['width'] / 2 + random.randint(-5, 5)
                    y = box['y'] + box['height'] / 2 + random.randint(-3, 3)
                    await self.page.mouse.move(x, y, {'steps': random.randint(10, 25)})
                    await asyncio.sleep(random.uniform(0.05, 0.15))
                    await self.page.mouse.down()
                    await asyncio.sleep(random.uniform(0.05, 0.1))
                    await self.page.mouse.up()
                    print("[Uploader] ✅ Đã click 'Tiếp' lần 2 (Chuột thật)")
                else:
                    print("[Uploader] ⚠️ Không chạm được đích, fallback tự click...")
                    await tiep_btn2.click()
            except StepTimeoutError:
                return ("FAIL", "Không tìm thấy nút 'Tiếp' sau khi chọn sản phẩm")

            await self.random_delay(1500, 2500)

            # ── BƯỚC 6: Sửa tên hiển thị sản phẩm ──
            print("[Uploader] Chờ chuyển sang trang Sửa tên (đợi nút 'Thêm' xuất hiện)...")
            them_xpath = "//button[.//div[contains(@class,'TUXButton-label') and normalize-space()='Thêm']]"
            
            try:
                # Chờ nút 'Thêm' xuất hiện để chắc chắn đã sang trang 2
                them_btn = await self.wait_for_visible_xpath(them_xpath, timeout=15)
                
                print("[Uploader] Đã sang trang sửa tên, tiến hành nhập tên mới...")
                display_name_sel = '.TUXTextInputCore--large .TUXTextInputCore-input'
                
                # Random chọn tên hiển thị
                display_names = [
                    "Bấm vào đây để mua",
                    "Mua ở đây",
                    "Mua tại đây",
                    "Mua ở đây có miễn phí ship",
                    "Mua ở đây free ship",
                    "Nhấn vào đây để mua"
                ]
                chosen_name = random.choice(display_names)
                
                name_input = await self.wait_for_visible_selector(display_name_sel, timeout=10)
                await self.stealth_click(name_input, "ô tên sản phẩm hiển thị")
                await self.random_delay(200, 400)
                
                # Xóa tên cũ (ID hoặc tên mặc định)
                await self.page.keyboard.down('Control')
                await self.page.keyboard.press('KeyA')
                await self.page.keyboard.up('Control')
                await self.random_delay(100, 200)
                await self.page.keyboard.press('Delete')
                await self.random_delay(200, 400)
                
                # Gõ tên mới
                await self.stealth_paste(chosen_name)
                await self.random_delay(500, 800)
                print(f"[Uploader] ✅ Đã sửa tên hiển thị thành: {chosen_name}")
                
                # ── BƯỚC 7: Click "Thêm" để hoàn tất ──
                print("[Uploader] Click nút 'Thêm' để chốt...")
                
                # Chuyển về click tọa độ (stealth) thuần túy
                box = await them_btn.boundingBox()
                if box:
                    x = box['x'] + box['width'] / 2 + random.randint(-5, 5)
                    y = box['y'] + box['height'] / 2 + random.randint(-3, 3)
                    await self.page.mouse.move(x, y, {'steps': random.randint(10, 25)})
                    await asyncio.sleep(random.uniform(0.05, 0.15))
                    await self.page.mouse.down()
                    await asyncio.sleep(random.uniform(0.05, 0.1))
                    await self.page.mouse.up()
                    print("[Uploader] ✅ Đã click 'Thêm' sản phẩm (Chuột thật)")
                else:
                    print("[Uploader] ⚠️ Không chạm được đích, fallback click...")
                    await them_btn.click()
            except StepTimeoutError:
                return ("FAIL", "Lỗi trang Sửa tên, không tìm thấy nút 'Thêm' hoặc ô nhập tên")

            await self.random_delay(2000, 3000)

            # ── BƯỚC 8: Verify giỏ hàng đã hiển thị ──
            print("[Uploader] Verify giỏ hàng đã thêm...")
            anchor_sel = 'div.anchor-tag'
            
            try:
                await self.wait_for_visible_selector(anchor_sel, timeout=10)
                print(f"[Uploader] ✅ GIỎ HÀNG ĐÃ THÊM THÀNH CÔNG! ({chosen_name})")
                return None
            except StepTimeoutError:
                print("[Uploader] ⚠️ Không verify được giỏ hàng, nhưng tiếp tục...")
                return None  # Không fail hard, tiếp tục đăng

        except Exception as e:
            if "STOP_REQUESTED" in str(e):
                raise
            msg = f"Lỗi thêm sản phẩm: {e}"
            print(f"[Uploader] ❌ {msg}")
            return ("FAIL", msg)

    # ══════════════════════ COPYRIGHT CHECK ══════════════════════

    async def check_copyright(self):
        """Kiểm tra bản quyền (User-defined strict XPaths). Timeout 300s."""
        print("[Uploader] Kiểm tra bản quyền...")
        await self.random_delay(500, 1000)

        try:
            await self.scroll_to_element_xpath(
                "//span[contains(., 'Kiểm tra bản quyền') or contains(., 'Copyright check')]"
            )
            await self.random_delay(1000, 2000)
        except:
            pass

        # Bật toggle chưa bật
        print("[Uploader] Bật toggle kiểm tra...")
        for _ in range(3):
            try:
                unchecked = await self.page.xpath(
                    "//div[contains(@class,'Switch__content') and @data-state='unchecked']"
                )
                if not unchecked:
                    break
                for toggle in unchecked:
                    if await toggle.boundingBox():
                        await self.stealth_click(toggle, "toggle")
                        await asyncio.sleep(0.5)
                await asyncio.sleep(1)
            except:
                break

        # Check kết quả
        print(f"[Uploader] Đang chờ kết quả kiểm tra bản quyền (timeout {COPYRIGHT_TIMEOUT}s)...")
        start = time.time()

        fail_xpath = "//div[@data-show='true' and contains(@class,'status-result') and contains(@class,'status-warn')]"
        pass_xpath_1 = "//div[@data-show='true' and contains(@class,'status-result') and contains(@class,'status-success')]"
        pass_xpath_2 = "//div[@data-show='true' and contains(@class,'status-result') and contains(@class,'status-ready')]"

        while time.time() - start < COPYRIGHT_TIMEOUT:
            self._check_stop()
            try:
                if await self.page.xpath(fail_xpath):
                    print("[Uploader] ❌ VI PHẠM BẢN QUYỀN! → Xóa file video ngay...")
                    try:
                        os.remove(self._current_video_path)
                        print(f"[Uploader] 🗑️ Đã xóa: {self._current_video_path}")
                    except Exception as del_err:
                        print(f"[Uploader] Không thể xóa file: {del_err}")
                    return False
                if await self.page.xpath(pass_xpath_1):
                    print("[Uploader] ✅ Bản quyền SẠCH!")
                    return True
                if await self.page.xpath(pass_xpath_2):
                    print("[Uploader] ⚠️ Cảnh báo nhẹ - vẫn đăng được.")
                    return True

                elapsed = int(time.time() - start)
                if elapsed % 10 == 0:
                    print(f"[Uploader] Đang kiểm tra... ({elapsed}s)")

                await asyncio.sleep(5)
            except Exception as e:
                if "STOP_REQUESTED" in str(e):
                    raise
                if "Session closed" in str(e):
                    return False
                await asyncio.sleep(2)

        print(f"[Uploader] ⏰ Timeout {COPYRIGHT_TIMEOUT}s kiểm tra bản quyền")
        return False

    # ══════════════════════ POST VIDEO ══════════════════════

    async def post_video(self, video_path=None):
        """
        Nhấn nút Đăng bằng tọa độ. Timeout 150s cho mỗi bước chờ.
        Returns: (True, "OK") hoặc (False, "error msg")
        """
        self._check_stop()
        print("[Uploader] Nhấn nút Đăng...")
        await self.random_delay(500, 1000)

        try:
            # Chờ nút Đăng – timeout 150s
            post_btn_xpath = '//button[contains(., "Đăng") or contains(., "Post")]'
            try:
                post_btn = await self.wait_for_xpath_timeout(post_btn_xpath, timeout=150)
            except StepTimeoutError as e:
                msg = "Timeout 150s chờ nút Đăng"
                print(f"[Uploader] ⏰ {msg}")
                return (False, msg)

            # Đợi nút enabled – tối đa 150s
            print("[Uploader] Chờ nút Đăng enabled...")
            enabled_start = time.time()
            while time.time() - enabled_start < 150:
                self._check_stop()
                try:
                    is_disabled = await self.page.evaluate('(el) => el.disabled', post_btn)
                    if not is_disabled:
                        break
                except:
                    break
                await asyncio.sleep(1)
            else:
                msg = "Timeout 150s chờ nút Đăng được kích hoạt"
                print(f"[Uploader] ⏰ {msg}")
                return (False, msg)

            await self.random_delay(300, 600)
            await self.stealth_click(post_btn, "nút Đăng")
            print("[Uploader] Đã click Đăng!")
            
            # Record history ngay sau khi bấm nút
            if self.on_post_click and video_path:
                try:
                    import os
                    self.on_post_click(os.path.basename(video_path))
                except Exception as e:
                    print(f"[Uploader] Callback on_post_click error: {e}")

            # Handle popup "Đăng ngay"
            try:
                post_now = await self.page.waitForXPath(
                    '//button[contains(., "Đăng ngay") or contains(., "Post anyway") or contains(., "Post now")]',
                    timeout=5000
                )
                if post_now:
                    print("[Uploader] ⚠️ Popup cảnh báo → Click 'Đăng ngay'")
                    await self.stealth_click(post_now, "Đăng ngay")
                    await self.random_delay(1000, 2000)
            except:
                pass

            # Chờ xác nhận đăng thành công – timeout 150s
            print("[Uploader] Chờ thông báo thành công (timeout 150s)...")
            success_1 = "//div[normalize-space(.)='Đã đăng video']"
            success_2 = "//span[normalize-space(.)='Đang xử lý…']"

            async def wait_success(timeout_sec):
                start_t = time.time()
                while time.time() - start_t < timeout_sec:
                    self._check_stop()
                    try:
                        if await self.page.xpath(success_1) or await self.page.xpath(success_2):
                            return True
                    except:
                        pass
                    await asyncio.sleep(2)
                return False

            if await wait_success(150):
                print("[Uploader] ✅ VIDEO ĐÃ ĐĂNG THÀNH CÔNG!")
                await asyncio.sleep(60)
                return (True, "OK")

            msg = "Timeout 150s chờ xác nhận đăng thành công"
            print(f"[Uploader] ⏰ {msg}")
            
            # Nếu quá timeout, thử check lại xem nút Đăng còn không (có thể click chưa nhận)
            print("[Uploader] Kiểm tra lại xem nút Đăng còn hiển thị không...")
            try:
                post_btn_retry = await self.page.xpath(post_btn_xpath)
                if post_btn_retry and len(post_btn_retry) > 0:
                    is_disabled = await self.page.evaluate('(el) => el.disabled', post_btn_retry[0])
                    if not is_disabled:
                        print("[Uploader] ⚠️ Nút Đăng vẫn còn hiển thị, thử click lại lần 2...")
                        await self.stealth_click(post_btn_retry[0], "nút Đăng (Retry)")
                        print("[Uploader] Chờ thông báo thành công sau khi retry (timeout 150s)...")
                        if await wait_success(150):
                            print("[Uploader] ✅ VIDEO ĐÃ ĐĂNG THÀNH CÔNG (sau retry)!")
                            await asyncio.sleep(60)
                            return (True, "OK")
                        else:
                            print(f"[Uploader] ⏰ Vẫn timeout 150s sau khi retry.")
            except Exception as retry_err:
                print(f"[Uploader] Lỗi khi retry click Đăng: {retry_err}")

            return (False, msg)

        except Exception as e:
            if "STOP_REQUESTED" in str(e):
                raise
            msg = f"Lỗi đăng video: {e}"
            print(f"[Uploader] {msg}")
            return (False, msg)

    # ══════════════════════ DISCONNECT ══════════════════════

    async def disconnect(self):
        if self.browser:
            await self.browser.disconnect()
            print("[Uploader] Disconnected.")


if __name__ == "__main__":
    pass
