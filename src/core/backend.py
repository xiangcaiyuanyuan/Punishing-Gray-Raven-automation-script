"""
输入/输出后端抽象。

前台模式（ForegroundBackend）：pyautogui 全屏截图 + 全局真实输入，
    坐标空间 = 屏幕绝对像素。
后台模式（BackgroundBackend）：PrintWindow 截取游戏客户区 + PostMessage
    消息输入，坐标空间 = 游戏客户区相对像素（鼠标不移动、不抢焦点）。

约定：find_image() 返回的 Box 坐标始终属于当前后端的截屏空间，且只会被
同一个后端消费，executor 不做坐标换算。
"""
import contextlib
import ctypes
from ctypes import wintypes
import threading
import time

import numpy as np
import pyautogui
import pygetwindow as gw
from PIL import Image

from utils.logger import get_logger

logger = get_logger()

GAME_WINDOW_TITLE = '战双帕弥什'
MOVE_OFFSET = 20          # 前台模式点击后的鼠标偏移，避免遮挡识别区域

PW_RENDERFULLCONTENT = 0x00000002

_user32 = ctypes.windll.user32


def _win_client_origin(hwnd):
    pt = wintypes.POINT(0, 0)
    if _user32.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(pt)):
        return pt.x, pt.y
    return 0, 0


def _win_client_size(hwnd):
    rect = wintypes.RECT()
    if _user32.GetClientRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
        return rect.right, rect.bottom
    return None


# ══════════════════════════════════════════════════
# 前台后端：与改造前的 pyautogui 行为保持一致
# ══════════════════════════════════════════════════

class ForegroundBackend:
    """pyautogui 全屏截图 + 全局输入（原有行为）"""

    is_background = False

    def capture(self):
        return pyautogui.screenshot()

    def click(self, x, y, clicks=1, interval=1):
        pyautogui.click(x, y, clicks=clicks, interval=interval)
        pyautogui.moveRel(MOVE_OFFSET, MOVE_OFFSET)

    def press(self, key, presses=1, interval=0):
        pyautogui.press(key, presses=presses, interval=interval)

    def hotkey(self, *keys):
        old_pause = pyautogui.PAUSE
        pyautogui.PAUSE = 0
        try:
            pyautogui.hotkey(*keys)
        finally:
            pyautogui.PAUSE = old_pause

    def paste(self):
        """粘贴剪贴板内容（前台模式 = ctrl+v）"""
        self.hotkey('ctrl', 'v')

    def key_down(self, key):
        pyautogui.keyDown(key)

    def key_up(self, key):
        pyautogui.keyUp(key)

    def hold(self, key, seconds):
        if seconds <= 0:
            return
        old_pause = pyautogui.PAUSE
        pyautogui.PAUSE = 0
        try:
            pyautogui.keyDown(key)
            time.sleep(seconds)
            pyautogui.keyUp(key)
        finally:
            pyautogui.PAUSE = old_pause

    @contextlib.contextmanager
    def no_pause(self):
        old_pause = pyautogui.PAUSE
        pyautogui.PAUSE = 0
        try:
            yield
        finally:
            pyautogui.PAUSE = old_pause

    def scroll(self, amount, x=None, y=None):
        if x is not None and y is not None:
            old_pause = pyautogui.PAUSE
            pyautogui.PAUSE = 0
            try:
                pyautogui.moveTo(x, y, duration=0)
            finally:
                pyautogui.PAUSE = old_pause

        step = 50
        remaining = amount

        old_pause = pyautogui.PAUSE
        pyautogui.PAUSE = 0.05
        try:
            while abs(remaining) >= step:
                pyautogui.scroll(step if remaining > 0 else -step)
                remaining -= step if remaining > 0 else -step
            if remaining != 0:
                pyautogui.scroll(remaining)
        finally:
            pyautogui.PAUSE = old_pause

    def ensure_ready(self):
        """还原并激活游戏窗口（原有启动逻辑）"""
        try:
            win = gw.getWindowsWithTitle(GAME_WINDOW_TITLE)
            if win:
                # 若窗口被最小化则先还原，否则点击/截图都落在桌面上
                if win[0].isMinimized:
                    try:
                        win[0].restore()
                        time.sleep(0.5)
                    except Exception:
                        pass
                win[0].activate()
                time.sleep(0.5)
            else:
                pyautogui.click(pyautogui.size()[0] // 2, pyautogui.size()[1] // 2)
        except Exception:
            pyautogui.click(pyautogui.size()[0] // 2, pyautogui.size()[1] // 2)

        time.sleep(1)
        return True

    def activate(self):
        try:
            win = gw.getWindowsWithTitle(GAME_WINDOW_TITLE)
            if win:
                win[0].activate()
        except Exception:
            pass

    def close(self):
        pass

    # ── 坐标接口 ──

    def _game_hwnd(self):
        try:
            wins = gw.getWindowsWithTitle(GAME_WINDOW_TITLE)
            return wins[0]._hWnd if wins else None
        except Exception:
            return None

    def get_client_size(self):
        hwnd = self._game_hwnd()
        return _win_client_size(hwnd) if hwnd else None

    def to_client(self, x, y):
        hwnd = self._game_hwnd()
        if not hwnd:
            return int(x), int(y)
        ox, oy = _win_client_origin(hwnd)
        return int(x) - ox, int(y) - oy

    def to_screen(self, x, y):
        hwnd = self._game_hwnd()
        if not hwnd:
            return int(x), int(y)
        ox, oy = _win_client_origin(hwnd)
        return int(x) + ox, int(y) + oy

    def click_client(self, x, y, clicks=1, interval=1):
        sx, sy = self.to_screen(x, y)
        self.click(sx, sy, clicks=clicks, interval=interval)


# ══════════════════════════════════════════════════
# 后台后端：PrintWindow 捕获 + PostMessage 输入
# ══════════════════════════════════════════════════

class BackgroundBackend:
    """游戏窗口可被遮挡/失焦，鼠标键盘不被占用"""

    is_background = True

    _NAMED_KEYS = {
        'esc': 0x1B, 'escape': 0x1B, 'enter': 0x0D, 'return': 0x0D,
        'tab': 0x09, 'space': 0x20, 'backspace': 0x08,
        'shift': 0x10, 'ctrl': 0x11, 'control': 0x11, 'alt': 0x12,
        'up': 0x26, 'down': 0x28, 'left': 0x25, 'right': 0x27,
        'delete': 0x2E, 'home': 0x24, 'end': 0x23,
        'pageup': 0x21, 'pagedown': 0x22,
    }

    def __init__(self, title_key=GAME_WINDOW_TITLE):
        try:
            import win32api
            import win32clipboard
            import win32con
            import win32gui
            import win32ui
        except ImportError as e:
            raise ImportError('后台模式需要 pywin32，请执行: py -m pip install pywin32') from e

        self._win32api = win32api
        self._win32clipboard = win32clipboard
        self._win32con = win32con
        self._win32gui = win32gui
        self._win32ui = win32ui
        self.title_key = title_key
        self._hwnd = None
        self._cap_lock = threading.Lock()
        self._repeat_interval = 0.05
        self._last_size = None
        self._no_pause = 0
        self._last_point = None   # 最近一次点击的客户区坐标（无图片的滚动以此为起点）

    # ── 窗口 ──

    def _resolve_hwnd(self):
        if self._hwnd and self._win32gui.IsWindow(self._hwnd):
            return self._hwnd
        wins = gw.getWindowsWithTitle(self.title_key)
        if wins:
            normal = [w for w in wins if not w.isMinimized]
            candidates = normal if normal else wins
            w = max(candidates, key=lambda x: x.width * x.height)
            self._hwnd = w._hWnd
        return self._hwnd

    def _client_size(self):
        _, _, cw, ch = self._win32gui.GetClientRect(self._hwnd)
        return cw, ch

    def ensure_ready(self):
        """后台模式不抢焦点：只校验窗口存在且未最小化"""
        hwnd = self._resolve_hwnd()
        if not hwnd:
            logger.error('[后台] 未找到游戏窗口')
            return False
        if self._win32gui.IsIconic(hwnd):
            logger.warning('[后台] 游戏窗口已最小化，后台模式无法运行')
            return False

        cw, ch = self._client_size()
        fg = self._win32gui.GetForegroundWindow()
        logger.info(f"[后台] 就绪: hwnd={hwnd} 客户区={cw}x{ch} "
                    f"当前前台={fg}{'（游戏在前台）' if fg == hwnd else ''}")
        self._fake_focus(hwnd)
        return True

    def _fake_focus(self, hwnd):
        """让游戏认为窗口处于激活状态（不会抢真实焦点）。

        Unity 在非激活时会丢弃 PostMessage 合成的输入，发送激活消息后
        才会处理；该状态会一直保持（游戏并未真正失去/获得前台）。
        """
        try:
            self._win32gui.PostMessage(hwnd, self._win32con.WM_ACTIVATE, 1, 0)  # WA_ACTIVE
            self._win32gui.PostMessage(hwnd, self._win32con.WM_SETFOCUS, 0, 0)
            time.sleep(0.2)
            logger.debug('[后台] 已发送伪焦点消息（WM_ACTIVATE/WM_SETFOCUS）')
        except Exception as e:
            logger.warning(f'[后台] 发送伪焦点消息失败: {e}')

    def activate(self):
        # 后台模式不激活窗口，避免抢焦点
        logger.debug('[后台] 跳过窗口激活')

    def close(self):
        self._hwnd = None

    # ── 坐标接口 ──

    def get_client_size(self):
        hwnd = self._resolve_hwnd()
        return self._client_size() if hwnd else None

    def to_client(self, x, y):
        return int(x), int(y)

    def to_screen(self, x, y):
        hwnd = self._resolve_hwnd()
        if not hwnd:
            return int(x), int(y)
        return self._win32gui.ClientToScreen(hwnd, (int(x), int(y)))

    def click_client(self, x, y, clicks=1, interval=1):
        self.click(x, y, clicks=clicks, interval=interval)

    # ── 截图 ──

    def capture(self):
        hwnd = self._resolve_hwnd()
        if not hwnd:
            logger.error('[后台] 未找到游戏窗口，截图失败')
            return None

        win32gui, win32ui = self._win32gui, self._win32ui
        with self._cap_lock:
            hwnd_dc = None
            mfc_dc = save_dc = bmp = None
            try:
                wx, wy, wr, wb = win32gui.GetWindowRect(hwnd)
                w, h = wr - wx, wb - wy
                if w <= 0 or h <= 0:
                    return None

                hwnd_dc = win32gui.GetWindowDC(hwnd)
                mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
                save_dc = mfc_dc.CreateCompatibleDC()
                bmp = win32ui.CreateBitmap()
                bmp.CreateCompatibleBitmap(mfc_dc, w, h)
                save_dc.SelectObject(bmp)

                ok = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(),
                                                      PW_RENDERFULLCONTENT)
                if not ok:
                    logger.warning('[后台] PrintWindow 返回 0（可能截到黑屏）')

                info = bmp.GetInfo()
                bits = bmp.GetBitmapBits(True)
                img = Image.frombuffer('RGB', (info['bmWidth'], info['bmHeight']),
                                       bits, 'raw', 'BGRX', 0, 1)
            except Exception as e:
                logger.error(f'[后台] 截图失败: {e}')
                return None
            finally:
                if bmp is not None:
                    win32gui.DeleteObject(bmp.GetHandle())
                if save_dc is not None:
                    save_dc.DeleteDC()
                if mfc_dc is not None:
                    mfc_dc.DeleteDC()
                if hwnd_dc is not None:
                    win32gui.ReleaseDC(hwnd, hwnd_dc)

        # 裁剪客户区（游戏渲染区域）
        try:
            cx0, cy0 = win32gui.ClientToScreen(hwnd, (0, 0))
            cw, ch = self._client_size()
            ox, oy = cx0 - wx, cy0 - wy
            if cw > 0 and ch > 0:
                img = img.crop((ox, oy, ox + cw, oy + ch))
        except Exception as e:
            logger.warning(f'[后台] 客户区裁剪失败: {e}')
            cw, ch = img.size

        if (cw, ch) != self._last_size:
            self._last_size = (cw, ch)
            logger.debug(f"[后台] 截图尺寸 client={cw}x{ch} "
                         f"capture={img.size[0]}x{img.size[1]} hwnd={hwnd}")
            if (img.size[0], img.size[1]) != (cw, ch):
                logger.warning('[后台] 截图尺寸与客户区不一致，请使用窗口化/无边框模式')

        return img

    # ── 输入 ──

    def _cursor_to_client(self, hwnd, x, y):
        """把真实鼠标移到游戏客户区坐标（Unity 用真实鼠标位置判定点击目标）"""
        sx, sy = self._win32gui.ClientToScreen(hwnd, (int(x), int(y)))
        self._win32api.SetCursorPos((sx, sy))

    def click(self, x, y, clicks=1, interval=1):
        hwnd = self._resolve_hwnd()
        if not hwnd:
            return
        cw, ch = self._client_size()
        x = max(0, min(int(x), cw - 1))
        y = max(0, min(int(y), ch - 1))
        self._last_point = (x, y)
        lparam = (y << 16) | x
        c = self._win32con

        # Unity 忽略消息里的坐标，只认真实鼠标的悬停位置；
        # 因此点击前把鼠标临时移到目标上，点击后立即还原
        old_pos = self._win32api.GetCursorPos()
        try:
            self._cursor_to_client(hwnd, x, y)
            time.sleep(0.2)                 # 等游戏更新悬停目标
            self._cursor_to_client(hwnd, x, y)  # 防止等待期间用户移动了鼠标
            time.sleep(0.05)

            for i in range(max(1, clicks)):
                if i:
                    time.sleep(interval)
                self._win32gui.PostMessage(hwnd, c.WM_MOUSEMOVE, 0, lparam)
                time.sleep(0.02)
                self._win32gui.PostMessage(hwnd, c.WM_LBUTTONDOWN, c.MK_LBUTTON, lparam)
                time.sleep(0.02)
                self._win32gui.PostMessage(hwnd, c.WM_LBUTTONUP, 0, lparam)
            time.sleep(0.15)                # 等游戏处理完点击（保持悬停）
        finally:
            try:
                self._win32api.SetCursorPos(old_pos)
            except Exception:
                pass

        # 前台点击 = pyautogui.click() + moveRel()，各触发一次 PAUSE；
        # 后台需要同样的两次等待，否则下一步会在 UI 动画完成前执行
        self._pause()
        self._pause()

    def _vk(self, key):
        k = str(key).strip().lower()
        if k in self._NAMED_KEYS:
            return self._NAMED_KEYS[k]
        if len(k) >= 2 and k[0] == 'f' and k[1:].isdigit() and 1 <= int(k[1:]) <= 12:
            return 0x70 + int(k[1:]) - 1
        if not k:
            raise ValueError('空按键')
        vk = self._win32api.VkKeyScan(k[0])
        if vk == -1:
            raise ValueError(f'不支持的按键: {key!r}')
        return vk & 0xFF

    def _key_lparam(self, vk, is_up):
        scan = self._win32api.MapVirtualKey(vk, 0)
        lparam = 1 | (scan << 16)
        if is_up:
            lparam |= (1 << 30) | (1 << 31)
        return lparam

    def _post_key(self, hwnd, vk, down):
        c = self._win32con
        msg = c.WM_KEYDOWN if down else c.WM_KEYUP
        self._win32gui.PostMessage(hwnd, msg, vk, self._key_lparam(vk, not down))

    def press(self, key, presses=1, interval=0):
        hwnd = self._resolve_hwnd()
        if not hwnd:
            return
        vk = self._vk(key)
        text = str(key)
        # 可打印单字符：额外投递 WM_CHAR，供游戏内文本框接收
        is_text = len(text) == 1 and text.isprintable() and ord(text) >= 0x20
        for _ in range(max(1, presses)):
            self._post_key(hwnd, vk, down=True)
            time.sleep(0.03)
            self._post_key(hwnd, vk, down=False)
            if is_text:
                self._win32gui.PostMessage(hwnd, self._win32con.WM_CHAR, ord(text), 1)
                time.sleep(0.02)
            # 与 pyautogui.press 一致：每次按键后（含最后一次）都等待 interval
            time.sleep(interval)
        self._pause()

    def hotkey(self, *keys):
        hwnd = self._resolve_hwnd()
        if not hwnd:
            return
        vks = [self._vk(k) for k in keys]
        for vk in vks:
            self._post_key(hwnd, vk, down=True)
            time.sleep(0.02)
        for vk in reversed(vks):
            self._post_key(hwnd, vk, down=False)
            time.sleep(0.02)
        self._pause()

    def type_text(self, text):
        """逐字符投递 WM_CHAR（Unity 文本框只接收字符消息，组合键无效）"""
        hwnd = self._resolve_hwnd()
        if not hwnd or not text:
            return
        c = self._win32con
        for ch in text:
            code = ord(ch)
            if code == 0x0D or code == 0x0A:
                continue
            self._win32gui.PostMessage(hwnd, c.WM_CHAR, code, 1)
            time.sleep(0.01)

    def paste(self):
        """读取剪贴板并逐字符输入（替代 ctrl+v，规避组合键不生效）"""
        try:
            self._win32clipboard.OpenClipboard()
            try:
                text = self._win32clipboard.GetClipboardData(self._win32clipboard.CF_UNICODETEXT)
            finally:
                self._win32clipboard.CloseClipboard()
        except Exception as e:
            logger.warning(f'[后台] 读取剪贴板失败: {e}')
            return

        text = (text or '').replace('\r', '').replace('\n', '')
        logger.debug(f'[后台] 粘贴剪贴板内容：{len(text)} 个字符')
        self.type_text(text)
        self._pause()   # 对齐前台 hotkey('ctrl', 'v') 的 PAUSE

    def key_down(self, key):
        hwnd = self._resolve_hwnd()
        if hwnd:
            self._post_key(hwnd, self._vk(key), down=True)

    def key_up(self, key):
        hwnd = self._resolve_hwnd()
        if hwnd:
            self._post_key(hwnd, self._vk(key), down=False)

    def hold(self, key, seconds):
        if seconds <= 0:
            return
        hwnd = self._resolve_hwnd()
        if not hwnd:
            return
        vk = self._vk(key)
        self._post_key(hwnd, vk, down=True)
        try:
            end = time.time() + seconds
            while time.time() < end:
                time.sleep(min(self._repeat_interval, max(0.01, end - time.time())))
                if time.time() < end:
                    self._post_key(hwnd, vk, down=True)   # 模拟按住时的自动重复
        finally:
            self._post_key(hwnd, vk, down=False)

    # 滚动换算：任务里的滚轮单位 → 拖拽像素；大数值滚动做“到尽头停止”检测
    _SCROLL_PX_PER_UNIT = 1.0
    _SCROLL_MIN_PX = 60
    _SCROLL_MAX_PX = 700
    _SCROLL_FEEDBACK_THRESHOLD = 2000

    @staticmethod
    def _thumb(img):
        if img is None:
            return None
        return np.asarray(img.convert('L').resize((160, 100)), dtype=np.int16)

    def _drag_once(self, hwnd, x, y, dy, cw, ch):
        """在 (x, y) 按下并沿垂直方向拖动 dy 像素（Unity 滚轮走 RawInput，消息注入无效）"""
        margin = 40
        x = max(margin, min(int(x), cw - margin))
        y = max(margin, min(int(y), ch - margin))
        end_y = max(margin, min(y + int(dy), ch - margin))
        if abs(end_y - y) < 5:
            return False

        self._cursor_to_client(hwnd, x, y)
        time.sleep(0.15)
        self._cursor_to_client(hwnd, x, y)   # 防止等待期间用户移动鼠标
        time.sleep(0.05)

        lparam = (y << 16) | x
        c = self._win32con
        self._win32gui.PostMessage(hwnd, c.WM_MOUSEMOVE, 0, lparam)
        time.sleep(0.03)
        self._win32gui.PostMessage(hwnd, c.WM_LBUTTONDOWN, c.MK_LBUTTON, lparam)

        steps = max(5, abs(end_y - y) // 60)
        for i in range(1, steps + 1):
            ny = y + (end_y - y) * i // steps
            self._cursor_to_client(hwnd, x, ny)
            time.sleep(0.03)
        time.sleep(0.08)
        self._win32gui.PostMessage(hwnd, c.WM_LBUTTONUP, 0, (end_y << 16) | x)
        time.sleep(0.15)
        return True

    def scroll(self, amount, x=None, y=None):
        hwnd = self._resolve_hwnd()
        if not hwnd or not amount:
            return
        cw, ch = self._client_size()
        if x is None or y is None:
            # 与前台一致：无图片时在最近一次点击的位置滚动（没有则用窗口中心）
            x, y = self._last_point if self._last_point else (cw // 2, ch // 2)
        x = max(0, min(int(x), cw - 1))
        y = max(0, min(int(y), ch - 1))

        amount = float(amount)
        total = max(self._SCROLL_MIN_PX, int(round(abs(amount) * self._SCROLL_PX_PER_UNIT)))
        # 负数 = 向下滚动 → 光标向上拖；正数相反
        sign = -1 if amount < 0 else 1

        old_pos = self._win32api.GetCursorPos()
        try:
            prev = None
            if abs(amount) >= self._SCROLL_FEEDBACK_THRESHOLD:
                prev = self._thumb(self.capture())

            done = 0
            while done < total:
                step = min(self._SCROLL_MAX_PX, total - done)
                if not self._drag_once(hwnd, x, y, sign * step, cw, ch):
                    break
                done += step

                if prev is not None:
                    cur = self._thumb(self.capture())
                    if cur is not None and prev is not None:
                        if float(np.abs(prev - cur).mean()) < 0.5:
                            logger.debug('[后台] 滚动已到尽头，提前停止')
                            break
                        prev = cur
        except Exception as e:
            logger.warning(f'[后台] 拖拽滚动失败: {e}')
        finally:
            try:
                self._win32api.SetCursorPos(old_pos)
            except Exception:
                pass

    def _pause(self):
        """模拟 pyautogui.PAUSE：每个动作后留出游戏响应时间"""
        if self._no_pause:
            return
        delay = pyautogui.PAUSE
        if delay:
            time.sleep(delay)

    @contextlib.contextmanager
    def no_pause(self):
        self._no_pause += 1
        try:
            yield
        finally:
            self._no_pause -= 1


# ══════════════════════════════════════════════════
# 全局当前后端
# ══════════════════════════════════════════════════

_backend = None


def get_backend():
    global _backend
    if _backend is None:
        _backend = ForegroundBackend()
    return _backend


def set_backend(backend):
    global _backend
    _backend = backend
