import os
import sys
import time

import pyautogui

# 项目以 src 目录作为导入根，直接运行本脚本时需要手动加入 sys.path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from utils.helpers import *
from core.executor import *
from core.task_builder import TaskBuilder
pyautogui.PAUSE = 2
time.sleep(2)
# TaskBuilder.offset_click('战略',offset_x=0,offset_y=100)

result = find_image('血清_2.png')   # 或传列表 ['公会', '签到']

if result:
    # 方法1：属性访问
    x, y = result.left, result.top
    w, h = result.width, result.height

    # 计算中心点
    center_x = result.left + result.width // 2
    center_y = result.top + result.height // 2

    pyautogui.click(center_x,center_y)
else:
    print("未找到图片")

