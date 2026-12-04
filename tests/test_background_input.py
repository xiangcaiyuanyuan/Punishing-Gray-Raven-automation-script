# -*- coding: utf-8 -*-
"""
后台输入测试：验证游戏不在前台时，PostMessage 合成的鼠标/键盘消息能否被游戏接受。

用法:
    python tests/test_background_input.py                 # 默认窗口「战双帕弥什」，发送 Esc + 中心点击
    python tests/test_background_input.py --no-click      # 只测按键
    python tests/test_background_input.py --x 1280 --y 800
    python tests/test_background_input.py 窗口标题关键字

依赖:
    py -m pip install pywin32

测试步骤:
    1. 脚本先倒计时若干秒，期间请切换到别的窗口（让游戏失焦/被遮挡）
    2. 脚本向游戏窗口 PostMessage 发送一次 Esc、一次鼠标点击
    3. 观察游戏是否响应（例如菜单打开/关闭、角色有动作），并确认你的前台窗口没有被抢走

结果解读:
    - 游戏有反应，且前台窗口保持不变 → 后台输入可行
    - 游戏毫无反应 → 游戏忽略合成消息（RawInput / 前台检查），后台输入不可行
"""
import argparse
import ctypes
import sys
import time

try:
    import win32api
    import win32con
    import win32gui
except ImportError:
    sys.exit("缺少 pywin32，请先安装：py -m pip install pywin32")

# 统一使用物理像素坐标（否则系统缩放 125%/150% 时客户区尺寸会被虚拟化）
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # Win8.1+ 每显示器 DPI 感知
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def find_window(title_key):
    """返回标题包含关键字的第一个可见窗口句柄"""
    matches = []

    def _enum(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and title_key in win32gui.GetWindowText(hwnd):
            matches.append(hwnd)

    win32gui.EnumWindows(_enum, None)
    return matches[0] if matches else None


def _key_lparam(vk, is_up):
    """构造 WM_KEYDOWN / WM_KEYUP 的 lParam（含扫描码）"""
    scan = win32api.MapVirtualKey(vk, 0)
    lparam = 1 | (scan << 16)
    if is_up:
        lparam |= (1 << 30) | (1 << 31)   # 前一状态位 + 抬起位
    return lparam


def post_key(hwnd, vk):
    """向窗口投递一次按键（按下 + 抬起）"""
    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, _key_lparam(vk, False))
    time.sleep(0.05)
    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, _key_lparam(vk, True))


def post_click(hwnd, x, y):
    """向窗口客户区坐标 (x, y) 投递一次左键点击"""
    lparam = (y << 16) | x
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lparam)
    time.sleep(0.05)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam)
    time.sleep(0.05)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lparam)


def main():
    parser = argparse.ArgumentParser(description="PostMessage 后台输入测试")
    parser.add_argument("title", nargs="?", default="战双帕弥什", help="窗口标题关键字")
    parser.add_argument("--key", default="esc", help="要发送的按键（默认 esc）")
    parser.add_argument("--x", type=int, default=None, help="点击的客户区 X 坐标（默认中心）")
    parser.add_argument("--y", type=int, default=None, help="点击的客户区 Y 坐标（默认中心）")
    parser.add_argument("--no-click", action="store_true", help="只测按键，不点击")
    parser.add_argument("--wait", type=int, default=5, help="发送前的倒计时秒数（默认 5）")
    args = parser.parse_args()

    hwnd = find_window(args.title)
    if not hwnd:
        print(f"未找到标题包含「{args.title}」的窗口，请先启动游戏。")
        return

    title = win32gui.GetWindowText(hwnd)
    print(f"窗口: {title!r}  hwnd={hwnd}")
    if win32gui.IsIconic(hwnd):
        print("警告：窗口已最小化。最小化窗口通常不会处理输入，建议先还原。")

    if args.no_click:
        cx = cy = None
    else:
        cw, ch = win32gui.GetClientRect(hwnd)[2:]
        cx = args.x if args.x is not None else cw // 2
        cy = args.y if args.y is not None else ch // 2
        if not (0 <= cx < cw and 0 <= cy < ch):
            print(f"错误：点击坐标 ({cx}, {cy}) 不在客户区 {cw}x{ch} 范围内")
            return

    print("\n请切换到其它窗口，让游戏失去焦点（脚本不会抢焦点）：")
    for i in range(args.wait, 0, -1):
        print(f"  {i} 秒后发送...")
        time.sleep(1)

    fg_before = win32gui.GetForegroundWindow()
    if fg_before == hwnd:
        print("警告：游戏仍在前台，本次测试无法验证“后台”输入（建议切到别的窗口后重跑）。")
    print(f"发送前的前台窗口 hwnd={fg_before}")

    # 1) 按键
    vk = getattr(win32con, f"VK_{args.key.upper()}", None)
    if vk is None:
        print(f"错误：不认识的按键 {args.key!r}")
        return
    print(f"\n→ 发送按键 {args.key.upper()} ...")
    post_key(hwnd, vk)
    time.sleep(0.5)

    # 2) 点击
    if cx is not None:
        print(f"→ 发送鼠标点击，客户区坐标 ({cx}, {cy}) ...")
        post_click(hwnd, cx, cy)
        time.sleep(0.5)

    fg_after = win32gui.GetForegroundWindow()
    print(f"发送后的前台窗口 hwnd={fg_after}")
    print("焦点未被抢占：" + ("✅ 是" if fg_after == fg_before else f"❌ 否（变为了 {fg_after}）"))

    print("\n请观察游戏画面（可以切回去看）：")
    print("  - 游戏有反应（菜单开关 / 角色动作）→ 后台输入可行")
    print("  - 完全没有反应 → 游戏忽略了合成消息，后台输入不可行")


if __name__ == "__main__":
    main()
