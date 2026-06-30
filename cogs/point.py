import discord
from discord import app_commands
from discord.ext import commands
from datetime import datetime, timedelta
import random
import asyncio
import re
import time
from typing import Optional
from . import hardcoded_config as cfg
from .database import get_db_connection

current_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
currency = '💰'
POINTS_ADMIN_OWNER_ID = 496589424939761665

JACKPOT_COOLDOWN_SECONDS = 60 * 60  # 잭팟 쿨타임(1시간)
_jackpot_cooldowns: dict[int, float] = {}  # user_id -> 마지막 사용(monotonic)

class Point(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.currency = currency

    def _get_runtime_channel_id(self, guild_id: int, setting_key: str) -> int | None:
        channels = {
            "point_attendance_channel_id": cfg.POINT_ATTENDANCE_CHANNEL_ID,
            "point_jackpot_channel_id": cfg.POINT_JACKPOT_CHANNEL_ID,
            "point_keno_channel_id": cfg.POINT_KENO_CHANNEL_ID,
        }
        return cfg.optional_int(channels.get(setting_key))

    async def _ensure_runtime_channel(self, ctx, setting_key: str, command_label: str) -> bool:
        allowed_channel_id = self._get_runtime_channel_id(ctx.guild.id, setting_key)
        if allowed_channel_id and ctx.channel.id != allowed_channel_id:
            await ctx.send(f"이 명령어는 <#{allowed_channel_id}>에서만 사용할 수 있습니다.")
            return False
        return True
        
    def load_points(self):
        """포인트 정보를 데이터베이스에서 가져오는 함수"""
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT guild_id, user_id, points FROM points')
        points_data = cursor.fetchall()
        conn.close()
        
        points = {}
        for guild_id, user_id, points_value in points_data:
            if guild_id not in points:
                points[guild_id] = {}
            points[guild_id][user_id] = points_value
        
        return points
    
    def save_points(self, points):
        """포인트 정보를 데이터베이스에 저장하는 함수"""
        conn = get_db_connection()
        cursor = conn.cursor()

        for guild_id, users in points.items():
            for user_id, points_value in users.items():
                cursor.execute(''' 
                INSERT OR REPLACE INTO points (guild_id, user_id, points)
                VALUES (?, ?, ?)
                ''', (guild_id, user_id, points_value))

        conn.commit()
        conn.close()
        
    def load_rpoints(self):
        """서버 포인트 정보를 데이터베이스에서 가져오는 함수"""
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT guild_id, server_points FROM rpoints')
        rpoints_data = cursor.fetchall()
        conn.close()
        
        rpoints = {}
        for guild_id, server_points in rpoints_data:
            rpoints[guild_id] = server_points
        
        return rpoints
    
    def save_rpoints(self, rpoints):
        """서버 포인트 정보를 데이터베이스에 저장하는 함수"""
        conn = get_db_connection()
        cursor = conn.cursor()

        for guild_id, server_points in rpoints.items():
            cursor.execute(''' 
            INSERT OR REPLACE INTO rpoints (guild_id, server_points)
            VALUES (?, ?)
            ''', (guild_id, server_points))

        conn.commit()
        conn.close()
        
    def load_levels(self):
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT guild_id, user_id, time, level FROM levels')
        levels_data = cursor.fetchall()
        conn.close()

        levels = {}
        for guild_id, user_id, time, level in levels_data:
            if guild_id not in levels:
                levels[guild_id] = {}
            levels[guild_id][user_id] = (time, level)

        return levels

    def load_wallet(self):
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT guild_id, user_id, balance FROM wallet')
        wallet_data = cursor.fetchall()
        conn.close()

        wallet = {}
        for guild_id, user_id, balance in wallet_data:
            if guild_id not in wallet:
                wallet[guild_id] = {}
            wallet[guild_id][user_id] = balance

        return wallet
                
    @commands.command(name='순위')
    async def check_rank(self, ctx):
        await self.display_rank(ctx, "💰")

    async def display_rank(self, ctx, emoji):
        points, levels, wallet = await asyncio.gather(
            asyncio.to_thread(self.load_points),
            asyncio.to_thread(self.load_levels),
            asyncio.to_thread(self.load_wallet),
        )
        guild_id = str(ctx.guild.id)

        if guild_id not in points and guild_id not in levels and guild_id not in wallet:
            await ctx.send("이 서버에는 데이터가 없습니다.")
            return

        if emoji == "💰":
            sorted_points = sorted(points.get(guild_id, {}).items(), key=lambda x: x[1], reverse=True)
            title = "포인트 순위"
            description = ""
            for rank, (user_id, user_points) in enumerate(sorted_points, start=1):
                member = ctx.guild.get_member(int(user_id))
                member_nick = member.nick if member and member.nick else member.name
                clean_nick = re.sub(r'\s+', '', member_nick)
                clean_nick = re.sub(r'[^\w가-힣]', '', clean_nick)
                description += f"**{rank}위**: {clean_nick} - {user_points} {self.currency}\n"

        elif emoji == "📊":
            sorted_levels = sorted(levels.get(guild_id, {}).items(), key=lambda x: x[1][0], reverse=True)
            title = "레벨 순위"
            description = ""
            for rank, (user_id, (time, level)) in enumerate(sorted_levels, start=1):
                member = ctx.guild.get_member(int(user_id))
                member_nick = member.nick if member and member.nick else member.name
                clean_nick = re.sub(r'\s+', '', member_nick)
                clean_nick = re.sub(r'[^\w가-힣]', '', clean_nick)
                time_str = self.convert_time(time)
                description += f"**{rank}위**: {clean_nick} - 레벨 {level} (경과 시간: {time_str})\n"

        elif emoji == "🪙":
            sorted_wallet = sorted(wallet.get(guild_id, {}).items(), key=lambda x: x[1], reverse=True)
            title = "코인 순위"
            description = ""
            for rank, (user_id, balance) in enumerate(sorted_wallet, start=1):
                member = ctx.guild.get_member(int(user_id))
                member_nick = member.nick if member and member.nick else member.name
                clean_nick = re.sub(r'\s+', '', member_nick)
                clean_nick = re.sub(r'[^\w가-힣]', '', clean_nick)
                description += f"**{rank}위**: {clean_nick} - {balance} 코인\n"

        embed = discord.Embed(
            title=title,
            description=description or "데이터가 없습니다.",
            color=0xcbd288
        )

        if not hasattr(self, 'rank_message'):
            self.rank_message = await ctx.send(embed=embed)
            await self.rank_message.add_reaction("💰")
            await self.rank_message.add_reaction("📊")
            await self.rank_message.add_reaction("🪙")
        else:
            await self.rank_message.edit(embed=embed)

        def check(reaction, user):
            return user == ctx.author and str(reaction.emoji) in ["💰", "📊", "🪙"] and reaction.message.id == self.rank_message.id

        try:
            while True:
                reaction, user = await self.bot.wait_for('reaction_add', timeout=60.0, check=check)
                await self.rank_message.remove_reaction(reaction.emoji, user)
                await self.display_rank(ctx, str(reaction.emoji))

        except asyncio.TimeoutError:
            try:
                await self.rank_message.delete()
                del self.rank_message
                await ctx.send('다시 보시려면 명령어를 다시 입력해주세요')
            except Exception:
                pass

    def convert_time(self, seconds):
        days = seconds // (24 * 3600)
        hours = (seconds % (24 * 3600)) // 3600
        minutes = (seconds % (3600)) // 60
        return f"{days}일 {hours}시간 {minutes}분"

    def _do_give_points_db(self, guild_id: str, member_id: str, amount: int) -> int:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT points FROM points WHERE guild_id = ? AND user_id = ?', (guild_id, member_id))
        result = cursor.fetchone()
        if result:
            new_points = result[0] + amount
            cursor.execute('UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?', (new_points, guild_id, member_id))
        else:
            new_points = amount
            cursor.execute('INSERT INTO points (guild_id, user_id, points) VALUES (?, ?, ?)', (guild_id, member_id, amount))
        conn.commit()
        conn.close()
        return new_points

    @commands.command(name='포인트주기')
    @commands.has_permissions(administrator=True)
    async def give_points(self, ctx, member: discord.Member, amount: int):
        if ctx.author.id != POINTS_ADMIN_OWNER_ID:
            await ctx.send("존재하지 않는 명령어입니다.")
            return
        await asyncio.to_thread(self._do_give_points_db, str(ctx.guild.id), str(member.id), amount)
        await ctx.send(f'{member.mention}님에게 {amount} {self.currency}를 부여했습니다.')

    def _do_confiscate_points_db(self, guild_id: str, member_id: str, amount: int):
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT points FROM points WHERE guild_id = ? AND user_id = ?', (guild_id, member_id))
        result = cursor.fetchone()
        if not result:
            conn.close()
            return None
        user_points = result[0]
        if amount <= 0 or amount > user_points:
            conn.close()
            return (False, user_points)
        new_points = user_points - amount
        cursor.execute('UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?', (new_points, guild_id, member_id))
        conn.commit()
        conn.close()
        return (True, new_points)

    @commands.command(name='포인트압수')
    @commands.has_permissions(administrator=True)
    async def confiscate_points(self, ctx, member: discord.Member, amount: int):
        if ctx.author.id != POINTS_ADMIN_OWNER_ID:
            await ctx.send("존재하지 않는 명령어입니다.")
            return
        if amount <= 0:
            await ctx.send("압수할 포인트는 0보다 커야 합니다.")
            return
        result = await asyncio.to_thread(self._do_confiscate_points_db, str(ctx.guild.id), str(member.id), amount)
        if result is None:
            await ctx.send("해당 멤버의 포인트가 없습니다.")
            return
        ok, new_or_current = result
        if not ok:
            await ctx.send("압수할 포인트가 멤버의 보유 포인트보다 많습니다.")
            return
        await ctx.send(f"{member.mention}님으로부터 {amount} {self.currency}를 압수했습니다. 현재 잔액: {new_or_current} {self.currency}")
        
    def _do_transfer_points_db(self, guild_id: str, author_id: str, member_id: str, amount: int):
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT points FROM points WHERE guild_id = ? AND user_id = ?', (guild_id, author_id))
        author_result = cursor.fetchone()
        cursor.execute('SELECT points FROM points WHERE guild_id = ? AND user_id = ?', (guild_id, member_id))
        member_result = cursor.fetchone()
        if not author_result:
            conn.close()
            return ('no_author', 0)
        author_points = author_result[0]
        if author_points < amount:
            conn.close()
            return ('insufficient', author_points)
        member_points = member_result[0] if member_result else 0
        if not member_result:
            cursor.execute('INSERT INTO points (guild_id, user_id, points) VALUES (?, ?, ?)', (guild_id, member_id, 0))
        cursor.execute('UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?', (author_points - amount, guild_id, author_id))
        cursor.execute('UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?', (member_points + amount, guild_id, member_id))
        conn.commit()
        conn.close()
        return ('ok', author_points - amount)

    @commands.command(name='이체')
    async def transfer_points(self, ctx, member: discord.Member, amount: int):
        if member.id == ctx.author.id:
            await ctx.send("자신에게 포인트를 이체할 수 없습니다!")
            return
        if amount <= 0:
            await ctx.send("이체할 포인트는 0보다 커야 합니다!")
            return
        result = await asyncio.to_thread(
            self._do_transfer_points_db,
            str(ctx.guild.id), str(ctx.author.id), str(member.id), amount
        )
        status = result[0]
        if status == 'no_author':
            await ctx.send(f"{ctx.author.mention}님은 포인트가 없습니다!")
            return
        if status == 'insufficient':
            await ctx.send(f"{ctx.author.mention}님, 보유 포인트가 부족합니다! 현재 잔액: {result[1]} {self.currency}")
            return
        embed = discord.Embed(
            title="포인트 이체 성공!",
            description=f"{member.mention}님 확인해주세요!\n\n보낸 이: {ctx.author.display_name}\n보낸 포인트: {amount} {self.currency} "
        )
        embed.set_footer(text=f"이체한 시간: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        await ctx.send(embed=embed)

    @commands.command(name='포인트')
    async def check_points(self, ctx, member: Optional[discord.Member] = None):
        member = member or ctx.author

        nick = member.nick or member.name
        clean_nick = re.sub(r'\s+', '', nick)
        clean_nick = re.sub(r'[^\w가-힣]', '', clean_nick)

        points = await asyncio.to_thread(self.load_points)
        guild_id = str(ctx.guild.id)
        member_id = str(member.id)

        if guild_id in points and member_id in points[guild_id]:
            user_points = points[guild_id][member_id]
        else:
            user_points = 0

        formatted_commas = self.format_points_with_commas(user_points)
        formatted_korean = self.format_points_with_korean_units(user_points)

        embed = discord.Embed(
            title=f"현재 {clean_nick}님의 포인트",
            description=(
                f"{formatted_korean} {self.currency}\n"
                f"{formatted_commas} {self.currency}"
            ),
            color=0xcbd288
        )

        current_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        embed.set_footer(text=f"포인트 조회 요청: {current_date}")

        await ctx.send(embed=embed)

    @app_commands.command(name="포인트", description="내 포인트 또는 다른 유저의 포인트를 확인합니다.")
    @app_commands.describe(member="확인할 유저")
    @app_commands.guild_only()
    async def check_points_slash(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        await interaction.response.defer(thinking=True)
        ctx = await commands.Context.from_interaction(interaction)
        ctx.command = self.check_points
        ctx.invoked_with = "포인트"
        ctx.send = interaction.followup.send
        await self.check_points.callback(self, ctx, member=member)

    def format_points_with_korean_units(self, points: int) -> str:
        """
        포인트를 한글 단위(천, 만, 억, 조)로 변환하여 반환합니다.
        """
        if points == 0:
            return "0"

        units = ["조", "억", "만", "천"]
        result = []
        
        if points >= 1000000000000:
            조, remainder = divmod(points, 1000000000000)
            result.append(f"{조}조")
            points = remainder
        
        if points >= 100000000:
            억, remainder = divmod(points, 100000000)
            result.append(f"{억}억")
            points = remainder

        if points >= 10000:
            만, remainder = divmod(points, 10000)
            result.append(f"{만}만")
            points = remainder

        if points >= 1000:
            천, remainder = divmod(points, 1000)
            result.append(f"{천}천")
            points = remainder

        if points > 0:
            result.append(str(points))

        return ''.join(result)

    def format_points_with_commas(self, points: int) -> str:
        return f"{points:,}"

    @check_points.error
    async def check_points_error(self, ctx, error):
        if isinstance(error, commands.CommandOnCooldown):
            minutes, seconds = divmod(error.retry_after, 60)
            
            embed = discord.Embed(
                title="쿨다운 중",
                description=f"죄송해요, {ctx.author.mention}! 🕒 이 명령어는 쿨다운 중이에요.",
                color=0xff0000
            )
            embed.add_field(name="남은 시간", value=f"{int(minutes)}분 {int(seconds)}초", inline=False)
            
            await ctx.send(embed=embed)
            
    def _do_check_in_db(self, guild_id: str, user_id: str, today: str):
        """Returns ('already',) or ('ok', continuous_days, total, points_awarded, new_points)"""
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT last_check, streak, total FROM checklist WHERE guild_id = ? AND user_id = ?', (guild_id, user_id))
            result = cursor.fetchone()
            if result:
                last_check, streak, total = result
                if last_check == today:
                    return ('already',)
                continuous_days = streak
                last_check_date = datetime.strptime(last_check, "%Y-%m-%d").date()
                if last_check_date == datetime.now().date() - timedelta(days=1):
                    continuous_days += 1
                else:
                    continuous_days = 1
            else:
                continuous_days = 1
                total = 0
            cursor.execute(
                'INSERT OR REPLACE INTO checklist (guild_id, user_id, last_check, streak, total) VALUES (?, ?, ?, ?, ?)',
                (guild_id, user_id, today, continuous_days, total + 1)
            )
            cursor.execute('SELECT points FROM points WHERE guild_id = ? AND user_id = ?', (guild_id, user_id))
            current_points_row = cursor.fetchone()
            current_points = current_points_row[0] if current_points_row else 0
            points_awarded = self.calculate_points(continuous_days, total + 1)
            new_points = current_points + points_awarded
            cursor.execute(
                'INSERT OR REPLACE INTO points (guild_id, user_id, points) VALUES (?, ?, ?)',
                (guild_id, user_id, new_points)
            )
            conn.commit()
            return ('ok', continuous_days, total, points_awarded, new_points)

    @commands.command(name='출석체크', aliases=['ㅊㅊ', '출첵'])
    async def check_in(self, ctx):
        if not await self._ensure_runtime_channel(ctx, "point_attendance_channel_id", "attendance"):
            return

        user_id = str(ctx.author.id)
        guild_id = str(ctx.guild.id)
        today = datetime.now().strftime("%Y-%m-%d")

        try:
            result = await asyncio.to_thread(self._do_check_in_db, guild_id, user_id, today)
        except Exception as e:
            await ctx.send("출석 체크 중 오류가 발생했습니다.")
            print(f"Error: {e}")
            return

        if result[0] == 'already':
            await ctx.send(embed=discord.Embed(
                title="오늘 이미 출석체크를 하셨습니다",
                description="내일 다시 찾아와주세요!",
                color=0x999999
            ))
            return

        _, continuous_days, total, points_awarded, new_points = result
        embed = discord.Embed(title="출석체크 완료!", description="내일도 찾아와주세요~", color=0x999999)
        embed.set_author(
            name=ctx.author.display_name,
            icon_url=ctx.author.avatar.url if ctx.author.avatar else ctx.author.default_avatar.url)
        embed.add_field(name="지급된 포인트", value=points_awarded, inline=False)
        embed.add_field(name="현재 포인트", value=f"{new_points} {self.currency}", inline=False)
        embed.add_field(name="연속 출석일수", value=continuous_days, inline=True)
        embed.add_field(name="총 출석일수", value=total + 1, inline=True)
        embed.set_thumbnail(url="https://media4.giphy.com/media/v1.Y2lkPTc5MGI3NjExY3M4d3M5ZGE2NDhqNHZ2cndrZTl2N2xydm14cHgxODBpeXMweWJ0aCZlcD12MV9pbnRlcm5naWZfYnlfaWQmY3Q9Zw/NyniJ2Nf2ZzlE8GYsl/giphy.gif")
        await ctx.send(embed=embed)

        try:
            dq = self.bot.get_cog("DailyQuest")
            if dq:
                await dq.record_action(ctx.guild.id, ctx.author.id, "attendance")
        except Exception:
            pass

    @app_commands.command(name="출석체크", description="오늘의 출석체크를 하고 포인트를 받습니다.")
    @app_commands.guild_only()
    async def check_in_slash(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        ctx = await commands.Context.from_interaction(interaction)
        ctx.command = self.check_in
        ctx.invoked_with = "출석체크"
        ctx.send = interaction.followup.send
        await self.check_in.callback(self, ctx)

    def calculate_points(self, continuous_days, total_checkins):
        points_awarded = 0

        if continuous_days == 10:
            points_awarded += 100 * 2
        elif continuous_days == 20:
            points_awarded += 100 * 3
        elif continuous_days == 30:
            points_awarded += 100 * 4
        elif continuous_days == 40:
            points_awarded += 100 * 5
        elif continuous_days == 50:
            points_awarded += 100 * 6
        elif continuous_days == 100:
            points_awarded += 100 * 7

        if 1 <= total_checkins < 20:
            points_awarded += 100
        elif 20 <= total_checkins < 40:
            points_awarded += 200
        elif 40 <= total_checkins < 60:
            points_awarded += 400
        elif 60 <= total_checkins < 80:
            points_awarded += 600
        elif 80 <= total_checkins < 100:
            points_awarded += 800
        elif total_checkins >= 100:
            points_awarded += 1000

        return points_awarded
    
    @commands.command(name='잭팟')
    @commands.cooldown(1, 60*60, commands.BucketType.user)
    async def jackpot(self, ctx):
        if not await self._ensure_runtime_channel(ctx, "point_jackpot_channel_id", "jackpot"):
            return

        points = await asyncio.to_thread(self.load_points)
        guild_points = points.get(str(ctx.guild.id), {})
        user_id = str(ctx.author.id)

        user_points = guild_points.get(user_id, 0)

        won_points = random.randint(1, 9999)
        user_points += won_points
        guild_points[user_id] = user_points
        points[str(ctx.guild.id)] = guild_points

        await asyncio.to_thread(self.save_points, points)
        
        embed = discord.Embed(
            title="잭팟 결과",
            description=f"{ctx.author.mention}님, 축하합니다! {won_points} {self.currency} 따셨네요!",
            color=0xb496ff
        )
        embed.set_author(
            name=ctx.author.display_name,
            icon_url=ctx.author.avatar.url if ctx.author.avatar else ctx.author.default_avatar.url
        )
        embed.set_thumbnail(url='https://media1.giphy.com/media/v1.Y2lkPTc5MGI3NjExcTJuOTN5MjdhcHdybmlpMXVrb2NlcXZ1M3IycmdmY2g1c2NteWF3YyZlcD12MV9pbnRlcm5hbF9naWZfYnlfaWQmY3Q9Zw/Ce18KspdcaxaKuZ1HC/giphy.gif')
        embed.add_field(name="얻은 포인트", value=f"{won_points} {self.currency}", inline=True)
        embed.add_field(name="현재 포인트", value=f"{user_points} {self.currency}", inline=True)
        
        await ctx.send(embed=embed)
        
    @jackpot.error
    async def jackpot_error(self, ctx, error):
        if isinstance(error, commands.CommandOnCooldown):
            minutes, seconds = divmod(error.retry_after, 60)
            
            embed = discord.Embed(
                title="쿨타임 알림",
                description=f"{ctx.author.mention}님 조금만 기다려주세요!",
                color=0xff0000
            )
            embed.add_field(name="남은 시간", value=f"{int(minutes)}분 {int(seconds)}초", inline=False)
            
            await ctx.send(embed=embed) 

    @app_commands.command(name="잭팟", description="랜덤 포인트 잭팟을 받습니다.")
    @app_commands.guild_only()
    async def jackpot_slash(self, interaction: discord.Interaction):
        # 슬래시는 callback 직접 호출이라 @commands.cooldown 이 적용되지 않으므로 수동으로 쿨타임 체크
        now = time.monotonic()
        last = _jackpot_cooldowns.get(interaction.user.id, 0.0)
        remaining = JACKPOT_COOLDOWN_SECONDS - (now - last)
        if remaining > 0:
            minutes, seconds = divmod(int(remaining), 60)
            embed = discord.Embed(
                title="쿨타임 알림",
                description=f"{interaction.user.mention}님 조금만 기다려주세요!",
                color=0xff0000,
            )
            embed.add_field(name="남은 시간", value=f"{minutes}분 {seconds}초", inline=False)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        _jackpot_cooldowns[interaction.user.id] = now
        await interaction.response.defer(thinking=True)
        notifier = self.bot.get_cog("CooldownNotify")
        if notifier:
            try:
                await notifier.schedule(interaction.user.id, "jackpot", JACKPOT_COOLDOWN_SECONDS, "잭팟")
            except Exception:
                pass
        ctx = await commands.Context.from_interaction(interaction)
        ctx.command = self.jackpot
        ctx.invoked_with = "잭팟"
        ctx.send = interaction.followup.send
        await self.jackpot.callback(self, ctx)
            
    def _do_roulette_db(self, server_id: str, user_id: str, cost: int, initial_rpoints: int):
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT points FROM points WHERE guild_id = ? AND user_id = ?', (server_id, user_id))
        user_points_row = cursor.fetchone()
        user_points = user_points_row[0] if user_points_row else 0
        if user_points < cost:
            conn.close()
            return ('insufficient', user_points)
        cursor.execute('UPDATE points SET points = points - ? WHERE guild_id = ? AND user_id = ?', (cost, server_id, user_id))
        cursor.execute('INSERT INTO rpoints (guild_id, server_points) VALUES (?, ?) ON CONFLICT(guild_id) DO UPDATE SET server_points = rpoints.server_points + EXCLUDED.server_points', (server_id, 500))
        cursor.execute('SELECT server_points FROM rpoints WHERE guild_id = ?', (server_id,))
        rpoints_row = cursor.fetchone()
        rpoints = rpoints_row[0] if rpoints_row else 0
        slots = [random.randint(1, 9) for _ in range(4)]
        jackpot_number = ''.join(map(str, slots))
        is_jackpot = all(slot == slots[0] for slot in slots)
        if is_jackpot:
            cursor.execute('UPDATE rpoints SET server_points = ? WHERE guild_id = ?', (initial_rpoints, server_id))
            cursor.execute('INSERT INTO points (guild_id, user_id, points) VALUES (?, ?, ?) ON CONFLICT(guild_id, user_id) DO UPDATE SET points = points.points + EXCLUDED.points', (server_id, user_id, rpoints))
        conn.commit()
        conn.close()
        return ('ok', slots, jackpot_number, is_jackpot, rpoints)

    @commands.command(name='룰렛', aliases=['룰렛돌리기', '룰렛게임', 'ㄹㄹ', '슬롯', 'ㅅㄹ', '슬롯머신'])
    @commands.cooldown(1, 1, commands.BucketType.user)
    async def roulette(self, ctx):
        cost = 500
        initial_rpoints = 100000
        user_id = str(ctx.author.id)
        server_id = str(ctx.guild.id)

        result = await asyncio.to_thread(self._do_roulette_db, server_id, user_id, cost, initial_rpoints)
        if result[0] == 'insufficient':
            await ctx.send(embed=discord.Embed(
                title="포인트 부족",
                description=f"{ctx.author.display_name}님 룰렛 게임을 하기 위해서는 {cost} 포인트가 필요합니다.\n현재 포인트: {result[1]} {self.currency}",
                color=0xFF0000
            ))
            return

        _, slots, jackpot_number, is_jackpot, rpoints = result
        if is_jackpot:
            aw = self.format_points_with_commas(rpoints)
            embed = discord.Embed(
                title="룰렛 잭팟 당첨!",
                description=f"축하합니다, {ctx.author.display_name}님! 잭팟에 당첨되었습니다! {aw} {self.currency}가 지급됩니다!",
                color=0x5e48ff
            )
            embed.add_field(name="당첨된 포인트", value=f"{aw} {self.currency}", inline=False)
            embed.add_field(name="잭팟 번호", value=f"당첨된 숫자: {jackpot_number}", inline=False)
            embed.add_field(name="부여된 역할", value="없음", inline=False)
        else:
            a = self.format_points_with_commas(rpoints)
            embed = discord.Embed(
                title="룰렛 결과",
                description=f"{ctx.author.display_name}님의 룰렛 결과:\n\n**{' | '.join(map(str, slots))}**\n\n슬롯머신에 포인트가 적립되었습니다.",
                color=0x71a9ff
            )
            embed.add_field(name="적립된 포인트", value=f"{a} {self.currency}", inline=False)
        embed.set_author(name=ctx.author.display_name, icon_url=ctx.author.avatar.url if ctx.author.avatar else ctx.author.default_avatar.url)
        await ctx.send(embed=embed)
    
    number_probabilities = {
        0: 0.60,       # 0이 나올 확률: 60%
        2: 0.15,       # 2가 나올 확률: 15%
        3: 0.10,       # 3이 나올 확률: 10%
        4: 0.05,       # 4가 나올 확률: 5%
        5: 0.03,       # 5가 나올 확률: 3%
        6: 0.02,       # 6이 나올 확률: 2%
        7: 0.01,       # 7이 나올 확률: 1%
        8: 0.005,      # 8이 나올 확률: 0.5%
        9: 0.001       # 9가 나올 확률: 0.1%
    }

    @commands.command(name='키노', aliases=["ㅋㄴ"])
    #@commands.cooldown(1, 60*10, commands.BucketType.user)
    async def keno(self, ctx, *, bet: str):
        if not await self._ensure_runtime_channel(ctx, "point_keno_channel_id", "keno"):
            return

        points = await asyncio.to_thread(self.load_points)
        guild_points = points.get(str(ctx.guild.id), {})
        user_id = str(ctx.author.id)

        user_points = guild_points.get(user_id, 0)

        bet_amount: int

        if bet.lower() in ['올인', 'ㅇㅇ']:
            bet_amount = user_points
        else:
            try:
                bet_amount = int(bet)
            except ValueError:
                await ctx.send("올인 또는 베팅할 포인트를 숫자로 입력해주세요!")
                return
        
        if bet_amount <= 0:
            await ctx.send("베팅할 포인트가 없네요..")
            return
        
        if bet_amount > user_points:
            await ctx.send("베팅할 포인트가 현재 보유한 포인트보다 많습니다!")
            return

        result = random.choices(
            list(self.number_probabilities.keys()), 
            weights=list(self.number_probabilities.values())
        )[0]
        
        user_points -= bet_amount
        
        if result != 0:
            user_points += bet_amount * result
            
        guild_points[user_id] = user_points
        points[str(ctx.guild.id)] = guild_points

        await asyncio.to_thread(self.save_points, points)

        embed = discord.Embed(
            title="키노 결과",
            color=0xe97161 if result != 0 else discord.Color.red()
        )
        embed.set_author(
            name=ctx.author.display_name,
            icon_url=ctx.author.avatar.url if ctx.author.avatar else ctx.author.default_avatar.url
        )
        
        a = self.format_points_with_commas(bet_amount)
        c = bet_amount * result
        b = self.format_points_with_commas(c)
        
        if result == 0:
            embed.description = f"0이 나와서 {a}{self.currency}를 다 잃었어요..."
        else:
            embed.description = f"{ctx.author.mention}, 축하합니다! 🎉 {result}배로 돌려받아 {b}{self.currency}를 획득하셨어요!"
            
        formatted_commas = self.format_points_with_commas(user_points)
            
        embed.add_field(name="현재 포인트", value=f'{formatted_commas} {self.currency}', inline=False)
        embed.set_thumbnail(url='https://media3.giphy.com/media/v1.Y2lkPTc5MGI3NjExb2xxcmp3azZ0cHZzZ291dHpzdjM2aHdoYm9lMHJwOXZoanhudm5wYSZlcD12MV9pbnRlcm5hbF9naWZfYnlfaWQmY3Q9Zw/26uflBhaGt5lQsaCA/giphy.gif')

        await ctx.send(embed=embed)

        try:
            dq = self.bot.get_cog("DailyQuest")
            if dq:
                await dq.record_action(ctx.guild.id, ctx.author.id, "keno")
        except Exception:
            pass

    @keno.error
    async def keno_error(self, ctx, error):
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("베팅할 포인트를 입력해주세요.")
        elif isinstance(error, commands.UserInputError):
            await ctx.send("베팅할 포인트가 현재 보유한 포인트보다 많습니다.")
        elif isinstance(error, commands.CommandOnCooldown):
            minutes, seconds = divmod(error.retry_after, 60)
            hours, minutes = divmod(minutes, 60)
            remaining_time = f"{int(hours)}시간 {int(minutes)}분 {int(seconds)}초" if hours > 0 else f"{int(minutes)}분 {int(seconds)}초" if minutes > 0 else f"{int(seconds)}초"
            
            embed = discord.Embed(
                title="쿨타임 알림",
                description=f"죄송해요, {ctx.author.mention}님.. 🕒 이 명령어는 아직 사용 못 해요!",
                color=0xff0000
            )
            embed.add_field(name="남은 시간", value=remaining_time, inline=False)
            
            await ctx.send(embed=embed)

    @app_commands.command(name="키노", description="포인트를 걸고 키노를 플레이합니다.")
    @app_commands.describe(bet="베팅할 포인트 또는 올인")
    @app_commands.guild_only()
    async def keno_slash(self, interaction: discord.Interaction, bet: str):
        await interaction.response.defer(thinking=True)
        ctx = await commands.Context.from_interaction(interaction)
        ctx.command = self.keno
        ctx.invoked_with = "키노"
        ctx.send = interaction.followup.send
        await self.keno.callback(self, ctx, bet=bet)
