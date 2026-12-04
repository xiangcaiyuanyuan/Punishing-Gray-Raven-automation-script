from tasks.daily_tasks import DAILY_TASKS
from tasks.huantong_tasks import HUANTONG_TASKS
from tasks.fenzheng_tasks import FENZHENG_TASKS
from tasks.guitu_tasks import GUITU_TASKS
from tasks.kuangqu_tasks import KUANGQU_TASKS
from tasks.juzhen_tasks import JUZHEN_TASKS
from tasks.hanjing_tasks import HANJING_TASKS

TASK_MODULES = {
    '日常任务': {'tasks': DAILY_TASKS},
    '幻痛囚笼': {'tasks': HUANTONG_TASKS},
    '纷争战区': {'tasks': FENZHENG_TASKS},
    '矿区': {'tasks': KUANGQU_TASKS},
    '矩阵循生': {'tasks': JUZHEN_TASKS},
    '寒境曙光': {'tasks': HANJING_TASKS},
    '归途之旅': {'tasks': GUITU_TASKS},
}

DEFAULT_MODULE = next(iter(TASK_MODULES))
