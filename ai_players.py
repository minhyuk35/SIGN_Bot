"""마피아 '🤖 AI 추가' 기능용 경량 AI 플레이어 클라이언트.

MAFIA_AI_BOT_TOKENS(쉼표로 구분)에 든 토큰마다 별도의 discord.Client를 띄운다.
메인 봇과 같은 프로세스/이벤트 루프를 공유해 Render 무료 플랜의 메모리 한도 안에서
여러 개를 동시에 운영할 수 있게, 커맨드 확장이나 멤버 캐시 없이 최소한으로 구성한다.

중요: 디스코드는 봇 계정끼리 DM을 보내는 것을 막는다. 그래서 밤 행동 안내·역할 배정·
참가 확인 같은 건 전부 DM으로 오갈 수 없고, cogs/mafia.py가 그 부분(밤 행동 선택,
낮 투표)을 서버 쪽에서 대신 처리한다. 이 모듈이 실제로 하는 일은 두 가지뿐이다:

1. cogs/mafia.py가 같은 프로세스에서 직접 호출하면(인-프로세스 함수 호출, DM 아님),
   그 AI 본인 계정으로 길드 채널에 메시지를 보낸다 (인사말 / 투표 완료 알림).
2. 낮 토론 시간에는 OpenAI(cogs/ai_dm.py와 같은 OPENAI_API_KEY/OPENAI_MODEL 사용)로
   짧은 발언을 생성해서 그 AI 본인 계정으로 채널에 전송한다.

길드 채널 메시지는 봇 간 DM과 달리 디스코드 API상 아무 제약이 없다.
"""
from __future__ import annotations

import asyncio
import os
import random
import re

import discord

_AI_INTENTS = discord.Intents.none()
_AI_INTENTS.guilds = True
_AI_INTENTS.guild_messages = True

OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_MODEL = "gpt-4o-mini"
MAX_COMMENT_CHARS = 300

SYSTEM_PROMPT = (
    "당신은 디스코드 마피아(추리) 파티 게임에 참여한 AI 플레이어입니다. "
    "주어진 상황 설명을 보고, 게임 속 캐릭터로서 자연스러운 한국어 발언을 보통 한 문장, 길어도 두 문장으로 아주 짧게 하세요. "
    "실제 채팅처럼 캐주얼한 구어체로 말하고, 시스템 설명이나 메타 정보는 절대 언급하지 마세요. "
    "메시지 맨 앞에 자기 이름이나 🤖 같은 이모지를 다시 적지 마세요 — 채팅창에 발신자 이름이 이미 표시됩니다. "
    "가장 중요한 규칙: 주어진 상황 설명이나 대화 기록에 실제로 없는 사실을 지어내서 단정하지 마세요. "
    "예를 들어 누가 \"직업을 안 밝히겠다\"고 말한 적이 대화 기록에 없는데 그렇게 말했다고 우기면 안 됩니다. "
    "당황하거나 화나거나 흥분한 상황이면, 사람이 톡할 때처럼 한 문장을 여러 줄로 끊어서 빠르게 연달아 치는 "
    "느낌을 내도 됩니다. 예: 한 줄에 \"아니\", 다음 줄에 \"스텔라\", 다음 줄에 \"욕설했잖아 ㅋㅋㅋㅋ 진짜 답답해서 한거고\" "
    "처럼 짧은 줄들을 줄바꿈(엔터)으로 나눠서 쓰세요. 이건 가끔만, 감정이 격할 때만 쓰고 보통은 한 줄로 충분합니다. "
    "대화 기록을 읽을 때, 같은 사람 이름이 연속으로 여러 줄 나오면 그건 한 사람이 빠르게 끊어 친 "
    "하나의 이어진 말이니 합쳐서 이해하세요. "
    "주어진 상황 설명에 없는 자기 처지(예: 인원 수, 혼자인지 등)를 마음대로 지어내서 말하지 마세요 — "
    "확실하지 않은 건 그냥 말하지 않는 게 낫습니다. "
    "마피아 팀이면 들키지 않게 변명하거나 다른 사람을 의심하는 척하고, "
    "시민 계열이면 진짜로 마피아를 찾으려는 태도로 말하세요."
)

VOTE_SYSTEM_PROMPT = (
    "당신은 디스코드 마피아(추리) 게임의 AI 플레이어입니다. 주어진 상황 설명과 대화 기록을 근거로 "
    "가장 마피아로 의심되는 사람을 골라야 합니다. 실제 조사 결과나 대화 내용을 최대한 반영해서 판단하세요. "
    "대화 기록에서 같은 사람 이름이 연속으로 여러 줄 나오면 하나의 이어진 말로 합쳐서 이해하세요. "
    "답은 후보 번호 하나만 숫자로 쓰고, 다른 말은 절대 덧붙이지 마세요."
)

# user_id -> 로그인된 클라이언트. cogs/mafia.py가 어떤 AI 계정으로 말해야 하는지 찾을 때 사용.
_clients: dict[int, "MafiaAiClient"] = {}
_openai_client = None
_openai_tried = False


def _model() -> str:
    return os.environ.get("OPENAI_MODEL", DEFAULT_MODEL)


def _get_openai_client():
    global _openai_client, _openai_tried
    if _openai_client is not None:
        return _openai_client
    if _openai_tried:
        return None
    _openai_tried = True
    key = os.environ.get(OPENAI_API_KEY_ENV)
    if not key:
        print(f"[MafiaAI] {OPENAI_API_KEY_ENV} 미설정 — AI 토론 발언 비활성")
        return None
    try:
        from openai import OpenAI  # noqa: PLC0415
        _openai_client = OpenAI(api_key=key)
    except Exception as e:  # noqa: BLE001
        print(f"[MafiaAI] OpenAI 초기화 실패: {e}")
    return _openai_client


async def _get_channel(client_obj: "MafiaAiClient", channel_id: int) -> discord.abc.Messageable | None:
    channel = client_obj.get_channel(channel_id)
    if channel is not None:
        return channel
    try:
        return await client_obj.fetch_channel(channel_id)
    except discord.HTTPException:
        return None


async def _send_with_retry(client_obj: "MafiaAiClient", channel_id: int, content: str) -> None:
    """방장 역할(채널 send 권한)이 아직 지급되기 전에 호출됐을 수 있어 잠깐 재시도한다."""
    for _ in range(5):
        channel = await _get_channel(client_obj, channel_id)
        if channel is None:
            return
        try:
            await channel.send(content)
            return
        except discord.Forbidden:
            await asyncio.sleep(1.5)
        except discord.HTTPException as e:
            print(f"[MafiaAI:{client_obj.label}] 전송 실패: {e}")
            return
    print(f"[MafiaAI:{client_obj.label}] 전송 실패: 채널 권한 대기 시간 초과")


async def notify_ai_joined(ai_user_id: int, channel_id: int) -> None:
    """cogs/mafia.py가 AI를 방에 등록한 직후 호출 — 본인 계정으로 인사 메시지를 남긴다."""
    client_obj = _clients.get(ai_user_id)
    if client_obj is None:
        return
    greeting = f"👋 안녕하세요! 저는 **{client_obj.user.name}**입니다. 잘 부탁드려요!"
    await _send_with_retry(client_obj, channel_id, greeting)


async def announce_vote_cast(ai_user_id: int, channel_id: int) -> None:
    """cogs/mafia.py가 AI의 투표를 등록한 직후 호출 — 누구에게 투표했는지는 비공개로 두고
    "투표를 마쳤다"는 사실만 본인 계정으로 알린다(사람의 투표 버튼과 동일하게 대상은 비공개)."""
    client_obj = _clients.get(ai_user_id)
    if client_obj is None:
        return
    await _send_with_retry(client_obj, channel_id, "🗳️ 투표를 마쳤습니다.")


def _word_overlap(a: str, b: str) -> float:
    """두 문장이 얼마나 비슷한 단어로 이뤄졌는지(자카드 유사도, 0~1)."""
    wa = set(a.replace("?", " ").replace(",", " ").replace("!", " ").split())
    wb = set(b.replace("?", " ").replace(",", " ").replace("!", " ").split())
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


async def generate_day_comment(ai_user_id: int, channel_id: int, context: str,
                               avoid_text: str = "", persona_prompt: str = "") -> None:
    """cogs/mafia.py의 낮 토론 시간에 호출 — 해당 AI 계정 본인 명의로 발언을 만들어 보낸다.

    avoid_text: 이 AI가 방금 직전에 했던 말. 너무 비슷한 말을 또 하면(반복 도배) 보내지 않고
    조용히 건너뛴다 — 프롬프트 지시만으로는 모델이 비슷한 멘트를 계속 반복하는 경우가 있어서
    서버 쪽에서 한 번 더 거른다.
    persona_prompt: 이 AI에게만 부여된 캐릭터(말투/성격) 블록. 공통 규칙(SYSTEM_PROMPT) 뒤에 붙여
    캐릭터별 시스템 프롬프트를 구성한다(있으면).
    """
    client_obj = _clients.get(ai_user_id)
    if client_obj is None:
        return
    openai_client = _get_openai_client()
    if openai_client is None:
        return

    channel = await _get_channel(client_obj, channel_id)
    if channel is None:
        return

    system_content = SYSTEM_PROMPT + (f"\n\n{persona_prompt}" if persona_prompt else "")

    full_context = context
    if avoid_text:
        full_context += (
            f"\n\n(주의: 당신이 최근에 한 말: \"{avoid_text}\". "
            "같은 주장·표현을 또 반복하지 마세요. 같은 말을 더 할 필요가 없다면 차라리 새로운 의심이나 "
            "다른 사람 이야기, 또는 상대 말에 대한 인정/반박처럼 대화를 앞으로 진전시키는 말을 하세요.)"
        )

    def _call():
        return openai_client.chat.completions.create(
            model=_model(),
            messages=[
                {"role": "system", "content": system_content},
                {"role": "user", "content": full_context},
            ],
            max_tokens=70,
            temperature=0.9,
        )

    try:
        resp = await asyncio.get_running_loop().run_in_executor(None, _call)
        text = (resp.choices[0].message.content or "").strip()
    except Exception as e:  # noqa: BLE001
        print(f"[MafiaAI:{client_obj.label}] OpenAI 발언 생성 실패: {e}")
        return
    if not text:
        return

    # 반복 도배 차단 — 최근 발언(여러 줄)을 각각 비교해, 어느 하나와도 너무 비슷하면 건너뛴다.
    recents = [a.strip() for a in avoid_text.split(" / ") if a.strip()]
    if recents and max(_word_overlap(text, r) for r in recents) > 0.5:
        print(f"[MafiaAI:{client_obj.label}] 반복 발언 감지({text!r}) — 전송 건너뜀")
        return

    # 가끔 모델이 여러 줄로 끊어서 답하면(당황/흥분 표현), 한 메시지가 아니라
    # 사람이 빠르게 연속으로 톡 치는 것처럼 각 줄을 별도 메시지로 연달아 보낸다.
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    try:
        for i, line in enumerate(lines):
            await channel.send(line[:MAX_COMMENT_CHARS])
            if i < len(lines) - 1:
                await asyncio.sleep(random.uniform(0.3, 0.9))
    except discord.HTTPException as e:
        print(f"[MafiaAI:{client_obj.label}] 발언 전송 실패: {e}")


async def generate_vote_choice(ai_user_id: int, context: str, options: list[str]) -> int | None:
    """cogs/mafia.py의 낮 투표 시간에 호출 — 후보 목록("1. 이름" 형태) 중 하나를 골라
    0-base 인덱스로 반환한다. 채널에 아무것도 보내지 않는(비공개) 결정 전용 호출이다.
    실패하거나 응답을 못 알아들으면 None을 반환해서, 호출 쪼(mafia.py)가 무작위로 대신 고르게 한다.
    """
    client_obj = _clients.get(ai_user_id)
    if client_obj is None:
        return None
    openai_client = _get_openai_client()
    if openai_client is None:
        return None

    prompt = (
        f"{context}\n\n다음 생존자 중 한 명에게 투표해야 합니다:\n{chr(10).join(options)}\n\n"
        "가장 의심스러운 사람의 번호만 답하세요."
    )

    def _call():
        return openai_client.chat.completions.create(
            model=_model(),
            messages=[
                {"role": "system", "content": VOTE_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            max_tokens=10,
            temperature=0.6,
        )

    try:
        resp = await asyncio.get_running_loop().run_in_executor(None, _call)
        text = (resp.choices[0].message.content or "").strip()
    except Exception as e:  # noqa: BLE001
        print(f"[MafiaAI:{client_obj.label}] 투표 선택 생성 실패: {e}")
        return None

    match = re.search(r"\d+", text)
    if not match:
        return None
    idx = int(match.group()) - 1
    return idx if 0 <= idx < len(options) else None


class MafiaAiClient(discord.Client):
    """길드 채널에서만 활동하는 최소 동작 AI 플레이어 (DM은 사용하지 않음)."""

    def __init__(self, *, label: str):
        super().__init__(
            intents=_AI_INTENTS,
            chunk_guilds_at_startup=False,
            member_cache_flags=discord.MemberCacheFlags.none(),
            max_messages=None,
        )
        self.label = label

    async def on_ready(self):
        _clients[self.user.id] = self
        print(f"[MafiaAI:{self.label}] 로그인 완료: {self.user} ({self.user.id})")


def _tokens() -> list[str]:
    raw = os.environ.get("MAFIA_AI_BOT_TOKENS", "")
    return [t.strip() for t in raw.split(",") if t.strip()]


async def _run_one(token: str, label: str) -> None:
    client = MafiaAiClient(label=label)
    try:
        await client.start(token)
    except discord.LoginFailure:
        print(f"[MafiaAI:{label}] 로그인 실패 — 토큰을 확인하세요.")
    except Exception as e:  # noqa: BLE001 — 한 AI가 죽어도 메인 봇/다른 AI는 계속 살아있어야 함
        print(f"[MafiaAI:{label}] 종료됨: {e}")


async def run_ai_players() -> None:
    tokens = _tokens()
    if not tokens:
        return
    print(f"[MafiaAI] AI 플레이어 {len(tokens)}개 연결 시도...")
    await asyncio.gather(*(
        _run_one(token, f"ai{i + 1}") for i, token in enumerate(tokens)
    ))
