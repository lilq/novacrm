"""语音转写与结构化纪要（I6；P21 拜访语音/会议——验收：语音 5 分钟 → 结构化纪要 + 任务）。

- asr 路由档（AI_DESIGN §8.1）：FunASR/faster-whisper 自托管优先；云 ASR 仅商业例外
  （租户显式 ff_asr + 音频不留存）——本实现先自托管链路，云 ASR 不在默认路径（〔D44〕同款方向约束：
  asr 不可用 → 任务挂起 pending_asr，不外发云端）。
- 转写执行体：NOVA_ASR_URL（FunASR/faster-whisper-server OpenAI 兼容 /audio/transcriptions）
  或本地 faster-whisper（懒加载，CPU 小模型 base；file-worker 解析容器内）。
- 纪要：LLM 结构化（要点/客户承诺/风险/下一步）→ 跟进记录 + 任务生成（低置信人工兜底同招标抽取口径）。
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import storage
from infra.llm_gateway import LlmUnavailable, chat_completion
from infra.snowflake import new_id
from modules.kb.models import SysFile

log = logging.getLogger("nova.voice")
ENDPOINT_ID = "ep_qwen3_8b_local_dev"
MAX_NOTE_CHARS = 6000


def _asr_transcribe(raw: bytes, file_name: str) -> str:
    """自托管 ASR：优先 NOVA_ASR_URL（OpenAI 兼容）→ 本地 faster-whisper（懒加载）。不可用抛 RuntimeError。"""
    url = os.environ.get("NOVA_ASR_URL", "")
    if url:
        import httpx
        resp = httpx.post(url, files={"file": (file_name or "audio.wav", raw)},
                          data={"model": os.environ.get("NOVA_ASR_MODEL", "sensevoice")},
                          timeout=300)
        resp.raise_for_status()
        data = resp.json()
        return data.get("text") or data.get("transcript") or ""
    # 本地 faster-whisper（file-worker 容器内；CPU base 模型）
    try:
        from faster_whisper import WhisperModel  # manifest 登记（I6，MIT）
    except ImportError as exc:
        raise RuntimeError(f"ASR 不可用：NOVA_ASR_URL 未配置且 faster-whisper 未安装（{exc}）——任务挂起，不外发云端") from exc
    model = WhisperModel(os.environ.get("NOVA_ASR_LOCAL_MODEL", "base"),
                         device="cpu", compute_type="int8")
    tmp = io.BytesIO(raw)
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=f"-{file_name or 'audio.wav'}", delete=False) as f:
        f.write(raw)
        path = f.name
    try:
        segments, _info = model.transcribe(path, language="zh", vad_filter=True)
        return "".join(seg.text for seg in segments).strip()
    finally:
        os.unlink(path)


def _summarize_prompt(text: str) -> str:
    return (
        "你是垂直行业销售助理。把下面的拜访/会议语音转写稿整理成结构化纪要，严格输出 JSON：\n"
        "{\"summary\": \"一句话纪要\", \"points\": [\"要点\"], \"commitment\": \"客户承诺（无则null）\", "
        "\"risks\": [\"风险\"], \"next_step\": \"下一步行动建议\", \"task_title\": \"建议生成的任务标题（无则null）\", "
        "\"task_deadline\": \"任务截止（ISO8601，无则null）\"}。\n\n"
        f"转写稿（截断）：\n{text[:MAX_NOTE_CHARS]}"
    )


async def transcribe_and_summarize(session: AsyncSession, tenant_id: int, file_id: int,
                                   ref_type: str | None = None, ref_id: str | None = None) -> dict:
    """worker 任务执行体：转写 → 纪要 → 跟进 + 任务。返回给 worker 记录用。"""
    sf = (await session.execute(
        select(SysFile).where(SysFile.id == file_id, SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if sf is None:
        return {"ok": False, "reason": "file 不存在"}
    raw = storage.get_object_raw(sf.storage_key or f"local:{sf.storage_path}")
    if raw is None:
        return {"ok": False, "reason": "音频不可读"}

    try:
        text = _asr_transcribe(raw, sf.file_name)
    except RuntimeError as exc:
        sf.scan_detail = {**(sf.scan_detail or {}), "asr": str(exc)}
        session.add(sf)
        return {"ok": False, "pending_asr": True, "reason": str(exc)}  # 挂起不落云（方向约束）
    if not text:
        sf.scan_detail = {**(sf.scan_detail or {}), "asr": "转写为空（静音/不支持格式）"}
        session.add(sf)
        return {"ok": False, "pending_asr": True, "reason": "转写为空"}

    note: dict = {"transcript_chars": len(text)}
    try:
        result = await chat_completion(
            tenant_id=tenant_id, endpoint_id=ENDPOINT_ID, agent_id="a3_project", skill_version="v1",
            system="你是销售纪要整理器：只输出 JSON，不编造转写稿没有的内容。",
            user_content=_summarize_prompt(text), response_json=True, max_tokens=1200, temperature=0.2)
        m = re.search(r"\{.*\}", result.content or "", re.S)
        note.update(json.loads(m.group(0)) if m else {})
        note["usage"] = {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}
    except LlmUnavailable as exc:
        note["summary"] = text[:500]  # LLM 不可用：原文前 500 字兜底成纪要
        note["degraded"] = True
        note["reason"] = str(exc)

    # 跟进 + 任务（挂到关联对象：ref_type=opp → 商机时间线；否则商机占位 0 不可行——挂 creator）
    from modules.crm.models import CrmActivity, CrmTask
    content = f"【语音纪要】{note.get('summary') or ''}\n" + "\n".join(f"· {p}" for p in (note.get("points") or [])[:8])
    activity = CrmActivity(
        id=new_id(), tenant_id=tenant_id, activity_type=3,
        activity_type_id=int(ref_id) if ref_type == "opp" and ref_id else 0,
        category="voice_note",
        content=content[:4000], related_ids={"voice_file": str(file_id)},
        creator_id=sf.creator_id, creator_name=sf.creator_name,
        gmt_create_time=datetime.now(UTC))
    session.add(activity)
    task_id = None
    if note.get("task_title"):
        deadline = None
        if note.get("task_deadline"):
            try:
                deadline = datetime.fromisoformat(str(note["task_deadline"]).replace("Z", "+00:00"))
            except ValueError:
                pass
        task = CrmTask(
            id=new_id(), tenant_id=tenant_id, title=note["task_title"][:255],
            owner_user_id=sf.creator_id or 0, deadline=deadline,
            related={"obj_type": ref_type or "visit", "obj_id": ref_id or None, "source": "voice_note"},
            status=0, creator_id=sf.creator_id, creator_name=sf.creator_name,
            gmt_create_time=datetime.now(UTC))
        session.add(task)
        task_id = str(task.id)
    sf.scan_detail = {**(sf.scan_detail or {}), "note_done": True}
    session.add(sf)
    return {"ok": True, "activity_id": str(activity.id), "task_id": task_id,
            "summary": note.get("summary"), "transcript_chars": len(text)}
