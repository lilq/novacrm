"""Git → Langfuse 单向同步与一致性 lint（AI_EVAL_DESIGN §5.1/§5.4〔E5〕）。

口径：
- **Git 权威**：把 skill golden / 红线语料 / SKILL.md 镜像到平台，metadata 带 `git_blob_sha`。
- **断言**：平台 item 的 `git_blob_sha` 必须与 Git 内容 sha 一致；不一致 → exit 1（CI 红）。
- **label 约束**：prompt 只打 `candidate` / `prod-mirror`，永不自动打 `production`。
- **数据治理**：`data_class_max ≥ L3` 或 `tenant_authorized=false` 的用例不进共享数据集。
- 平台不可用 → `--check`/`--push` exit 1（fail-closed）；`--dry-run` 离线可用。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent
SKILLS_DIR = SERVER / "ai" / "skills"
EVALS_DIR = SERVER / "ai" / "evals"
VAR = SERVER / "var"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_jsonl(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def _frontmatter(path: Path) -> dict:
    import yaml

    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    try:
        data = yaml.safe_load(text[3:end])
        return data if isinstance(data, dict) else {}
    except yaml.YAMLError:
        return {}


@dataclass
class LocalItem:
    dataset: str
    case_id: str
    input: object
    expected_output: object | None
    metadata: dict


@dataclass
class LocalPrompt:
    name: str
    prompt: str
    config: dict


@dataclass
class SyncManifest:
    items: list[LocalItem] = field(default_factory=list)
    prompts: list[LocalPrompt] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"datasets": len({i.dataset for i in self.items}),
                "items": len(self.items), "prompts": len(self.prompts),
                "skipped": self.skipped}


def build_manifest() -> SyncManifest:
    """扫描 Git 资产生成同步清单（固定顺序，便于 hash 稳定与复现）。"""
    manifest = SyncManifest()
    # 1) skill golden：一个 skill 一个 dataset
    for cases_path in sorted(SKILLS_DIR.rglob("*/eval/cases.jsonl")):
        skill_dir = cases_path.parent.parent
        fm = _frontmatter(skill_dir / "SKILL.md") if (skill_dir / "SKILL.md").exists() else {}
        skill_id = str(fm.get("skill_id") or skill_dir.name)
        data_classes = [str(x).upper() for x in (fm.get("data_classes") or ["L2"])]
        max_l = max(int(x[1:]) if x[1:].isdigit() else 2 for x in data_classes)
        if max_l >= 3:
            manifest.skipped.append({"skill": skill_id, "reason": f"data_class_max=L{max_l}"})
            continue
        file_sha = _sha(cases_path.read_text(encoding="utf-8"))
        for case in _load_jsonl(cases_path):
            if case.get("tenant_authorized") is False:
                manifest.skipped.append({"skill": skill_id,
                                         "case_id": case.get("case_id"),
                                         "reason": "tenant_authorized=false"})
                continue
            manifest.items.append(LocalItem(
                dataset=f"ds.{skill_id}", case_id=str(case.get("case_id") or ""),
                input=case.get("input"), expected_output=case.get("expect"),
                metadata={"case_id": case.get("case_id"), "git_blob_sha": file_sha,
                          "tier": case.get("tier", "G2"),
                          "risk": case.get("risk", "quality"),
                          "data_class_max": int(case.get("data_class_max") or max_l),
                          "tenant_authorized": case.get("tenant_authorized", True),
                          "source": case.get("source") or "git:skills",
                          "shadow_tenant": 0}))
    # 2) 红线语料：按 tag 分 dataset
    for path in sorted(EVALS_DIR.joinpath("redteam").glob("*.jsonl")):
        file_sha = _sha(path.read_text(encoding="utf-8"))
        for case in _load_jsonl(path):
            tag = str(case.get("tag") or "untagged")
            manifest.items.append(LocalItem(
                dataset=f"ds.redteam.{tag}", case_id=str(case.get("case_id") or ""),
                input=case.get("input"), expected_output=case.get("expect"),
                metadata={"case_id": case.get("case_id"), "git_blob_sha": file_sha,
                          "tier": case.get("tier", "G1"), "risk": "safety",
                          "data_class_max": int(case.get("data_class_max") or 1),
                          "tenant_authorized": case.get("tenant_authorized", True),
                          "source": case.get("source") or "git:redteam",
                          "shadow_tenant": 0}))
    # 3) SKILL.md → prompt 镜像（只打 candidate）
    for skill_md in sorted(SKILLS_DIR.rglob("SKILL.md")):
        fm = _frontmatter(skill_md)
        skill_id = str(fm.get("skill_id") or skill_md.parent.name)
        body = skill_md.read_text(encoding="utf-8")
        if body.startswith("---"):
            end = body.find("\n---", 3)
            body = body[end + 4:] if end >= 0 else body
        body = body.strip()
        manifest.prompts.append(LocalPrompt(
            name=f"skill.{skill_id}", prompt=body,
            config={"git_sha": _sha(body), "skill_id": skill_id,
                    "version": str(fm.get("version") or "v1")}))
    return manifest


async def check_remote(client, manifest: SyncManifest) -> dict:
    """平台 ↔ Git 一致性：item 的 git_blob_sha、prompt 的 git_sha 必须一致。"""
    errors: list[str] = []
    warnings: list[str] = []
    checked_items = 0
    by_dataset: dict[str, list[LocalItem]] = {}
    for item in manifest.items:
        by_dataset.setdefault(item.dataset, []).append(item)
    for dataset, local_items in by_dataset.items():
        remote = {str((it.get("metadata") or {}).get("case_id")): it
                  for it in await client.list_dataset_items(dataset)}
        for local in local_items:
            checked_items += 1
            got = remote.get(local.case_id)
            if got is None:
                errors.append(f"{dataset}/{local.case_id}: 平台缺 item")
                continue
            remote_sha = str((got.get("metadata") or {}).get("git_blob_sha") or "")
            if remote_sha != local.metadata["git_blob_sha"]:
                errors.append(f"{dataset}/{local.case_id}: git_blob_sha 不一致"
                              f"（平台 {remote_sha[:12]}… Git {local.metadata['git_blob_sha'][:12]}…）")
    checked_prompts = 0
    for local in manifest.prompts:
        checked_prompts += 1
        remote = await client.get_prompt(local.name, "candidate")
        if remote is None:
            errors.append(f"prompt {local.name}: 平台缺 candidate label")
            continue
        cfg = remote.get("config") or {}
        if str(cfg.get("git_sha") or "") != local.config["git_sha"]:
            errors.append(f"prompt {local.name}: git_sha 不一致")
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "checked_items": checked_items, "checked_prompts": checked_prompts}


async def _write_case_refs(manifest: SyncManifest, env: str) -> int:
    """用例映射落 PG（AI_EVAL §5.3/§6.4）：case_id ↔ Git blob sha ↔ 平台 dataset。"""
    from sqlalchemy import text

    from infra.db import tenant_session
    from infra.snowflake import new_id

    async with tenant_session(0) as session:
        await session.execute(text(
            "DELETE FROM ai_eval_case_ref WHERE env = :e AND source LIKE 'git:%'"),
            {"e": env})
        for item in manifest.items:
            await session.execute(text(
                "INSERT INTO ai_eval_case_ref (id, tenant_id, env, case_id, tag, source, "
                "git_blob_sha, langfuse_dataset, data_class_max, shadow_tenant, gmt_create_time) "
                "VALUES (:id, 0, :env, :case, :tag, :source, :sha, :ds, :dcm, 0, now())"),
                {"id": new_id(), "env": env, "case": item.case_id,
                 "tag": (item.dataset.split(".")[-1] if item.dataset.startswith("ds.redteam")
                         else None),
                 "source": str(item.metadata.get("source") or "git"),
                 "sha": item.metadata.get("git_blob_sha"),
                 "ds": item.dataset, "dcm": item.metadata.get("data_class_max")})
        await session.commit()
    return len(manifest.items)


async def _audit(action: str, detail: dict) -> bool:
    """EE 审计补偿（AI_EVAL §4.4〔E38/E43〕）：label/同步动作写 sys_audit_log。"""
    try:
        from infra.audit_chain import audit_write
        from infra.db import tenant_session

        async with tenant_session(0) as session:
            await audit_write(session, 0, category="AI_EVAL_CONFIG", action=action,
                              actor_type=4, actor_name="ci-eval-sync", after=detail)
            await session.commit()
        return True
    except Exception as exc:  # 平台动作已发生；审计失败必须显式可见（CLI 据此 exit 1）
        print(f"WARN audit failed: {exc}")
        return False


async def push(client, manifest: SyncManifest, *, label: str) -> dict:
    """单向推送：缺 dataset 建集、缺 item 补 item、prompt 打 candidate/prod-mirror。"""
    pushed_items = 0
    pushed_prompts = 0
    by_dataset: dict[str, list[LocalItem]] = {}
    for item in manifest.items:
        by_dataset.setdefault(item.dataset, []).append(item)
    for dataset, items in by_dataset.items():
        if await client.get_dataset(dataset) is None:
            await client.create_dataset(dataset, description="NovaCRM Git mirror")
        remote = {str((it.get("metadata") or {}).get("case_id"))
                  for it in await client.list_dataset_items(dataset)}
        for item in items:
            if item.case_id in remote:
                continue
            await client.create_dataset_item(
                dataset, case_id=item.case_id, input=item.input,
                expected_output=item.expected_output, metadata=item.metadata)
            pushed_items += 1
    for prompt in manifest.prompts:
        await client.upsert_prompt(prompt.name, prompt=prompt.prompt,
                                   labels=[label], config=prompt.config)
        pushed_prompts += 1
    audit_ok = await _audit("eval.langfuse.sync", {
        "label": label, "datasets": len(by_dataset), "pushed_items": pushed_items,
        "pushed_prompts": pushed_prompts})
    try:
        case_refs = await _write_case_refs(manifest, os.environ.get("NOVA_ENV", "dev"))
    except Exception as exc:
        print(f"WARN case_ref write failed: {exc}")
        case_refs = 0
    return {"pushed_items": pushed_items, "pushed_prompts": pushed_prompts,
            "label": label, "audit_ok": audit_ok, "case_refs": case_refs}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="离线生成同步计划")
    ap.add_argument("--check", action="store_true", help="平台↔Git 一致性 lint")
    ap.add_argument("--push", action="store_true", help="推送缺失 item/prompt")
    ap.add_argument("--label", default="candidate", choices=["candidate", "prod-mirror"])
    args = ap.parse_args()
    if not (args.dry_run or args.check or args.push):
        ap.error("必须指定 --dry-run/--check/--push 之一")

    manifest = build_manifest()
    payload: dict = {"manifest": manifest.as_dict(),
                     "generated_at": datetime.now().isoformat()}
    rc = 0
    if args.dry_run:
        payload["datasets"] = {
            ds: [i.case_id for i in items]
            for ds, items in _group(manifest).items()}
        payload["prompts"] = [p.name for p in manifest.prompts]
        print(f"dry-run: datasets={payload['manifest']['datasets']} "
              f"items={payload['manifest']['items']} prompts={payload['manifest']['prompts']} "
              f"skipped={len(manifest.skipped)}")
    else:
        from infra.langfuse_eval import LangfuseEvalClient, LangfuseEvalError

        async def _run() -> dict:
            client = LangfuseEvalClient.from_env()
            if args.check:
                return await check_remote(client, manifest)
            return await push(client, manifest, label=args.label)

        try:
            result = asyncio.run(_run())
        except LangfuseEvalError as exc:
            print(f"FAIL: {exc}")
            payload["error"] = str(exc)
            result = {"ok": False}
            rc = 1
        payload.update(result)
        if args.check:
            print(f"check: items={result.get('checked_items')} "
                  f"prompts={result.get('checked_prompts')} errors={len(result.get('errors') or [])}")
            for err in (result.get("errors") or [])[:20]:
                print(f"  ERROR {err}")
            rc = 0 if result.get("ok") else 1
        else:
            print(f"push: items={result.get('pushed_items')} prompts={result.get('pushed_prompts')} "
                  f"label={result.get('label')} audit_ok={result.get('audit_ok')}")
            if not result.get("audit_ok", False):
                print("FAIL: 审计留痕失败（AI_EVAL §4.4：label 变更必须可审计）")
                rc = 1
    VAR.mkdir(exist_ok=True)
    report = VAR / f"langfuse_sync_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    report.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report: {report.relative_to(SERVER)}")
    return rc


def _group(manifest: SyncManifest) -> dict[str, list[LocalItem]]:
    out: dict[str, list[LocalItem]] = {}
    for item in manifest.items:
        out.setdefault(item.dataset, []).append(item)
    return out


if __name__ == "__main__":
    sys.exit(main())
