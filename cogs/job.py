from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from . import hardcoded_config as cfg
from .database import get_db_connection
from .db_repo import add_user_points

WORK_COOLDOWN_MINUTES = 30
ASTRA_FOOTER = "ASTRA · 직업 시스템"

try:
    JOB_CHANNEL_ID = int(cfg.JOB_CHANNEL_ID)
except (ValueError, TypeError, AttributeError):
    JOB_CHANNEL_ID = 0


async def _reject_wrong_channel(interaction: discord.Interaction) -> bool:
    """직업 전용 채널이 아니면 안내하고 True 반환(명령 중단용)."""
    if JOB_CHANNEL_ID and interaction.channel_id != JOB_CHANNEL_ID:
        await interaction.response.send_message(
            f"직업 명령어는 <#{JOB_CHANNEL_ID}> 에서만 사용할 수 있습니다.", ephemeral=True
        )
        return True
    return False

# ─── 티어 색상 / 이름 ──────────────────────────────────────────────────────────

TIER_COLORS: dict[int, int] = {
    1: 0x8B949E,
    2: 0x3FB950,
    3: 0xF0883E,
    4: 0xBC8CFF,
    5: 0xE3B341,
}

TIER_NAMES: dict[int, str] = {
    1: "⭐ 알바",
    2: "⭐⭐ 정규직",
    3: "⭐⭐⭐ 전문직",
    4: "⭐⭐⭐⭐ 관리직",
    5: "⭐⭐⭐⭐⭐ 최고위",
}

TIER_MIN_LEVEL: dict[int, int] = {1: 0, 2: 10, 3: 30, 4: 50, 5: 70}

# ─── 직업 데이터 ───────────────────────────────────────────────────────────────

JOB_DATA: dict[str, dict[str, Any]] = {
    "convenience": {
        "name": "편의점 알바", "emoji": "🏪", "tier": 1, "min_level": 0,
        "min_pay": 50, "max_pay": 200,
        "messages": {
            "normal": [
                "오늘도 묵묵히 계산대를 지켰습니다. 손님이 많아 정신없었지만 잘 버텼어요.",
                "유통기한 확인을 하다 시간이 훌쩍 지나갔습니다.",
                "심야 시간대 편의점을 혼자 지키며 무사히 마감했습니다.",
                "삼각김밥 진열을 끝내고 퇴근 도장을 찍었습니다.",
            ],
            "bonus":   ["오늘따라 손님이 많아 사장님께 보너스를 받았습니다!"],
            "jackpot": ["복권 당첨 손님의 팁이 들어왔습니다! 대박이네요!"],
            "tired":   ["긴 야간 알바에 몸이 무거웠습니다. 겨우겨우 버텼어요."],
            "accident":["실수로 결제 오류를 냈다가 혼났습니다. 오늘은 재수가 없네요."],
        },
    },
    "delivery": {
        "name": "택배 기사", "emoji": "📦", "tier": 1, "min_level": 6,
        "min_pay": 70, "max_pay": 220,
        "messages": {
            "normal": [
                "무거운 박스와 씨름하며 배달을 완료했습니다.",
                "좁은 골목길을 뚫고 모든 물건을 제시간에 배달했어요.",
                "오늘 할당량 50개를 채우고 간신히 퇴근했습니다.",
                "경비원 없는 아파트에서 고객을 기다리며 땀을 흘렸습니다.",
            ],
            "bonus":   ["고객이 친절한 리뷰를 남겨 인센티브가 지급됐습니다!"],
            "jackpot": ["특급 당일 배송 물량을 전부 처리해 특별 수당이 터졌습니다!"],
            "tired":   ["폭우 속에서 배달하느라 온몸이 젖었습니다. 힘든 하루였어요."],
            "accident":["박스를 떨어뜨려 내용물이 파손됐습니다. 변상 걱정이네요..."],
        },
    },
    "cafe": {
        "name": "카페 알바", "emoji": "☕", "tier": 1, "min_level": 0,
        "min_pay": 60, "max_pay": 180,
        "messages": {
            "normal": [
                "라떼 아트를 완성하고 손님에게 칭찬을 들었습니다.",
                "러시 타임을 혼자 버텨냈습니다. 팔이 빠질 뻔 했어요.",
                "오늘도 달콤한 커피 향 속에서 하루를 보냈습니다.",
                "마감 청소를 끝내고 퇴근했습니다. 지치지만 뿌듯해요.",
            ],
            "bonus":   ["단골 손님이 팁을 두둑이 남겨줬습니다!"],
            "jackpot": ["SNS에 올린 라떼 아트가 바이럴됐습니다! 사장님이 특별 수당을 줬어요!"],
            "tired":   ["에스프레소 머신이 고장나 수동으로 버텼습니다. 손목이 아파요."],
            "accident":["실수로 주문을 잘못 내렸습니다. 다시 만드느라 시간이 날아갔어요."],
        },
    },
    "gas_station": {
        "name": "주유소 알바", "emoji": "⛽", "tier": 1, "min_level": 3,
        "min_pay": 55, "max_pay": 190,
        "messages": {
            "normal": [
                "주유기를 능숙하게 다뤄 손님을 만족시켰습니다.",
                "한여름 炎天下에서도 묵묵히 주유를 도왔습니다.",
                "세차 서비스까지 곁들여 손님에게 감사 인사를 받았습니다.",
                "야간 주유소를 혼자 지키며 무사히 새벽을 넘겼습니다.",
            ],
            "bonus":   ["트럭 기사님이 감사하다며 팁을 주셨습니다!"],
            "jackpot": ["유조차 대량 주유로 매출이 터졌습니다! 사장님이 두둑이 챙겨줬어요."],
            "tired":   ["뙤약볕에 서서 일하다 어지러울 뻔 했습니다."],
            "accident":["주유건을 잘못 꽂아 작은 소동이 벌어졌습니다. 다행히 큰일은 없었어요."],
        },
    },
    "office_worker": {
        "name": "회사원", "emoji": "💼", "tier": 2, "min_level": 10,
        "min_pay": 200, "max_pay": 550,
        "messages": {
            "normal": [
                "야근을 버티고 보고서를 제출했습니다. 팀장님이 고생했다고 했어요.",
                "회의가 세 개나 연속으로 있었지만 모두 마쳤습니다.",
                "엑셀 파일과 씨름하며 마감 기한을 지켜냈습니다.",
                "동료와 점심을 먹으며 기운을 충전하고 오후를 버텼습니다.",
            ],
            "bonus":   ["이번 달 KPI를 달성해 성과급이 지급됐습니다!"],
            "jackpot": ["분기 MVP로 선정돼 특별 보너스를 받았습니다!"],
            "tired":   ["야근 3일째, 몸은 힘들지만 일은 해냈습니다."],
            "accident":["중요한 파일을 잘못 삭제해 밤새 복구했습니다. 식은땀이 흘렀어요."],
        },
    },
    "teacher": {
        "name": "교사", "emoji": "📚", "tier": 2, "min_level": 14,
        "min_pay": 220, "max_pay": 600,
        "messages": {
            "normal": [
                "학생들에게 열정적으로 수업을 진행했습니다.",
                "오늘 수업 준비에 공을 들였더니 아이들이 집중했습니다.",
                "학부모 상담을 잘 마치고 퇴근했습니다.",
                "시험지 채점 더미를 다 처리하고 한숨 돌렸습니다.",
            ],
            "bonus":   ["학부모가 감사 선물을 보내왔습니다!"],
            "jackpot": ["올해 우수 교원으로 선정돼 포상금을 받았습니다!"],
            "tired":   ["학생 생활지도로 진이 빠진 하루였습니다."],
            "accident":["수업 중 빔프로젝터가 고장나 즉흥 수업을 진행했습니다."],
        },
    },
    "police": {
        "name": "경찰관", "emoji": "🚔", "tier": 2, "min_level": 18,
        "min_pay": 210, "max_pay": 580,
        "messages": {
            "normal": [
                "사건을 해결하고 시민을 안심시켰습니다.",
                "순찰 구역을 빠짐없이 돌고 이상 없음을 확인했습니다.",
                "민원 처리부터 현장 출동까지 바쁜 하루였습니다.",
                "교통 단속을 성공적으로 마쳤습니다.",
            ],
            "bonus":   ["시민의 감사 편지가 서장에게 전달돼 칭찬을 받았습니다!"],
            "jackpot": ["지명 수배 용의자를 검거해 포상금을 받았습니다!"],
            "tired":   ["밤새 현장 대기를 하고 교대 시간을 겨우 넘겼습니다."],
            "accident":["무전기 오작동으로 출동이 늦어졌습니다. 다음엔 더 조심해야겠어요."],
        },
    },
    "nurse": {
        "name": "간호사", "emoji": "💉", "tier": 2, "min_level": 22,
        "min_pay": 230, "max_pay": 610,
        "messages": {
            "normal": [
                "환자를 정성껏 돌보고 퇴근했습니다.",
                "야간 병동을 혼자 지키며 응급 상황을 잘 처리했습니다.",
                "주사와 투약 업무를 실수 없이 마쳤습니다.",
                "힘든 환자 가족을 위로하고 보람을 느꼈습니다.",
            ],
            "bonus":   ["환자 가족에게 감사 선물을 받았습니다!"],
            "jackpot": ["우수 간호사로 선정돼 병원 표창을 받았습니다!"],
            "tired":   ["12시간 연속 근무로 발이 퉁퉁 부었습니다."],
            "accident":["바쁜 와중에 차트를 혼동하는 실수를 저질렀습니다. 다행히 빨리 잡았어요."],
        },
    },
    "doctor": {
        "name": "의사", "emoji": "🩺", "tier": 3, "min_level": 40,
        "min_pay": 600, "max_pay": 1400,
        "messages": {
            "normal": [
                "복잡한 수술을 성공적으로 마쳤습니다. 집도의로서의 자부심을 느꼈어요.",
                "오늘도 수많은 차트를 검토하고 회진을 마쳤습니다.",
                "응급실에서 쉴 틈 없이 환자를 돌봤습니다.",
                "까다로운 보호자를 끈기 있게 설득해 동의를 이끌어냈습니다.",
            ],
            "bonus":   ["성공적인 수술로 학회 발표 초청을 받았습니다!"],
            "jackpot": ["TV 의학 프로그램 출연 요청이 들어왔습니다. 유명세를 탔네요!"],
            "tired":   ["연속 수술 세 건에 집중력이 한계에 달했지만 모두 마쳤습니다."],
            "accident":["수술 중 예상치 못한 변수가 생겼습니다. 다행히 큰일은 없었지만 진땀을 뺐어요."],
        },
    },
    "lawyer": {
        "name": "변호사", "emoji": "⚖️", "tier": 3, "min_level": 45,
        "min_pay": 650, "max_pay": 1500,
        "messages": {
            "normal": [
                "치열한 법정 공방 끝에 승소했습니다.",
                "밤새 판례를 검토하고 준비서면을 완성했습니다.",
                "의뢰인의 복잡한 사건을 차분하게 정리해 법적 전략을 세웠습니다.",
                "조정 절차에서 합리적인 합의를 이끌어냈습니다.",
            ],
            "bonus":   ["대형 기업 사건 수임에 성공했습니다!"],
            "jackpot": ["대법원 파기환송 판결을 이끌어냈습니다! 업계에서 화제가 됐어요!"],
            "tired":   ["마감에 쫓겨 밤새 서류를 작성했습니다. 눈이 따갑네요."],
            "accident":["중요한 증거를 제때 제출하지 못해 불리한 판결을 받았습니다."],
        },
    },
    "engineer": {
        "name": "엔지니어", "emoji": "💻", "tier": 3, "min_level": 35,
        "min_pay": 580, "max_pay": 1300,
        "messages": {
            "normal": [
                "까다로운 버그를 잡고 배포에 성공했습니다.",
                "코드 리뷰를 꼼꼼히 마치고 PR을 머지했습니다.",
                "서버 장애를 신속하게 복구해 팀원들에게 박수를 받았습니다.",
                "새 기능 스펙을 분석하고 설계 문서를 완성했습니다.",
            ],
            "bonus":   ["오픈소스 기여가 주목받아 협업 제안이 들어왔습니다!"],
            "jackpot": ["작성한 알고리즘이 성능 10배 개선을 달성했습니다! 전사 공유됐어요!"],
            "tired":   ["레거시 코드와 씨름하다 머리가 핑핑 돌았습니다."],
            "accident":["실수로 프로덕션에 잘못된 코드를 푸시해 롤백 소동이 벌어졌습니다."],
        },
    },
    "architect": {
        "name": "건축가", "emoji": "🏛️", "tier": 3, "min_level": 30,
        "min_pay": 560, "max_pay": 1250,
        "messages": {
            "normal": [
                "설계도를 완성하고 현장 감리를 마쳤습니다.",
                "클라이언트의 까다로운 요구를 도면에 완벽히 반영했습니다.",
                "구조 검토 회의를 주도해 설계 안전성을 확인했습니다.",
                "3D 모델링 작업을 마치고 프레젠테이션을 준비했습니다.",
            ],
            "bonus":   ["설계한 건물이 디자인 어워드 후보에 올랐습니다!"],
            "jackpot": ["대형 공공시설 설계 공모전에서 1위를 차지했습니다!"],
            "tired":   ["현장 감리와 설계 수정이 동시에 터져 정신없는 하루였습니다."],
            "accident":["도면 오류가 발견돼 전체 재검토를 해야 했습니다."],
        },
    },
    "team_leader": {
        "name": "팀장", "emoji": "📊", "tier": 4, "min_level": 50,
        "min_pay": 1500, "max_pay": 3000,
        "messages": {
            "normal": [
                "팀원들을 이끌고 분기 목표를 달성했습니다.",
                "성과 면담을 마치고 팀 사기를 끌어올렸습니다.",
                "경영진 보고를 깔끔하게 마무리했습니다.",
                "팀 내 갈등을 중재하고 분위기를 안정시켰습니다.",
            ],
            "bonus":   ["팀 전체가 목표 120% 달성으로 특별 보너스를 받았습니다!"],
            "jackpot": ["올해 최우수 팀장으로 선정돼 해외 연수 기회를 얻었습니다!"],
            "tired":   ["윗선과 팀원 사이에서 샌드위치가 된 하루였습니다."],
            "accident":["팀 프로젝트가 납기를 놓쳐 임원 질책을 받았습니다."],
        },
    },
    "director": {
        "name": "이사", "emoji": "🏢", "tier": 4, "min_level": 60,
        "min_pay": 1800, "max_pay": 3500,
        "messages": {
            "normal": [
                "이사회 발표를 성공적으로 마쳤습니다.",
                "신사업 전략 보고서를 완성하고 승인을 받았습니다.",
                "주요 파트너사와의 협상을 유리하게 마무리했습니다.",
                "임직원 경영 설명회를 주도해 신뢰를 쌓았습니다.",
            ],
            "bonus":   ["전략 발표가 투자자들의 호평을 받았습니다!"],
            "jackpot": ["M&A 협상을 성사시켜 회사 역사에 남을 성과를 냈습니다!"],
            "tired":   ["이사회 자료 준비로 며칠을 고생했습니다. 드디어 끝났어요."],
            "accident":["중요한 계약에서 조항 하나를 놓쳐 재협상이 필요해졌습니다."],
        },
    },
    "lab_director": {
        "name": "연구소장", "emoji": "🔬", "tier": 4, "min_level": 55,
        "min_pay": 1700, "max_pay": 3400,
        "messages": {
            "normal": [
                "획기적인 연구 결과를 논문으로 발표했습니다.",
                "연구팀 회의를 주재하고 방향성을 잡았습니다.",
                "국책 연구 과제 심사를 통과해 예산을 확보했습니다.",
                "해외 학술지 심사 의견을 반영해 논문을 수정 제출했습니다.",
            ],
            "bonus":   ["연구 결과가 국제 학술지 표지 논문으로 채택됐습니다!"],
            "jackpot": ["연구 성과를 기반으로 대형 기업 기술 이전 계약을 체결했습니다!"],
            "tired":   ["정부 과제 보고서 마감에 연구팀 전체가 밤샘했습니다."],
            "accident":["실험 데이터 오류가 발견돼 3개월치 결과를 재분석해야 합니다."],
        },
    },
    "ceo": {
        "name": "CEO", "emoji": "👔", "tier": 5, "min_level": 70,
        "min_pay": 3500, "max_pay": 7000,
        "messages": {
            "normal": [
                "전략 회의를 주도하고 대형 계약을 체결했습니다.",
                "투자자 IR 발표를 성공적으로 마쳤습니다.",
                "글로벌 파트너십 협상을 마무리했습니다.",
                "연간 사업 전략을 확정하고 전 직원에게 공유했습니다.",
            ],
            "bonus":   ["분기 실적이 시장 예상치를 상회해 주가가 급등했습니다!"],
            "jackpot": ["회사가 업계 1위를 달성했습니다! 언론이 일제히 보도했어요!"],
            "tired":   ["글로벌 출장 연속으로 시차 적응도 못 하고 일했습니다."],
            "accident":["핵심 임원 한 명이 갑자기 이탈해 위기 대응에 진땀을 뺐습니다."],
        },
    },
    "astronaut": {
        "name": "우주비행사", "emoji": "🚀", "tier": 5, "min_level": 80,
        "min_pay": 4000, "max_pay": 8000,
        "messages": {
            "normal": [
                "ASTRA 함선을 조종해 임무를 완수했습니다. 지구가 아름답게 보였어요.",
                "우주정거장 외부 선체 점검 임무를 성공적으로 마쳤습니다.",
                "무중력 환경에서 정밀 실험을 진행하고 데이터를 지구로 송신했습니다.",
                "성간 항법 장치를 점검하고 궤도 수정을 완료했습니다.",
            ],
            "bonus":   ["미지의 소행성에서 희귀 광물을 발견했습니다! 학계가 들썩였어요."],
            "jackpot": ["새로운 항성계를 발견해 ASTRA 역사에 이름을 남겼습니다!"],
            "tired":   ["장거리 항행으로 수면 부족이 누적됐지만 임무를 완수했습니다."],
            "accident":["통신 장비 이상으로 지구와 연락이 잠깐 끊겼습니다. 가슴이 철렁했어요."],
        },
    },
    "captain": {
        "name": "함장", "emoji": "🛸", "tier": 5, "min_level": 75,
        "min_pay": 3800, "max_pay": 7500,
        "messages": {
            "normal": [
                "함대를 지휘해 성간 항로를 개척했습니다.",
                "함선 전 승무원을 이끌고 위험 구역을 무사히 통과했습니다.",
                "행성 궤도 도킹 작전을 완벽하게 수행했습니다.",
                "함교에서 전략 브리핑을 마치고 항로를 확정했습니다.",
            ],
            "bonus":   ["적 함선과의 교섭을 평화적으로 마무리해 ASTRA 본부로부터 표창을 받았습니다!"],
            "jackpot": ["은하 외곽에서 미지의 문명 신호를 포착했습니다! 역사적인 발견이에요!"],
            "tired":   ["48시간 연속 항행 지휘로 함교 의자에 쓰러질 뻔 했습니다."],
            "accident":["항법 오류로 예정 항로에서 이탈했습니다. 긴급 수정으로 복귀했어요."],
        },
    },
}

# ─── DB 헬퍼 (동기) ────────────────────────────────────────────────────────────

def _get_user_level(guild_id: str, user_id: str) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT level FROM levels WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    row = cursor.fetchone()
    conn.close()
    return int(row[0]) if row else 0


def _get_user_job(guild_id: str, user_id: str) -> dict[str, Any] | None:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT job_id, last_work_at, total_earned, work_count "
        "FROM user_jobs WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "job_id": row[0],
        "last_work_at": row[1],
        "total_earned": int(row[2]),
        "work_count": int(row[3]),
    }


def _set_user_job(guild_id: str, user_id: str, job_id: str) -> None:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT last_work_at, total_earned, work_count "
        "FROM user_jobs WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    existing = cursor.fetchone()
    last_work_at = existing[0] if existing else None
    total_earned = int(existing[1]) if existing else 0
    work_count   = int(existing[2]) if existing else 0
    cursor.execute(
        "INSERT OR REPLACE INTO user_jobs "
        "(guild_id, user_id, job_id, last_work_at, total_earned, work_count) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (guild_id, user_id, job_id, last_work_at, total_earned, work_count),
    )
    conn.commit()
    conn.close()


def _record_work(guild_id: str, user_id: str, earned: int) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE user_jobs SET last_work_at = ?, "
        "total_earned = total_earned + ?, work_count = work_count + 1 "
        "WHERE guild_id = ? AND user_id = ?",
        (now, earned, guild_id, user_id),
    )
    conn.commit()
    conn.close()

# ─── 이벤트 롤 ────────────────────────────────────────────────────────────────

_EVENTS   = ["jackpot", "bonus", "normal", "tired", "accident"]
_WEIGHTS  = [1,         7,       87,       4,        1]

_MULTIPLIERS = {
    "jackpot":  3.0,
    "bonus":    1.5,
    "normal":   1.0,
    "tired":    0.5,
    "accident": 0.0,
}

_EVENT_LABELS = {
    "jackpot":  ("🎰 대박!", 0xE3B341),
    "bonus":    ("🎉 보너스!", 0x3FB950),
    "normal":   ("💼 일반", 0x5865F2),
    "tired":    ("😓 피곤", 0x8B949E),
    "accident": ("💥 사고", 0xE74C3C),
}

# ─── 직업 선택 UI ──────────────────────────────────────────────────────────────

def _available_jobs(level: int) -> list[str]:
    return [jid for jid, j in JOB_DATA.items() if j["min_level"] <= level]


def jobs_unlocked_at(level: int) -> list[tuple[str, dict]]:
    """레벨 채널에서 참조 — 정확히 이 레벨에서 처음 해금되는 직업 목록."""
    return [(jid, j) for jid, j in JOB_DATA.items() if j["min_level"] == level]


class _JobSelect(discord.ui.Select):
    def __init__(self, available: list[str], current_job_id: str | None):
        options: list[discord.SelectOption] = []
        for jid in available:
            j = JOB_DATA[jid]
            label = f"{j['emoji']} {j['name']}"
            if jid == current_job_id:
                label += " ✅"
            options.append(
                discord.SelectOption(
                    label=label,
                    value=jid,
                    description=f"Lv.{j['min_level']} 해금  ·  {j['min_pay']:,}~{j['max_pay']:,}P",
                    default=(jid == current_job_id),
                )
            )
        super().__init__(
            placeholder="직업을 선택하세요",
            options=options[:25],
            min_values=1,
            max_values=1,
        )
        self.selected: str | None = current_job_id

    async def callback(self, interaction: discord.Interaction) -> None:
        self.selected = self.values[0]
        await interaction.response.defer()


class _ConfirmButton(discord.ui.Button["_JobSelectView"]):
    def __init__(self):
        super().__init__(label="선택 확인", emoji="✅", style=discord.ButtonStyle.success)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: _JobSelectView = self.view  # type: ignore[assignment]

        if interaction.user.id != view.author_id:
            await interaction.response.send_message("본인만 사용할 수 있습니다.", ephemeral=True)
            return

        select: _JobSelect = view.children[0]  # type: ignore[assignment]
        if not select.selected:
            await interaction.response.send_message("먼저 직업을 선택해주세요.", ephemeral=True)
            return

        new_job_id  = select.selected
        prev_job_id = view.current_job_id

        await asyncio.to_thread(
            _set_user_job, view.guild_id, view.user_id, new_job_id
        )

        view.stop()
        for item in view.children:
            item.disabled = True  # type: ignore[union-attr]

        job = JOB_DATA[new_job_id]
        embed = discord.Embed(color=TIER_COLORS[job["tier"]])

        if prev_job_id and prev_job_id != new_job_id and prev_job_id in JOB_DATA:
            prev = JOB_DATA[prev_job_id]
            embed.title = "🔄 직업이 변경됐습니다!"
            embed.add_field(name="이전", value=f"{prev['emoji']} {prev['name']}", inline=True)
            embed.add_field(name="새 직업", value=f"{job['emoji']} {job['name']}", inline=True)
        else:
            embed.title = "✅ 직업이 설정됐습니다!"
            embed.description = f"{job['emoji']} **{job['name']}** 으로 결정됐습니다."

        embed.set_footer(text=ASTRA_FOOTER)
        await interaction.response.edit_message(embed=embed, view=view)


class _JobSelectView(discord.ui.View):
    def __init__(
        self,
        author_id: int,
        guild_id: str,
        user_id: str,
        available: list[str],
        current_job_id: str | None,
    ):
        super().__init__(timeout=60)
        self.author_id      = author_id
        self.guild_id       = guild_id
        self.user_id        = user_id
        self.current_job_id = current_job_id
        self.add_item(_JobSelect(available, current_job_id))
        self.add_item(_ConfirmButton())

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[union-attr]

# ─── Cog ──────────────────────────────────────────────────────────────────────

class Job(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    job_group = app_commands.Group(name="직업", description="직업 시스템 명령어")

    # ── /직업 선택 ────────────────────────────────────────────────────────────

    @job_group.command(name="선택", description="직업을 선택하거나 변경합니다.")
    @app_commands.guild_only()
    async def job_select(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if await _reject_wrong_channel(interaction):
            return

        guild_id = str(interaction.guild.id)
        user_id  = str(interaction.user.id)

        level    = await asyncio.to_thread(_get_user_level, guild_id, user_id)
        job_info = await asyncio.to_thread(_get_user_job, guild_id, user_id)
        current  = job_info["job_id"] if job_info and job_info["job_id"] in JOB_DATA else None

        available = _available_jobs(level)

        tier_line = ""
        for tier, min_lv in TIER_MIN_LEVEL.items():
            unlocked = level >= min_lv
            icon = "🔓" if unlocked else f"🔒 Lv.{min_lv}"
            tier_line += f"{TIER_NAMES[tier]} {icon}\n"

        current_str = (
            f"{JOB_DATA[current]['emoji']} **{JOB_DATA[current]['name']}**"
            if current else "없음 (미설정)"
        )

        embed = discord.Embed(
            title="💼 직업 선택",
            color=0x5865F2,
        )
        embed.add_field(name="현재 레벨", value=f"Lv. **{level}**", inline=True)
        embed.add_field(name="현재 직업", value=current_str, inline=True)
        embed.add_field(name="​", value="​", inline=True)
        embed.add_field(name="티어 해금 현황", value=tier_line, inline=False)
        embed.set_footer(text=f"{ASTRA_FOOTER}  ·  60초 안에 선택해주세요")

        view = _JobSelectView(
            author_id=interaction.user.id,
            guild_id=guild_id,
            user_id=user_id,
            available=available,
            current_job_id=current,
        )
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    # ── /직업 목록 ────────────────────────────────────────────────────────────

    @job_group.command(name="목록", description="전체 직업 목록과 레벨 조건을 확인합니다.")
    @app_commands.guild_only()
    async def job_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if await _reject_wrong_channel(interaction):
            return

        guild_id = str(interaction.guild.id)
        user_id  = str(interaction.user.id)
        level    = await asyncio.to_thread(_get_user_level, guild_id, user_id)
        job_info = await asyncio.to_thread(_get_user_job, guild_id, user_id)
        current  = job_info["job_id"] if job_info else None

        embed = discord.Embed(
            title="📋 직업 목록",
            description=f"현재 레벨: **Lv. {level}**",
            color=0x5865F2,
        )

        for tier in range(1, 6):
            jobs_in_tier = sorted(
                [(jid, j) for jid, j in JOB_DATA.items() if j["tier"] == tier],
                key=lambda x: x[1]["min_level"],
            )
            lines = []
            for jid, j in jobs_in_tier:
                unlocked = level >= j["min_level"]
                mark = "✅" if jid == current else ("" if unlocked else "🔒")
                pay_range = f"{j['min_pay']:,}~{j['max_pay']:,}P"
                lv_tag = f"Lv.{j['min_level']}"
                lines.append(f"{j['emoji']} {j['name']} {mark}  `{lv_tag}` · {pay_range}")
            tier_min = TIER_MIN_LEVEL[tier]
            lock_str = "" if level >= tier_min else f"  (Lv.{tier_min}~)"
            embed.add_field(
                name=f"{TIER_NAMES[tier]}{lock_str}",
                value="\n".join(lines),
                inline=False,
            )

        embed.set_footer(text=f"{ASTRA_FOOTER}  ·  /직업 선택 으로 직업을 고르세요")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── /직업 일하기 ──────────────────────────────────────────────────────────

    async def perform_work(self, guild_id: str, user_id: str) -> dict[str, Any]:
        """일하기 핵심 로직(채널/응답과 분리). AI DM 대행 등에서 재사용한다.

        반환 status: 'no_job' | 'cooldown'(remaining 초) | 'ok'(job/event/earned/work_count)
        """
        job_info = await asyncio.to_thread(_get_user_job, guild_id, user_id)
        if not job_info or job_info["job_id"] not in JOB_DATA:
            return {"status": "no_job"}

        # 쿨타임 체크
        if job_info["last_work_at"]:
            last_dt = datetime.fromisoformat(job_info["last_work_at"])
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            remaining = timedelta(minutes=WORK_COOLDOWN_MINUTES) - (
                datetime.now(timezone.utc) - last_dt
            )
            if remaining.total_seconds() > 0:
                return {"status": "cooldown", "remaining": int(remaining.total_seconds())}

        job_id = job_info["job_id"]
        job    = JOB_DATA[job_id]

        # 이벤트 결정
        event  = random.choices(_EVENTS, weights=_WEIGHTS, k=1)[0]
        base   = random.randint(job["min_pay"], job["max_pay"])
        earned = int(base * _MULTIPLIERS[event])

        # DB 업데이트
        await asyncio.to_thread(_record_work, guild_id, user_id, earned)
        if earned > 0:
            await asyncio.to_thread(add_user_points, guild_id, user_id, earned)

        # 일일 퀘스트 '일하기' 진행 기록
        dq = self.bot.get_cog("DailyQuest")
        if dq:
            try:
                await dq.record_action(int(guild_id), int(user_id), "work")  # type: ignore[attr-defined]
            except Exception:
                pass

        # 쿨타임 종료 DM 예약
        notifier = self.bot.get_cog("CooldownNotify")
        if notifier:
            try:
                await notifier.schedule(int(user_id), "work", WORK_COOLDOWN_MINUTES * 60, "일하기")
            except Exception:
                pass

        return {
            "status": "ok",
            "job": job,
            "job_id": job_id,
            "event": event,
            "earned": earned,
            "work_count": job_info["work_count"] + 1,
        }

    @job_group.command(name="일하기", description="일하고 포인트를 받습니다. (30분 쿨타임)")
    @app_commands.guild_only()
    async def job_work(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if await _reject_wrong_channel(interaction):
            return

        await interaction.response.defer()

        guild_id = str(interaction.guild.id)
        user_id  = str(interaction.user.id)
        result = await self.perform_work(guild_id, user_id)

        if result["status"] == "no_job":
            await interaction.followup.send(
                "직업이 없습니다! `/직업 선택` 으로 먼저 직업을 골라주세요.", ephemeral=True
            )
            return
        if result["status"] == "cooldown":
            m, s = divmod(result["remaining"], 60)
            await interaction.followup.send(
                f"⏳ 아직 쉬어야 해요! **{m}분 {s}초** 후에 다시 일할 수 있습니다.",
                ephemeral=True,
            )
            return

        job    = result["job"]
        event  = result["event"]
        earned = result["earned"]

        label, color = _EVENT_LABELS[event]
        msg  = random.choice(job["messages"][event])

        embed = discord.Embed(
            title=f"{job['emoji']} {job['name']} · {label}",
            description=msg,
            color=color,
        )
        if earned > 0:
            embed.add_field(name="획득 포인트", value=f"**{earned:,}** P", inline=True)
        else:
            embed.add_field(name="획득 포인트", value="**0** P (사고)", inline=True)
        embed.add_field(
            name="다음 일하기",
            value=f"<t:{int((datetime.now(timezone.utc) + timedelta(minutes=WORK_COOLDOWN_MINUTES)).timestamp())}:R>",
            inline=True,
        )
        embed.set_footer(text=f"{ASTRA_FOOTER}  ·  총 {result['work_count']}번째 출근")
        await interaction.followup.send(embed=embed)

    # ── /직업 정보 ────────────────────────────────────────────────────────────

    @job_group.command(name="정보", description="직업 카드를 확인합니다.")
    @app_commands.describe(유저="확인할 유저 (생략 시 본인)")
    @app_commands.guild_only()
    async def job_info(
        self,
        interaction: discord.Interaction,
        유저: discord.Member | None = None,
    ) -> None:
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if await _reject_wrong_channel(interaction):
            return

        target   = 유저 or interaction.user
        guild_id = str(interaction.guild.id)
        user_id  = str(target.id)

        job_info = await asyncio.to_thread(_get_user_job, guild_id, user_id)

        if not job_info or job_info["job_id"] not in JOB_DATA:
            name = "본인" if target == interaction.user else target.display_name
            await interaction.response.send_message(
                f"{name}은(는) 아직 직업이 없습니다.", ephemeral=True
            )
            return

        job = JOB_DATA[job_info["job_id"]]
        level = await asyncio.to_thread(_get_user_level, guild_id, user_id)

        last_str = "없음"
        if job_info["last_work_at"]:
            last_dt = datetime.fromisoformat(job_info["last_work_at"])
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            last_str = f"<t:{int(last_dt.timestamp())}:R>"

        embed = discord.Embed(
            title=f"{job['emoji']} {job['name']}",
            description=f"{TIER_NAMES[job['tier']]}",
            color=TIER_COLORS[job["tier"]],
        )
        embed.set_author(
            name=target.display_name,
            icon_url=target.display_avatar.url,
        )
        embed.add_field(name="레벨", value=f"Lv. **{level}**", inline=True)
        embed.add_field(name="총 출근", value=f"**{job_info['work_count']:,}** 회", inline=True)
        embed.add_field(name="총 수입", value=f"**{job_info['total_earned']:,}** P", inline=True)
        embed.add_field(
            name="급여 범위",
            value=f"{job['min_pay']:,}~{job['max_pay']:,} P / 회",
            inline=True,
        )
        embed.add_field(name="마지막 출근", value=last_str, inline=True)
        embed.set_footer(text=ASTRA_FOOTER)
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Job(bot))
