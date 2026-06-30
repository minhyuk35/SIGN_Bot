import discord
from discord.ext import commands
from .database import get_db_connection

def get_user_data(guild_id, user_id):
    # Use the shared database helper so custom BOT_DB_PATH is respected
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('SELECT points FROM points WHERE guild_id = ? AND user_id = ?', (guild_id, user_id))
    points = cursor.fetchone()
    
    cursor.execute('SELECT level FROM levels WHERE guild_id = ? AND user_id = ?', (guild_id, user_id))
    level = cursor.fetchone()
    
    cursor.execute('SELECT coins FROM wallet WHERE guild_id = ? AND user_id = ?', (guild_id, user_id))
    coins = cursor.fetchone()

    cursor.execute('SELECT total FROM checklist WHERE guild_id = ? AND user_id = ?', (guild_id, user_id))
    total_checkins = cursor.fetchone()

    conn.close()
    
    return {
        'points': points[0] if points else 0,
        'level': level[0] if level else 1,
        'coins': coins[0] if coins else 0,
        'total_checkins': total_checkins[0] if total_checkins else 0,
    }

class Info(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        
    @commands.command(name='테스트')
    async def userinfo(self, ctx, member: discord.Member = None):
        if member is None:
            member = ctx.author
            
        guild_id = str(ctx.guild.id)
        user_id = str(member.id)
        
        user_data = get_user_data(guild_id, user_id)
        
        embed = discord.Embed(title=f"{member.name}님의 정보", color=0x00ff00)
        embed.add_field(name="레벨", value=user_data['level'], inline=True)
        embed.add_field(name="보유 포인트", value=user_data['points'], inline=True)
        embed.add_field(name="보유 중인 코인", value=user_data['coins'], inline=True)
        embed.add_field(name="출석 일 수", value=user_data['total_checkins'], inline=True)
        
        await ctx.send(embed=embed)
