import time

import pyautogui
import pygetwindow as gw

from core.task_builder import TaskBuilder


def switch_to_game_window():
    """还原并激活游戏窗口到前台（与启动自动化时的逻辑一致）"""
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


def create_guitu_tasks():
    tasks = [
        TaskBuilder.reset_menu(),
        TaskBuilder.click('归途'),
        TaskBuilder.wait(timeout=5),
        TaskBuilder.click('复制'),
        {'type': 'call', 'func': switch_to_game_window, 'desc': '切回游戏窗口'},
        TaskBuilder.key_press('enter'),
        TaskBuilder.offset_click('频道', offset_y=50),
        TaskBuilder.choice(TaskBuilder.click('回归')),
        TaskBuilder.click('确定_2'),
        TaskBuilder.key_press('enter'),
        TaskBuilder.loop(
            TaskBuilder.combo(
                TaskBuilder.key_press(['ctrl', 'v']),
                TaskBuilder.key_press('enter',press_times=2),
            )
        )
    ]
    return tasks

GUITU_TASKS = create_guitu_tasks()