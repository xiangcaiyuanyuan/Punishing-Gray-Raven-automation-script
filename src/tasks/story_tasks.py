# -*- coding: utf-8 -*-
"""剧情速通任务（TaskBuilder 声明式流程）。

流程：
1. 检测「剧情」：
   - 有 → 点击「播放」（不记录坐标）→ 交替按 g/j 5 组（共 10 次）→ 重新检测
   - 无 → 6×6 网格扫描（参考矩形 0,300 ~ 2560,1330）
2. 网格每格点击后检测「速通」：
   - 出现 → 速通 → 出战 → 预设 → 使用 → 开始 → 按「=」100 次 → g/j 5 组 → 重新检测
3. 结束标志：出现「出战」且没有「速通」→ 退出循环，任务完成
"""
from core.task_builder import TaskBuilder

_GRID_RECT = (0, 300, 2560, 1330)
_GRID_COLS = 6
_GRID_ROWS = 6
_SCAN_SETTLE = 0.3

_EQUALS_COUNT = 100
_EQUALS_INTERVAL = 0.5

_GJ_GROUPS = 5
_GJ_INTERVAL = 0.2

STORY_TASKS = [
    TaskBuilder.loop(
        TaskBuilder.combo(
            TaskBuilder.check(
                image='剧情',
                confidence=0.8,
                success_task=TaskBuilder.combo(
                    # 播放是动态位置，不记录坐标
                    TaskBuilder.click('剧情', record=False, confidence=0.8),
                    TaskBuilder.click('播放'),
                    # 等待剧情跳过按钮出现，然后依次按 g、j
                    TaskBuilder.wait('跳过', timeout=60),
                    TaskBuilder.key_press('g'),
                    TaskBuilder.key_press('j'),
                ),
                fail_task=TaskBuilder.grid_scan(
                    rect=_GRID_RECT,
                    cols=_GRID_COLS,
                    rows=_GRID_ROWS,
                    check_image=['速通_off', '速通_on'],
                    confidence=0.9,
                    found_task=TaskBuilder.combo(
                        # off 状态才需要点击；on 状态表示已开启，跳过点击
                        TaskBuilder.check(
                            image='速通_off',
                            confidence=0.9,
                            success_task=TaskBuilder.click('速通_off'),
                            fail_task=None,
                        ),
                        TaskBuilder.click('出战'),
                        TaskBuilder.click('预设'),
                        TaskBuilder.click('使用'),
                        TaskBuilder.click('开始'),
                        TaskBuilder.wait('跳过', timeout=10),
                        TaskBuilder.key_press('g'),
                        TaskBuilder.key_press('j'),
                        TaskBuilder.wait(timeout=10),
                        TaskBuilder.key_press_until_image(['=','tab'], '跳过', interval=0.3),
                        TaskBuilder.wait(timeout=5),
                        TaskBuilder.key_press('g'),
                        TaskBuilder.key_press('j'),
                        TaskBuilder.click('点击空白'),
                    ),
                    settle=_SCAN_SETTLE,
                    # 误点到剧情会出现播放界面，按 Esc 返回后继续扫描
                    escape_image='播放',
                    # 结束标志：点击格子后出现出战且没有速通
                    end_required=['出战'],
                    end_absent=['速通'],
                ),
            ),
        ),
    ),
]
