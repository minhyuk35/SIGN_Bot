<div align="center">

# SIGN Bot

**ASTRA 디스코드 커뮤니티 전용 다기능 봇**

경제 생태계, AI 마피아 게임, 취업 정보 스크래핑까지 통합한<br>
Python 기반 Discord 봇으로 Render에 24시간 배포 운영 중입니다.

[![Python](https://img.shields.io/badge/Python_3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![discord.py](https://img.shields.io/badge/discord.py-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discordpy.readthedocs.io/)
[![OpenAI](https://img.shields.io/badge/OpenAI_API-412991?style=for-the-badge&logo=openai&logoColor=white)](https://openai.com/)
[![SQLite](https://img.shields.io/badge/SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Render](https://img.shields.io/badge/Render-46E3B7?style=for-the-badge&logo=render&logoColor=black)](https://render.com/)

</div>

---

## 개요

SIGN은 `discord.py` 기반의 슬래시 커맨드 전용 Discord 봇입니다. 서버 자체 경제 시스템을 중심으로 미니게임, AI 연동, 정보 스크래핑 등 40개 이상의 Cog 모듈로 구성되어 있습니다. Cog 구조 덕분에 재시작 없이 개별 모듈만 핫리로드할 수 있고, Render의 Worker 서비스로 24시간 안정적으로 운영됩니다.

---

## 주요 기능

### 🪙 경제 시스템

서버 자체 화폐(포인트)를 중심으로 한 커뮤니티 경제 생태계입니다.

| 기능 | 설명 |
|------|------|
| 출석 · 레벨 | 매일 출석으로 포인트 획득, 채팅 활동으로 레벨업 |
| 일일 퀘스트 | 매일 초기화되는 퀘스트 완료 시 보상 지급 |
| 직업 | 직업을 선택하면 관련 활동에 보너스 적용 |
| 은행 | 포인트 예금·이자 시스템 |
| 복권 | 포인트를 배팅해 당첨 시 대규모 보상 |
| 포인트 상점 | 포인트로 서버 역할·아이템 구매 |
| 교환 | 유저 간 포인트 거래 |

### 🎮 미니게임

**마피아 (AI 연동)**
OpenAI API를 활용해 AI가 실제 플레이어처럼 참여하는 텍스트 마피아 게임. AI 플레이어는 자신의 역할(시민·마피아·의사 등)에 맞는 전략적 발언과 투표를 수행합니다. 인원이 부족해도 AI가 자동으로 빈 자리를 채워 게임을 진행할 수 있습니다.

| 게임 | 설명 |
|------|------|
| 마피아 | AI 플레이어 참여 가능한 멀티플레이 추리 게임 |
| 블랙잭 | 포인트 배팅 블랙잭 |
| 강도(Heist) | 다수 유저 협력 이벤트, 성공 시 포인트 분배 |
| 에코 배틀 / 레이드 | 생태계 기반 전투·레이드 콘텐츠 |
| 낚시 · 농장 · 요리 | 자원 수집 · 가공 생활형 콘텐츠 |
| 애완동물 | 포인트로 펫 육성 |

### 🤖 AI DM

OpenAI GPT 기반의 AI 전용 채팅 채널. 봇이 설정된 페르소나를 유지하며 유저와 대화합니다. 대화 컨텍스트를 유지해 자연스러운 흐름을 제공합니다.

### 💼 취업 정보 스크래핑

사람인(Saramin)과 잡코리아(JobKorea)의 채용공고를 실시간으로 검색해 Discord 임베드로 전송합니다. 키워드·직종 기반 필터링을 지원합니다.

### 🔧 서버 관리

| 기능 | 설명 |
|------|------|
| 온보딩 패널 | 신규 멤버 입장 시 역할 선택 UI |
| 티켓 시스템 | 문의·신고용 전용 채널 자동 생성 |
| 서버 로그 | 입퇴장, 닉네임 변경, 채널 수정 등 자동 기록 |
| 닉네임 포맷 | 서버 닉네임 규칙 자동 강제 적용 |
| 부스트 / 범프 보상 | 서버 부스트·범프 시 포인트 자동 지급 |
| 게임 룸 | 임시 게임 전용 음성 채널 자동 생성 |
| 리마인더 | 개인 알림 예약 |

---

## 아키텍처

```
SIGN_Bot/
├── bot.py              # 봇 진입점 · Cog 자동 로딩 · 싱글 인스턴스 잠금
├── main.py             # Render Worker 실행 래퍼
├── bot_logger.py       # 구조화 로깅
├── ai_players.py       # 마피아 AI 플레이어 로직 (OpenAI 연동)
├── cogs/               # 기능별 Cog 모듈 (40+개)
│   ├── mafia.py        # 마피아 게임
│   ├── ai_dm.py        # AI DM 채널
│   ├── eco_*.py        # 에코시스템 서브 기능
│   ├── saramin.py      # 사람인 스크래핑
│   ├── jobkorea.py     # 잡코리아 스크래핑
│   └── ...
├── render.yaml         # Render 배포 블루프린트
├── health.html         # 헬스체크 페이지
└── requirements.txt
```

**Cog 핫리로드** — `/reload <cog>` 커맨드로 봇 재시작 없이 개별 모듈만 갱신할 수 있습니다.

---

## 기술 스택

| 분류 | 기술 |
|------|------|
| 언어 | Python 3.11+ |
| 봇 프레임워크 | discord.py 2.3+ (슬래시 커맨드 / Cog) |
| AI | OpenAI API (GPT-4o) |
| 데이터베이스 | SQLite (봇 전용) · PostgreSQL (웹 공유) |
| 스크래핑 | BeautifulSoup4 · aiohttp |
| 배포 | Render — Worker 서비스 24시간 운영 |
| 설정 관리 | 환경 변수 (.env / Render Secret) |

---

## 배포 구조

`render.yaml` 블루프린트 기반으로 Render에 배포됩니다.

```
Render
├── Worker  → main.py      (봇 프로세스, 24시간 상시 실행)
└── Web     → health.html  (헬스체크 엔드포인트)
```

PostgreSQL 데이터베이스는 ASTRA 웹사이트와 공유해 웹과 봇 간 포인트·유저 데이터가 실시간 동기화됩니다.

---

## 환경 변수

```env
DISCORD_TOKEN=              # 디스코드 봇 토큰
OPENAI_API_KEY=             # OpenAI API 키 (마피아 AI · AI DM)
DATABASE_URL=               # PostgreSQL 연결 문자열
BOT_DB_PATH=                # SQLite 경로 (Render 퍼시스턴스 디스크)
BOT_ALLOWED_GUILD_ID=       # 봇이 동작할 서버 ID
COMMAND_PREFIX=             # 레거시 명령 접두사 (기본값: !)
```
