"""HM8 凭证引用模式单测（纯内存，不依赖 DB）：引用形态判定与 $ENV:/字面量/旧形态解析。"""
from __future__ import annotations

import asyncio

from infra.credentials import is_credential_reference, resolve_credential, resolve_env_ref


def test_is_credential_reference_forms():
    assert is_credential_reference("$ENV:NOVA_KEY")
    assert is_credential_reference("$REF:tenant_webhook_hmac")
    assert not is_credential_reference("NOVA_KEY")  # 旧形态裸名是引用但不是显式前缀——判定仅限显式
    assert not is_credential_reference("plain-value")
    assert not is_credential_reference(123)


def test_resolve_env_ref(monkeypatch):
    monkeypatch.setenv("NOVA_TEST_CRED", "s3cr3t")
    assert resolve_env_ref("$ENV:NOVA_TEST_CRED") == "s3cr3t"
    assert resolve_env_ref("$ENV:NOVA_NOT_SET_XYZ") is None  # fail-closed：缺失即 None
    assert resolve_env_ref("not-a-ref") is None  # 同步版只支持 $ENV:


def test_resolve_credential_env_and_legacy(monkeypatch):
    monkeypatch.setenv("NOVA_TEST_CRED", "v1")
    # 显式 $ENV:
    assert asyncio.run(resolve_credential("$ENV:NOVA_TEST_CRED", 1)) == "v1"
    # 旧形态：裸大写环境变量名 = $ENV: 语义
    assert asyncio.run(resolve_credential("NOVA_TEST_CRED", 1)) == "v1"
    assert asyncio.run(resolve_credential("NOVA_NOT_SET_XYZ", 1)) is None
    # 非凭证形态字面量透传（本函数只对凭证字段调用）
    assert asyncio.run(resolve_credential("literal-value", 1)) == "literal-value"
    assert asyncio.run(resolve_credential("", 1)) is None


def test_resolve_credential_no_caching(monkeypatch):
    """轮换语义：同一引用两次解析取实时值（不缓存即热更新）。"""
    monkeypatch.setenv("NOVA_ROTATE_KEY", "old")
    assert asyncio.run(resolve_credential("$ENV:NOVA_ROTATE_KEY", 1)) == "old"
    monkeypatch.setenv("NOVA_ROTATE_KEY", "new")
    assert asyncio.run(resolve_credential("$ENV:NOVA_ROTATE_KEY", 1)) == "new"
