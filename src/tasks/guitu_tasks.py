import time
import tkinter as tk
from tkinter import messagebox

import pyautogui
import pygetwindow as gw

from core.task_builder import TaskBuilder


def switch_to_game_window():
    """还原并激活游戏窗口到前台（与启动自动化时的逻辑一致）"""
    from core.backend import get_backend
    if get_backend().is_background:
        # 后台模式不抢焦点，无需切换窗口
        return

    try:
        win = gw.getWindowsWithTitle('战双帕弥什')
        if win:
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


def close_copy_window():
    """关闭复制邀请码时打开的外部窗口（仅前台模式）"""
    from core.backend import get_backend
    if get_backend().is_background:
        return
    pyautogui.hotkey('alt', 'f4')


def _ask_code_copied():
    """启动时询问邀请码是否已复制：是 → 跳过打开归途并复制的步骤"""
    from core.backend import get_backend
    background = get_backend().is_background

    root = tk.Tk()
    root.withdraw()
    try:
        if background:
            text = ('后台模式下无法操作「归途」打开的外部窗口。\n'
                    '请确认邀请码已经复制（可在前台模式或手动复制）。\n\n'
                    '邀请码是否已经复制？')
        else:
            text = ('邀请码是否已经复制？\n\n'
                    '是：跳过「打开归途 → 复制邀请码」步骤\n'
                    '否：自动执行复制流程')
        return messagebox.askyesno('归途之旅', text)
    finally:
        root.destroy()


def create_guitu_tasks():
    from core.backend import get_backend
    background = get_backend().is_background

    tasks = [TaskBuilder.reset_menu()]

    copied = _ask_code_copied()
    if not copied and background:
        raise RuntimeError(
            '后台模式无法操作「打开归途 → 复制邀请码」的外部窗口。\n'
            '请先手动复制邀请码（或切换到前台模式完成复制），然后重新运行并选择「是」。'
        )

    if not copied:
        tasks.extend([
            TaskBuilder.click('归途'),
            TaskBuilder.wait(timeout=5),
            TaskBuilder.click('复制'),
            {'type': 'call', 'func': close_copy_window, 'desc': '关闭复制窗口'},
            {'type': 'call', 'func': switch_to_game_window, 'desc': '切回游戏窗口'},
        ])

    tail = [
        TaskBuilder.key_press('enter', 2),
        TaskBuilder.offset_click('频道', offset_y=50),
        TaskBuilder.choice(TaskBuilder.click('回归')),
        TaskBuilder.click('确定_2'),
        TaskBuilder.key_press('enter'),
    ]
    if background:
        # 后台模式下 Enter 只打开聊天面板、不一定让输入框获得焦点，
        # 需要点击输入框（模板仅在输入框为空时出现）再粘贴
        tail.append(TaskBuilder.click('聊天输入'))
    tail.append(
        TaskBuilder.loop(
            TaskBuilder.combo(
                TaskBuilder.key_press(['ctrl', 'v']),
                TaskBuilder.key_press('enter'),
                TaskBuilder.key_press('enter'),
            )
        )
    )
    tasks.extend(tail)
    return tasks