import pyautogui
import time
import os
import json
import threading
import traceback
from pynput import keyboard as kb_listener
from tasks.task_modules import TASK_MODULES, DEFAULT_MODULE
from core.backend import get_backend
from core import coords
from core.window import StatusWindow, get_progress_file_path
from core.executor import execute_task
from utils.helpers import find_image, find_image_info, init_image_scale
from utils.logger import get_logger

logger = get_logger()

pyautogui.PAUSE = 1
pyautogui.FAILSAFE = False

# 进度文件路径（与 window.py 共用同一函数，避免逻辑重复）
PROGRESS_FILE = get_progress_file_path()


def pause_monitor(window, pause_images, stop_event):
    """监控暂停状态，检测 loading 画面时暂停任务。

    stop_event 被设置（任务结束/中断）时退出循环，停止截屏省资源。
    """
    consecutive_loading = 0
    consecutive_normal = 0
    threshold = 2

    while not window.is_interrupted and not stop_event.is_set():
        try:
            # 一次截屏检测所有候选图，避免每张图重复截图
            # 加载检测不参与坐标记录/保底计数
            is_loading = find_image(pause_images, log_result=False,
                                    record=False, count_success=False) is not None

            if is_loading:
                consecutive_loading += 1
                consecutive_normal = 0

                if consecutive_loading >= threshold and not window.is_paused:
                    window.is_paused = True
                    window.pause_event.clear()
            else:
                consecutive_normal += 1
                consecutive_loading = 0

                if consecutive_normal >= threshold and window.is_paused:
                    window.is_paused = False
                    window.pause_event.set()

        except Exception:
            consecutive_loading = 0

        # 后台模式单次截图/匹配更重，适当降低轮询频率
        time.sleep(0.2 if get_backend().is_background else 0.1)


def run_automation(window, module_key=DEFAULT_MODULE, start_index=0, tasks=None):
    """执行自动化任务"""
    # 检测分辨率并设置模板缩放系数（后台模式不还原最小化窗口，避免抢焦点）
    init_image_scale(restore_minimized=not get_backend().is_background)

    # 本机坐标校准（首次/客户区尺寸变化时用锚点求解缩放与偏移）
    backend = get_backend()
    try:
        size = backend.get_client_size()
        if size:
            def _anchor_match(name):
                info = find_image_info(name, log_result=False,
                                       record=False, count_success=False)
                if not info:
                    return None
                box = info[0]
                return backend.to_client(box.left + box.width // 2,
                                         box.top + box.height // 2)
            coords.ensure_calibration(size[0], size[1], _anchor_match)
        else:
            logger.warning('[坐标] 无法获取游戏客户区尺寸，跳过坐标校准')
    except Exception as e:
        logger.warning(f'[坐标] 校准失败: {e}')

    pause_image = ['加载中', '升级']
    stop_event = threading.Event()
    monitor_thread = threading.Thread(target=pause_monitor, args=(window, pause_image, stop_event), daemon=True)
    monitor_thread.start()

    current_index = start_index
    try:
        module_info = TASK_MODULES.get(module_key, TASK_MODULES[DEFAULT_MODULE])
        module_name = module_key
        if tasks is None:
            tasks = module_info['tasks']
            # 部分模块的任务列表在运行时才构建（如归途之旅需先询问邀请码是否已复制）
            if callable(tasks):
                tasks = tasks()

        logger.debug(f"run_automation 接收到的 module_key: {module_key}")
        logger.debug(f"解析后的 module_name: {module_name}")

        window.root.after(0, lambda: window.update_status(f"✅ 正在运行: {module_name}"))

        if not tasks:
            window.root.after(0, lambda: window.show_failed(f"模块 '{module_name}' 的任务尚未配置"))
            return

        logger.info(f"========== 开始执行 {module_name} ==========")
        logger.info(f"总任务数: {len(tasks)}")
        logger.info(f"起始索引: {start_index}")
        logger.info(f"进度文件路径: {PROGRESS_FILE}")

        for i in range(start_index, len(tasks)):
            if window.check_interrupt():
                logger.warning(f"在步骤 {i + 1} 被用户中断")
                logger.debug(f"保存进度 - module_key: {module_key}, index: {i}")
                save_progress(module_key, i, is_completed=False)
                window.root.after(0, lambda: window.show_interrupted())
                return

            current_index = i
            coords.set_context(module_key, i)

            task = tasks[i]
            task_desc = get_task_description(task, i)

            logger.info(f"步骤 {i + 1}/{len(tasks)}: {task_desc}")
            logger.debug(f"任务详情: {task}")
            window.root.after(0,
                              lambda idx=i + 1, desc=task_desc: window.update_status(f" {desc} ({idx}/{len(tasks)})"))

            success = execute_task(task, window, should_exit=False)

            if success:
                logger.info(f"步骤 {i + 1} 执行完成")
                if task.get('type') != 'loop':
                    logger.debug(f"保存进度 - module_key: {module_key}, index: {i}")
                    save_progress(module_key, i, is_completed=True)
                else:
                    logger.debug("loop任务完成，不保存进度")
            else:
                logger.error(f"步骤 {i + 1} 执行失败")
                logger.debug(f"任务详情: {task}")
                logger.debug(f"保存进度 - module_key: {module_key}, index: {i}")
                save_progress(module_key, i, is_completed=False)
                window.root.after(0, lambda t=task, d=task_desc: window.show_failed(
                    f"步骤 {i + 1}/{len(tasks)} 执行失败\n"
                    f"任务描述: {d}\n"
                    f"任务详情: {t}"
                ))
                return

        if not window.check_interrupt():
            logger.info(f"========== {module_name} 执行完成 ==========")
            if os.path.exists(PROGRESS_FILE):
                os.remove(PROGRESS_FILE)
            window.root.after(0, window.show_completed)
        elif tasks and tasks[-1].get('type') == 'loop':
            logger.info(f"========== {module_name} 循环任务被中断 ==========")
            if os.path.exists(PROGRESS_FILE):
                os.remove(PROGRESS_FILE)
            window.root.after(0, window.show_completed)

    except coords.FallbackAbort as e:
        logger.error(f"任务中止: {e}")
        try:
            save_progress(module_key, current_index, is_completed=False)
        except Exception:
            pass
        abort_msg = str(e)
        window.root.after(0, lambda msg=abort_msg: window.show_failed(msg))
    except Exception as e:
        logger.error(f"发生未知错误: {e}")
        traceback.print_exc()
        error_msg = str(e)
        window.root.after(0, lambda msg=error_msg: window.show_failed(f"发生未知错误：{msg}"))
    finally:
        # 无论完成/中断/异常，都停止 loading 监控线程，避免空转浪费资源
        stop_event.set()
        coords.flush()
        coords.clear_context()


def save_progress(module_key, index, is_completed=False):
    """保存当前进度到 JSON 文件"""
    data = {
        'module': module_key,
        'index': index,
        'completed': is_completed,
        'timestamp': time.time()
    }
    try:
        progress_dir = os.path.dirname(PROGRESS_FILE)
        os.makedirs(progress_dir, exist_ok=True)
        logger.debug(f"准备保存 - module: {module_key}, index: {index}, completed: {is_completed}")
        logger.info(f"保存进度到: {PROGRESS_FILE}")
        with open(PROGRESS_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        logger.debug("进度保存成功")
    except Exception as e:
        logger.error(f"保存进度失败: {e}")
        traceback.print_exc()


def get_task_description(task, index):
    """获取任务的描述信息"""
    if isinstance(task, dict):
        task_type = task.get('type', 'click')

        if task_type == 'click':
            img = task.get('image', 'unknown')
            clicks = task.get('clicks', 1)
            return f"点击 [{img}] x{clicks}"
        elif task_type == 'key_press':
            key = task.get('key', 'esc')
            times = task.get('press_times', 1)
            return f"按键 [{key}] x{times}"
        elif task_type == 'offset_click':
            img = task.get('image', 'unknown')
            offset_x = task.get('offset_x', 0)
            offset_y = task.get('offset_y', 0)
            return f"偏移点击 [{img}] (+{offset_x},+{offset_y})"
        elif task_type == 'move':
            return "移动角色"
        elif task_type == 'choice':
            options = task.get('options', [])
            return f"选择分支 ({len(options)}个选项)"
        elif task_type == 'combo':
            sub_tasks = task.get('tasks', [])
            return f"组合任务 ({len(sub_tasks)}个子任务)"
        elif task_type == 'scroll':
            amount = task.get('amount', 0)
            img = task.get('image', '')
            return f"滚动 {amount} (目标: {img or '当前位置'})"
        elif task_type == 'check':
            img = task.get('image', 'unknown')
            return f"检测 [{img}]"
        elif task_type == 'wait':
            img = task.get('image', 'unknown')
            timeout = task.get('timeout', 30)
            return f"等待 [{img}] (超时{timeout}秒)"
        elif task_type == 'key_press_until_image':
            key = task.get('key', 'f')
            target = task.get('target_image', '?')
            return f"按键 [{key}] 直到 [{target}] 出现"
        elif task_type == 'call':
            return task.get('desc', '自定义操作')
        elif task_type == 'first_click':
            images = task.get('images', [])
            return f"多图选择点击 ({len(images)}个候选)"
        elif task_type == 'key_alternating':
            return f"交替按键 {task.get('keys')} ×{task.get('groups')}"
        elif task_type == 'grid_scan':
            return (f"网格扫描 {task.get('rows')}×{task.get('cols')} "
                    f"检测 [{task.get('check_image')}]")
        elif task_type == 'loop_until_flag':
            return "条件循环"
        elif task_type == 'set_confidence':
            return f"设置匹配阈值 {task.get('value')}"
        else:
            return f"未知任务类型: {task_type}"
    elif isinstance(task, list):
        return f"多选一 ({len(task)}个候选)"
    else:
        return f"步骤 {index + 1}"


if __name__ == '__main__':
    status_window = StatusWindow()
    status_window._alt_pressed = False

    # 初始化pause_event
    status_window.pause_event = threading.Event()
    status_window.pause_event.set()


    def on_press(key):
        try:
            if key == kb_listener.Key.alt_l or key == kb_listener.Key.alt_r:
                status_window._alt_pressed = True
            elif status_window._alt_pressed:
                if hasattr(key, 'char') and key.char == 'e':
                    if not status_window.check_interrupt() and status_window.is_running:
                        status_window.is_interrupted = True
                        logger.warning("收到 Alt+E 信号，等待当前步骤完成后停止...")
                status_window._alt_pressed = False
        except Exception as e:
            logger.error(f"键盘监听异常: {e}")


    def on_release(key):
        try:
            if key == kb_listener.Key.alt_l or key == kb_listener.Key.alt_r:
                status_window._alt_pressed = False
        except Exception as e:
            logger.error(f"键盘释放监听异常: {e}")


    listener = kb_listener.Listener(on_press=on_press, on_release=on_release)
    listener.start()
    status_window.root.mainloop()
    listener.stop()