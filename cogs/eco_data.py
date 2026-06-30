"""ASTRA 통합 생태계 — 정의(상수) 모듈.

생명체/재료/희귀도 정의는 여기 코드에 두고, 보유/상태만 DB에 저장한다.
Phase 1(채집)에서 사용. 이후 재배/요리/펫이 같은 재료 키를 공유한다.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

_KST = timezone(timedelta(hours=9))


def current_season() -> str:
    return datetime.now(_KST).strftime("%Y-%m")


# 도감 마일스톤 (수집 종 수 -> 보상)
DEX_MILESTONES: list[tuple[int, int]] = [(5, 500), (10, 2000), (15, 5000), (17, 15000)]


class Rarity:
    COMMON = "common"
    UNCOMMON = "uncommon"
    RARE = "rare"
    EPIC = "epic"
    LEGENDARY = "legendary"


# 등급 -> (라벨, 색, 스폰 가중치, 첫 포획 보너스 포인트, 이모지)
RARITY_META: dict[str, tuple[str, int, int, int, str]] = {
    Rarity.COMMON:    ("일반", 0x9FB0CC, 60, 50,   "⬜"),
    Rarity.UNCOMMON:  ("고급", 0x22D3EE, 25, 150,  "🟦"),
    Rarity.RARE:      ("희귀", 0x9B8CFF, 10, 400,  "🟪"),
    Rarity.EPIC:      ("영웅", 0xF59E0B, 4,  1000, "🟧"),
    Rarity.LEGENDARY: ("전설", 0xFBBF24, 1,  3000, "🟨"),
}

# 재료 key -> (이름, 이모지)
MATERIALS: dict[str, tuple[str, str]] = {
    "stardust":   ("별가루",   "✨"),
    "meteor":     ("운석조각", "☄️"),
    "nebula":     ("성운정수", "🌫️"),
    "light":      ("빛결정",   "💎"),
    "darkmatter": ("암흑물질", "🌑"),
    "spore":      ("외계포자", "🍄"),  # 재배 부산물(추후 Phase)
}


@dataclass(frozen=True)
class Creature:
    id: str
    name: str
    emoji: str
    rarity: str
    hp: int
    atk: int
    dfn: int
    spd: int
    drop_key: str
    drop_min: int
    drop_max: int


CREATURES: list[Creature] = [
    # 일반
    Creature("stardust_moth", "별먼지나비",   "🦋", Rarity.COMMON,    30,  8,  6, 14, "stardust", 1, 2),
    Creature("meteor_crab",   "운석게",       "🦀", Rarity.COMMON,    42, 10,  9,  6, "stardust", 1, 2),
    Creature("nebula_snail",  "성운달팽이",   "🐌", Rarity.COMMON,    50,  6, 12,  4, "stardust", 1, 2),
    # 고급
    Creature("crystal_fox",   "크리스탈여우", "🦊", Rarity.UNCOMMON,  60, 16, 12, 16, "meteor",   1, 2),
    Creature("gas_jelly",     "가스해파리",   "🎐", Rarity.UNCOMMON,  70, 12, 16, 12, "meteor",   1, 2),
    # 희귀
    Creature("blackhole_cat", "블랙홀고양이", "🐈‍⬛", Rarity.RARE,     90, 24, 18, 20, "nebula",   1, 1),
    Creature("aurora_drake",  "오로라새끼용", "🐲", Rarity.RARE,      100, 22, 22, 16, "nebula",   1, 1),
    # 영웅
    Creature("supernova_wolf", "초신성늑대",  "🐺", Rarity.EPIC,      140, 34, 26, 24, "light",    1, 1),
    # 전설
    Creature("galaxy_whale",  "은하수고래",   "🐋", Rarity.LEGENDARY, 220, 40, 40, 14, "darkmatter", 1, 1),
    Creature("time_cocoon",   "시간고치",     "🛸", Rarity.LEGENDARY, 180, 50, 30, 30, "darkmatter", 1, 1),
    # ── Phase 8 추가 ──
    Creature("photon_rabbit", "광자토끼",     "🐇", Rarity.COMMON,    28,  9,  5, 16, "stardust", 1, 2),
    Creature("magnet_snake",  "자기장뱀",     "🐍", Rarity.COMMON,    46, 11, 10,  8, "stardust", 1, 2),
    Creature("plasma_dolphin","플라즈마돌고래","🐬", Rarity.UNCOMMON,  65, 15, 13, 17, "meteor",   1, 2),
    Creature("gravity_spider","중력거미",     "🕷️", Rarity.UNCOMMON,  62, 18, 14, 10, "meteor",   1, 2),
    Creature("pulsar_owl",    "펄사올빼미",   "🦉", Rarity.RARE,      95, 23, 19, 19, "nebula",   1, 1),
    Creature("quasar_tiger",  "퀘이사호랑이", "🐯", Rarity.EPIC,     135, 36, 24, 26, "light",    1, 1),
    Creature("dimension_whale","차원고래",    "🌌", Rarity.LEGENDARY, 200, 44, 38, 18, "darkmatter", 1, 1),
]

CREATURE_BY_ID: dict[str, Creature] = {c.id: c for c in CREATURES}
_CREATURES_BY_RARITY: dict[str, list[Creature]] = {}
for _c in CREATURES:
    _CREATURES_BY_RARITY.setdefault(_c.rarity, []).append(_c)

_RARITY_ORDER = [Rarity.COMMON, Rarity.UNCOMMON, Rarity.RARE, Rarity.EPIC, Rarity.LEGENDARY]


def get_creature(creature_id: str) -> Creature | None:
    return CREATURE_BY_ID.get(creature_id)


def material_name(key: str) -> str:
    meta = MATERIALS.get(key)
    if not meta:
        return key
    return f"{meta[1]} {meta[0]}"


def rarity_label(rarity: str) -> str:
    meta = RARITY_META.get(rarity)
    return f"{meta[4]} {meta[0]}" if meta else rarity


def roll_spawn() -> Creature:
    """희귀도 가중치로 등급을 뽑고, 그 등급 내에서 균등하게 생명체를 고른다."""
    rarities = [r for r in _RARITY_ORDER if _CREATURES_BY_RARITY.get(r)]
    weights = [RARITY_META[r][2] for r in rarities]
    rarity = random.choices(rarities, weights=weights, k=1)[0]
    return random.choice(_CREATURES_BY_RARITY[rarity])


# ─── 진행도 EXP 커브 (스킬/펫 공용) ────────────────────────────────────────────
def exp_to_next(level: int) -> int:
    return level * 100


def apply_exp(level: int, exp: int, gain: int) -> tuple[int, int]:
    exp += max(0, gain)
    while exp >= exp_to_next(level):
        exp -= exp_to_next(level)
        level += 1
    return level, exp


# ─── 재배: 씨앗 / 작물 ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SeedSpec:
    base: str
    seed_name: str
    crop_name: str
    crop_emoji: str
    price: int
    voice_hours: float
    crop_min: int
    crop_max: int
    farm_level: int


SEEDS: dict[str, SeedSpec] = {
    "moonshroom":   SeedSpec("moonshroom",   "달빛버섯 씨앗", "달빛버섯", "🍄", 200,  1.5, 2, 4, 1),
    "nebula_grass": SeedSpec("nebula_grass", "성운초 씨앗",   "성운초",   "🌿", 500,  3.0, 3, 3, 3),
    "star_apple":   SeedSpec("star_apple",   "별사과 씨앗",   "별사과",   "🍎", 1200, 6.0, 2, 2, 6),
    "time_flower":  SeedSpec("time_flower",  "시간꽃 씨앗",   "시간꽃",   "🌸", 3000, 12.0, 1, 1, 10),
    "meteor_cactus":SeedSpec("meteor_cactus","운석선인장 씨앗","운석선인장","🌵", 800, 4.0, 2, 2, 4),
    "galaxy_rose":  SeedSpec("galaxy_rose",  "은하장미 씨앗", "은하장미", "🌹", 2000, 8.0, 1, 1, 8),
}


def seed_key(base: str) -> str:
    return f"seed_{base}"


def crop_key(base: str) -> str:
    return f"crop_{base}"


# ─── 요리/제작: 레시피 ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class RecipeSpec:
    key: str
    name: str
    emoji: str
    category: str            # "food" | "item"
    ingredients: dict        # item_key -> qty
    effect: dict             # {"type": ..., "value": ...}
    cook_level: int


RECIPES: dict[str, RecipeSpec] = {
    "cosmic_porridge": RecipeSpec("cosmic_porridge", "우주죽", "🍲", "food", {"crop_moonshroom": 2, "stardust": 1}, {"type": "pet_exp", "value": 50}, 1),
    "nebula_stew":     RecipeSpec("nebula_stew", "성운스튜", "🥘", "food", {"crop_nebula_grass": 2, "meteor": 2}, {"type": "pet_intimacy", "value": 10}, 3),
    "star_pie":        RecipeSpec("star_pie", "별사과파이", "🥧", "food", {"crop_star_apple": 2, "light": 1}, {"type": "pet_exp", "value": 150}, 5),
    "fertilizer":      RecipeSpec("fertilizer", "비료", "🌿", "item", {"spore": 3}, {"type": "fertilizer"}, 2),
    "catch_net":       RecipeSpec("catch_net", "포획망", "🕸️", "item", {"meteor": 2, "light": 1}, {"type": "catch_net"}, 4),
    "incubator":       RecipeSpec("incubator", "부화기", "🥚", "item", {"darkmatter": 2, "light": 2}, {"type": "incubator"}, 7),
    "cosmic_salad":    RecipeSpec("cosmic_salad", "우주샐러드", "🥗", "food", {"crop_galaxy_rose": 1, "crop_star_apple": 1}, {"type": "pet_exp", "value": 200}, 6),
    "super_fertilizer":RecipeSpec("super_fertilizer", "강화비료", "💪", "item", {"spore": 5, "nebula": 1}, {"type": "fertilizer"}, 5),
}


# ─── 펫 ───────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class PetSpec:
    species: str
    name: str
    emoji: str
    rarity: str
    hp: int
    atk: int
    dfn: int
    spd: int
    ability: str             # "catch_boost" | "auto_gather" | "battle"
    evolves_to: str | None = None  # 진화 후 종 (None이면 최종 단계)
    evolve_level: int = 0          # 진화 가능 최소 레벨


ABILITY_LABEL = {
    "catch_boost": "🎯 채집 동행(포획 보너스)",
    "auto_gather": "⛏️ 자동채집(시간당 재료)",
    "battle":      "⚔️ 배틀 특화",
}

PETS: dict[str, PetSpec] = {
    # ── 기본 단계 (진화 가능: Lv.20) ──
    "stardust_pup":    PetSpec("stardust_pup", "별먼지강아지", "🐶", Rarity.COMMON,    40, 10,  8, 12, "catch_boost", evolves_to="star_wolf",       evolve_level=20),
    "meteor_kit":      PetSpec("meteor_kit", "운석새끼", "🐱", Rarity.COMMON,          44, 12,  9, 10, "auto_gather", evolves_to="meteor_lynx",      evolve_level=20),
    "crystal_fox_pet": PetSpec("crystal_fox_pet", "크리스탈여우", "🦊", Rarity.RARE,    70, 20, 14, 18, "catch_boost", evolves_to="crystal_ninetails",evolve_level=20),
    "aurora_drake_pet":PetSpec("aurora_drake_pet", "오로라용", "🐲", Rarity.RARE,       90, 24, 20, 16, "battle",      evolves_to="aurora_dragon",    evolve_level=20),
    "galaxy_whale_pet":PetSpec("galaxy_whale_pet", "은하수고래", "🐋", Rarity.LEGENDARY,160, 34, 34, 12, "auto_gather", evolves_to="cosmic_leviathan", evolve_level=20),
    "nebula_cat":      PetSpec("nebula_cat", "성운고양이", "🐈", Rarity.RARE,            62, 18, 14, 18, "catch_boost", evolves_to="nebula_tiger",     evolve_level=20),
    "pulsar_owl_pet":  PetSpec("pulsar_owl_pet", "펄사올빼미", "🦉", Rarity.LEGENDARY,   150, 38, 30, 26, "battle",      evolves_to="pulsar_phoenix",   evolve_level=20),
    # ── 진화 단계 (최종) ──
    "star_wolf":        PetSpec("star_wolf", "별빛늑대", "🐺", Rarity.RARE,             72, 19, 15, 20, "catch_boost"),
    "meteor_lynx":      PetSpec("meteor_lynx", "운석스라소니", "🐆", Rarity.RARE,        78, 20, 16, 16, "auto_gather"),
    "crystal_ninetails":PetSpec("crystal_ninetails", "크리스탈구미호", "🦊", Rarity.LEGENDARY, 120, 34, 24, 30, "catch_boost"),
    "aurora_dragon":    PetSpec("aurora_dragon", "오로라드래곤", "🐉", Rarity.LEGENDARY, 150, 40, 33, 26, "battle"),
    "cosmic_leviathan": PetSpec("cosmic_leviathan", "코스믹리바이어던", "🐳", Rarity.LEGENDARY, 260, 55, 55, 18, "auto_gather"),
    "nebula_tiger":     PetSpec("nebula_tiger", "성운호랑이", "🐅", Rarity.LEGENDARY,    105, 30, 24, 28, "catch_boost"),
    "pulsar_phoenix":   PetSpec("pulsar_phoenix", "펄사피닉스", "🦅", Rarity.LEGENDARY,  240, 62, 48, 40, "battle"),
}
# 진화형(다른 종의 evolves_to 대상)은 랜덤 풀에서 제외 — 진화로만 획득
_EVOLVED_SPECIES = {p.evolves_to for p in PETS.values() if p.evolves_to}
_PETS_BY_RARITY: dict[str, list[str]] = {}
for _s, _p in PETS.items():
    if _s in _EVOLVED_SPECIES:
        continue
    _PETS_BY_RARITY.setdefault(_p.rarity, []).append(_s)


def pet_stats_at(spec: PetSpec, level: int) -> tuple[int, int, int, int]:
    f = 1 + 0.1 * (level - 1)
    return int(spec.hp * f), int(spec.atk * f), int(spec.dfn * f), int(spec.spd * f)


# ─── 협동 보스 레이드 ──────────────────────────────────────────────────────────
@dataclass(frozen=True)
class BossSpec:
    key: str
    name: str
    emoji: str
    hp: int
    dfn: int
    reward_pool: int   # 격파 시 기여도 비례로 분배할 총 포인트
    drop_key: str      # 격파 보상 재료
    drop_qty: int


BOSSES: dict[str, BossSpec] = {
    "void_titan":  BossSpec("void_titan", "공허의 타이탄", "👁️", 3000, 15, 15000, "darkmatter", 2),
    "star_kraken": BossSpec("star_kraken", "별바다 크라켄", "🐙", 6000, 25, 30000, "darkmatter", 3),
    "nova_golem":  BossSpec("nova_golem", "초신성 골렘", "🗿", 10000, 35, 60000, "light", 4),
}


def roll_boss() -> BossSpec:
    return random.choice(list(BOSSES.values()))


def get_boss(key: str) -> BossSpec | None:
    return BOSSES.get(key)


def roll_pet_species(boosted: bool = False) -> str:
    # 부화기(boosted)면 등급 상향
    tiers = [(Rarity.COMMON, 60), (Rarity.RARE, 30), (Rarity.LEGENDARY, 10)] if boosted \
        else [(Rarity.COMMON, 85), (Rarity.RARE, 13), (Rarity.LEGENDARY, 2)]
    tiers = [(r, w) for r, w in tiers if _PETS_BY_RARITY.get(r)]
    r = random.choices([t[0] for t in tiers], weights=[t[1] for t in tiers], k=1)[0]
    return random.choice(_PETS_BY_RARITY[r])


def roll_seed_bases(n: int = 3) -> list[str]:
    bases = list(SEEDS.keys())
    weights = [10 if SEEDS[b].farm_level <= 3 else (4 if SEEDS[b].farm_level <= 6 else 1) for b in bases]
    return random.choices(bases, weights=weights, k=n)


# ─── 가챠 팩 ───────────────────────────────────────────────────────────────────
GACHA_PACKS: dict[str, tuple[str, int]] = {
    "생명체": ("생명체 팩", 300),
    "알":     ("알 팩", 800),
    "씨앗":   ("씨앗 팩", 500),
}


# ─── 아이템 이름 레지스트리 (가방/마켓 공용) ───────────────────────────────────
ITEM_INFO: dict[str, tuple[str, str]] = {}
for _k, (_n, _e) in MATERIALS.items():
    ITEM_INFO[_k] = (_n, _e)
for _b, _s in SEEDS.items():
    ITEM_INFO[seed_key(_b)] = (_s.seed_name, "🌱")
    ITEM_INFO[crop_key(_b)] = (_s.crop_name, _s.crop_emoji)
for _rk, _r in RECIPES.items():
    ITEM_INFO[_rk] = (_r.name, _r.emoji)
ITEM_INFO["egg"] = ("우주 알", "🥚")  # 알 가챠 결과(거래 가능) → /펫 부화


def item_label(key: str) -> str:
    info = ITEM_INFO.get(key)
    if info:
        return f"{info[1]} {info[0]}"
    return f"📦 {key}"
