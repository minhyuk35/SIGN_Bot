from cogs import (
    Boost,
    Point,
    Level,
    Ticket,
    VoiceChannel,
    Info,
    Nickname,
    Rankings,
    Onboarding,
    PointsAdminSlash,
    PointShop,
    ServerLogs,
    JobKorea,
    TreasureDrop,
    Heist,
    DailyQuest,
    Blackjack,
    TimedRoleShop,
    Mafia,
    GameRoom,
    Job,
    Exchange,
    ShopRoles,
    EcoCatch,
    EcoFarm,
    EcoCook,
    EcoPet,
    EcoBattle,
    EcoMarket,
    EcoSeason,
    BumpRewards,
    GameRoles,
    AIDM,
    HelpCommands,
    CooldownNotify,
    Reminder,
    Bank,
    Lottery,
    EcoRaid,
)
from cogs.saramin import ENABLED as SARAMIN_ENABLED, Saramin
from cogs.astra_web import AstraWeb

async def setup(bot):
    # Load shared web/AI settings before constructing the AI DM cog.
    await bot.add_cog(AstraWeb(bot))
    await bot.add_cog(Info(bot))
    await bot.add_cog(Boost(bot))
    await bot.add_cog(Level(bot))
    await bot.add_cog(Nickname(bot))
    await bot.add_cog(Point(bot))
    await bot.add_cog(PointShop(bot))
    await bot.add_cog(Ticket(bot))
    await bot.add_cog(Rankings(bot))
    await bot.add_cog(Onboarding(bot))
    await bot.add_cog(PointsAdminSlash(bot))
    await bot.add_cog(VoiceChannel(bot))
    await bot.add_cog(ServerLogs(bot))

    # 잡코리아 신입 채용 공고 알림 (활성)
    await bot.add_cog(JobKorea(bot))

    # 사람인 신입 채용 공고 알림 (API 승인 후 자동 활성화)
    # 활성화: cogs/saramin.py 에서 ENABLED = True, SARAMIN_API_KEY 설정
    if SARAMIN_ENABLED:
        await bot.add_cog(Saramin(bot))
    else:
        print(
            "[Saramin] 비활성화 — API 승인 후 cogs/saramin.py의 ENABLED = True로 전환하세요."
        )

    # 신규 컨텐츠 cog
    await bot.add_cog(TreasureDrop(bot))
    await bot.add_cog(Heist(bot))
    await bot.add_cog(DailyQuest(bot))
    await bot.add_cog(Blackjack(bot))
    await bot.add_cog(TimedRoleShop(bot))
    await bot.add_cog(Mafia(bot))
    await bot.add_cog(GameRoom(bot))
    await bot.add_cog(Job(bot))
    await bot.add_cog(Exchange(bot))
    await bot.add_cog(ShopRoles(bot))
    await bot.add_cog(EcoCatch(bot))
    await bot.add_cog(EcoFarm(bot))
    await bot.add_cog(EcoCook(bot))
    await bot.add_cog(EcoPet(bot))
    await bot.add_cog(EcoBattle(bot))
    await bot.add_cog(EcoMarket(bot))
    await bot.add_cog(EcoSeason(bot))
    await bot.add_cog(BumpRewards(bot))
    await bot.add_cog(GameRoles(bot))
    await bot.add_cog(AIDM(bot))
    await bot.add_cog(HelpCommands(bot))
    await bot.add_cog(CooldownNotify(bot))
    await bot.add_cog(Reminder(bot))
    await bot.add_cog(Bank(bot))
    await bot.add_cog(Lottery(bot))
    await bot.add_cog(EcoRaid(bot))

    print("SIGN Bot Online")
