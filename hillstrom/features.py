"""兼容冻结 joblib 反序列化的顶层模块别名。

冻结模型由研究仓库 src/features.py 中的 FeatureBuilder 类序列化；
本产品仓库提供等价的独立实现 engine.features.FeatureBuilderA，
通过此别名确保运行时不依赖研究仓库源码。
"""
from engine.features import (  # noqa: F401
    FeatureBuilderA as FeatureBuilder,
    assert_no_target_leakage,
    build_interaction_design,
    normalize_categories,
)
