"""语音转写与结构化纪要（I6；P21 拜访语音/会议——验收：语音 5 分钟 → 结构化纪要 + 任务）。

- asr 路由档（AI_DESIGN §8.1）：FunASR/faster-whisper 自托管优先；云 ASR 仅商业例外
  （租户显式 ff_asr + 音频不留存）——本实现先自托管链路，云 ASR 不在默认路径（〔D44〕同款方向约束：
  asr 不可用 → 任务挂起 pending_asr，不外发云端）。
- 转写执行体：NOVA_ASR_URL（FunASR/faster-whisper-server OpenAI 兼容 /audio/transcriptions）
  或本地 faster-whisper（模型只从本地模型库发现，禁触网下载）。
- 纪要：LLM 结构化（要点/承诺/风险/下一步/任务建议）→ 跟进时间线 + 任务生成；LLM 不可用降级为
  转写原文前 500 字。
- 挂起重试：ASR 不可用时记 scan_detail.asr.status=pending，由 scheduler 定时重试（上限 5 次）。
"""
from __future__ import annotations

import asyncio
import glob
import logging
import os
import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import storage
from infra.llm_gateway import LlmUnavailable
from infra.llm_json import parse_json_object
from infra.snowflake import new_id
from modules.kb.models import SysFile
from infra.model_call import call_model

log = logging.getLogger("nova.voice")


def transcribe_audio(raw: bytes, file_name: str) -> tuple[str, str | None, list[dict] | None]:
    """公开的 ASR 入口（语音 Agent 复用；内部实现与拜访纪要同源，云 ASR 不在默认路径）。"""
    return _asr_transcribe(raw, file_name)
ROUTE_KEY = "doc.long"  # A-04：纪要整理（生产代码只引用路由键）
MAX_NOTE_CHARS = 6000
POOL_WAIT_S = 600         # 本地池打满时「排队中」的最长等待（〔D44〕只排队不溢出）
MAX_AUDIO_SECONDS = 1800  # 单条转写时长上限（30 分钟；超出只转前 30 分钟并标注）
ASR_HTTP_TIMEOUT_S = 300
# 挂接对象 → 时间线类型（TECH §4.8：1线索/2客户/3商机）
REF_ACTIVITY_TYPE = {"opp": 3, "customer": 2, "lead": 1}
_whisper = None  # 进程内模型单例（每次转写都重新加载 460MB 权重会把 5 分钟音频拖到数分钟）


def _discover_whisper_model() -> str:
    """离线模型发现（不触网下载——egress 约束同〔D44〕方向）。

    NOVA_ASR_LOCAL_MODEL 指向模型目录或仓库目录优先 → NOVA_MODEL_DIR（容器内 /models）按 HF 缓存
    布局 glob models--Systran--faster-whisper-*/snapshots/*/model.bin → 都没有则报错（任务挂起）。
    此前把开发机的绝对路径硬编码在源码里，换一台机器/容器必然找不到模型。
    """
    def _model_dir(base: str) -> str | None:
        if os.path.isfile(os.path.join(base, "model.bin")):
            return base
        hits = sorted(glob.glob(os.path.join(base, "snapshots", "*", "model.bin")))
        return os.path.dirname(hits[-1]) if hits else None

    named = os.environ.get("NOVA_ASR_LOCAL_MODEL", "")
    if named:
        found = _model_dir(named)
        if found:
            return found
    root = os.environ.get("NOVA_MODEL_DIR", "/models")
    hits = sorted(glob.glob(os.path.join(root, "models--Systran--faster-whisper-*", "snapshots", "*", "model.bin")))
    if hits:
        return os.path.dirname(hits[-1])
    raise RuntimeError(
        "未发现本地 whisper 模型（NOVA_ASR_LOCAL_MODEL 与模型库快照均无 model.bin）——任务挂起，不外发云端")


def _local_model():
    global _whisper
    if _whisper is None:
        try:
            from faster_whisper import WhisperModel  # manifest 登记（I6，MIT）
        except ImportError as exc:
            raise RuntimeError(
                f"ASR 不可用：NOVA_ASR_URL 未配置且 faster-whisper 未安装（{exc}）——任务挂起，不外发云端") from exc
        _whisper = WhisperModel(_discover_whisper_model(), device="cpu", compute_type="int8")
    return _whisper


def _audio_seconds(path: str) -> float | None:
    """时长探测（PyAV；探测失败不阻断转写）。"""
    try:
        import av
        with av.open(path) as container:
            return float(container.duration / av.time_base) if container.duration else None
    except Exception:
        return None


def _asr_transcribe(raw: bytes, file_name: str) -> tuple[str, str | None, list[dict] | None]:
    """自托管 ASR（阻塞，调用方放线程池）。返回 (转写文本, 提示, 说话人分段 | None)。

    C-R02 说话人分离：FunASR runtime 完整形态（响应含 segments/sentences 且带 speaker）→
    提取 [说话人N] 分段；OpenAI 兼容形态与本地 faster-whisper（无分离）→ None（diarization
    显式标记不可用，纪要端如实标注——不推测说话人）。不可用抛 RuntimeError（→ 挂起）。"""
    url = os.environ.get("NOVA_ASR_URL", "")
    if url:
        import httpx
        resp = httpx.post(url, files={"file": (file_name or "audio.wav", raw)},
                          data={"model": os.environ.get("NOVA_ASR_MODEL", "sensevoice")},
                          timeout=ASR_HTTP_TIMEOUT_S)
        resp.raise_for_status()
        data = resp.json()
        text = (data.get("text") or data.get("transcript") or "").strip()
        segments = _speakers_of(data)
        if segments:
            text = _render_diarized(segments) or text
        return text, None, segments

    import tempfile
    model = _local_model()
    with tempfile.NamedTemporaryFile(suffix=f"-{file_name or 'audio.wav'}", delete=False) as f:
        f.write(raw)
        path = f.name
    try:
        note = None
        kwargs: dict = {"language": "zh", "vad_filter": True}
        seconds = _audio_seconds(path)
        if seconds and seconds > MAX_AUDIO_SECONDS:
            kwargs["clip_timestamps"] = f"0,{MAX_AUDIO_SECONDS}"  # 只转前 30 分钟
            note = f"音频时长 {seconds / 60:.0f} 分钟，仅转写前 {MAX_AUDIO_SECONDS // 60} 分钟"
        segments, _info = model.transcribe(path, **kwargs)
        segs = [{"text": seg.text.strip(), "speaker": None, "start": seg.start, "end": seg.end}
                for seg in segments if seg.text.strip()]
        return "".join(s["text"] for s in segs).strip(), note, None  # 本地路径无分离（pyannote 备选未装，登记）
    finally:
        os.unlink(path)


def _speakers_of(data: dict) -> list[dict] | None:
    """FunASR runtime 完整响应 → 说话人分段（无 speaker 字段 = 未分离 → None）。"""
    segs = data.get("segments") or data.get("sentences") or []
    if not isinstance(segs, list) or not segs or not any(
            isinstance(s, dict) and s.get("speaker") is not None for s in segs):
        return None
    return [{"text": str(s.get("text") or "").strip(), "speaker": str(s.get("speaker")),
             "start": s.get("start"), "end": s.get("end")}
            for s in segs if isinstance(s, dict) and str(s.get("text") or "").strip()]


def _render_diarized(segments: list[dict]) -> str | None:
    """说话人分段 → [说话人N] 前缀文本（同说话人连续段合并）。"""
    lines: list[str] = []
    last_spk = None
    for s in segments:
        spk = s.get("speaker")
        if spk != last_spk:
            lines.append(f"\n[说话人{spk}] ")
            last_spk = spk
        lines.append(s["text"])
    out = "".join(lines).strip()
    return out or None


def _summarize_prompt(text: str, skill_body: str | None) -> str:
    """纪要 prompt：C-R02 起以 task.debrief SKILL.md body 为 system（入册化）+ 输出契约固定后缀。

    skill 未注册/加载失败 → 内联兜底 prompt（行为不回退）。"""
    if skill_body:
        system_rules = skill_body
    else:
        system_rules = (
            "你是销售纪要整理器：行动项必须带 quote（转写稿逐字片段≤60字）；"
            "无行动项输出空数组，不编造；未分离说话人时 owner 一律 null。")
    return (
        f"{system_rules}\n\n严格输出 JSON：\n"
        "{\"summary\": \"一句话纪要\", \"points\": [\"要点\"], \"commitment\": \"客户承诺（无则null）\", "
        "\"risks\": [\"风险\"], \"next_step\": \"下一步行动建议\", "
        "\"action_items\": [{\"content\": \"可执行的一句话\", \"owner\": \"说话人/姓名或null\", "
        "\"due\": \"ISO8601或null\", \"quote\": \"转写稿逐字片段≤60字\"}]}。\n\n"
        f"转写稿（截断）：\n{text[:MAX_NOTE_CHARS]}"
    )


def _norm_note(raw: dict | None, text: str) -> dict:
    """纪要归一化：字段类型兜底（模型偶发把数组写成字符串、把 null 写成 "null"）。"""
    def _lines(v) -> list[str]:
        if isinstance(v, str):
            return [x.strip() for x in re.split(r"[;；\n]", v) if x.strip()][:8]
        if isinstance(v, list):
            return [str(x).strip()[:200] for x in v if str(x).strip()][:8]
        return []

    def _text(v) -> str | None:
        if isinstance(v, str) and v.strip() and v.strip().lower() != "null":
            return v.strip()[:500]
        return None

    node = raw or {}
    deadline = _text(node.get("task_deadline"))
    if deadline:
        try:
            datetime.fromisoformat(deadline.replace("Z", "+00:00"))
        except ValueError:
            deadline = None

    def _date(v) -> str | None:
        s = _text(v)
        if not s:
            return None
        try:
            datetime.fromisoformat(s.replace("Z", "+00:00"))
            return s
        except ValueError:
            return None

    items: list[dict] = []
    for it in node.get("action_items") or []:
        if not isinstance(it, dict):
            continue
        content = _text(it.get("content"))
        if not content:
            continue
        items.append({"content": content, "owner": _text(it.get("owner")),
                      "due": _date(it.get("due")), "quote": _text(it.get("quote"))})
    return {
        "summary": _text(node.get("summary")) or "",
        "points": _lines(node.get("points")),
        "commitment": _text(node.get("commitment")),
        "risks": _lines(node.get("risks")),
        "next_step": _text(node.get("next_step")),
        "task_title": _text(node.get("task_title")),
        "task_deadline": deadline,
        "action_items": items[:8],  # 〔MM30〕同族上限口径：单次纪要行动项 ≤8
    }


def _verify_action_items(items: list[dict], transcript: str) -> tuple[list[dict], int]:
    """C-R02 证据闭合：quote 必须在转写稿逐字出现——不合格丢弃并计数（防编造，capture 同思路）。"""
    kept, dropped = [], 0
    for it in items:
        q = (it.get("quote") or "").strip()
        if q and q in transcript:
            kept.append(it)
        elif not q:
            kept.append(it)  # 模型未给 quote：保留 content 但标 quote 未验证（低置信提案）
        else:
            dropped += 1
    return kept, dropped


async def _resolve_ref(session: AsyncSession, tenant_id: int,
                       ref_type: str | None, ref_id: str | None) -> tuple[int, int | None]:
    """挂接对象 → (时间线类型, 对象 ID)。visit 由拜访自身的关联对象推导（商机 > 客户 > 线索）。

    此前非商机引用一律写 activity_type_id=0——时间线上挂一条指向「0 号对象」的孤儿记录。
    """
    if ref_type in REF_ACTIVITY_TYPE and ref_id and str(ref_id).isdigit():
        return REF_ACTIVITY_TYPE[ref_type], int(ref_id)
    if ref_type == "visit" and ref_id and str(ref_id).isdigit():
        from modules.crm.models import CrmVisit
        visit = (await session.execute(
            select(CrmVisit).where(CrmVisit.id == int(ref_id), CrmVisit.tenant_id == tenant_id,
                                   CrmVisit.deleted_at.is_(None)))).scalar_one_or_none()
        if visit is not None:
            if visit.opp_id:
                return 3, visit.opp_id
            if visit.customer_id:
                return 2, visit.customer_id
            if visit.lead_id:
                return 1, visit.lead_id
            return 3, None
    return 0, None


async def transcribe_and_summarize(session: AsyncSession, tenant_id: int, file_id: int,
                                   ref_type: str | None = None, ref_id: str | None = None,
                                   *, skill_body: str | None = None, skill_version: str = "v1",
                                   skill_data_class: int | None = None) -> dict:
    """worker 任务执行体：转写 → 纪要 → 跟进时间线 + 行动项提案数据（C-R02）。

    任务改为提案语义：直接建 CrmTask（I6 行为）升级为 action_items 返回 → worker 组装层
    产 task.create 的 CW Plan（人确认后建任务；GATE-2 后 auto_apply 升 L1）——
    「registry 仍为 CW，Plan 运行时升级」（设计 v2.2 §5.2）。skill_body 由组装层注入
    （modules 禁 import ai：SKILL.md body 经 worker 层读取传入）。"""
    sf = (await session.execute(
        select(SysFile).where(SysFile.id == file_id, SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if sf is None:
        return {"ok": False, "reason": "file 不存在"}
    detail = dict(sf.scan_detail or {})
    if detail.get("note_done"):  # 幂等：重试/重放入队不产生第二条纪要与任务
        return {"ok": True, "replayed": True, **(detail.get("note") or {})}

    raw = await asyncio.to_thread(storage.get_object_raw, sf.storage_key or f"local:{sf.storage_path}")
    if raw is None:
        return {"ok": False, "reason": "音频不可读"}

    asr = dict(detail.get("asr") or {})
    asr.update({"status": "running", "ref_type": ref_type, "ref_id": str(ref_id) if ref_id else None,
                "attempts": int(asr.get("attempts") or 0) + 1})
    sf.scan_detail = {**detail, "asr": asr}
    session.add(sf)
    await session.flush()

    try:
        text, hint, speakers = await asyncio.to_thread(_asr_transcribe, raw, sf.file_name or "audio.wav")
    except RuntimeError as exc:
        sf.scan_detail = {**(sf.scan_detail or {}), "asr": {
            **asr, "status": "pending", "reason": str(exc)[:300]}}  # 挂起不落云（方向约束）
        session.add(sf)
        return {"ok": False, "pending_asr": True, "reason": str(exc)}
    except Exception as exc:  # 解码失败/损坏音频：终态失败，不重试
        sf.scan_detail = {**(sf.scan_detail or {}), "asr": {
            **asr, "status": "failed", "reason": f"转写失败：{type(exc).__name__}: {exc}"[:300]}}
        session.add(sf)
        return {"ok": False, "reason": f"转写失败：{exc}"}
    if not text:
        sf.scan_detail = {**(sf.scan_detail or {}), "asr": {
            **asr, "status": "failed", "reason": "转写为空（静音/不支持格式）"}}
        session.add(sf)
        return {"ok": False, "reason": "转写为空"}

    # C-R02：diarization 状态如实标记（FunASR 分离通道 / 不可用路径——不推测说话人）
    diarized = bool(speakers)
    note: dict = {"transcript_chars": len(text), "hint": hint,
                  "diarization": "funasr_segments" if diarized else "unavailable",
                  "speaker_count": len({s.get("speaker") for s in speakers}) if diarized else 0}
    try:
        result = await call_model(
            tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id="a3_project",
            skill_version=skill_version, call_data_class=skill_data_class,
            system="你是销售纪要整理器：只输出 JSON，不编造转写稿没有的内容。",
            user_content=_summarize_prompt(text, skill_body), response_json=True, max_tokens=1600,
            temperature=0.2, pool_wait_s=POOL_WAIT_S,
            state_truncated=len(text) > MAX_NOTE_CHARS)  # 〔MM45〕转写稿超长被截断：纪要基于残缺转写稿
        parsed = parse_json_object(result.content)
        if parsed is None:
            raise ValueError("纪要不是合法 JSON")
        note.update(_norm_note(parsed, text))
        note["usage"] = {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}
    except (LlmUnavailable, ValueError) as exc:
        note.update(_norm_note(None, text))
        note["summary"] = text[:500]  # LLM 不可用：原文前 500 字兜底成纪要
        note["degraded"] = True
        note["reason"] = str(exc)[:200]

    # 行动项证据闭合：quote 逐字回指（不合格丢弃并计数）；旧 task_title 归一为单行动项
    items = note.get("action_items") or []
    if not items and note.get("task_title"):
        items = [{"content": note["task_title"], "owner": None,
                  "due": note.get("task_deadline"), "quote": None}]
        note.pop("task_title", None), note.pop("task_deadline", None)
    items, dropped = _verify_action_items(items, text)
    note["action_items"], note["action_items_dropped"] = items, dropped

    # 跟进时间线（纪要保留直写——跟进记录非业务写意图，I6 已交付行为）
    from modules.crm.models import CrmActivity
    act_type, act_id = await _resolve_ref(session, tenant_id, ref_type, ref_id)
    content = f"【语音纪要】{note['summary']}\n" + "\n".join(f"· {p}" for p in note["points"][:8])
    if not diarized:
        content = "【未分离说话人】" + content
    activity_id = None
    if act_id is not None:
        activity = CrmActivity(
            id=new_id(), tenant_id=tenant_id, activity_type=act_type, activity_type_id=act_id,
            category="voice_note", content=content[:4000],
            related_ids={"voice_file": str(file_id), **({"ref_type": ref_type, "ref_id": str(ref_id)}
                                                       if ref_type == "visit" and ref_id else {})},
            creator_id=sf.creator_id, creator_name=sf.creator_name,
            gmt_create_time=datetime.now(UTC))
        session.add(activity)
        activity_id = str(activity.id)
        note["activity_id"] = activity_id
    sf.scan_detail = {**(sf.scan_detail or {}), "asr": {**asr, "status": "done"},
                      "note": note, "note_done": True}
    session.add(sf)
    return {"ok": True, "activity_id": activity_id, "action_items": items,
            "action_items_dropped": dropped, "diarization": note["diarization"],
            "summary": note["summary"], "transcript_chars": len(text),
            "degraded": bool(note.get("degraded"))}
