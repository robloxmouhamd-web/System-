
import discord
from discord import app_commands
from discord.ext import commands
from datetime import datetime, timezone

# تخزين حالات AFK مؤقتًا
afk_users = {}


class General(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="ping", description="معرفة سرعة استجابة البوت")
    async def ping(self, interaction: discord.Interaction):
        latency = round(self.bot.latency * 1000)
        await interaction.response.send_message(
            f"🏓 Pong! سرعة الاستجابة: **{latency}ms**"
        )

    @app_commands.command(name="server-info", description="معلومات السيرفر")
    async def server_info(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message(
                "هذا الأمر يعمل داخل السيرفر فقط.", ephemeral=True
            )

        embed = discord.Embed(
            title=f"معلومات {guild.name}",
            color=discord.Color.gold()
        )
        embed.add_field(name="اسم السيرفر", value=guild.name, inline=False)
        embed.add_field(name="عدد الأعضاء", value=str(guild.member_count))
        embed.add_field(name="معرّف السيرفر", value=str(guild.id))
        embed.add_field(
            name="تاريخ الإنشاء",
            value=discord.utils.format_dt(guild.created_at, style="D"),
            inline=False
        )

        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="user-info", description="معلومات عضو")
    @app_commands.describe(member="العضو المطلوب")
    async def user_info(
        self,
        interaction: discord.Interaction,
        member: discord.Member = None
    ):
        member = member or interaction.user

        embed = discord.Embed(
            title=f"معلومات {member.display_name}",
            color=discord.Color.gold()
        )
        embed.add_field(name="اسم الحساب", value=str(member), inline=False)
        embed.add_field(name="معرّف العضو", value=str(member.id))
        embed.add_field(
            name="انضم إلى السيرفر",
            value=discord.utils.format_dt(member.joined_at, style="D")
            if member.joined_at else "غير معروف",
            inline=False
        )
        embed.set_thumbnail(url=member.display_avatar.url)

        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="avatar", description="عرض صورة عضو")
    @app_commands.describe(member="العضو المطلوب")
    async def avatar(
        self,
        interaction: discord.Interaction,
        member: discord.Member = None
    ):
        member = member or interaction.user

        embed = discord.Embed(
            title=f"صورة {member.display_name}",
            color=discord.Color.gold()
        )
        embed.set_image(url=member.display_avatar.url)

        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="poll", description="إنشاء تصويت")
    @app_commands.describe(question="سؤال التصويت")
    async def poll(self, interaction: discord.Interaction, question: str):
        if len(question) > 250:
            return await interaction.response.send_message(
                "السؤال طويل جدًا. الحد الأقصى 250 حرفًا.",
                ephemeral=True
            )

        embed = discord.Embed(
            title="📊 تصويت جديد",
            description=question,
            color=discord.Color.gold()
        )
        embed.add_field(name="التصويت", value="👍 نعم\n👎 لا")
        embed.set_footer(text=f"بواسطة {interaction.user.display_name}")

        await interaction.response.send_message(embed=embed)
        message = await interaction.original_response()
        await message.add_reaction("👍")
        await message.add_reaction("👎")

    @app_commands.command(name="afk", description="تفعيل أو إلغاء حالة AFK")
    @app_commands.describe(reason="سبب الغياب")
    async def afk(self, interaction: discord.Interaction, reason: str = "غير متوفر"):
        afk_users[interaction.user.id] = reason[:150]

        await interaction.response.send_message(
            f"💤 تم تفعيل AFK.\nالسبب: {reason[:150]}"
        )

    @app_commands.command(name="help", description="عرض أوامر البوت")
    async def help_command(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="『VRX』 System — المساعدة",
            description="الأوامر العامة المتاحة حاليًا:",
            color=discord.Color.gold()
        )

        embed.add_field(
            name="🌐 الأوامر العامة",
            value=(
                "`/ping` — سرعة البوت\n"
                "`/server-info` — معلومات السيرفر\n"
                "`/user-info` — معلومات عضو\n"
                "`/avatar` — صورة العضو\n"
                "`/poll` — إنشاء تصويت\n"
                "`/afk` — حالة الغياب"
            ),
            inline=False
        )
        embed.add_field(
            name="🔊 أوامر الصوت",
            value="`/voice-status` — حالة الاتصال\n"
                  "`/voice-set` — تحديد قناة الصوت\n"
                  "`/voice-leave` — مغادرة قناة الصوت",
            inline=False
        )
        embed.set_footer(text="ستُضاف بقية الأنظمة بعد تجهيزها.")

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or message.guild is None:
            return

        # إلغاء AFK عند إرسال رسالة
        if message.author.id in afk_users:
            del afk_users[message.author.id]
            try:
                await message.channel.send(
                    f"👋 {message.author.mention} رجع من AFK."
                )
            except discord.HTTPException:
                pass

        # إبلاغ المستخدمين بحالة AFK عند منشنه
        for user in message.mentions:
            if user.id in afk_users:
                reason = afk_users[user.id]
                try:
                    await message.channel.send(
                        f"💤 {user.display_name} غير متصل حاليًا.\n"
                        f"السبب: {reason}"
                    )
                except discord.HTTPException:
                    pass


async def setup(bot):
    await bot.add_cog(General(bot))

