# -*- coding: utf-8 -*-
"""
固定坐标保底系统。

- 参考坐标：开发环境客户区 2560×1600 下的模板中心坐标
- data/coords.json：开发环境录制、分发给其它电脑的基准坐标（含锚点）
- config/calibration.json：本机缩放/偏移校准结果
- config/coords_local.json：非开发机的本地记录（打包运行时写入）

坐标换算：
    client = reference * scale + offset
    reference = (client - offset) / scale
前后台都使用「客户区坐标」，窗口位置不影响；缩放/偏移由本机锚点校准得到。
"""
import json
import os
import sys
import threading
import time

from utils.logger import get_logger

logger = get_logger()

REFERENCE_WIDTH = 2560
REFERENCE_HEIGHT = 1600
FALLBACK_ABORT_COUNT = 3
ANCHOR_ELEMENTS = ('活动', '图标', '战斗')

_lock = threading.Lock()
_data = None
_calib = None
_dirty = False
_fallback_count = 0
_context = None          # (module_key, step_index)
_current_size = None     # 当前游戏客户区尺寸 (w, h)


class FallbackAbort(Exception):
    """匹配失败且无坐标，或连续使用保底次数超限，中止本次任务"""


# ── 路径 ──

def _app_root():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    # src/core -> src -> 项目根目录
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _config_dir():
    if getattr(sys, 'frozen', False):
        return os.path.join(os.path.dirname(sys.executable), 'config')
    # src/core -> src
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config')


def _log_dir():
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, 'logs')


def _reference_path():
    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, 'data', 'coords.json')
    return os.path.join(_app_root(), 'data', 'coords.json')


def _local_path_for_size(w, h):
    """本机/本分辨率的坐标文件（按分辨率隔离，避免不同布局互相覆盖）"""
    return os.path.join(_config_dir(), f'coords_local_{int(w)}x{int(h)}.json')


def _calib_path():
    return os.path.join(_config_dir(), 'calibration.json')


def _save_path():
    """录制写入位置：

    - 参考分辨率 2560×1600 且为开发环境 → data/coords.json（分发基准）
    - 其它情况（非参考分辨率 / 打包环境）→ config/coords_local_<宽>x<高>.json
    """
    size = _current_size or (REFERENCE_WIDTH, REFERENCE_HEIGHT)
    if size == (REFERENCE_WIDTH, REFERENCE_HEIGHT) and not getattr(sys, 'frozen', False):
        return _reference_path()
    return _local_path_for_size(*size)


# ── 数据读写 ──

def _load():
    global _data
    if _data is not None:
        return _data

    data = {
        'reference_width': REFERENCE_WIDTH,
        'reference_height': REFERENCE_HEIGHT,
        'game_version': '',
        'elements': {},
        'anchors': {},
    }

    paths = [(_reference_path(), True)]
    if _current_size:
        local = _local_path_for_size(*_current_size)
        if os.path.normcase(local) != os.path.normcase(_reference_path()):
            # 非参考分辨率只合并元素坐标，不合并锚点（锚点以基准文件为准）
            merge_anchors = _current_size == (REFERENCE_WIDTH, REFERENCE_HEIGHT)
            paths.append((local, merge_anchors))

    for path, merge_anchors in paths:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                d = json.load(f)
            data['elements'].update(d.get('elements', {}))
            if merge_anchors:
                data['anchors'].update(d.get('anchors', {}))
            if d.get('game_version'):
                data['game_version'] = d['game_version']
        except FileNotFoundError:
            continue
        except Exception as e:
            logger.warning(f'[坐标] 读取 {path} 失败: {e}')

    _data = data
    return data


def _mark_dirty():
    global _dirty
    _dirty = True


def _flush_locked():
    """已持有 _lock 时调用"""
    global _dirty
    if not _dirty:
        return
    path = _save_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(_load(), f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        _dirty = False
        logger.debug(f'[坐标] 已保存: {path}')
    except Exception as e:
        logger.warning(f'[坐标] 保存失败: {e}')


def flush():
    """把内存中的坐标/锚点写入磁盘（原子写入）"""
    with _lock:
        _flush_locked()


# ── 上下文 ──

def set_context(module_key, step_index):
    global _context
    _context = (module_key, int(step_index))


def clear_context():
    global _context
    _context = None


def has_context():
    return _context is not None


def _element_name(name):
    n = str(name)
    return n[:-4] if n.lower().endswith('.png') else n


def context_key(element):
    name = _element_name(element)
    if _context is None:
        return name
    module, step = _context
    return f'{module}/{step + 1}/{name}'


# ── 校准 ──

def _default_calib():
    return {
        'sx': 1.0, 'sy': 1.0, 'ox': 0.0, 'oy': 0.0,
        'client_width': REFERENCE_WIDTH, 'client_height': REFERENCE_HEIGHT,
        'residual': 0.0, 'anchors': 0,
    }


def _get_calib():
    global _calib
    if _calib is not None:
        return _calib
    try:
        with open(_calib_path(), 'r', encoding='utf-8') as f:
            c = json.load(f)
        if all(k in c for k in ('sx', 'sy', 'ox', 'oy')):
            _calib = c
            return _calib
    except Exception:
        pass
    _calib = _default_calib()
    return _calib


def _save_calib(c):
    try:
        os.makedirs(_config_dir(), exist_ok=True)
        tmp = _calib_path() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(c, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _calib_path())
    except Exception as e:
        logger.warning(f'[坐标] 保存校准失败: {e}')


def _solve_scale_offset(points):
    """按轴最小二乘拟合 client = ref * s + offset；返回 (sx, sy, ox, oy, 残差)"""
    n = len(points)
    rx = sum(p[0] for p in points) / n
    ry = sum(p[1] for p in points) / n
    cx = sum(p[2] for p in points) / n
    cy = sum(p[3] for p in points) / n

    var_x = sum((p[0] - rx) ** 2 for p in points)
    cov_x = sum((p[0] - rx) * (p[2] - cx) for p in points)
    var_y = sum((p[1] - ry) ** 2 for p in points)
    cov_y = sum((p[1] - ry) * (p[3] - cy) for p in points)

    sx = cov_x / var_x if var_x > 1e-6 else 1.0
    sy = cov_y / var_y if var_y > 1e-6 else 1.0
    ox = cx - sx * rx
    oy = cy - sy * ry

    residual = 0.0
    for rx_i, ry_i, cx_i, cy_i in points:
        dx = rx_i * sx + ox - cx_i
        dy = ry_i * sy + oy - cy_i
        residual += (dx * dx + dy * dy) ** 0.5
    residual /= n
    return sx, sy, ox, oy, residual


def ensure_calibration(client_width, client_height, match_fn=None):
    """计算或加载本机校准。

    match_fn(element_name) -> (client_x, client_y) | None
    """
    global _calib, _data, _current_size
    with _lock:
        size = (int(client_width), int(client_height))
        if _current_size is not None and size != _current_size:
            # 分辨率切换：先按旧尺寸保存，再重新加载新尺寸对应的本地文件
            _flush_locked()
            _data = None
        elif _current_size is None and _data is not None:
            # 校准前可能只加载了基准文件，需要按当前尺寸重新合并
            _data = None
        _current_size = size

        if client_width == REFERENCE_WIDTH and client_height == REFERENCE_HEIGHT:
            _calib = {
                'sx': 1.0, 'sy': 1.0, 'ox': 0.0, 'oy': 0.0,
                'client_width': client_width, 'client_height': client_height,
                'residual': 0.0, 'anchors': 0,
            }
            return _calib

        # 已有同尺寸且用锚点校准过的结果
        try:
            with open(_calib_path(), 'r', encoding='utf-8') as f:
                saved = json.load(f)
            if (saved.get('client_width') == client_width and
                    saved.get('client_height') == client_height and
                    saved.get('anchors', 0) >= 2):
                _calib = saved
                logger.info(f"[坐标] 使用已保存校准: sx={saved['sx']:.4f} "
                            f"sy={saved['sy']:.4f}")
                return _calib
        except Exception:
            pass

        anchors = _load().get('anchors', {})
        points = []
        if match_fn:
            for name in ANCHOR_ELEMENTS:
                ref = anchors.get(name)
                if not ref:
                    continue
                cur = match_fn(name)
                if cur:
                    points.append((float(ref['x']), float(ref['y']),
                                   float(cur[0]), float(cur[1])))

        if len(points) >= 2:
            sx, sy, ox, oy, residual = _solve_scale_offset(points)
            _calib = {
                'sx': sx, 'sy': sy, 'ox': ox, 'oy': oy,
                'client_width': client_width, 'client_height': client_height,
                'residual': residual, 'anchors': len(points),
            }
            _save_calib(_calib)
            logger.info(f'[坐标] 锚点校准完成: sx={sx:.4f} sy={sy:.4f} '
                        f'offset=({ox:.1f},{oy:.1f}) 残差={residual:.1f}px')
            if residual > 20:
                logger.warning('[坐标] 校准残差较大，UI 缩放可能不是线性变化，请留意坐标准确性')
            return _calib

        # 锚点不足：临时按客户区尺寸缩放（不保存，下次继续尝试锚点）
        _calib = {
            'sx': client_width / REFERENCE_WIDTH,
            'sy': client_height / REFERENCE_HEIGHT,
            'ox': 0.0, 'oy': 0.0,
            'client_width': client_width, 'client_height': client_height,
            'residual': -1.0, 'anchors': len(points),
        }
        logger.warning(f'[坐标] 锚点不足({len(points)}/2)，临时按客户区尺寸缩放 '
                       f'sx={_calib["sx"]:.4f} sy={_calib["sy"]:.4f}')
        return _calib


def is_reference_size():
    """当前是否为参考分辨率（锚点只允许在参考分辨率下更新）"""
    return _current_size is None or _current_size == (REFERENCE_WIDTH, REFERENCE_HEIGHT)


def reference_to_client(rx, ry):
    c = _get_calib()
    return rx * c['sx'] + c['ox'], ry * c['sy'] + c['oy']


def client_to_reference(cx, cy):
    c = _get_calib()
    sx = c['sx'] or 1.0
    sy = c['sy'] or 1.0
    return (cx - c['ox']) / sx, (cy - c['oy']) / sy


# ── 记录与查找 ──

def _accept(entry, rx, ry, score):
    """决定是否用新样本更新已有坐标（防止 0.7 误匹配把坐标带偏）"""
    if entry is None:
        return True
    dx = entry.get('x', 0) - rx
    dy = entry.get('y', 0) - ry
    dist = (dx * dx + dy * dy) ** 0.5
    if dist <= 8:
        return True
    if score >= 0.8:
        return True
    if score > entry.get('score', 0) + 0.02:
        return True
    return False


def is_anchor(element):
    return _element_name(element) in ANCHOR_ELEMENTS


def record(element, score, client_x, client_y):
    """记录点击目标的模板中心（客户区坐标），换算为参考坐标保存"""
    if _context is None:
        return
    with _lock:
        data = _load()
        rx, ry = client_to_reference(float(client_x), float(client_y))
        key = context_key(element)
        entry = data['elements'].get(key)

        if _accept(entry, rx, ry, score):
            if entry is None:
                data['elements'][key] = {
                    'x': round(rx, 2), 'y': round(ry, 2),
                    'score': round(float(score), 4), 'samples': 1,
                    'updated': time.strftime('%Y-%m-%d %H:%M:%S'),
                }
            else:
                entry['x'] = round(entry['x'] * 0.7 + rx * 0.3, 2)
                entry['y'] = round(entry['y'] * 0.7 + ry * 0.3, 2)
                entry['score'] = round(max(entry.get('score', 0), score), 4)
                entry['samples'] = entry.get('samples', 0) + 1
                entry['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
            _mark_dirty()


def record_anchor(element, score, client_x, client_y):
    """更新锚点坐标（用于跨机器校准，不要求点击上下文）"""
    name = _element_name(element)
    if name not in ANCHOR_ELEMENTS:
        return
    # 锚点是校准基准，只在参考分辨率下更新，避免非参考布局反向污染
    if not is_reference_size():
        return
    with _lock:
        data = _load()
        rx, ry = client_to_reference(float(client_x), float(client_y))
        anchors = data.setdefault('anchors', {})
        a = anchors.get(name)
        if a is None or score >= a.get('score', 0):
            anchors[name] = {
                'x': round(rx, 2), 'y': round(ry, 2),
                'score': round(float(score), 4),
            }
            _mark_dirty()


def lookup(element):
    """按上下文查找参考坐标，返回 (x, y) 或 None"""
    data = _load()
    name = _element_name(element)

    keys = [context_key(element)]
    if _context is not None:
        module, _step = _context
        keys.append(f'{module}/{name}')
    keys.append(name)

    for k in keys:
        entry = data['elements'].get(k)
        if entry:
            return entry['x'], entry['y']
    return None


# ── 保底计数 ──

def reset_fallback_counter():
    global _fallback_count
    _fallback_count = 0


def add_fallback():
    global _fallback_count
    _fallback_count += 1
    return _fallback_count


def fallback_count():
    return _fallback_count


# ── 诊断截图 ──

def save_diagnostic(img, tag='fallback'):
    try:
        d = _log_dir()
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f'{tag}_{time.strftime("%Y%m%d_%H%M%S")}.png')
        img.save(path)
        logger.error(f'[坐标] 已保存诊断截图: {path}')
    except Exception as e:
        logger.warning(f'[坐标] 保存诊断截图失败: {e}')
