class TaskBuilder:
    """任务构建器，提供便捷的任务创建方法"""

    @staticmethod
    def click(image, clicks=1, interval=1, record=True, confidence=None):
        """record=False：点击该元素时不记录坐标（动态/临时位置）
        confidence：固定该步骤的匹配阈值（不设置则用 0.8/0.7 两级匹配）
        """
        task = {'type': 'click', 'image': image, 'clicks': clicks,
                'interval': interval, 'record': record}
        if confidence is not None:
            task['confidence'] = confidence
        return task

    @staticmethod
    def key_press(key, press_times=1, interval=1):
        return {'type': 'key_press', 'key': key, 'press_times': press_times, 'interval': interval}

    @staticmethod
    def offset_click(image, clicks=1, offset_x=0, offset_y=0, record=True):
        return {
            'type': 'offset_click',
            'image': image,
            'clicks': clicks,
            'offset_x': offset_x,
            'offset_y': offset_y,
            'record': record
        }

    @staticmethod
    def move(actions):
        return {'type': 'move', 'actions': actions}

    @staticmethod
    def choice(*options):
        return {'type': 'choice', 'options': list(options)}

    @staticmethod
    def first_click(images, clicks=1, interval=1):
        """多图一选：images 为候选图片列表（也接受单个字符串）。

        同一帧里匹配所有候选，第一个命中的元素点击 clicks 次；
        全部不匹配时使用坐标保底。
        """
        if isinstance(images, str):
            images = [images]
        return {'type': 'first_click', 'images': list(images),
                'clicks': clicks, 'interval': interval}

    @staticmethod
    def combo(*tasks):
        return {'type': 'combo', 'tasks': list(tasks)}

    @staticmethod
    def scroll(amount, image=None):
        task = {'type': 'scroll', 'amount': amount}
        if image:
            task['image'] = image
        return task

    @staticmethod
    def check(image, success_task, fail_task=None, confidence=None):
        images = image if isinstance(image, list) else [image]

        task = {
            'type': 'check',
            'images': images,
            'success': success_task,
            'fail': fail_task
        }
        if confidence is not None:
            task['confidence'] = confidence
        return task

    @staticmethod
    def wait(image=None, timeout=30, interval=0.5, fail_on_timeout=True):
        return {
            'type': 'wait',
            'image': image,
            'timeout': timeout,
            'interval': interval,
            'fail_on_timeout': fail_on_timeout
        }

    @staticmethod
    def reset_menu():
        """返回主菜单：先固定按 5 次 esc，再检测活动（未出现则继续按，最多再按 20 次）"""
        return TaskBuilder.combo(
            TaskBuilder.key_press('esc', press_times=5, interval=0.5),
            TaskBuilder.key_press_until_image('esc', '活动', interval=0.5, max_attempts=20),
        )

    @staticmethod
    def set_confidence(value):
        """临时调整图片匹配置信度阈值（0~1），影响后续所有图像检测"""
        return {'type': 'set_confidence', 'value': value}

    @staticmethod
    def loop(task):
        """创建循环任务，会一直重复执行直到用户中断"""
        return {'type': 'loop', 'task': task}

    @staticmethod
    def key_alternating(keys, groups=1, interval=0.2):
        """交替按键：按顺序循环 keys，共 groups 组，间隔 interval 秒"""
        return {'type': 'key_alternating', 'keys': list(keys),
                'groups': groups, 'interval': interval}

    @staticmethod
    def grid_scan(rect, cols, rows, check_image, found_task=None,
                  flag=None, settle=0.3, escape_image=None, escape_key='esc',
                  confidence=None, end_required=None, end_absent=None):
        """网格扫描：在参考坐标矩形内均分 cols×rows 格，依次点击每格中心。

        每次点击后检测 check_image；命中则执行 found_task 并结束扫描；
        全部未命中则把 flag 置为 True（供 loop_until_flag 退出）。
        escape_image：每次点击后若出现该图像，按一次 escape_key 后继续下一格。
        confidence：固定 check_image 的匹配阈值（不设置则用 0.8/0.7 两级）。
        end_required/end_absent：每次点击后若 required 全部出现且 absent 全部
            不出现，则结束外层 loop。
        """
        task = {
            'type': 'grid_scan',
            'rect': tuple(rect),
            'cols': cols,
            'rows': rows,
            'check_image': check_image,
            'found': found_task,
            'flag': flag,
            'settle': settle,
            'escape_image': escape_image,
            'escape_key': escape_key,
        }
        if confidence is not None:
            task['confidence'] = confidence
        if end_required is not None:
            task['end_required'] = ([end_required] if isinstance(end_required, str)
                                    else list(end_required))
        if end_absent is not None:
            task['end_absent'] = ([end_absent] if isinstance(end_absent, str)
                                  else list(end_absent))
        return task

    @staticmethod
    def loop_until_flag(task, flag):
        """循环执行 task，直到 task 把指定 flag 置为 True"""
        return {'type': 'loop_until_flag', 'task': task, 'flag': flag}

    @staticmethod
    def break_if_images(required, absent):
        """required 全部出现且 absent 全部不出现时，结束当前 loop"""
        req = [required] if isinstance(required, str) else list(required)
        abt = [absent] if isinstance(absent, str) else list(absent)
        return {'type': 'break_if_images', 'required': req, 'absent': abt}

    @staticmethod
    def key_press_until_image(key, target_image, interval=0.5, max_attempts=None):
        """持续按键直到目标图片出现后停止，可设置最大尝试次数。

        key 可以是字符串或列表：
        - 字符串：每次尝试按一次该键
        - 列表：每次尝试按顺序依次按下列表中的键
        """
        task = {
            'type': 'key_press_until_image',
            'key': key,
            'target_image': target_image,
            'interval': interval,
        }
        if max_attempts is not None:
            task['max_attempts'] = max_attempts
        return task


def create_claim_task():
    """创建每日任务领取流程"""
    return TaskBuilder.combo(
        TaskBuilder.first_click(['任务', '任务_1']),
        TaskBuilder.first_click(['每日','每日_1']),
        TaskBuilder.check(
            image='领取',
            success_task=TaskBuilder.combo(
                TaskBuilder.click('领取'),
                TaskBuilder.wait('活跃'),
                TaskBuilder.key_press('esc')
            ),
            fail_task=None
        )
    )


def claim_weekly_rewards():
    """创建每周任务领取流程"""
    return TaskBuilder.combo(
        TaskBuilder.click('任务_1'),
        TaskBuilder.first_click(['每周','每周_1']),
        TaskBuilder.choice(TaskBuilder.click('领取')),
        TaskBuilder.choice(TaskBuilder.click('补签卡')),
        TaskBuilder.key_press('esc')
    )

def create_team_setup_logic(team_image, key_char, scroll_back_amount):
    """【通用】配队流程：导航 -> 检查/新建 -> 应用"""
    return TaskBuilder.combo(
        TaskBuilder.click('准备'),
        TaskBuilder.click('预设'),
        TaskBuilder.offset_click('预设_1', 1, 0, 500),
        TaskBuilder.scroll(-3000),
        TaskBuilder.check(
            image=team_image,
            success_task=TaskBuilder.combo(
                TaskBuilder.click(team_image),
                TaskBuilder.click('使用')
            ),
            fail_task=TaskBuilder.combo(
                TaskBuilder.click('新增'),
                TaskBuilder.click('命名'),
                TaskBuilder.click('输入'),
                TaskBuilder.key_press(key_char, 8),
                TaskBuilder.key_press('enter'),
                TaskBuilder.click('确定_2'),
                TaskBuilder.click('选择'),
                TaskBuilder.offset_click('参数', 1, offset_x=0, offset_y=500),
                TaskBuilder.scroll(-15000),
                TaskBuilder.scroll(scroll_back_amount),
                TaskBuilder.click('参数'),
                TaskBuilder.click('编入'),
                TaskBuilder.click('使用')
            )
        )
    )

