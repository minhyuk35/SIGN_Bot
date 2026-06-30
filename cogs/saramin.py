# -*- coding: utf-8 -*-
from __future__ import annotations

# ──────────────────────────────────────────────
# 사람인 API 채용 공고 알림
#
# API 승인 완료 후 아래 항목을 설정하세요:
#   1. ENABLED = True
#   2. SARAMIN_API_KEY = "발급받은 키"
#
# 하루 요청 한도: 500회
# 현재 간격(5분) 기준 최대 사용량: 288회/일 (여유 212회)
# ──────────────────────────────────────────────
import asyncio
import json
import logging
import random
from pathlib import Path

import aiohttp
import discord
from discord.ext import commands, tasks

logger = logging.getLogger("bot.saramin")

# API 승인 대기 중 → False 유지 (승인 후 True로 변경)
ENABLED = False

# ──────────────────────────────────────────────
# 설정 (ENABLED = True 전환 시 함께 설정)
# ──────────────────────────────────────────────
SARAMIN_API_KEY = ""  # 발급받은 API 접근 키

# 포럼 채널 또는 텍스트 채널 ID (자동 감지)
JOB_CHANNEL_ID = 1511236430502821949

# 하루 500회 한도 → 5분 간격 = 최대 288회 소비
CHECK_INTERVAL_MINUTES = 5

# ──────────────────────────────────────────────
# 내부 상수
# ──────────────────────────────────────────────
SARAMIN_API_URL = "https://oapi.saramin.co.kr/job-search"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

SEEN_FILE = Path(__file__).parent.parent / "data" / "saramin_seen.json"
MAX_SEEN = 1000
EMBED_COLOR = 0xFF6B35  # 사람인 오렌지 계열


# ──────────────────────────────────────────────
# 헬퍼
# ──────────────────────────────────────────────
def _load_seen() -> set[str]:
    if SEEN_FILE.exists():
        try:
            return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return set()


def _save_seen(seen: set[str]) -> None:
    SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    ids = list(seen)
    if len(ids) > MAX_SEEN:
        ids = ids[-MAX_SEEN:]
    SEEN_FILE.write_text(json.dumps(ids, ensure_ascii=False), encoding="utf-8")


def _trunc(text: str, limit: int = 1024) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


# ──────────────────────────────────────────────
# Cog
# ──────────────────────────────────────────────
class Saramin(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.seen: set[str] = _load_seen()
        self._session: aiohttp.ClientSession | None = None
        self.check_jobs.start()

    def cog_unload(self) -> None:
        self.check_jobs.cancel()
        if self._session and not self._session.closed:
            asyncio.create_task(self._session.close())

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=HEADERS)
        return self._session

    async def _fetch_jobs(self) -> list[dict]:
        """사람인 API로 신입 채용 공고 조회.

        API 문서: https://oapi.saramin.co.kr/guide/
        """
        params = {
            "access-key": SARAMIN_API_KEY,
            "career_from": 0,
            "career_to": 0,
            "count": 10,
            "sort": "rd",
            "order-by": "desc",
        }

        session = await self._get_session()
        try:
            async with session.get(
                SARAMIN_API_URL,
                params=params,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    logger.warning("API 응답 오류: %d", resp.status)
                    return []
                data = await resp.json(content_type=None)
        except Exception as e:
            logger.error("요청 실패: %s", e)
            return []

        raw_jobs = (
            data.get("jobs", {}).get("job", [])
            if isinstance(data.get("jobs"), dict)
            else []
        )

        result: list[dict] = []
        for raw in raw_jobs:
            job_id = str(raw.get("id", "")).strip()
            if not job_id:
                continue

            position = raw.get("position", {})
            result.append({
                "id": job_id,
                "title": position.get("title", "제목 없음"),
                "company": (
                    raw.get("company", {})
                    .get("detail", {})
                    .get("name", "회사명 없음")
                ),
                "url": raw.get("url", ""),
                "location": position.get("location", {}).get("name", ""),
                "experience": position.get("experience-level", {}).get("name", "신입"),
                "job_type": position.get("job-type", {}).get("name", ""),
                "industry": position.get("industry", {}).get("name", ""),
                "salary": raw.get("salary", {}).get("name", ""),
                "deadline": raw.get("expiration-date", "").split(" ")[0],
                "start_date": raw.get("posting-date", "").split(" ")[0],
            })

        return result

    def _build_embed(self, job: dict) -> discord.Embed:
        deadline = job.get("deadline", "")
        start    = job.get("start_date", "")

        embed = discord.Embed(
            title=f"📋  {job['company']}  |  {job['title']}",
            url=job["url"],
            color=EMBED_COLOR,
        )

        embed.add_field(name="🏢  회사",    value=f"**{job['company']}**",              inline=True)
        embed.add_field(name="👤  경력",    value=job.get("experience", "신입"),         inline=True)

        if job.get("job_type"):
            embed.add_field(name="📝  고용형태", value=job["job_type"],                 inline=True)
        if job.get("salary"):
            embed.add_field(name="💰  급여",    value=job["salary"],                    inline=True)
        if job.get("location"):
            embed.add_field(name="📍  지역",    value=job["location"],                  inline=True)
        if job.get("industry"):
            embed.add_field(name="🗂️  직무",    value=_trunc(job["industry"]),          inline=True)

        # 접수기간
        if start or deadline:
            period_lines: list[str] = []
            if start:
                period_lines.append(f"시작일: {start}")
            if deadline:
                period_lines.append(f"마감일: **{deadline}**" if deadline else "")
            embed.add_field(
                name="⏰  접수기간",
                value="\n".join(period_lines),
                inline=True,
            )

        embed.set_footer(text="사람인 신입 채용공고")
        embed.timestamp = discord.utils.utcnow()
        return embed

    async def _send_post(
        self,
        channel: discord.TextChannel | discord.ForumChannel,
        job: dict,
    ) -> None:
        embed = self._build_embed(job)

        view = discord.ui.View()
        view.add_item(
            discord.ui.Button(
                label="공고 보러가기",
                url=job["url"],
                style=discord.ButtonStyle.link,
            )
        )

        if isinstance(channel, discord.ForumChannel):
            thread_name = f"{job['company']} | {job['title']}"[:100]
            await channel.create_thread(
                name=thread_name,
                embed=embed,
                view=view,
            )
            # 사람인은 단일 embed만 전송 (create_thread 자체로 완료)
        else:
            await channel.send(embed=embed, view=view)

    @tasks.loop(minutes=CHECK_INTERVAL_MINUTES)
    async def check_jobs(self) -> None:
        if not JOB_CHANNEL_ID or not SARAMIN_API_KEY:
            return

        channel = self.bot.get_channel(JOB_CHANNEL_ID)
        if not isinstance(channel, (discord.TextChannel, discord.ForumChannel)):
            return

        jobs = await self._fetch_jobs()
        new_jobs = [j for j in jobs if j["id"] not in self.seen]

        if new_jobs:
            logger.info("새 공고 %d건 발견 — 전송 시작", len(new_jobs))

        for job in new_jobs:
            try:
                await self._send_post(channel, job)
                self.seen.add(job["id"])
                logger.info("전송: [%s] %s", job["company"], job["title"])
                await asyncio.sleep(random.uniform(0.5, 1.5))
            except Exception as e:
                logger.error("전송 실패 (%s): %s", job.get("company"), e)

        if new_jobs:
            _save_seen(self.seen)
            logger.info("정기 체크 완료 — %d건 알림", len(new_jobs))

    @check_jobs.before_loop
    async def before_check_jobs(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    if not ENABLED:
        logger.info(
            "API 승인 대기 중 — 비활성화 상태. "
            "cogs/saramin.py 에서 ENABLED = True 및 SARAMIN_API_KEY 설정 후 재시작하세요."
        )
        return
    if not SARAMIN_API_KEY:
        logger.error("SARAMIN_API_KEY가 비어 있습니다.")
        return
    await bot.add_cog(Saramin(bot))
    logger.info("로드 완료 (채널=%d)", JOB_CHANNEL_ID)
