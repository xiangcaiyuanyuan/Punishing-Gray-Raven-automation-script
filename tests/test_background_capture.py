# -*- coding: utf-8 -*-
"""
后台窗口捕获测试：验证游戏窗口被遮挡 / 失焦时能否截到实时画面。

用法:
    python tests/test_background_capture.py              # 默认窗口标题「战双帕弥什」
    python tests/test_background_capture.py 窗口标题关键字

依赖:
    py -m pip install pywin32 windows-capture pillow numpy

测试内容:
    1. PrintWindow(PW_RENDERFULLCONTENT) 间隔 1 秒截两帧
    2. Windows Graphics Capture (WGC) 间隔 1 秒截两帧

    每种方式都会输出：是否截图成功、尺寸、黑屏比例、两帧差异（判断画面是否实时更新），
    并把截图保存到 tests/ 目录（bg_printwindow_*.png / bg_wgc_*.png），便于人工检查内容。

测试建议:
    - 先启动游戏，并用其它窗口把游戏窗口遮住（或让它失焦）
    - 让游戏停留在有动画的界面（如主界面），静态界面下两帧相同属正常现象
"""
import ctypes
import os
import sys
import threading
import time

import numpy as np
from PIL import Image

try:
    import win32gui
    import win32ui
except ImportError:
    sys.exit("缺少 pywin32，请先安装：py -m pip install pywin32")

# 统一使用物理像素坐标（否则系统缩放 125%/150% 时窗口尺寸会被虚拟化）
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # Win8.1+ 每显示器 DPI 感知
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
PW_RENDERFULLCONTENT = 0x00000002


# ── 窗口工具 ──

def find_window(title_key):
    """返回标题包含关键字的第一个可见窗口句柄"""
    matches = []

    def _enum(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and title_key in win32gui.GetWindowText(hwnd):
            matches.append(hwnd)

    win32gui.EnumWindows(_enum, None)
    return matches[0] if matches else None


def print_state(hwnd):
    title = win32gui.GetWindowText(hwnd)
    minimized = bool(win32gui.IsIconic(hwnd))
    foreground = win32gui.GetForegroundWindow() == hwnd
    print(f"窗口: {title!r}  hwnd={hwnd}")
    print(f"状态: {'已最小化' if minimized else '未最小化'} | "
          f"{'在前台' if foreground else '不在前台（被遮挡/失焦）'}")
    return minimized, foreground


# ── 图像分析 ──

def analyze(img):
    """返回 (RGB 数组, 均值, 标准差, 黑屏比例)"""
    arr = np.asarray(img.convert("RGB"))
    black_ratio = float((arr.max(axis=2) < 10).mean())
    return arr, float(arr.mean()), float(arr.std()), black_ratio


def diff_score(a, b):
    """两帧平均像素差；尺寸不同返回 None"""
    if a.shape != b.shape:
        return None
    return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())


def verdict(arr, std, black, diff, label):
    usable = std > 1.0 and black < 0.98
    print(f"  结论：{'✅ 能截到非黑屏画面' if usable else '❌ 画面全黑 / 无内容'}")
    if usable and diff is not None:
        if diff > 0.5:
            print(f"  实时性：✅ 画面在实时更新（两帧差异 {diff:.2f}）")
        else:
            print(f"  ⚠️ 两帧几乎相同（差异 {diff:.2f}），可能是静态界面，或游戏失焦后暂停渲染")
    return usable


# ── 方式 1：PrintWindow ──

def capture_printwindow(hwnd):
    """用 PrintWindow 截取整个窗口，裁剪出客户区，返回 (PIL.Image | None, 返回值)"""
    wx, wy, wr, wb = win32gui.GetWindowRect(hwnd)
    w, h = wr - wx, wb - wy
    if w <= 0 or h <= 0:
        return None, 0

    hwnd_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
    save_dc = mfc_dc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(mfc_dc, w, h)
        save_dc.SelectObject(bmp)
        ok = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), PW_RENDERFULLCONTENT)
        info = bmp.GetInfo()
        bits = bmp.GetBitmapBits(True)
        img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]),
                               bits, "raw", "BGRX", 0, 1)
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)

    # 裁剪出客户区（游戏实际渲染区域）
    try:
        wx, wy, _, _ = win32gui.GetWindowRect(hwnd)
        cx, cy = win32gui.ClientToScreen(hwnd, (0, 0))
        cw, ch = win32gui.GetClientRect(hwnd)[2:]
        if cw > 0 and ch > 0:
            ox, oy = cx - wx, cy - wy
            img = img.crop((ox, oy, ox + cw, oy + ch))
    except Exception:
        pass
    return img, ok


def test_printwindow(hwnd):
    print("\n[1/2] PrintWindow（PW_RENDERFULLCONTENT）")
    frames, stds, blacks = [], [], []

    for idx in (1, 2):
        img, ok = capture_printwindow(hwnd)
        if img is None:
            print(f"  第 {idx} 帧：窗口尺寸无效（可能已最小化），无法截图")
            return False
        path = os.path.join(OUT_DIR, f"bg_printwindow_{idx}.png")
        img.save(path)
        arr, mean, std, black = analyze(img)
        frames.append(arr)
        stds.append(std)
        blacks.append(black)
        print(f"  第 {idx} 帧：返回值={ok} 尺寸={img.size} 均值={mean:.1f} "
              f"标准差={std:.1f} 黑屏={black:.1%} -> {path}")
        if idx == 1:
            time.sleep(1)

    diff = diff_score(frames[0], frames[1])
    return verdict(frames[0], stds[0], blacks[0], diff, "PrintWindow")


# ── 方式 2：Windows Graphics Capture ──

def _save_frame(frame, path):
    """兼容不同版本的 windows-capture：优先 save_as_image，失败则用 frame_buffer"""
    try:
        frame.save_as_image(path)
        return
    except Exception:
        pass
    buf = np.array(frame.frame_buffer)
    if buf.ndim == 3 and buf.shape[2] == 4:          # BGRA -> RGB
        buf = buf[:, :, :3][:, :, ::-1]
    Image.fromarray(buf).save(path)


def test_wgc(hwnd, window_title):
    print("\n[2/2] Windows Graphics Capture（WGC）")
    try:
        from windows_capture import WindowsCapture
    except ImportError:
        print("  未安装 windows-capture，跳过：py -m pip install windows-capture")
        return False

    result = {"paths": [], "error": None, "done": threading.Event()}
    paths = [os.path.join(OUT_DIR, "bg_wgc_1.png"), os.path.join(OUT_DIR, "bg_wgc_2.png")]
    t0 = [0.0]

    # 新版优先按 hwnd 捕获，旧版回退到窗口标题
    try:
        capture = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=hwnd)
    except TypeError:
        capture = WindowsCapture(cursor_capture=False, draw_border=False, window_name=window_title)

    @capture.event
    def on_frame_arrived(frame, capture_control):
        if not result["paths"]:
            t0[0] = time.time()
            _save_frame(frame, paths[0])
            result["paths"].append(paths[0])
        elif time.time() - t0[0] >= 1.0:
            _save_frame(frame, paths[1])
            result["paths"].append(paths[1])
            try:
                capture_control.stop()
            except Exception:
                pass

    @capture.event
    def on_closed():
        result["done"].set()

    def _run():
        try:
            capture.start()
        except Exception as e:
            result["error"] = e
        finally:
            result["done"].set()

    threading.Thread(target=_run, daemon=True).start()
    result["done"].wait(timeout=10)

    if result["error"]:
        print(f"  ❌ 启动失败: {result['error']}")
        return False
    if len(result["paths"]) < 2:
        print("  ❌ 10 秒内没有收到足够帧（窗口可能已最小化，或游戏停止渲染）")
        return False

    frames, stds, blacks = [], [], []
    for idx, path in enumerate(result["paths"], 1):
        img = Image.open(path)
        arr, mean, std, black = analyze(img)
        frames.append(arr)
        stds.append(std)
        blacks.append(black)
        print(f"  第 {idx} 帧：尺寸={img.size} 均值={mean:.1f} "
              f"标准差={std:.1f} 黑屏={black:.1%} -> {path}")

    diff = diff_score(frames[0], frames[1])
    return verdict(frames[0], stds[0], blacks[0], diff, "WGC")


# ── 入口 ──

def main():
    title_key = sys.argv[1] if len(sys.argv) > 1 else "战双帕弥什"
    hwnd = find_window(title_key)
    if not hwnd:
        print(f"未找到标题包含「{title_key}」的窗口，请先启动游戏。")
        return

    print_state(hwnd)
    print("\n提示：请先用其它窗口把游戏窗口遮挡住（不要最小化），再观察测试结果。")

    pw_ok = test_printwindow(hwnd)
    wgc_ok = test_wgc(hwnd, win32gui.GetWindowText(hwnd))

    print("\n===== 汇总 =====")
    print(f"PrintWindow：{'✅ 可用' if pw_ok else '❌ 不可用'}")
    print(f"WGC        ：{'✅ 可用' if wgc_ok else '❌ 不可用（或未安装依赖）'}")
    print("若两者都不可用：该游戏无法在后台截屏，后台方案不成立。")


if __name__ == "__main__":
    main()
