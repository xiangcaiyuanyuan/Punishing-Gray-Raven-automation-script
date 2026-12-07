import time
import random
import inspect
from core.backend import get_backend
from core import coords
from utils.helpers import (find_image, find_image_info, find_first_image_info,
                          set_confidence)
from utils.logger import get_logger

logger = get_logger()

# 点击位置随机噪声范围（±px，模拟人类点击防止脚本检测）
CLICK_NOISE = 5

# 任务间共享的流程标记（loop_until_flag / grid_scan 使用）
_FLAGS = {}


class LoopBreak(Exception):
    """break_if_images 命中时用于结束外层循环"""


def _save_abort_shot(backend):
    try:
        img = backend.capture()
        if img is not None:
            coords.save_diagnostic(img)
    except Exception:
        pass


def execute_mouse_action(img_name, click_times=1, interval=1, offset_x=0, offset_y=0,
                         window=None, should_exit=True, noise=CLICK_NOISE,
                         strict=True, record=True, confidence=None):
    """执行鼠标操作：图像匹配（0.8/0.7 两级）→ 失败则固定坐标保底

    strict=True：无坐标且匹配失败时中止任务（顶部步骤）
    strict=False：仅表示该选项不匹配，返回 False（choice 分支）
    record=False：不记录该元素的坐标（动态/临时位置）
    confidence：固定该步骤的匹配阈值（不设置则使用两级阈值）
    """
    if window:
        window.wait_if_paused()

    backend = get_backend()
    if confidence is None:
        info = find_image_info(img_name, record=record)
    else:
        info = find_image_info(img_name, high=confidence, low=confidence, record=record)

    if info:
        address, score, tier = info
        center_x = address.left + address.width // 2
        center_y = address.top + address.height // 2

        # 基础偏移 + 随机噪声（模拟真实人类点击）
        target_x = center_x + offset_x + random.randint(-noise, noise)
        target_y = center_y + offset_y + random.randint(-noise, noise)

        if click_times >= 0:
            logger.debug(f"[操作] 点击 {img_name} @ ({target_x}, {target_y})")
            backend.click(target_x, target_y, clicks=click_times, interval=interval)
        return True

    # 两级匹配均失败 → 固定坐标保底
    coord = coords.lookup(img_name)
    if coord is None:
        if not strict:
            logger.info(f"[图像] {img_name} 未匹配且无保底坐标，跳过该选项")
            return False
        msg = f"匹配失败且没有保底坐标：{img_name}（已中止任务）"
        logger.error(msg)
        _save_abort_shot(backend)
        raise coords.FallbackAbort(msg)

    cx, cy = coords.reference_to_client(coord[0], coord[1])
    target_x = int(round(cx)) + offset_x + random.randint(-noise, noise)
    target_y = int(round(cy)) + offset_y + random.randint(-noise, noise)
    logger.warning(f"[保底] 匹配失败，使用固定坐标点击 {img_name} @ ({target_x}, {target_y})")

    if click_times >= 0:
        backend.click_client(target_x, target_y, clicks=click_times, interval=interval)

    count = coords.add_fallback()
    if count >= coords.FALLBACK_ABORT_COUNT:
        msg = f"连续 {count} 次使用保底坐标，任务中止（元素：{img_name}）"
        logger.error(msg)
        _save_abort_shot(backend)
        raise coords.FallbackAbort(msg)
    return True


def execute_key_press(key, press_times=1, interval=1, window=None, should_exit=True):
    """执行按键操作"""
    if window:
        window.wait_if_paused()

    backend = get_backend()
    if isinstance(key, list):
        key_list = [str(k).strip().lower() for k in key]
        if key_list == ['ctrl', 'v']:
            # 后台模式下组合键无效，改为读剪贴板逐字符输入（前台模式等价 ctrl+v）
            backend.paste()
        else:
            backend.hotkey(*key_list)
    else:
        backend.press(key, presses=press_times, interval=interval)
    return True


def execute_first_click(images, window=None, offset_x=0, offset_y=0,
                        clicks=1, interval=1, noise=CLICK_NOISE):
    """多图一选：同一帧匹配所有候选，命中第一个即在该位置点击 clicks 次；
    全部失败时用坐标保底"""
    if window:
        window.wait_if_paused()

    backend = get_backend()
    info = find_first_image_info(images)

    if info:
        name, address, score, tier = info
        center_x = address.left + address.width // 2
        center_y = address.top + address.height // 2
        target_x = center_x + offset_x + random.randint(-noise, noise)
        target_y = center_y + offset_y + random.randint(-noise, noise)
        logger.debug(f"[操作] 多图点击 {name} @ ({target_x}, {target_y}) x{clicks}")
        backend.click(target_x, target_y, clicks=clicks, interval=interval)
        return True

    # 全部未匹配 → 任一候选有坐标即可保底（适用于同位置不同样式的元素）
    for name in images:
        coord = coords.lookup(name)
        if coord is None:
            continue
        cx, cy = coords.reference_to_client(coord[0], coord[1])
        target_x = int(round(cx)) + offset_x + random.randint(-noise, noise)
        target_y = int(round(cy)) + offset_y + random.randint(-noise, noise)
        logger.warning(f"[保底] 多图均未匹配，使用固定坐标点击 {name} @ ({target_x}, {target_y}) x{clicks}")
        backend.click_client(target_x, target_y, clicks=clicks, interval=interval)

        count = coords.add_fallback()
        if count >= coords.FALLBACK_ABORT_COUNT:
            msg = f"连续 {count} 次使用保底坐标，任务中止（元素：{name}）"
            logger.error(msg)
            _save_abort_shot(backend)
            raise coords.FallbackAbort(msg)
        return True

    names = ' / '.join(str(n) for n in images)
    msg = f"多图候选全部匹配失败且没有保底坐标：{names}（已中止任务）"
    logger.error(msg)
    _save_abort_shot(backend)
    raise coords.FallbackAbort(msg)


def execute_offset_click(img_name, click_times=1, offset_x=0, offset_y=0,
                         window=None, should_exit=True, strict=True, record=True):
    """执行偏移点击"""
    return execute_mouse_action(
        img_name,
        click_times=click_times,
        offset_x=offset_x,
        offset_y=offset_y,
        window=window,
        should_exit=should_exit,
        strict=strict,
        record=record
    )


def move_character(sec_a, sec_w, sec_d, sec_s):
    """按 WASD 方向移动角色，参数为各方向按住时长（秒）"""
    backend = get_backend()
    for key, seconds in (('a', sec_a), ('w', sec_w), ('d', sec_d), ('s', sec_s)):
        if seconds > 0:
            backend.hold(key, seconds)


def _press_until_key(backend, key):
    """key 为列表时按顺序逐个按下；否则按单个键"""
    if isinstance(key, (list, tuple)):
        for k in key:
            backend.press(k, interval=0)
            time.sleep(0.05)
    else:
        backend.press(key, interval=0)


def execute_key_alternating(keys, groups=1, interval=0.2, window=None):
    """交替按键：按顺序循环 keys，共 groups 组"""
    if window:
        window.wait_if_paused()
    backend = get_backend()
    with backend.no_pause():
        for _ in range(max(1, int(groups))):
            if window and window.check_interrupt():
                return True
            for key in keys:
                backend.press(key, interval=0)
                time.sleep(interval)
    return True


def execute_grid_scan(rect, cols, rows, check_image, found_task=None, flag=None,
                      settle=0.3, window=None, should_exit=True,
                      escape_image=None, escape_key='esc', confidence=None,
                      end_required=None, end_absent=None):
    """网格扫描：参考矩形均分为 cols×rows 格，依次点击中心并检测 check_image

    escape_image：每次点击后若出现该图像，按一次 escape_key 并跳到下一格。
    confidence：固定 check_image 的匹配阈值（不设置则用 0.8/0.7 两级）。
    end_required/end_absent：每次点击后若 required 全部出现且 absent 全部
        不出现，则结束外层 loop。
    """
    if window:
        window.wait_if_paused()

    backend = get_backend()
    size = backend.get_client_size() or (coords.REFERENCE_WIDTH, coords.REFERENCE_HEIGHT)
    x0, y0 = coords.reference_to_client(rect[0], rect[1])
    x1, y1 = coords.reference_to_client(rect[2], rect[3])
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(size[0], int(x1)), min(size[1], int(y1))
    if x1 <= x0 or y1 <= y0:
        logger.error('[网格] 扫描区域无效')
        if flag:
            _FLAGS[flag] = True
        return True

    cell_w = (x1 - x0) / max(1, int(cols))
    cell_h = (y1 - y0) / max(1, int(rows))
    names = (' / '.join(str(x) for x in check_image)
             if isinstance(check_image, (list, tuple)) else str(check_image))

    for row in range(int(rows)):
        for col in range(int(cols)):
            if window and window.check_interrupt():
                return True
            if window:
                window.wait_if_paused()

            cx = int(x0 + (col + 0.5) * cell_w)
            cy = int(y0 + (row + 0.5) * cell_h)
            # 格子点击不记录坐标
            with backend.no_pause():
                backend.click_client(cx, cy)
            time.sleep(settle)

            # 误点到剧情时会出现播放界面，按一次 Esc 退回后继续扫描
            if escape_image and find_image_info(escape_image, record=False):
                logger.info(f'[网格] 第 {row + 1} 行第 {col + 1} 列出现 {escape_image}，'
                            f'按 {escape_key} 返回')
                execute_key_press(escape_key, window=window)
                time.sleep(settle)
                continue

            # 结束标志：点击格子后出现 end_required 且没有 end_absent
            if end_required:
                if all(find_image(img, record=False) for img in end_required):
                    absent_found = (any(find_image(img, record=False) for img in end_absent)
                                    if end_absent else False)
                    if not absent_found:
                        logger.info('[网格] 出现出战且没有速通，任务完成')
                        raise LoopBreak()

            if confidence is None:
                found_state = find_image_info(check_image, record=False)
            else:
                found_state = find_image_info(check_image, record=False,
                                              high=confidence, low=confidence)
            if found_state:
                logger.info(f'[网格] 第 {row + 1} 行第 {col + 1} 列出现 {names}')
                if found_task:
                    if not execute_task(found_task, window, should_exit):
                        return False
                return True

    logger.info(f'[网格] {rows}×{cols} 格均未出现 {names}')
    if flag:
        _FLAGS[flag] = True
    return True


def execute_loop_until_flag(body, flag, window=None, strict_click=True):
    """循环执行 body，直到 body 把指定 flag 置为 True"""
    if flag:
        _FLAGS[flag] = False
    while True:
        if window and window.check_interrupt():
            return True
        if window:
            window.wait_if_paused()
        try:
            if not execute_task(body, window, should_exit=False, strict_click=strict_click):
                if window and window.check_interrupt():
                    return True
                return False
        except LoopBreak:
            return True
        if flag and _FLAGS.get(flag):
            return True


def execute_scroll(amount, img_name=None, window=None, should_exit=True):
    """执行滚动操作"""
    if window:
        window.wait_if_paused()

    x = y = None
    if img_name:
        # 滚动定位用的图像不是点击目标，不记录坐标
        address = find_image(img_name, record=False)
        if address:
            x = address.left + address.width // 2
            y = address.top + address.height // 2
        else:
            if window and should_exit:
                window.root.after(0, lambda: window.show_failed(f"未检索到图片: {img_name}"))
            return False

    get_backend().scroll(amount, x, y)
    return True


def execute_task(task, window, should_exit=True, strict_click=True):
    """执行单个任务

    strict_click=False 用于 choice 的候选项：点击不匹配时只跳过，不中止任务。
    """
    if task is None:
        return True

    if window and window.check_interrupt():
        return False

    if isinstance(task, dict):
        task_type = task.get('type', 'click')

        if task_type == 'click':
            return execute_mouse_action(
                task['image'],
                click_times=task.get('clicks', 1),
                interval=task.get('interval', 1),
                window=window,
                should_exit=should_exit,
                strict=strict_click,
                record=task.get('record', True),
                confidence=task.get('confidence')
            )

        elif task_type == 'key_press':
            return execute_key_press(
                task.get('key', 'esc'),
                task.get('press_times', 1),
                task.get('interval', 1),
                window,
                should_exit
            )

        elif task_type == 'first_click':
            return execute_first_click(
                task.get('images', []),
                window,
                clicks=task.get('clicks', 1),
                interval=task.get('interval', 1)
            )

        elif task_type == 'key_alternating':
            return execute_key_alternating(
                task.get('keys', []),
                task.get('groups', 1),
                task.get('interval', 0.2),
                window
            )

        elif task_type == 'grid_scan':
            return execute_grid_scan(
                task.get('rect', (0, 0, 0, 0)),
                task.get('cols', 6),
                task.get('rows', 6),
                task.get('check_image'),
                task.get('found'),
                task.get('flag'),
                task.get('settle', 0.3),
                window,
                should_exit,
                task.get('escape_image'),
                task.get('escape_key', 'esc'),
                task.get('confidence'),
                task.get('end_required'),
                task.get('end_absent')
            )

        elif task_type == 'loop_until_flag':
            return execute_loop_until_flag(
                task.get('task'),
                task.get('flag'),
                window,
                strict_click
            )


        elif task_type == 'offset_click':
            return execute_offset_click(
                task['image'],
                task.get('clicks', 1),
                task.get('offset_x', 0),
                task.get('offset_y', 0),
                window,
                should_exit,
                strict=strict_click,
                record=task.get('record', True)
            )

        elif task_type == 'move':
            for action in task['actions']:
                img_name, sec_a, sec_w, sec_d, sec_s = action
                # 移动判定用的图像不是点击目标，不记录坐标
                if find_image(img_name, record=False):
                    move_character(sec_a, sec_w, sec_d, sec_s)
                    return True
            return False

        elif task_type == 'choice':
            options = task.get('options', [])
            for option in options:
                # 候选项是“可选分支”：不匹配时跳过，不触发中止
                if execute_task(option, window, should_exit=False, strict_click=False):
                    return True
            logger.info("选择分支的所有选项均未匹配,跳过此步骤")
            return True

        elif task_type == 'combo':
            for sub_task in task.get('tasks', []):
                if not execute_task(sub_task, window, should_exit, strict_click):
                    return False
            return True

        elif task_type == 'scroll':
            return execute_scroll(
                task.get('amount', 0),
                task.get('image', None),
                window,
                should_exit
            )

        elif task_type == 'check':
            images = task.get('images', [])
            confidence = task.get('confidence')
            found = False
            for img in images:
                # 状态检测用的图像不是点击目标，不记录坐标
                if confidence is None:
                    res = find_image(img, record=False)
                else:
                    res = find_image(img, record=False,
                                     high=confidence, low=confidence)
                if res:
                    found = True
                    break
            if found:
                return execute_task(task.get('success'), window, should_exit, strict_click)
            else:
                return execute_task(task.get('fail'), window, should_exit, strict_click)

        elif task_type == 'wait':

            img_name = task.get('image')
            timeout = task.get('timeout', 60)
            interval = task.get('interval', 0.5)
            fail_on_timeout = task.get('fail_on_timeout', True)

            # image 为 None 或纯数字 → 纯延时等待；字符串/列表走图片检测
            if img_name is None or isinstance(img_name, (int, float)):
                time.sleep(timeout)
                return True

            start_time = time.time()

            while time.time() - start_time < timeout:

                if window and window.check_interrupt():
                    return False

                if window:
                    window.wait_if_paused()

                if find_image(img_name, record=False):
                    return True

                time.sleep(interval)

            if fail_on_timeout:
                if should_exit and window:
                    names = ' / '.join(img_name) if isinstance(img_name, list) else str(img_name)
                    error_msg = f"等待图片超时: {names} (超时{timeout}秒)"
                    window.root.after(0, lambda msg=error_msg: window.show_failed(msg))
                return False
            else:
                names = ' / '.join(img_name) if isinstance(img_name, list) else str(img_name)
                logger.info(f"等待图片超时: {names} (超时{timeout}秒)，继续执行")
                return True

        elif task_type == 'key_press_until_image':
            key = task.get('key', 'f')
            target = task.get('target_image')
            interval = task.get('interval', 0.5)
            max_attempts = task.get('max_attempts')
            backend = get_backend()
            attempt = 0
            with backend.no_pause():
                while max_attempts is None or attempt < max_attempts:
                    if window and window.check_interrupt():
                        return True
                    if window:
                        window.wait_if_paused()

                    if find_image(target, record=False):
                        return True

                    attempt += 1
                    # key 支持列表：按顺序依次按下列表中的按键
                    _press_until_key(backend, key)
                    time.sleep(interval)

        elif task_type == 'call':
            func = task['func']
            try:
                accepts_window = len(inspect.signature(func).parameters) >= 1
            except (TypeError, ValueError):
                accepts_window = False
            result = func(window) if accepts_window else func()
            # 允许流程函数返回 False 表示失败；None 视为成功
            return True if result is None else bool(result)

        elif task_type == 'set_confidence':
            old = set_confidence(task.get('value'))
            logger.info(f"匹配置信度阈值 → {task.get('value')}（原 {old:.3f}）")
            return True

        elif task_type == 'break_if_images':
            required = task.get('required') or []
            absent = task.get('absent') or []
            if required and not all(find_image(img, record=False) for img in required):
                return True
            if absent and any(find_image(img, record=False) for img in absent):
                return True
            raise LoopBreak()

        elif task_type == 'loop':
            loop_task = task.get('task')
            if not loop_task:
                return True

            while True:
                if window and window.check_interrupt():
                    return True

                try:
                    if not execute_task(loop_task, window, should_exit=False, strict_click=strict_click):
                        if window and window.check_interrupt():
                            return True
                        return False
                except LoopBreak:
                    return True

        else:
            logger.warning(f"未知任务类型: {task_type}")
            return False

    elif isinstance(task, list):
        for sub_task in task:
            if window and window.check_interrupt():
                return False
            if execute_task(sub_task, window, should_exit=False):
                return True

        if should_exit and window:
            first_item = task[0]
            first_name = first_item.get('image', 'unknown') if isinstance(first_item, dict) else (
                first_item[0] if isinstance(first_item, tuple) else first_item
            )
            error_msg = f"未检索到图片: {first_name}"
            window.root.after(0, lambda msg=error_msg: window.show_failed(msg))
        return False

    else:
        logger.warning(f"无效任务格式: {type(task)}")
        return False