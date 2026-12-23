"""Time capsule: a sealed message that opens later."""
import io
import logging
import math
import random
from datetime import timedelta

import asyncpg
import discord
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageDraw, ImageFilter

import settings

log = logging.getLogger("Capsule")


def capsule_gif(opened=False):
    rng = random.Random(7)
    stars = [(rng.randrange(400), rng.randrange(260), rng.random() * 6) for _ in range(45)]
    frames = []
    for i in range(20):
        t = i / 20 * math.tau
        img = Image.new("RGB", (400, 260), (14, 10, 34))
        d = ImageDraw.Draw(img)
        for x, y, phase in stars:
            r = 1 + (math.sin(t + phase) > 0.6)
            d.ellipse((x - r, y - r, x + r, y + r), fill=(200, 200, 255))
        bob = int(math.sin(t) * 8)
        glow = Image.new("RGB", img.size)
        color = (255, 190, 60) if opened else (150, 70, 255)
        size = 90 + int(math.sin(t) * 12)
        ImageDraw.Draw(glow).ellipse((200 - size, 130 - size, 200 + size, 130 + size), fill=color)
        img = Image.blend(img, glow.filter(ImageFilter.GaussianBlur(35)), 0.4)
        d = ImageDraw.Draw(img)
        gap = 28 + int(math.sin(t) * 6) if opened else 0
        top, mid, low = 45 + bob - gap, 130 + bob, 215 + bob + gap
        d.rounded_rectangle((155, top, 245, mid - gap), 45, fill=(190, 130, 255),
                            corners=(True, True, False, False))
        d.rounded_rectangle((155, mid + gap, 245, low), 45, fill=(235, 235, 250),
                            corners=(False, False, True, True))
        for edge in (mid - gap, mid + gap):
            d.rectangle((149, edge - 6, 251, edge + 6), fill=(255, 205, 80))
        d.line((172, top + 30, 172, mid - gap - 16), fill=(230, 205, 255), width=7)
        frames.append(img)
    out = io.BytesIO()
    frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=80, loop=0)
    out.seek(0)
    return out


async def query(sql, *args):
    conn = await asyncpg.connect(settings.URL, timeout=15)
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


class Capsule(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        await query("CREATE TABLE IF NOT EXISTS capsules (id BIGSERIAL PRIMARY KEY, channel_id BIGINT NOT NULL,"
                    " user_id BIGINT NOT NULL, message TEXT NOT NULL, open_at TIMESTAMPTZ NOT NULL)")
        self.opener.start()

    async def cog_unload(self):
        self.opener.cancel()

    @app_commands.command(name="capsule", description="ادفن رسالة تنفتح بعدين")
    @app_commands.describe(message="الرسالة", amount="كم", unit="الوحدة")
    @app_commands.choices(unit=[app_commands.Choice(name="دقيقة", value=1),
                                app_commands.Choice(name="ساعة", value=60),
                                app_commands.Choice(name="يوم", value=1440)])
    @app_commands.guild_only()
    async def capsule(self, interaction: discord.Interaction, message: app_commands.Range[str, 1, 1000],
                      amount: app_commands.Range[int, 1, 365], unit: app_commands.Choice[int]):
        await interaction.response.defer()
        opens = discord.utils.utcnow() + timedelta(minutes=amount * unit.value)
        perms = interaction.channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.attach_files):
            return await interaction.followup.send("أحتاج صلاحية إرسال الرسائل والملفات في هذا الروم.")
        await query("INSERT INTO capsules (channel_id, user_id, message, open_at) VALUES ($1, $2, $3, $4)",
                    interaction.channel_id, interaction.user.id, message, opens)
        await interaction.followup.send(
            f"🕰️ {interaction.user.mention} دفن كبسولة زمن!\n"
            f"تنفتح {discord.utils.format_dt(opens, 'R')} ⏳ ({discord.utils.format_dt(opens, 'f')})",
            file=discord.File(capsule_gif(), "capsule.gif"))

    @tasks.loop(seconds=30)
    async def opener(self):
        try:
            for row in await query("SELECT * FROM capsules WHERE open_at <= NOW() LIMIT 10"):
                try:
                    channel = self.bot.get_channel(row["channel_id"])
                    if channel:
                        await channel.send(
                            f"✨ انفتحت كبسولة <@{row['user_id']}>!\n>>> {row['message']}",
                            file=discord.File(capsule_gif(opened=True), "open.gif"),
                            allowed_mentions=discord.AllowedMentions(
                                everyone=False, roles=False, users=[discord.Object(row["user_id"])]))
                except (discord.Forbidden, discord.NotFound):
                    pass
                await query("DELETE FROM capsules WHERE id = $1", row["id"])
        except Exception:
            log.exception("Capsule check failed")

    @opener.before_loop
    async def before(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Capsule(bot))
