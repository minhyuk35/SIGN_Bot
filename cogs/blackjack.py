from __future__ import annotations

import asyncio
import random
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from .db_repo import credit_points_once, deduct_user_points

BJ_MIN_BET = 100
BJ_MAX_BET = 50_000

SUITS  = ["♠", "♥", "♦", "♣"]
RANKS  = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def _card_value(rank: str) -> int:
    if rank in ("J", "Q", "K"):
        return 10
    if rank == "A":
        return 11
    return int(rank)


def _hand_value(hand: list[str]) -> int:
    total = sum(_card_value(r) for r in hand)
    aces = hand.count("A")
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total


def _hand_str(hand: list[str]) -> str:
    return "  ".join(hand)


def _is_blackjack(hand: list[str]) -> bool:
    return len(hand) == 2 and _hand_value(hand) == 21


def _new_deck() -> list[str]:
    deck = [rank for rank in RANKS for _ in SUITS] * 2  # 2 decks
    random.shuffle(deck)
    return deck


def _build_embed(
    player_hand: list[str],
    dealer_hand: list[str],
    bet: int,
    reveal_dealer: bool,
    result: Optional[str] = None,
    points_delta: Optional[int] = None,
    doubled: bool = False,
) -> discord.Embed:
    player_val = _hand_value(player_hand)
    dealer_shown = _hand_str(dealer_hand) if reveal_dealer else f"{dealer_hand[0]}  🂠"
    dealer_val = _hand_value(dealer_hand) if reveal_dealer else _card_value(dealer_hand[0])

    if result == "win_blackjack":
        color, title = 0xFFD700, "🃏 블랙잭! 완벽한 승리!"
    elif result == "win":
        color, title = 0x2ECC71, "🎉 승리!"
    elif result == "push":
        color, title = 0xA8A8A8, "🤝 무승부"
    elif result == "bust":
        color, title = 0xE74C3C, "💥 버스트! 패배"
    elif result == "lose":
        color, title = 0xE74C3C, "😞 패배"
    else:
        color, title = 0x5865F2, "🃏 블랙잭"

    embed = discord.Embed(title=title, color=color)
    embed.add_field(
        name=f"딜러 (합계: {'?' if not reveal_dealer else dealer_val})",
        value=dealer_shown,
        inline=False,
    )
    embed.add_field(
        name=f"플레이어 (합계: {player_val}{'  🃏 블랙잭!' if _is_blackjack(player_hand) else ''})",
        value=_hand_str(player_hand),
        inline=False,
    )
    if doubled:
        # 더블다운: 베팅이 2배가 됐음을 '원금 → 2배'로 표기해 결과 칸과 헷갈리지 않게 한다.
        embed.add_field(name="베팅 ⚡더블", value=f"**{bet // 2:,}** → **{bet:,}** 포인트", inline=True)
    else:
        embed.add_field(name="베팅", value=f"**{bet:,}** 포인트", inline=True)

    if result and points_delta is not None:
        sign = "+" if points_delta >= 0 else ""
        embed.add_field(name="결과", value=f"**{sign}{points_delta:,}** 포인트", inline=True)

    if not result:
        embed.set_footer(text="Hit: 카드 추가 | Stand: 현재 유지 | Double: 배팅 2배 + 카드 1장")

    return embed


class BlackjackView(discord.ui.View):
    def __init__(
        self,
        cog: "Blackjack",
        guild_id: int,
        user_id: int,
        bet: int,
        deck: list[str],
        player: list[str],
        dealer: list[str],
    ):
        super().__init__(timeout=120)
        self.cog = cog
        self.guild_id = guild_id
        self.user_id = user_id
        self.bet = bet
        self.deck = deck
        self.player = player
        self.dealer = dealer
        self.doubled = False
        self.finished = False
        # 정산 멱등키: 게임 메시지가 만들어진 뒤 슬래시 핸들러에서 'bj:<message_id>'로 채운다.
        # 같은 게임의 정산은 항상 같은 키 → 프로세스가 2개여도 한 번만 지급된다.
        self.settlement_id: str | None = None

    def _draw(self) -> str:
        return self.deck.pop()

    def _settlement_key(self) -> str:
        if self.settlement_id:
            return self.settlement_id
        if self.message:
            return f"bj:{self.message.id}"
        return f"bj:user:{self.user_id}"  # 메시지가 없는 극단적 폴백(사실상 발생 안 함)

    def _settle_credit(self, result: str, points_delta: int) -> int:
        """돌려줄 포인트를 계산한다. 베팅은 게임 시작 시 이미 차감(에스크로)된 상태다.

        - 승리: 베팅 원금 + 순이익(points_delta=베팅)을 환급 → 순이익 +베팅 (1:1 배당).
        - 무승부: 베팅 원금만 환급 → 순이익 0.
        - 패배/버스트: 환급 없음 → 차감된 베팅 몰수.
        points_delta는 임베드에 표시되는 '순손익'이다.
        """
        if result in ("win", "win_blackjack"):
            return self.bet + points_delta
        if result == "push":
            return self.bet
        return 0

    async def _end_game(self, interaction: discord.Interaction, result: str, points_delta: int):
        if self.finished:  # 이미 정산된 게임은 절대 재정산하지 않는다(중복 지급 방지)
            return
        self.finished = True
        self.cog._active_games.discard(self.user_id)
        self.stop()  # 뷰 종료 → 정산 후 on_timeout이 결과 메시지를 덮어쓰지 못하게 함
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

        embed = _build_embed(self.player, self.dealer, self.bet, True, result, points_delta, self.doubled)
        await interaction.response.edit_message(embed=embed, view=self)

        credit = self._settle_credit(result, points_delta)
        if credit > 0:
            await asyncio.to_thread(
                credit_points_once, str(self.guild_id), str(self.user_id), credit, self._settlement_key()
            )

        dq = interaction.client.get_cog("DailyQuest")
        if dq:
            await dq.record_action(self.guild_id, self.user_id, "blackjack")  # type: ignore[attr-defined]

    async def _end_game_deferred(self, interaction: discord.Interaction, result: str, points_delta: int):
        """Double 버튼처럼 이미 defer()된 interaction에서 사용."""
        if self.finished:  # 중복 정산 방지
            return
        self.finished = True
        self.cog._active_games.discard(self.user_id)
        self.stop()
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

        embed = _build_embed(self.player, self.dealer, self.bet, True, result, points_delta, self.doubled)
        if self.message:
            await self.message.edit(embed=embed, view=self)

        credit = self._settle_credit(result, points_delta)
        if credit > 0:
            await asyncio.to_thread(
                credit_points_once, str(self.guild_id), str(self.user_id), credit, self._settlement_key()
            )

        dq = interaction.client.get_cog("DailyQuest")
        if dq:
            await dq.record_action(self.guild_id, self.user_id, "blackjack")  # type: ignore[attr-defined]

    async def _dealer_play(self):
        while _hand_value(self.dealer) < 17:
            self.dealer.append(self._draw())

    @discord.ui.button(label="Hit", emoji="👊", style=discord.ButtonStyle.primary)
    async def hit_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("당신의 게임이 아닙니다!", ephemeral=True)
            return
        if self.finished:
            return

        self.player.append(self._draw())
        total = _hand_value(self.player)

        if total > 21:
            await self._end_game(interaction, "bust", -self.bet)
        elif total == 21:
            await self._dealer_play()
            dealer_val = _hand_value(self.dealer)
            if dealer_val > 21 or 21 > dealer_val:
                await self._end_game(interaction, "win", self.bet)
            else:
                await self._end_game(interaction, "push", 0)
        else:
            embed = _build_embed(self.player, self.dealer, self.bet, False)
            await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Stand", emoji="✋", style=discord.ButtonStyle.secondary)
    async def stand_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("당신의 게임이 아닙니다!", ephemeral=True)
            return
        if self.finished:
            return

        await self._dealer_play()
        player_val = _hand_value(self.player)
        dealer_val = _hand_value(self.dealer)

        if dealer_val > 21 or player_val > dealer_val:
            await self._end_game(interaction, "win", self.bet)
        elif player_val == dealer_val:
            await self._end_game(interaction, "push", 0)
        else:
            await self._end_game(interaction, "lose", -self.bet)

    @discord.ui.button(label="Double", emoji="⚡", style=discord.ButtonStyle.success)
    async def double_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("당신의 게임이 아닙니다!", ephemeral=True)
            return
        if self.finished or len(self.player) != 2:
            await interaction.response.send_message("첫 두 장에서만 더블이 가능합니다!", ephemeral=True)
            return

        await interaction.response.defer()

        ok, remaining = await asyncio.to_thread(
            deduct_user_points, str(self.guild_id), str(self.user_id), self.bet
        )
        if not ok:
            await interaction.followup.send(
                f"포인트가 부족합니다! 현재 **{remaining:,}** 포인트", ephemeral=True
            )
            return

        self.doubled = True
        self.bet *= 2
        self.player.append(self._draw())

        total = _hand_value(self.player)
        if total > 21:
            await self._end_game_deferred(interaction, "bust", -self.bet)
            return

        await self._dealer_play()
        player_val = _hand_value(self.player)
        dealer_val = _hand_value(self.dealer)

        if dealer_val > 21 or player_val > dealer_val:
            await self._end_game_deferred(interaction, "win", self.bet)
        elif player_val == dealer_val:
            await self._end_game_deferred(interaction, "push", 0)
        else:
            await self._end_game_deferred(interaction, "lose", -self.bet)

    async def on_timeout(self):
        if self.finished:  # 이미 끝난 게임이면 결과 메시지를 건드리지 않는다
            return
        self.finished = True
        self.cog._active_games.discard(self.user_id)
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        if self.message:
            try:
                embed = discord.Embed(
                    title="⏰ 시간 초과",
                    description="2분 내에 응답하지 않아 게임이 종료되었습니다. 베팅 포인트를 잃었습니다.",
                    color=0x555555,
                )
                await self.message.edit(embed=embed, view=self)
            except Exception:
                pass

    message: discord.Message | None = None


class Blackjack(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._active_games: set[int] = set()  # user_ids with active games

    @app_commands.command(name="블랙잭", description="포인트를 베팅하고 블랙잭을 플레이합니다.")
    @app_commands.describe(베팅="베팅할 포인트 (100 ~ 50,000)")
    @app_commands.guild_only()
    async def blackjack_slash(self, interaction: discord.Interaction, 베팅: int):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return

        if not (BJ_MIN_BET <= 베팅 <= BJ_MAX_BET):
            await interaction.response.send_message(
                f"베팅은 **{BJ_MIN_BET:,}** ~ **{BJ_MAX_BET:,}** 포인트 사이여야 합니다.", ephemeral=True
            )
            return

        user_id = interaction.user.id
        if user_id in self._active_games:
            await interaction.response.send_message("이미 진행 중인 게임이 있습니다!", ephemeral=True)
            return

        ok, remaining = await asyncio.to_thread(
            deduct_user_points, str(interaction.guild.id), str(user_id), 베팅
        )
        if not ok:
            await interaction.response.send_message(
                f"포인트가 부족합니다! 현재 **{remaining:,}** 포인트 (필요: **{베팅:,}** 포인트)", ephemeral=True
            )
            return

        self._active_games.add(user_id)
        deck = _new_deck()
        player = [deck.pop(), deck.pop()]
        dealer = [deck.pop(), deck.pop()]

        # Blackjack check
        if _is_blackjack(player):
            payout = int(베팅 * 1.5)
            await asyncio.to_thread(
                credit_points_once,
                str(interaction.guild.id),
                str(user_id),
                베팅 + payout,
                f"bj:{interaction.id}",
            )
            self._active_games.discard(user_id)
            dq = self.bot.get_cog("DailyQuest")
            if dq:
                await dq.record_action(interaction.guild.id, user_id, "blackjack")  # type: ignore[attr-defined]
            embed = _build_embed(player, dealer, 베팅, True, "win_blackjack", payout)
            await interaction.response.send_message(embed=embed)
            return

        view = BlackjackView(self, interaction.guild.id, user_id, 베팅, deck, player, dealer)
        embed = _build_embed(player, dealer, 베팅, False)
        await interaction.response.send_message(embed=embed, view=view)
        msg = await interaction.original_response()
        view.message = msg
        view.settlement_id = f"bj:{msg.id}"  # 같은 게임의 모든 정산이 공유하는 멱등키


async def setup(bot: commands.Bot):
    await bot.add_cog(Blackjack(bot))
