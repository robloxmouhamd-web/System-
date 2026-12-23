"""Voice points + shop, player card, team finder, duels, server court."""
import asyncio

import discord
from discord import app_commands
from discord.ext import commands, tasks

import settings

QUIET = discord.AllowedMentions.none()


def pts(g, u):
    return settings.get(f"points:{g}:{u}", 0)


async def add(key, amount):
    await settings.put(key, settings.get(key, 0) + amount)


def safe_role(role):
    p = role.permissions
    return role.is_assignable() and not any((p.administrator, p.manage_guild, p.manage_roles, p.manage_channels,
                                             p.manage_messages, p.ban_members, p.kick_members, p.moderate_members))


class Team(discord.ui.View):
    def __init__(self, leader, game, size):
        super().__init__(timeout=900)
        self.players, self.game, self.size = {leader.id: leader}, game, size

    def text(self):
        names = "، ".join(p.mention for p in self.players.values())
        return f"🎮 **{self.game}** ({len(self.players)}/{self.size})\n{names}"

    @discord.ui.button(label="ادخل التيم", style=discord.ButtonStyle.success)
    async def join(self, interaction, button):
        if self.is_finished() or interaction.user.id in self.players:
            return await interaction.response.send_message("أنت داخل أو التيم اكتمل.", ephemeral=True)
        self.players[interaction.user.id] = interaction.user
        full = len(self.players) >= self.size
        if full:
            self.stop()
        await interaction.response.edit_message(content=self.text(), view=None if full else self, allowed_mentions=QUIET)
        if full:
            try:
                room = await interaction.guild.create_voice_channel(
                    f"تيم {self.game}"[:90], category=interaction.channel.category, user_limit=self.size)
                await settings.put(f"tmp:{room.id}", next(iter(self.players)))  # auto-deletes when empty
                who = " ".join(p.mention for p in self.players.values())
                await interaction.followup.send(f"اكتمل التيم! {who}\nرومكم: {room.mention}")
            except discord.Forbidden:
                await interaction.followup.send("اكتمل التيم، بس أحتاج Manage Channels عشان أفتح روم.")


class Duel(discord.ui.View):
    def __init__(self, first, second):
        super().__init__(timeout=1800)
        self.players, self.accepted, self.claims = (first, second), False, {}
        self.win_first.label, self.win_second.label = (f"فاز {p.display_name}"[:80] for p in self.players)

    async def interaction_check(self, interaction):
        if interaction.user in self.players:
            return True
        await interaction.response.send_message("التحدي مو لك.", ephemeral=True)
        return False

    @discord.ui.button(label="أقبل التحدي", style=discord.ButtonStyle.primary)
    async def accept(self, interaction, button):
        if interaction.user != self.players[1]:
            return await interaction.response.send_message("ينتظر الخصم يقبل.", ephemeral=True)
        self.accepted = True
        self.remove_item(button)
        await interaction.response.edit_message(content="⚔️ بدأ التحدي! بعد المباراة كل لاعب يضغط اسم الفايز.", view=self)

    async def claim(self, interaction, winner):
        if not self.accepted or self.is_finished():
            return await interaction.response.send_message("لازم الخصم يقبل أول.", ephemeral=True)
        self.claims[interaction.user.id] = winner
        if len(self.claims) < 2 or len({w.id for w in self.claims.values()}) > 1:
            return await interaction.response.send_message("انحسب اختيارك، ننتظر تأكيد الثاني.", ephemeral=True)
        self.stop()
        g = interaction.guild.id
        await interaction.response.edit_message(content=f"🏆 الفايز {winner.mention} (+20 نقطة)", view=None)
        await add(f"wins:{g}:{winner.id}", 1)
        await add(f"points:{g}:{winner.id}", 20)

    @discord.ui.button(label="1", style=discord.ButtonStyle.success)
    async def win_first(self, interaction, button):
        await self.claim(interaction, self.players[0])

    @discord.ui.button(label="2", style=discord.ButtonStyle.success)
    async def win_second(self, interaction, button):
        await self.claim(interaction, self.players[1])


class Court(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.votes = {}

    async def vote(self, interaction, guilty):
        self.votes[interaction.user.id] = guilty
        await interaction.response.send_message("انحسب صوتك ⚖️", ephemeral=True)

    @discord.ui.button(label="مذنب", style=discord.ButtonStyle.danger)
    async def yes(self, interaction, button):
        await self.vote(interaction, True)

    @discord.ui.button(label="بريء", style=discord.ButtonStyle.success)
    async def no(self, interaction, button):
        await self.vote(interaction, False)


class Fun(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.voice_points.start()

    async def cog_unload(self):
        self.voice_points.cancel()

    @tasks.loop(minutes=5)
    async def voice_points(self):
        for guild in self.bot.guilds:
            for channel in guild.voice_channels:
                humans = [m for m in channel.members if not m.bot and not m.voice.self_deaf]
                if len(humans) > 1 and channel != guild.afk_channel:
                    for member in humans:
                        await add(f"points:{guild.id}:{member.id}", 5)

    @voice_points.before_loop
    async def before(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="card", description="بطاقة اللاعب")
    @app_commands.guild_only()
    async def card(self, interaction: discord.Interaction, member: discord.Member | None = None):
        m, g = member or interaction.user, interaction.guild.id
        e = discord.Embed(title=f"🪪 {m.display_name}", color=m.color)
        e.set_thumbnail(url=m.display_avatar.url)
        e.add_field(name="النقاط", value=str(pts(g, m.id)))
        e.add_field(name="انتصارات", value=str(settings.get(f"wins:{g}:{m.id}", 0)))
        e.add_field(name="أعلى رتبة", value=m.top_role.mention)
        if m.joined_at:
            e.add_field(name="انضم", value=discord.utils.format_dt(m.joined_at, "R"))
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="top", description="ترتيب النقاط")
    @app_commands.guild_only()
    async def top(self, interaction: discord.Interaction):
        rows = sorted(((pts(interaction.guild.id, m.id), m) for m in interaction.guild.members if not m.bot),
                      key=lambda r: r[0], reverse=True)[:10]
        text = "\n".join(f"**{i}.** {m.mention}: {p}" for i, (p, m) in enumerate(rows, 1))
        await interaction.response.send_message(f"🏅 الترتيب\n{text}", allowed_mentions=QUIET)

    @app_commands.command(name="shop-set", description="حط رتبة للبيع بالنقاط")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def shop_set(self, interaction: discord.Interaction, role: discord.Role,
                       price: app_commands.Range[int, 1, 1000000]):
        if not safe_role(role):
            return await interaction.response.send_message("رتبة إدارية أو أعلى من البوت.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await settings.put(f"shop:{interaction.guild.id}:{role.id}", price)
        await interaction.followup.send(f"{role.mention} سعرها {price} نقطة.", ephemeral=True)

    @app_commands.command(name="buy", description="اشتر رتبة بنقاطك")
    @app_commands.guild_only()
    async def buy(self, interaction: discord.Interaction, role: discord.Role):
        g, u = interaction.guild.id, interaction.user
        price = settings.get(f"shop:{g}:{role.id}", 0)
        if not price or not safe_role(role) or role in u.roles:
            text = "الرتبة مو للبيع أو عندك إياها."
        elif pts(g, u.id) < price:
            text = f"تحتاج {price} وعندك {pts(g, u.id)}."
        else:
            await interaction.response.defer(ephemeral=True)
            await u.add_roles(role)
            await add(f"points:{g}:{u.id}", -price)
            return await interaction.followup.send(f"مبروك {role.mention} 🎉", ephemeral=True)
        await interaction.response.send_message(text, ephemeral=True)

    @app_commands.command(name="team", description="دوّر لك تيم")
    @app_commands.guild_only()
    async def team(self, interaction: discord.Interaction, game: app_commands.Range[str, 1, 50],
                   size: app_commands.Range[int, 2, 25]):
        view = Team(interaction.user, discord.utils.escape_markdown(game), size)
        await interaction.response.send_message(view.text(), view=view, allowed_mentions=QUIET)

    @app_commands.command(name="duel", description="تحدى عضو 1 ضد 1")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 300)
    async def duel(self, interaction: discord.Interaction, opponent: discord.Member):
        if opponent.bot or opponent == interaction.user:
            return await interaction.response.send_message("اختر شخص ثاني.", ephemeral=True)
        await interaction.response.send_message(
            f"⚔️ {interaction.user.mention} يتحدى {opponent.mention}!", view=Duel(interaction.user, opponent))

    @app_commands.command(name="court", description="محكمة السيرفر (للمزح)")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 300)
    async def court(self, interaction: discord.Interaction, accused: discord.Member,
                    charge: app_commands.Range[str, 1, 200]):
        view = Court()
        await interaction.response.send_message(
            f"⚖️ المتهم {accused.mention}\nالتهمة: {charge}\nصوتوا خلال 60 ثانية!",
            view=view, allowed_mentions=QUIET)
        await asyncio.sleep(60)
        view.stop()
        guilty = sum(view.votes.values())
        innocent = len(view.votes) - guilty
        verdict = "مذنب 🔨" if guilty > innocent else "بريء 🕊️"
        await interaction.edit_original_response(
            content=f"⚖️ {accused.mention}: **{verdict}** ({guilty} مقابل {innocent})", view=None, allowed_mentions=QUIET)


async def setup(bot):
    await bot.add_cog(Fun(bot))
