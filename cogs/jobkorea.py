# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import random
import re
from pathlib import Path

import aiohttp
import discord
from bs4 import BeautifulSoup
from discord.ext import commands, tasks

logger = logging.getLogger("bot.jobkorea")

ENABLED = True

# ──────────────────────────────────────────────
# 설정
# ──────────────────────────────────────────────
# 포럼 채널 또는 텍스트 채널 ID (자동 감지)
JOB_CHANNEL_ID = 1511247727999320165

CHECK_INTERVAL_MINUTES = 15
BACKFILL_DAYS = 3
BACKFILL_DELAY_SEC = 10.0   # 상세 크롤링 추가로 여유 있게
BACKFILL_MAX_PAGES = 3

ALLOWED_LOCATIONS: tuple[str, ...] = ("서울", "대전", "전주", "부산", "인천")

# career=1 → 신입, ord=RegDt → 최신 등록순
# duty 코드 (IT/컴퓨터 계열)
#   10031 = AI·개발·데이터   10032 = IT서비스·시스템운영·DBA
#   10033 = 정보통신·네트워크 10034 = 보안
# 추가하고 싶은 코드가 있으면 쉼표로 이어 쓰세요
DUTY_CODES = "10031,10032,10033,10034"

JOBKOREA_SEARCH_URL = (
    "https://www.jobkorea.co.kr/recruit/joblist"
    f"?menucode=duty&career=1&ord=RegDt&duty={DUTY_CODES}"
    "&Page={page}"
)

# ──────────────────────────────────────────────
# 내부 상수
# ──────────────────────────────────────────────
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,image/avif,image/webp,*/*;q=0.8"
    ),
    "Referer": "https://www.jobkorea.co.kr/",
    "Connection": "keep-alive",
}

SEEN_FILE = Path(__file__).parent.parent / "data" / "jobkorea_seen.json"
MAX_SEEN = 1000
JOB_BASE_URL = "https://www.jobkorea.co.kr"
EMBED_COLOR_MAIN   = 0x2F58CD
EMBED_COLOR_DETAIL = 0x4A90D9

KST = datetime.timezone(datetime.timedelta(hours=9), "KST")

_ONGOING = ("상시", "채용시", "수시", "없음")
_CLOSED_DEADLINE_STATUSES = ("마감", "채용완료")

UPDATE_HOUR = 4   # 매일 새벽 4시 (KST 기준 UTC+9) 실행
POST_SCAN_LIMIT: int | None = None  # None이면 채널/포럼의 모든 공고를 훑습니다.
TEXT_EXTRA_DELETE_SCAN_LIMIT = 12


# ──────────────────────────────────────────────
# 날짜 / 등록시간 헬퍼
# ──────────────────────────────────────────────
def _today_kst() -> datetime.date:
    return datetime.datetime.now(KST).date()


def _deadline_core(text: str) -> str:
    raw = re.sub(r"[*⚠️️]", "", text or "").strip()
    return raw.split("(", 1)[0].strip()


def _parse_date(s: str) -> datetime.date | None:
    if not s:
        return None
    raw = re.sub(r"\([가-힣]\)", "", _deadline_core(s)).strip().lstrip("~").strip()
    today = _today_kst()

    m = re.search(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", raw)
    if m:
        try:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    m = re.search(r"(\d{2})[.\-/](\d{2})[.\-/](\d{2})", raw)
    if m:
        try:
            return datetime.date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})", raw)
    if m:
        try:
            c = datetime.date(today.year, int(m.group(1)), int(m.group(2)))
            if c < today:
                c = datetime.date(today.year + 1, int(m.group(1)), int(m.group(2)))
            return c
        except ValueError:
            pass

    return None


def _days_remaining_label(deadline: str) -> str:
    if not deadline:
        return ""
    deadline_core = _deadline_core(deadline)
    if deadline_core in _CLOSED_DEADLINE_STATUSES:
        return "마감"
    if any(kw in deadline_core for kw in _ONGOING):
        return "상시채용"
    d = _parse_date(deadline_core)
    if d is None:
        return ""
    delta = (d - _today_kst()).days
    if delta < 0:
        return "마감"
    if delta == 0:
        return "오늘 마감"
    if delta == 1:
        return "내일 마감 (D-1)"
    return f"D-{delta}"


def _reg_time_within_days(reg_time: str, days: int) -> bool:
    if not reg_time:
        return True
    m = re.search(r"(\d+)일 전", reg_time)
    if m:
        return int(m.group(1)) <= days
    if re.search(r"\d+(시간|분) 전", reg_time):
        return True
    return True


def _location_ok(location: str) -> bool:
    if not ALLOWED_LOCATIONS:
        return True
    return any(city in location for city in ALLOWED_LOCATIONS)


def _clean(text: str) -> str:
    """HTML 파싱 잔여 줄바꿈·연속 공백 제거."""
    return " ".join(text.split())


def _is_deadline_passed(deadline_raw: str) -> bool:
    """마감일이 오늘 이전이면 True. 상시채용이거나 파싱 불가면 False."""
    deadline_core = _deadline_core(deadline_raw)
    if not deadline_core:
        return False
    if deadline_core in _CLOSED_DEADLINE_STATUSES:
        return True
    if any(kw in deadline_core for kw in _ONGOING):
        return False
    d = _parse_date(deadline_core)
    if d is None:
        return False
    return d < _today_kst()


def _deadline_from_embed(embed: discord.Embed) -> str:
    """embed 필드에서 마감일 원본 텍스트를 추출합니다."""
    for field in embed.fields:
        if "마감일" in (field.name or ""):
            return _deadline_core(field.value or "")
    return ""


def _job_dict_from_embed(embed: discord.Embed) -> dict:
    """embed에서 기본 job dict를 재구성합니다 (업데이트 시 사용)."""
    title_raw = (embed.title or "").replace("📋  ", "")
    parts = title_raw.split("  |  ", 1)
    company = parts[0].strip() if parts else "회사명 없음"
    title   = parts[1].strip() if len(parts) > 1 else "제목 없음"

    location = career = deadline = ""
    for field in embed.fields:
        fname = field.name or ""
        fval  = field.value or ""
        if "지역"  in fname: location = fval
        elif "경력" in fname: career   = fval
        elif "마감일" in fname:
            deadline = _deadline_core(fval)

    job_id = ""
    if embed.url and "/Recruit/GI_Read/" in embed.url:
        job_id = embed.url.split("/Recruit/GI_Read/")[-1].split("?")[0].strip()

    return {
        "id": job_id, "title": title, "company": company,
        "url": embed.url or "", "location": location,
        "career": career, "deadline": deadline,
    }


def _deadline_from_detail(detail: dict) -> str:
    """상세 페이지의 접수기간 블록에서 최신 마감일을 추출합니다."""
    apply_period = detail.get("apply_period", "")
    if not apply_period:
        return ""

    if "채용완료" in apply_period:
        return "채용완료"
    for kw in _ONGOING:
        if kw in apply_period:
            return kw

    for raw_line in apply_period.splitlines():
        line = _deadline_core(_clean(raw_line))
        if not line or "마감" not in line:
            continue
        if ":" in line or "：" in line:
            return re.split(r"[:：]", line, 1)[1].strip()
        if _parse_date(line):
            return line
        m = re.search(r"마감(?:일|시간)?\s*(.+)", line)
        if m and m.group(1).strip():
            return m.group(1).strip()

    date_matches = re.findall(
        r"\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}|\d{2}[.\-/]\d{2}[.\-/]\d{2}|\b\d{1,2}[./]\d{1,2}\b",
        apply_period,
    )
    return date_matches[-1] if date_matches else ""


def _trunc(text: str, limit: int = 1024) -> str:
    """Discord embed 글자 수 제한 적용."""
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _split_message(text: str, limit: int = 2000, first_prefix: str = "") -> list[str]:
    """2000자 Discord 메시지 한도에 맞게 줄 단위로 분할."""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    is_first = True

    for line in text.splitlines(keepends=True):
        # 첫 청크는 prefix 포함 길이로 계산
        overhead = len(first_prefix) if is_first and not current else 0
        if current_len + len(line) + overhead > limit and current:
            chunks.append("".join(current).strip())
            current = []
            current_len = 0
            is_first = False
        current.append(line)
        current_len += len(line)

    if current:
        chunks.append("".join(current).strip())

    return [c for c in chunks if c]


# ──────────────────────────────────────────────
# seen 파일 헬퍼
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


# ──────────────────────────────────────────────
# 목록 페이지 파싱
# ──────────────────────────────────────────────
def _parse_job_item(row) -> dict | None:
    """<tr class="devloopArea"> → 공고 기본 정보 딕셔너리."""
    job_id = row.get("data-gno", "").strip()
    if not job_id:
        return None

    url = f"{JOB_BASE_URL}/Recruit/GI_Read/{job_id}"

    title_tag = row.select_one("td.tplTit strong a")
    if not title_tag:
        return None
    title = (title_tag.get("title") or title_tag.get_text(strip=True) or "").strip()

    corp_tag = row.select_one("td.tplCo a.link")
    company = corp_tag.get_text(strip=True) if corp_tag else "회사명 없음"

    cells = row.select("td.tplTit p.etc span.cell")
    career   = cells[0].get_text(strip=True) if len(cells) > 0 else ""
    location = cells[2].get_text(strip=True) if len(cells) > 2 else ""

    time_tag = row.select_one("td.odd span.time")
    reg_time = time_tag.get_text(strip=True) if time_tag else ""

    date_tag = row.select_one("td.odd span.date")
    deadline = date_tag.get_text(strip=True) if date_tag else ""

    return {
        "id": job_id,
        "title": title or "제목 없음",
        "company": company,
        "url": url,
        "location": location,
        "deadline": deadline,
        "reg_time": reg_time,
        "career": career,
    }


# ──────────────────────────────────────────────
# 상세 페이지 파싱
# ──────────────────────────────────────────────
def _extract_label_value(item) -> tuple[str, str]:
    """data-sentry-component 항목에서 (라벨, 값) 추출."""
    label_tag = item.select_one("span")
    if not label_tag:
        return "", ""
    label = _clean(label_tag.get_text())
    full  = _clean(item.get_text())
    value = full[len(label):].strip()
    return label, value


def _parse_detail_page(soup) -> dict:
    """공고 상세 페이지 HTML → 추가 정보 딕셔너리."""
    result: dict = {}

    # 모집요강 (고용형태, 급여, 근무시간, 근무지주소 등)
    recruitment: dict[str, str] = {}
    for item in soup.select('[data-sentry-component="RecruitmentItem"]'):
        label, value = _extract_label_value(item)
        if label and value:
            recruitment[label] = value
    result["recruitment"] = recruitment

    # 지원자격 (경력, 학력, 우대조건/스킬 서브 항목 포함)
    qualification: dict[str, str] = {}
    for item in soup.select('[data-sentry-component="QualificationItem"]'):
        label_tag = item.select_one("span")
        if not label_tag:
            continue
        label = _clean(label_tag.get_text())

        # 우대조건처럼 서브 항목(기본우대, 스킬우대 등)이 있는 경우
        # 각 서브 행은 "div.flex.items-start" 안에 서브라벨 + 값 span 두 개
        sub_rows = item.select("div.flex.items-start")
        sub_parts: list[str] = []
        for row in sub_rows:
            spans = row.find_all("span", recursive=False)
            if len(spans) >= 2:
                sl = _clean(spans[0].get_text())
                sv = _clean(spans[1].get_text())
                if sl and sv:
                    sub_parts.append(f"**{sl}**: {sv}")

        if sub_parts:
            qualification[label] = "\n".join(sub_parts)
        else:
            # 서브 항목 없는 단순 항목 (경력, 학력 등)
            full = _clean(item.get_text())
            value = full[len(label):].strip()
            if value:
                qualification[label] = value

    result["qualification"] = qualification

    # 접수기간 (시작일, 마감일)
    timer_box = soup.select_one('[data-sentry-component="ApplyTimerBox"]')
    if timer_box:
        rows = timer_box.select('[data-sentry-component="SimpleTable"] > div')
        parts: list[str] = []
        for row in rows:
            children = row.find_all("div", recursive=False)
            if len(children) >= 2:
                lbl = children[0].get_text(strip=True)
                val = children[1].get_text(strip=True)
                if lbl and val:
                    parts.append(f"{lbl}: {val}")
        result["apply_period"] = "\n".join(parts) if parts else timer_box.get_text(strip=True)

    # 접수방법
    method_box = soup.select_one('[data-sentry-component="ApplyMethodBox"]')
    if method_box:
        rows = method_box.select('[data-sentry-component="SimpleTable"] > div')
        parts = []
        for row in rows:
            children = row.find_all("div", recursive=False)
            if len(children) >= 2:
                lbl = children[0].get_text(strip=True)
                val = children[1].get_text(strip=True)
                if lbl and val:
                    parts.append(f"{lbl}: {val}")
        result["apply_method"] = "\n".join(parts) if parts else ""

    # 복리후생 (카테고리별)
    benefit_card = soup.select_one('[data-sentry-component="BenefitCard"]')
    if benefit_card:
        parts = []
        for row in benefit_card.select("div.ml-2"):
            spans = row.find_all("span")
            if len(spans) >= 2:
                cat     = spans[0].get_text(strip=True)
                content = spans[1].get_text(strip=True)
                if cat and content:
                    parts.append(f"**{cat}**\n{content}")
        result["benefits"] = "\n\n".join(parts)

    # 모집분야 (RecruitmentField — 있을 때만)
    field_tag = soup.select_one('[data-sentry-component="RecruitmentField"] span.flex-1')
    if field_tag:
        result["recruit_field"] = field_tag.get_text(strip=True)

    # 취업 전략 / 자소서 항목 (StrategyWrapper — 있는 공고만 존재)
    strategy_div = soup.select_one('[data-sentry-component="StrategyWrapper"]')
    if strategy_div:
        raw = strategy_div.get_text(separator="\n", strip=True)

        # 합격자소서 예시·면접 후기 이후는 불필요 → 잘라냄
        for stop in ("합격자소서", "인적성·면접 후기", "인적성/면접"):
            idx = raw.find(stop)
            if idx != -1:
                raw = raw[:idx]

        # 연속 공백·빈 줄 정리
        raw = re.sub(r"[ \t]+", " ", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw).strip()

        if raw:
            result["strategy"] = raw

    return result


# ──────────────────────────────────────────────
# Cog
# ──────────────────────────────────────────────
class JobKorea(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.seen: set[str] = _load_seen()
        self._is_first_run = False
        self._session: aiohttp.ClientSession | None = None
        self.check_jobs.start()
        self.daily_update.start()

    def cog_unload(self) -> None:
        self.check_jobs.cancel()
        self.daily_update.cancel()
        if self._session and not self._session.closed:
            asyncio.create_task(self._session.close())

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=HEADERS)
        return self._session

    # ── HTTP ──────────────────────────────────

    async def _fetch_page(self, page: int = 1) -> list[dict]:
        """목록 페이지 스크래핑."""
        session = await self._get_session()
        await asyncio.sleep(random.uniform(2.0, 5.0))

        logger.info("크롤링 시작 — 목록 페이지 %d", page)
        try:
            async with session.get(
                JOBKOREA_SEARCH_URL.format(page=page),
                timeout=aiohttp.ClientTimeout(total=25),
                ssl=False,
            ) as resp:
                if resp.status != 200:
                    logger.warning("HTTP %d — 목록 페이지 %d", resp.status, page)
                    return []
                html = await resp.text(encoding="utf-8", errors="ignore")
        except Exception as e:
            logger.error("목록 페이지 %d 요청 오류: %s", page, e)
            return []

        soup = BeautifulSoup(html, "html.parser")
        table = soup.select_one("div.tplList.tplJobList:not(.AgiList) table tbody")
        if not table:
            logger.warning("공고 테이블 없음 (페이지 %d) — HTML 구조 변경 가능성", page)
            return []

        jobs: list[dict] = []
        for row in table.select("tr.devloopArea"):
            try:
                job = _parse_job_item(row)
                if job:
                    jobs.append(job)
            except Exception:
                continue

        logger.info("크롤링 완료 — 목록 페이지 %d: %d건", page, len(jobs))
        return jobs

    async def _fetch_detail(self, job_id: str) -> dict:
        """상세 페이지 스크래핑 (모집요강·지원자격·접수기간·복리후생)."""
        session = await self._get_session()
        await asyncio.sleep(random.uniform(1.5, 3.0))

        url = f"{JOB_BASE_URL}/Recruit/GI_Read/{job_id}"
        try:
            async with session.get(
                url, timeout=aiohttp.ClientTimeout(total=20), ssl=False
            ) as resp:
                if resp.status != 200:
                    logger.warning("상세 페이지 HTTP %d (%s)", resp.status, job_id)
                    return {}
                html = await resp.text(encoding="utf-8", errors="ignore")
        except Exception as e:
            logger.error("상세 페이지 요청 실패 (%s): %s", job_id, e)
            return {}

        return _parse_detail_page(BeautifulSoup(html, "html.parser"))

    # ── 임베드 빌더 ──────────────────────────

    def _build_embeds(
        self,
        job: dict,
        detail: dict,
        footer: str = "잡코리아 신입 채용공고",
    ) -> list[discord.Embed]:
        deadline_raw = job.get("deadline", "")
        d_label      = _days_remaining_label(deadline_raw)
        if deadline_raw and d_label and d_label not in (deadline_raw, ""):
            deadline_display = f"{deadline_raw}  ({d_label})"
        else:
            deadline_display = d_label or deadline_raw

        rec  = detail.get("recruitment",  {})
        qual = detail.get("qualification", {})

        # ── Embed 1: 핵심 요약 ──────────────────
        e1 = discord.Embed(
            title=f"📋  {job['company']}  |  {job['title']}",
            url=job["url"],
            color=EMBED_COLOR_MAIN,
        )

        # 회사·경력·고용형태 한 줄에
        e1.add_field(name="🏢  회사",    value=f"**{job['company']}**",           inline=True)
        e1.add_field(name="👤  경력",    value=job.get("career") or "신입",        inline=True)
        if rec.get("고용형태"):
            e1.add_field(name="📝  고용형태", value=rec["고용형태"],               inline=True)

        # 급여·근무시간
        if rec.get("급여"):
            e1.add_field(name="💰  급여",    value=rec["급여"],                    inline=True)
        if rec.get("근무시간"):
            e1.add_field(name="🕐  근무시간", value=rec["근무시간"],               inline=True)

        # 지역
        location = job.get("location") or rec.get("근무지주소", "")
        if location:
            e1.add_field(name="📍  지역",    value=location,                        inline=True)

        # 마감일 — 강조 표시
        if deadline_display:
            d_label_only = _days_remaining_label(deadline_raw)
            if d_label_only in ("오늘 마감", "내일 마감 (D-1)", "마감"):
                dl_value = f"**⚠️  {deadline_display}**"
            elif d_label_only.startswith("D-") and int(d_label_only[2:]) <= 7:
                dl_value = f"**{deadline_display}**"
            else:
                dl_value = deadline_display
            e1.add_field(name="⏰  마감일", value=dl_value, inline=True)

        e1.set_footer(text=footer)
        e1.timestamp = discord.utils.utcnow()

        # 모집분야 안내 (있을 때만)
        recruit_field = detail.get("recruit_field", "")
        if recruit_field:
            e1.add_field(
                name="📂  모집분야",
                value=f"{recruit_field}\n*세부 내용은 공고 페이지에서 확인하세요*",
                inline=False,
            )

        e1.set_footer(text=footer)
        e1.timestamp = discord.utils.utcnow()

        # ── Embed 2: 지원자격 ──────────────────
        qual_lines: list[str] = []
        if qual:
            qual_lines.append("## 📌 지원자격")
            for k, v in qual.items():
                if not v:
                    continue
                # 서브 항목(기본우대, 스킬우대 등)이 포함된 경우 들여쓰기
                if "\n" in v:
                    qual_lines.append(f"**{k}**")
                    for sub in v.splitlines():
                        qual_lines.append(f"> {sub}")
                else:
                    qual_lines.append(f"> **{k}**  {v}")

        embeds = [e1]
        qual_desc = "\n".join(qual_lines).strip()
        if qual_desc:
            e2 = discord.Embed(
                description=_trunc(qual_desc, 4096),
                color=EMBED_COLOR_DETAIL,
            )
            embeds.append(e2)

        return embeds

    def _build_extra_texts(self, detail: dict) -> list[str]:
        """임베드 없이 plain text로 보낼 추가 내용 목록 반환 (없으면 빈 리스트)."""
        texts: list[str] = []

        # 접수기간 · 방법 + 복리후생
        block: list[str] = []
        period = detail.get("apply_period", "")
        method = detail.get("apply_method", "")
        if period or method:
            block.append("**📅  접수기간 · 방법**")
            for line in (period + ("\n" + method if method else "")).splitlines():
                if line.strip():
                    block.append(f"> {line.strip()}")

        benefits_raw = detail.get("benefits", "")
        if benefits_raw:
            if block:
                block.append("")
            block.append("**🎁  복리후생**")
            for section in benefits_raw.split("\n\n"):
                section = section.strip()
                if not section:
                    continue
                sec_lines = section.splitlines()
                block.append(sec_lines[0])  # 카테고리 제목
                if len(sec_lines) > 1:
                    joined = " / ".join(l.strip() for l in sec_lines[1:] if l.strip())
                    block.append(f"> {joined}")

        if block:
            texts.extend(_split_message("\n".join(block)))

        # 취업 전략 / 자소서 항목 (있는 공고만)
        strategy = detail.get("strategy", "").strip()
        if strategy:
            strategy = re.sub(r"[ \t]+", " ", strategy)
            strategy = re.sub(r"\n{3,}", "\n\n", strategy)
            header = "**💼  이 기업의 취업 전략 · 자소서 항목**\n\n"
            texts.extend(_split_message(header + strategy, first_prefix=header))

        return texts

    # ── 전송 (포럼 / 텍스트 자동 감지) ──────

    async def _send_post(
        self,
        channel: discord.TextChannel | discord.ForumChannel,
        job: dict,
        detail: dict,
        footer: str = "잡코리아 신입 채용공고",
    ) -> None:
        embeds = self._build_embeds(job, detail, footer)

        view = discord.ui.View()
        view.add_item(
            discord.ui.Button(
                label="공고 보러가기",
                url=job["url"],
                style=discord.ButtonStyle.link,
            )
        )

        extra_texts = self._build_extra_texts(detail)

        if isinstance(channel, discord.ForumChannel):
            thread_name = f"{job['company']} | {job['title']}"[:100]

            # 공고 지역과 포럼 태그 매칭 (태그명에 지역명이 포함되면 적용)
            location = job.get("location", "")
            applied_tags = [
                tag for tag in channel.available_tags
                if any(city in tag.name for city in ALLOWED_LOCATIONS)
                and tag.name in location
            ]

            result = await channel.create_thread(
                name=thread_name,
                embeds=embeds,
                view=view,
                applied_tags=applied_tags,
            )
            thread = result.thread
            for text in extra_texts:
                await thread.send(text)
        else:
            await channel.send(embeds=embeds, view=view)
            for text in extra_texts:
                await channel.send(text)

    # ── 채널 포스트 수집 ─────────────────────

    async def _collect_channel_posts(
        self,
        channel: discord.TextChannel | discord.ForumChannel,
    ) -> dict[str, tuple[discord.Thread | discord.Message, str, discord.Message]]:
        """
        채널에 올라간 모든 공고를 수집합니다.
        반환: {job_id: (thread_or_msg, deadline_raw, first_message)}
        """
        result: dict[str, tuple] = {}

        if isinstance(channel, discord.ForumChannel):
            all_threads: list[discord.Thread] = list(channel.threads)
            try:
                async for t in channel.archived_threads(limit=POST_SCAN_LIMIT):
                    all_threads.append(t)
            except (discord.Forbidden, discord.HTTPException):
                pass

            for thread in all_threads:
                try:
                    first_msg: discord.Message | None = None
                    async for m in thread.history(limit=1, oldest_first=True):
                        first_msg = m
                    if not first_msg or not first_msg.embeds:
                        continue
                    embed = first_msg.embeds[0]
                    if not embed.url or "/Recruit/GI_Read/" not in embed.url:
                        continue
                    job_id = embed.url.split("/Recruit/GI_Read/")[-1].split("?")[0].strip()
                    if job_id:
                        result[job_id] = (thread, _deadline_from_embed(embed), first_msg)
                except Exception:
                    continue
        else:
            async for msg in channel.history(limit=POST_SCAN_LIMIT):
                if not msg.embeds:
                    continue
                embed = msg.embeds[0]
                if not embed.url or "/Recruit/GI_Read/" not in embed.url:
                    continue
                job_id = embed.url.split("/Recruit/GI_Read/")[-1].split("?")[0].strip()
                if job_id and job_id not in result:
                    result[job_id] = (msg, _deadline_from_embed(embed), msg)

        return result

    async def _delete_job_post(
        self,
        target: discord.Thread | discord.Message,
        first_msg: discord.Message,
    ) -> None:
        """포럼은 스레드 전체, 텍스트 채널은 본문과 이어진 부가 메시지를 삭제합니다."""
        extra_messages: list[discord.Message] = []

        if isinstance(target, discord.Message):
            bot_user = self.bot.user
            if bot_user is not None:
                async for msg in first_msg.channel.history(
                    after=first_msg.created_at,
                    oldest_first=True,
                    limit=TEXT_EXTRA_DELETE_SCAN_LIMIT,
                ):
                    if msg.id == first_msg.id:
                        continue
                    if msg.embeds and any(
                        embed.url and "/Recruit/GI_Read/" in embed.url
                        for embed in msg.embeds
                    ):
                        break
                    if msg.author.id != bot_user.id or msg.embeds:
                        break
                    extra_messages.append(msg)

        await target.delete()

        for msg in extra_messages:
            try:
                await msg.delete()
            except (discord.Forbidden, discord.HTTPException, discord.NotFound):
                continue

    # ── 일일 업데이트 ─────────────────────────

    @tasks.loop(time=datetime.time(hour=UPDATE_HOUR, tzinfo=KST))
    async def daily_update(self) -> None:
        """매일: 만료된 공고 삭제 + 활성 공고 정보 업데이트."""
        channel = self.bot.get_channel(JOB_CHANNEL_ID)
        if not isinstance(channel, (discord.TextChannel, discord.ForumChannel)):
            return

        logger.info("일일 업데이트 시작")
        posts = await self._collect_channel_posts(channel)
        expired_count = updated_count = 0

        for job_id, (target, deadline_raw, first_msg) in posts.items():
            await asyncio.sleep(random.uniform(1.5, 3.5))

            job_dict = _job_dict_from_embed(first_msg.embeds[0])
            job_dict["id"] = job_id
            detail = await self._fetch_detail(job_id)
            latest_deadline = _deadline_from_detail(detail)
            if latest_deadline:
                deadline_raw = latest_deadline
                job_dict["deadline"] = latest_deadline
            elif job_dict.get("deadline"):
                deadline_raw = job_dict["deadline"]

            if _is_deadline_passed(deadline_raw):
                # 만료 → 삭제
                try:
                    await self._delete_job_post(target, first_msg)
                    self.seen.discard(job_id)
                    expired_count += 1
                    logger.info("만료 삭제: %s (마감: %s)", job_id, deadline_raw)
                except (discord.Forbidden, discord.HTTPException, discord.NotFound) as e:
                    logger.warning("삭제 실패 (%s): %s", job_id, e)
            else:
                # 활성 → 상세 재크롤링 후 embed 수정
                if not detail:
                    logger.warning("상세 정보 없음 — 업데이트 건너뜀 (%s)", job_id)
                    continue
                try:
                    new_embeds = self._build_embeds(job_dict, detail)
                    await first_msg.edit(embeds=new_embeds)
                    updated_count += 1
                except (discord.Forbidden, discord.NotFound):
                    pass
                except Exception as e:
                    logger.error("업데이트 실패 (%s): %s", job_id, e)

        if expired_count or updated_count:
            _save_seen(self.seen)

        logger.info(
            "일일 업데이트 완료 — 만료 삭제 %d건 / 정보 업데이트 %d건",
            expired_count, updated_count,
        )

    @daily_update.before_loop
    async def before_daily_update(self) -> None:
        await self.bot.wait_until_ready()
        logger.info("일일 업데이트 스케줄 준비 완료 (매일 KST %02d:00)", UPDATE_HOUR)

    # ── 채널 히스토리 복원 ───────────────────

    async def _restore_seen_from_channel(
        self, channel: discord.TextChannel | discord.ForumChannel
    ) -> None:
        """
        채널에 이미 올라간 공고 embed의 URL에서 job_id를 추출해 seen에 추가합니다.
        Render처럼 파일시스템이 재시작 시 초기화되는 환경에서 중복 게시를 방지합니다.
        """
        count_before = len(self.seen)

        def _extract_id(url: str) -> str | None:
            if "/Recruit/GI_Read/" in url:
                return url.split("/Recruit/GI_Read/")[-1].split("?")[0].strip() or None
            return None

        try:
            if isinstance(channel, discord.ForumChannel):
                # 활성 스레드
                for thread in channel.threads:
                    async for msg in thread.history(limit=1, oldest_first=True):
                        for embed in msg.embeds:
                            if embed.url:
                                jid = _extract_id(embed.url)
                                if jid:
                                    self.seen.add(jid)
                # 보관된 스레드
                async for thread in channel.archived_threads(limit=300):
                    async for msg in thread.history(limit=1, oldest_first=True):
                        for embed in msg.embeds:
                            if embed.url:
                                jid = _extract_id(embed.url)
                                if jid:
                                    self.seen.add(jid)
            else:
                async for msg in channel.history(limit=500):
                    for embed in msg.embeds:
                        if embed.url:
                            jid = _extract_id(embed.url)
                            if jid:
                                self.seen.add(jid)
        except (discord.Forbidden, discord.HTTPException) as e:
            logger.warning("채널 히스토리 복원 실패: %s", e)
            return

        added = len(self.seen) - count_before
        if added:
            logger.info("채널 히스토리에서 기존 공고 %d건 복원", added)
            _save_seen(self.seen)

    # ── 백필 ─────────────────────────────────

    async def _initial_backfill(
        self, channel: discord.TextChannel | discord.ForumChannel
    ) -> None:
        logger.info("최초 실행 — 최근 %d일 공고 소급 시작", BACKFILL_DAYS)
        backfill: list[dict] = []
        queued_ids: set[str] = set()  # 이번 소급에서 이미 추가한 ID (페이지 간 중복 방지)

        for page in range(1, BACKFILL_MAX_PAGES + 1):
            page_jobs = await self._fetch_page(page)
            if not page_jobs:
                break

            for job in page_jobs:
                if job["id"] in self.seen or job["id"] in queued_ids:
                    continue
                if (
                    _reg_time_within_days(job.get("reg_time", ""), BACKFILL_DAYS)
                    and _location_ok(job.get("location", ""))
                ):
                    backfill.append(job)
                    queued_ids.add(job["id"])

            parseable = [
                j for j in page_jobs
                if re.search(r"\d+일 전", j.get("reg_time", ""))
            ]
            if parseable and all(
                not _reg_time_within_days(j["reg_time"], BACKFILL_DAYS)
                for j in parseable
            ):
                break

            if page < BACKFILL_MAX_PAGES:
                await asyncio.sleep(random.uniform(5.0, 10.0))

        if not backfill:
            logger.info("소급할 최근 공고 없음 — 현재 ID 기록 후 종료")
            first = await self._fetch_page(1)
            for j in first:
                self.seen.add(j["id"])
            _save_seen(self.seen)
            return

        logger.info(
            "소급 대상 %d건 — 상세 크롤링 후 %.0f초 간격으로 전송 시작",
            len(backfill), BACKFILL_DELAY_SEC,
        )
        footer = f"잡코리아 신입 채용공고 (최근 {BACKFILL_DAYS}일)"

        for idx, job in enumerate(backfill, 1):
            try:
                detail = await self._fetch_detail(job["id"])
                await self._send_post(channel, job, detail, footer)
                self.seen.add(job["id"])
                logger.info(
                    "소급 전송 (%d/%d): [%s] %s",
                    idx, len(backfill), job["company"], job["title"],
                )
                await asyncio.sleep(BACKFILL_DELAY_SEC)
            except Exception as e:
                logger.error("소급 전송 실패 (%s): %s", job.get("company"), e)

        _save_seen(self.seen)
        logger.info("소급 완료 — 총 %d건 전송", len(backfill))

    # ── 정기 체크 ─────────────────────────────

    @tasks.loop(minutes=CHECK_INTERVAL_MINUTES)
    async def check_jobs(self) -> None:
        if not JOB_CHANNEL_ID:
            return

        channel = self.bot.get_channel(JOB_CHANNEL_ID)
        if not isinstance(channel, (discord.TextChannel, discord.ForumChannel)):
            return

        jobs = await self._fetch_page(page=1)
        new_jobs = [
            j for j in jobs
            if j["id"] not in self.seen and _location_ok(j.get("location", ""))
        ]

        if new_jobs:
            logger.info("새 공고 %d건 발견 — 상세 크롤링 후 전송 시작", len(new_jobs))

        for job in new_jobs:
            try:
                detail = await self._fetch_detail(job["id"])
                await self._send_post(channel, job, detail)
                self.seen.add(job["id"])
                logger.info(
                    "전송: [%s] %s / %s",
                    job["company"], job["title"], job.get("location", ""),
                )
                await asyncio.sleep(random.uniform(1.0, 2.5))
            except Exception as e:
                logger.error("전송 실패 (%s): %s", job.get("company"), e)

        if new_jobs:
            _save_seen(self.seen)
            logger.info("정기 체크 완료 — %d건 알림", len(new_jobs))

    @check_jobs.before_loop
    async def before_check_jobs(self) -> None:
        await self.bot.wait_until_ready()

        if not JOB_CHANNEL_ID:
            return

        channel = self.bot.get_channel(JOB_CHANNEL_ID)
        if not isinstance(channel, (discord.TextChannel, discord.ForumChannel)):
            return

        # 1. 채널 히스토리에서 기존 공고 복원 (Render 재시작 후 중복 방지)
        await self._restore_seen_from_channel(channel)

        # 2. 히스토리 복원 후에도 seen이 비어있으면 진짜 첫 실행 → 소급
        if not self.seen:
            await self._initial_backfill(channel)


async def setup(bot: commands.Bot) -> None:
    if not ENABLED:
        logger.info("비활성화 상태입니다.")
        return
    if not JOB_CHANNEL_ID:
        logger.warning("JOB_CHANNEL_ID가 0입니다.")
    await bot.add_cog(JobKorea(bot))
    logger.info(
        "로드 완료 (채널=%d, 허용지역=%s)",
        JOB_CHANNEL_ID, ALLOWED_LOCATIONS,
    )
