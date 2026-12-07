from tasks.daily_tasks import DAILY_TASKS
from tasks.huantong_tasks import HUANTONG_TASKS
from tasks.fenzheng_tasks import FENZHENG_TASKS
from tasks.guitu_tasks import create_guitu_tasks
from tasks.kuangqu_tasks import KUANGQU_TASKS
from tasks.juzhen_tasks import JUZHEN_TASKS
from tasks.hanjing_tasks import HANJING_TASKS
from tasks.story_tasks import STORY_TASKS

TASK_MODULES = {
    '日常任务': {'tasks': DAILY_TASKS},
    '幻痛囚笼': {'tasks': HUANTONG_TASKS},
    '纷争战区': {'tasks': FENZHENG_TASKS},
    '矿区': {'tasks': KUANGQU_TASKS},
    '矩阵循生': {'tasks': JUZHEN_TASKS},
    '寒境曙光': {'tasks': HANJING_TASKS},
    # 任务列表在开始运行时构建（需先询问邀请码是否已复制）
    '归途之旅': {'tasks': create_guitu_tasks},
    '剧情速通': {'tasks': STORY_TASKS},
}

DEFAULT_MODULE = next(iter(TASK_MODULES))

# 暂不支持后台模式的模块（当前全部模块均支持；保留该集合以便将来扩展）
BACKGROUND_INCOMPATIBLE = set()
