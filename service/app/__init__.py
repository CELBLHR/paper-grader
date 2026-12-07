# -*- coding: utf-8 -*-
"""参赛论文批改服务 · 应用包。

在这里一次性把 `config/` 加入 sys.path，包内任何模块都可以直接 `import paths`，
不必各自推算目录层级。
"""

import sys
from pathlib import Path

_CONFIG = Path(__file__).resolve().parents[2] / "config"
if str(_CONFIG) not in sys.path:
    sys.path.insert(0, str(_CONFIG))

__version__ = "0.1.0"
