import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# 测试使用每轮独立的隔离数据集目录，避免污染真实业务演示数据或残留活动版本
TEST_DATASETS_ROOT = (ROOT / "data" / "datasets" / "_pytest_runs" /
                      f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}")
TEST_DATASETS_ROOT.mkdir(parents=True, exist_ok=True)
os.environ["DECISIONFLOW_DATASETS_ROOT"] = str(TEST_DATASETS_ROOT)
