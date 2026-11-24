"""ORM 映射完整性：凡是继承了 TenantMixin/AuditMixin 的模型类必须同时继承 Base。

I7 两次出现「class X(TenantMixin, AuditMixin)」漏写 Base 的疏忽（CollisionRequest / PerfTarget）——
类不会被 SQLAlchemy 映射，实例化时报「takes no arguments」，直到 E2E 才暴露。本用例把它前移到单测。"""
from __future__ import annotations

import importlib
import pkgutil


def test_all_mixin_models_are_mapped():
    import infra.db as db
    import modules

    bad = []
    for mod_info in pkgutil.walk_packages(modules.__path__, "modules."):
        mod = importlib.import_module(mod_info.name)
        for name in dir(mod):
            obj = getattr(mod, name)
            if not isinstance(obj, type) or obj.__module__ != mod.__name__:
                continue
            mixes = issubclass(obj, db.TenantMixin) or issubclass(obj, db.AuditMixin)
            if mixes and db.Base not in obj.__mro__:
                bad.append(f"{mod.__name__}.{name}")
    assert not bad, f"模型类继承 mixin 却未继承 Base（不会被映射）：{bad}"
