# -*- coding: utf-8 -*-
"""团队批改的状态机。

设计原则：
  1. **状态只由这张表定义**，任何代码想改状态都必须过 `can_transition()`；
  2. **每个状态都是可恢复的**——进程崩了，扫一遍 status 就知道从哪继续；
  3. **失败是显式的**：`failed` 不会自动变回成功，必须有人/流程明确重试；
  4. **`edited` 不是终点**：人工改分后必须重新校验，否则"算得平"这条保证就断了。

流转（主线）：
    discovered → gated → converted → graded → normalized → verified → rendered → done
                                  ↑                                    │
                                  └──────────── failed ←───────────────┘
                                                edited（人工改分后回 verified）

异常终态：invalid（跳过并记因）、missing（无报告）
"""

# 主线顺序（仅用于展示与排序，不用于判定）
MAINLINE = [
    "discovered", "gated", "converted", "graded",
    "normalized", "verified", "rendered", "done",
]

# 允许的流转。键为当前状态，值为可达状态集合。
TRANSITIONS = {
    "discovered": {"gated", "invalid", "missing"},
    "gated":      {"converted", "failed", "invalid", "missing", "discovered"},  # discovered: 回退改选择
    "converted":  {"graded", "failed", "invalid"},
    "graded":     {"normalized", "failed"},
    "normalized": {"verified", "failed"},
    "verified":   {"rendered", "edited", "failed"},
    "rendered":   {"done", "edited"},
    "done":       {"edited"},          # 允许事后人工改分（改完必须重新校验）
    "edited":     {"verified", "failed"},
    "failed":     {"converted", "gated", "invalid"},   # 归一化失败→gated；批改失败→converted
    # 终态
    "invalid":    set(),
    "missing":    set(),
}

# 会占用 worker 的状态（用于回收僵死认领）
WORKING = {"converted", "graded", "normalized", "rendered"}

# 视为"已出结果"的状态，UI 上显示分数
HAS_SCORE = {"verified", "rendered", "done", "edited"}

# 需要人看一眼的状态
NEEDS_HUMAN = {"invalid", "missing", "failed"}

LABELS = {
    "discovered": "已识别",
    "gated": "待批改",
    "converted": "已归一化",
    "graded": "已批改",
    "normalized": "已标准化",
    "verified": "已校验",
    "rendered": "已出PDF",
    "done": "完成",
    "edited": "人工改分",
    "failed": "失败",
    "invalid": "无效",
    "missing": "缺报告",
}


class TransitionError(ValueError):
    """非法状态流转。"""

    def __init__(self, frm, to):
        super().__init__(f"不允许的状态流转：{frm} → {to}")
        self.frm, self.to = frm, to


def can_transition(frm: str, to: str) -> bool:
    return to in TRANSITIONS.get(frm, set())


def require(frm: str, to: str) -> None:
    if not can_transition(frm, to):
        raise TransitionError(frm, to)


def next_actions(status: str) -> list:
    """给界面用：这个状态下可以做什么。"""
    return sorted(TRANSITIONS.get(status, set()))


def is_terminal(status: str) -> bool:
    return not TRANSITIONS.get(status)


def label(status: str) -> str:
    return LABELS.get(status, status)
