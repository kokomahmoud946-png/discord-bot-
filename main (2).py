"""
Discord System Bot — Replit Edition
"""
import time
from collections import defaultdict
from flask import Flask
from threading import Thread
import discord
from discord.ext import commands
import json
import os
import datetime
import aiohttp
import io
from PIL import Image, ImageDraw, ImageFont
from typing import Optional

# ═══════════════════════════════════════════════════════════════
#  KEEP-ALIVE
# ═══════════════════════════════════════════════════════════════
app = Flask("")

@app.route("/")
def home():
    return "✅ Bot is running!"

def run_server():
    app.run(host="0.0.0.0", port=8080)

def keep_alive():
    Thread(target=run_server, daemon=True).start()

# ═══════════════════════════════════════════════════════════════
#  CONFIG
# ═══════════════════════════════════════════════════════════════
TOKEN         = os.environ["DISCORD_TOKEN"]
SETTINGS_FILE = "settings.json"

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        with open(SETTINGS_FILE, "r") as f:
            return json.load(f)
    return {}

def save_settings(data):
    with open(SETTINGS_FILE, "w") as f:
        json.dump(data, f, indent=2)

def get_guild_settings(guild_id):
    data = load_settings()
    gid  = str(guild_id)
    if gid not in data:
        data[gid] = {}
    return data, gid

WARN_FILE = "warnings.json"

def load_warnings():
    if os.path.exists(WARN_FILE):
        with open(WARN_FILE, "r") as f:
            return json.load(f)
    return {}

def save_warnings(data):
    with open(WARN_FILE, "w") as f:
        json.dump(data, f, indent=2)

# ═══════════════════════════════════════════════════════════════
#  BOT SETUP
# ═══════════════════════════════════════════════════════════════
def get_prefix(bot, message):
    data, gid = get_guild_settings(message.guild.id if message.guild else 0)
    return data.get(gid, {}).get("prefix", "!")

intents = discord.Intents.default()
intents.members         = True
intents.message_content = True
intents.voice_states    = True

bot = commands.Bot(command_prefix=get_prefix, intents=intents, help_command=None)

# ═══════════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════════
def make_embed(title, description, color):
    e = discord.Embed(title=title, description=description, color=color,
                      timestamp=datetime.datetime.utcnow())
    e.set_footer(text="System Bot")
    return e

def ok(desc):         return make_embed("✅ Success", desc, discord.Color.green())
def err(desc):        return make_embed("❌ Error",   desc, discord.Color.red())
def inf(title, desc): return make_embed(title,        desc, discord.Color.blurple())

# ═══════════════════════════════════════════════════════════════
#  ANTI-RAID TRACKING
# ═══════════════════════════════════════════════════════════════
join_tracker           = defaultdict(list)
message_tracker        = defaultdict(list)
role_delete_tracker    = defaultdict(list)
channel_create_tracker = defaultdict(list)

def is_whitelisted(guild_id, user_id):
    data, gid = get_guild_settings(guild_id)
    whitelist = data.get(gid, {}).get("whitelist", [])
    return str(user_id) in whitelist

# ═══════════════════════════════════════════════════════════════
#  TICKET CLASSES
# ═══════════════════════════════════════════════════════════════
class CloseTicketButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🔒 Close Ticket", style=discord.ButtonStyle.red, custom_id="close_ticket")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(embed=make_embed("🔒 Closing", "Ticket will be deleted shortly.", discord.Color.red()))
        await interaction.channel.delete()

class TicketDropdown(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="General Support", emoji="🎫", description="General questions and help"),
            discord.SelectOption(label="Report a User",   emoji="🚨", description="Report a member"),
            discord.SelectOption(label="Appeal a Ban",    emoji="⚖️", description="Appeal a punishment"),
            discord.SelectOption(label="Other",           emoji="📩", description="Something else"),
        ]
        super().__init__(placeholder="Select a ticket category", min_values=1, max_values=1,
                         options=options, custom_id="ticket_dropdown")

    async def callback(self, interaction: discord.Interaction):
        guild          = interaction.guild
        member         = interaction.user
        category_label = self.values[0]

        existing = discord.utils.get(guild.text_channels, name=f"ticket-{member.name.lower()}")
        if existing:
            return await interaction.response.send_message(
                embed=err(f"You already have an open ticket: {existing.mention}"), ephemeral=True)

        data, gid   = get_guild_settings(guild.id)
        category_id = data.get(gid, {}).get("ticket_category")
        category    = guild.get_channel(int(category_id)) if category_id else None

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            member:             discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True)
        }

        ticket_channel = await guild.create_text_channel(
            f"ticket-{member.name.lower()}", overwrites=overwrites,
            category=category, topic=f"Ticket by {member} — {category_label}")

        await ticket_channel.send(
            embed=make_embed(f"🎫 {category_label}",
                f"Hey {member.mention}, support will be with you shortly!\nClick the button below to close this ticket.",
                discord.Color.blurple()),
            view=CloseTicketButton())

        await interaction.response.send_message(
            embed=ok(f"Ticket created: {ticket_channel.mention}"), ephemeral=True)

class TicketDropdownView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(TicketDropdown())

# ═══════════════════════════════════════════════════════════════
#  HELP CLASSES
# ═══════════════════════════════════════════════════════════════
class HelpDropdown(discord.ui.Select):
    def __init__(self, prefix):
        self.prefix = prefix
        options = [
            discord.SelectOption(label="Moderation", emoji="🔨", description="kick, ban, timeout, warn, purge, lock..."),
            discord.SelectOption(label="Info",        emoji="ℹ️",  description="userinfo, serverinfo, avatar, ping..."),
            discord.SelectOption(label="Utility",     emoji="⚙️",  description="slowmode, lock, unlock, topic..."),
            discord.SelectOption(label="Setup",       emoji="🛠️",  description="setwelcome, setlogs, setprefix, autorole..."),
            discord.SelectOption(label="Voice",       emoji="🎙️",  description="joinvc, leave, move, vcmute..."),
            discord.SelectOption(label="Anti-Raid",   emoji="🛡️",  description="antiraid, antispam, whitelist, raidmode..."),
        ]
        super().__init__(placeholder="Browse a category...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        p = self.prefix
        pages = {
            "Moderation": f"""**Moderation**
`{p}ban <member> [reason]` — Ban a member
`{p}unban <id>` — Unban by user ID
`{p}kick <member> [reason]` — Kick a member
`{p}mute <member> [reason]` — Timeout 10 min
`{p}unmute <member>` — Remove timeout
`{p}warn <member> [reason]` — Warn a member
`{p}warnings <member>` — View warnings
`{p}clearwarns <member>` — Clear all warnings
`{p}purge <1-100>` — Bulk-delete messages""",
            "Info": f"""**Info**
`{p}userinfo [member]` — Member information
`{p}serverinfo` — Server information
`{p}avatar [member]` — Show avatar
`{p}ping` — Bot latency
`{p}uptime` — Bot uptime
`{p}prefix` — Show current prefix""",
            "Utility": f"""**Utility**
`{p}slowmode <seconds>` — Set slowmode (0 = off)
`{p}lock [channel]` — Lock a channel
`{p}unlock [channel]` — Unlock a channel
`{p}topic <text>` — Set channel topic""",
            "Setup": f"""**Setup**
`{p}setwelcome #channel` — Set welcome channel
`{p}setwelcomeimage <url>` — Set welcome background
`{p}setlogs #channel` — Set log channel
`{p}setprefix <prefix>` — Change prefix
`{p}autorole @role` — Auto-assign role on join
`{p}ticketsetup [image]` — Create ticket panel""",
            "Voice": f"""**Voice**
`{p}joinvc [channel]` — Join a voice channel
`{p}leave` — Leave voice channel
`{p}move <member> <channel>` — Move member to VC
`{p}vcmute <member>` — Toggle server-mute
`{p}vcdeafen <member>` — Toggle server-deafen""",
            "Anti-Raid": f"""**Anti-Raid**
`{p}antiraid on/off` — Enable or disable anti-raid
`{p}antispam` — Toggle anti-spam
`{p}wladd <member>` — Whitelist a user
`{p}wlremove <member>` — Remove from whitelist
`{p}wllist` — View whitelisted users
`{p}antistatus` — View current anti-raid config
`{p}raidmode` — Manually lock all channels
`{p}unraidmode` — Unlock all channels

**Auto-detects and punishes:**
8+ joins in 10s → server lockdown
Mass mentions (5+ pings) → ban
2+ role deletions in 10s → ban
3+ channel creations in 10s → ban
Admin role granted → removes role + bans executor"""
        }
        await interaction.response.send_message(pages[self.values[0]], ephemeral=True)

class HelpView(discord.ui.View):
    def __init__(self, prefix, ctx):
        super().__init__(timeout=15)
        self.prefix  = prefix
        self.ctx     = ctx
        self.message = None
        self.add_item(HelpDropdown(prefix))

    async def on_timeout(self):
        e = discord.Embed(
            title="Bot Commands",
            description="""use the dropdown below to browse
**moderation** — kick, ban, timeout, warn, purge, lock, hide, nick...
**info** — userinfo, serverinfo, avatar, botinfo, roleinfo
**utility** — slowmode, lock, unlock, topic
**voice** — joinvc, leave, move, vcmute, vcdeafen
**setup** — setwelcome, setlogs, setprefix, autorole
**anti-raid** — whitelist, toggle, auto-detection
Made by **@syseng**""",
            color=discord.Color.blurple()
        )
        e.set_footer(text=f"Prefix: {self.prefix}")
        try:
            await self.message.edit(embed=e, view=None)
        except:
            pass

# ═══════════════════════════════════════════════════════════════
#  EVENTS
# ═══════════════════════════════════════════════════════════════
@bot.event
async def on_ready():
    print(f"✅ Online as {bot.user} (ID: {bot.user.id})")
    await bot.change_presence(
        status=discord.Status.online,
        activity=discord.Streaming(name="!help | System Bot", url="https://www.twitch.tv/placeholder")
    )

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send(embed=err("You don't have permission to use this command."))
    elif isinstance(error, commands.BotMissingPermissions):
        await ctx.send(embed=err("I'm missing the required permissions."))
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send(embed=err("Member not found — mention them or use their ID."))
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(embed=err(f"Missing argument: `{error.param.name}`"))
    elif isinstance(error, commands.CommandNotFound):
        pass
    else:
        await ctx.send(embed=err(str(error)))

# ═══════════════════════════════════════════════════════════════
#  ON MEMBER JOIN (welcome + anti-raid) — only ONE event
# ═══════════════════════════════════════════════════════════════
@bot.event
async def on_member_join(member: discord.Member):
    data, gid = get_guild_settings(member.guild.id)
    settings  = data.get(gid, {})

    # Auto Role
    autorole_id = settings.get("autorole")
    if autorole_id:
        role = member.guild.get_role(int(autorole_id))
        if role:
            try:
                await member.add_roles(role)
            except:
                pass

    # Anti-Raid join check
    if settings.get("antiraid"):
        now = time.time()
        join_tracker[member.guild.id] = [t for t in join_tracker[member.guild.id] if now - t < 10]
        join_tracker[member.guild.id].append(now)
        if len(join_tracker[member.guild.id]) >= 8:
            for ch in member.guild.text_channels:
                try:
                    ow = ch.overwrites_for(member.guild.default_role)
                    ow.send_messages = False
                    await ch.set_permissions(member.guild.default_role, overwrite=ow)
                except:
                    pass
            log_id = settings.get("log_channel")
            if log_id:
                log_ch = member.guild.get_channel(int(log_id))
                if log_ch:
                    await log_ch.send(embed=make_embed("🚨 Raid Detected!",
                        "**8+ joins in 10 seconds!**\nServer locked down automatically.", discord.Color.red()))

    # Welcome card
    welcome_id = settings.get("welcome_channel")
    if not welcome_id:
        return
    channel = member.guild.get_channel(int(welcome_id))
    if not channel:
        return

    print(f"✅ {member} joined, generating welcome card...")

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(str(member.display_avatar.url)) as resp:
                avatar_bytes = await resp.read()

        bg_url = settings.get("welcome_image")
        if bg_url:
            async with aiohttp.ClientSession() as session:
                async with session.get(bg_url, allow_redirects=True) as resp:
                    bg_bytes = await resp.read()
            bg = Image.open(io.BytesIO(bg_bytes)).convert("RGBA").resize((900, 250))
        else:
            bg = Image.new("RGBA", (900, 250), (30, 31, 34, 255))

        overlay = Image.new("RGBA", (900, 250), (0, 0, 0, 110))
        bg      = Image.alpha_composite(bg, overlay)

        avatar_size = 130
        av_x = 30
        av_y = (250 - avatar_size) // 2

        avatar_img = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA").resize((avatar_size, avatar_size))
        av_mask    = Image.new("L", (avatar_size, avatar_size), 0)
        ImageDraw.Draw(av_mask).ellipse((0, 0, avatar_size, avatar_size), fill=255)
        avatar_img.putalpha(av_mask)

        border     = 5
        border_img = Image.new("RGBA", (avatar_size+border*2, avatar_size+border*2), (255,255,255,255))
        b_mask     = Image.new("L",    (avatar_size+border*2, avatar_size+border*2), 0)
        ImageDraw.Draw(b_mask).ellipse((0,0,avatar_size+border*2,avatar_size+border*2), fill=255)
        border_img.putalpha(b_mask)

        bg.paste(border_img, (av_x - border, av_y - border), border_img)
        bg.paste(avatar_img, (av_x, av_y), avatar_img)

        try:
            font_welcome = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 11)
            font_name    = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 54)
            font_user    = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 20)
            font_member  = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 14)
        except:
            font_welcome = font_name = font_user = font_member = ImageFont.load_default()

        draw   = ImageDraw.Draw(bg)
        text_x = av_x + avatar_size + 25
        cy     = 125
        line_y = cy + 22
        draw.line([(text_x, line_y), (text_x + 320, line_y)],          fill=(255,255,255,70), width=1)

        draw.text((text_x, line_y + 8),  str(member.name),                        font=font_user,   fill=(210, 210, 210, 255))
        draw.text((text_x, line_y + 33), f"Member #{member.guild.member_count}", font=font_member, fill=(150, 150, 150, 255))

        buffer = io.BytesIO()
        bg.convert("RGB").save(buffer, format="PNG")
        buffer.seek(0)

        await channel.send(
            content=f"Welcome {member.mention} to **{member.guild.name}**! 🎉",
            file=discord.File(buffer, filename="welcome.png"))
        print("✅ Welcome card sent!")

    except Exception as e:
        print(f"❌ Welcome card error: {e}")
        await channel.send(f"👋 Welcome {member.mention}! You are member #{member.guild.member_count}.")

# ── Logs ─────────────────────────────────────────────────────────────────────
@bot.event
async def on_member_remove(member):
    data, gid = get_guild_settings(member.guild.id)
    log_id    = data.get(gid, {}).get("log_channel")
    if not log_id:
        return
    channel = member.guild.get_channel(int(log_id))
    if channel:
        await channel.send(embed=make_embed("📤 Member Left", f"**{member}** left the server.", discord.Color.red()))

@bot.event
async def on_member_ban(guild, user):
    data, gid = get_guild_settings(guild.id)
    log_id    = data.get(gid, {}).get("log_channel")
    if not log_id:
        return
    channel = guild.get_channel(int(log_id))
    if channel:
        await channel.send(embed=make_embed("🔨 Member Banned", f"**{user}** was banned.", discord.Color.red()))

@bot.event
async def on_member_unban(guild, user):
    data, gid = get_guild_settings(guild.id)
    log_id    = data.get(gid, {}).get("log_channel")
    if not log_id:
        return
    channel = guild.get_channel(int(log_id))
    if channel:
        await channel.send(embed=make_embed("✅ Member Unbanned", f"**{user}** was unbanned.", discord.Color.green()))

@bot.event
async def on_message_delete(message):
    if message.author.bot:
        return
    data, gid = get_guild_settings(message.guild.id)
    log_id    = data.get(gid, {}).get("log_channel")
    if not log_id:
        return
    channel = message.guild.get_channel(int(log_id))
    if channel:
        await channel.send(embed=make_embed(
            "🗑️ Message Deleted",
            f"**Author:** {message.author.mention}\n**Channel:** {message.channel.mention}\n**Message:** {message.content or '*empty*'}",
            discord.Color.orange()))

# Anti spam + mention spam
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        await bot.process_commands(message)
        return

    data, gid = get_guild_settings(message.guild.id)
    settings  = data.get(gid, {})

    if settings.get("antispam") and not is_whitelisted(message.guild.id, message.author.id):
        uid = message.author.id
        now = time.time()
        message_tracker[uid] = [t for t in message_tracker[uid] if now - t < 5]
        message_tracker[uid].append(now)
        if len(message_tracker[uid]) >= 5:
            try:
                await message.author.timeout(datetime.timedelta(minutes=5), reason="Auto: Spam")
                await message.channel.send(embed=make_embed("🔇 Auto-Mute",
                    f"{message.author.mention} muted for spamming.", discord.Color.orange()), delete_after=5)
                message_tracker[uid] = []
                log_id = settings.get("log_channel")
                if log_id:
                    ch = message.guild.get_channel(int(log_id))
                    if ch:
                        await ch.send(embed=make_embed("🔇 Spam", f"**{message.author}** auto-muted for spamming.", discord.Color.orange()))
            except:
                pass

    if settings.get("antiraid") and not is_whitelisted(message.guild.id, message.author.id):
        if len(message.mentions) >= 5:
            try:
                await message.delete()
                await message.author.ban(reason="Auto: Mass mentions")
                log_id = settings.get("log_channel")
                if log_id:
                    ch = message.guild.get_channel(int(log_id))
                    if ch:
                        await ch.send(embed=make_embed("🔨 Mass Mention Ban",
                            f"**{message.author}** banned for mass pinging.", discord.Color.red()))
            except:
                pass

    await bot.process_commands(message)

@bot.event
async def on_guild_role_delete(role):
    data, gid = get_guild_settings(role.guild.id)
    if not data.get(gid, {}).get("antiraid"):
        return
    now = time.time()
    role_delete_tracker[role.guild.id] = [t for t in role_delete_tracker[role.guild.id] if now - t < 10]
    role_delete_tracker[role.guild.id].append(now)
    if len(role_delete_tracker[role.guild.id]) >= 2:
        async for entry in role.guild.audit_logs(limit=1, action=discord.AuditLogAction.role_delete):
            if not is_whitelisted(role.guild.id, entry.user.id):
                try:
                    await entry.user.ban(reason="Auto: Mass role deletion")
                    log_id = data.get(gid, {}).get("log_channel")
                    if log_id:
                        ch = role.guild.get_channel(int(log_id))
                        if ch:
                            await ch.send(embed=make_embed("🔨 Role Delete Ban",
                                f"**{entry.user}** banned for mass role deletion.", discord.Color.red()))
                except:
                    pass

@bot.event
async def on_guild_channel_create(channel):
    data, gid = get_guild_settings(channel.guild.id)
    if not data.get(gid, {}).get("antiraid"):
        return
    now = time.time()
    channel_create_tracker[channel.guild.id] = [t for t in channel_create_tracker[channel.guild.id] if now - t < 10]
    channel_create_tracker[channel.guild.id].append(now)
    if len(channel_create_tracker[channel.guild.id]) >= 3:
        async for entry in channel.guild.audit_logs(limit=1, action=discord.AuditLogAction.channel_create):
            if not is_whitelisted(channel.guild.id, entry.user.id):
                try:
                    await entry.user.ban(reason="Auto: Mass channel creation")
                    log_id = data.get(gid, {}).get("log_channel")
                    if log_id:
                        ch = channel.guild.get_channel(int(log_id))
                        if ch:
                            await ch.send(embed=make_embed("🔨 Channel Create Ban",
                                f"**{entry.user}** banned for mass channel creation.", discord.Color.red()))
                except:
                    pass

@bot.event
async def on_guild_role_update(before, after):
    data, gid = get_guild_settings(after.guild.id)
    if not data.get(gid, {}).get("antiraid"):
        return
    if not before.permissions.administrator and after.permissions.administrator:
        async for entry in after.guild.audit_logs(limit=1, action=discord.AuditLogAction.role_update):
            if not is_whitelisted(after.guild.id, entry.user.id):
                try:
                    await after.edit(permissions=before.permissions)
                    await entry.user.ban(reason="Auto: Granted admin role")
                    log_id = data.get(gid, {}).get("log_channel")
                    if log_id:
                        ch = after.guild.get_channel(int(log_id))
                        if ch:
                            await ch.send(embed=make_embed("🔨 Admin Grant Ban",
                                f"**{entry.user}** banned for granting admin.", discord.Color.red()))
                except:
                    pass

# ═══════════════════════════════════════════════════════════════
#  SETUP COMMANDS
# ═══════════════════════════════════════════════════════════════
@bot.command()
@commands.has_permissions(administrator=True)
async def setwelcome(ctx, channel: discord.TextChannel):
    data, gid = get_guild_settings(ctx.guild.id)
    data[gid]["welcome_channel"] = str(channel.id)
    save_settings(data)
    await ctx.send(embed=ok(f"Welcome channel set to {channel.mention}"))

@bot.command()
@commands.has_permissions(administrator=True)
async def setwelcomeimage(ctx, url: str):
    data, gid = get_guild_settings(ctx.guild.id)
    data[gid]["welcome_image"] = url
    save_settings(data)
    await ctx.send(embed=ok("Welcome background image updated!"))

@bot.command()
@commands.has_permissions(administrator=True)
async def setlogs(ctx, channel: discord.TextChannel):
    data, gid = get_guild_settings(ctx.guild.id)
    data[gid]["log_channel"] = str(channel.id)
    save_settings(data)
    await ctx.send(embed=ok(f"Log channel set to {channel.mention}"))

@bot.command()
@commands.has_permissions(administrator=True)
async def setprefix(ctx, new_prefix: str):
    data, gid = get_guild_settings(ctx.guild.id)
    data[gid]["prefix"] = new_prefix
    save_settings(data)
    await ctx.send(embed=ok(f"Prefix changed to `{new_prefix}`"))

@bot.command()
@commands.has_permissions(administrator=True)
async def autorole(ctx, role: discord.Role):
    data, gid = get_guild_settings(ctx.guild.id)
    data[gid]["autorole"] = str(role.id)
    save_settings(data)
    await ctx.send(embed=ok(f"Auto role set to {role.mention} — new members will get it automatically."))

@bot.command()
@commands.has_permissions(administrator=True)
async def ticketsetup(ctx, image_url: str = None):
    data, gid = get_guild_settings(ctx.guild.id)
    category = discord.utils.get(ctx.guild.categories, name="Tickets")
    if not category:
        category = await ctx.guild.create_category("Tickets")
    data[gid]["ticket_category"] = str(category.id)
    save_settings(data)
    e = discord.Embed(color=discord.Color.blurple())
    if image_url:
        e.set_image(url=image_url)
    await ctx.send(embed=e, view=TicketDropdownView())
    await ctx.message.delete()

# ═══════════════════════════════════════════════════════════════
#  ANTI-RAID COMMANDS
# ═══════════════════════════════════════════════════════════════
@bot.command()
@commands.has_permissions(administrator=True)
async def antiraid(ctx, action: str = "toggle"):
    data, gid = get_guild_settings(ctx.guild.id)
    if action.lower() == "on":
        data[gid]["antiraid"] = True
    elif action.lower() == "off":
        data[gid]["antiraid"] = False
    else:
        data[gid]["antiraid"] = not data[gid].get("antiraid", False)
    save_settings(data)
    state = "✅ Enabled" if data[gid]["antiraid"] else "❌ Disabled"
    await ctx.send(embed=make_embed("🛡️ Anti-Raid", f"Anti-raid is now **{state}**.", discord.Color.blurple()))

@bot.command()
@commands.has_permissions(administrator=True)
async def antispam(ctx):
    data, gid = get_guild_settings(ctx.guild.id)
    data[gid]["antispam"] = not data[gid].get("antispam", False)
    save_settings(data)
    state = "✅ Enabled" if data[gid]["antispam"] else "❌ Disabled"
    await ctx.send(embed=make_embed("🛡️ Anti-Spam", f"Anti-spam is now **{state}**.", discord.Color.blurple()))

@bot.command(name="antiraid_whitelist_add", aliases=["wladd"])
@commands.has_permissions(administrator=True)
async def whitelist_add(ctx, member: discord.Member):
    data, gid = get_guild_settings(ctx.guild.id)
    wl = data[gid].setdefault("whitelist", [])
    if str(member.id) not in wl:
        wl.append(str(member.id))
    save_settings(data)
    await ctx.send(embed=ok(f"**{member}** added to anti-raid whitelist."))

@bot.command(name="antiraid_whitelist_remove", aliases=["wlremove"])
@commands.has_permissions(administrator=True)
async def whitelist_remove(ctx, member: discord.Member):
    data, gid = get_guild_settings(ctx.guild.id)
    wl = data[gid].get("whitelist", [])
    if str(member.id) in wl:
        wl.remove(str(member.id))
    save_settings(data)
    await ctx.send(embed=ok(f"**{member}** removed from whitelist."))

@bot.command(name="antiraid_whitelist_list", aliases=["wllist"])
@commands.has_permissions(administrator=True)
async def whitelist_list(ctx):
    data, gid = get_guild_settings(ctx.guild.id)
    wl = data[gid].get("whitelist", [])
    if not wl:
        return await ctx.send(embed=inf("Whitelist", "No whitelisted users."))
    await ctx.send(embed=inf("✅ Whitelist", "\n".join([f"<@{uid}>" for uid in wl])))

@bot.command(name="antiraid_settings", aliases=["antistatus"])
@commands.has_permissions(administrator=True)
async def antiraid_settings(ctx):
    data, gid = get_guild_settings(ctx.guild.id)
    s  = data.get(gid, {})
    wl = s.get("whitelist", [])
    await ctx.send(embed=make_embed("🛡️ Anti-Raid Settings", f"""
Anti-Raid:  {"✅ On" if s.get("antiraid") else "❌ Off"}
Anti-Spam:  {"✅ On" if s.get("antispam") else "❌ Off"}
Whitelist:  **{len(wl)}** users

**Auto-detects and punishes:**
8+ joins in 10s → server lockdown
Mass mentions (5+ pings) → ban
2+ role deletions in 10s → ban
3+ channel creations in 10s → ban
Admin role granted → removes role + bans executor
""", discord.Color.blurple()))

@bot.command()
@commands.has_permissions(administrator=True)
async def raidmode(ctx):
    locked = 0
    for ch in ctx.guild.text_channels:
        try:
            ow = ch.overwrites_for(ctx.guild.default_role)
            ow.send_messages = False
            await ch.set_permissions(ctx.guild.default_role, overwrite=ow)
            locked += 1
        except:
            pass
    await ctx.send(embed=make_embed("🔒 Raid Mode ON", f"Locked **{locked}** channels.", discord.Color.red()))

@bot.command()
@commands.has_permissions(administrator=True)
async def unraidmode(ctx):
    unlocked = 0
    for ch in ctx.guild.text_channels:
        try:
            ow = ch.overwrites_for(ctx.guild.default_role)
            ow.send_messages = None
            await ch.set_permissions(ctx.guild.default_role, overwrite=ow)
            unlocked += 1
        except:
            pass
    await ctx.send(embed=make_embed("🔓 Raid Mode OFF", f"Unlocked **{unlocked}** channels.", discord.Color.green()))

# ═══════════════════════════════════════════════════════════════
#  HELP
# ═══════════════════════════════════════════════════════════════
@bot.command(name="help")
async def help_cmd(ctx):
    prefix = get_prefix(bot, ctx.message)
    e = discord.Embed(
        title="Bot Commands",
        description="""use the dropdown below to browse
**moderation** — kick, ban, timeout, warn, purge, lock, hide, nick...
**info** — userinfo, serverinfo, avatar, botinfo, roleinfo
**utility** — slowmode, lock, unlock, topic
**voice** — joinvc, leave, move, vcmute, vcdeafen
**setup** — setwelcome, setlogs, setprefix, autorole
**anti-raid** — whitelist, toggle, auto-detection
Made by **@syseng**""",
        color=discord.Color.blurple()
    )
    e.set_footer(text=f"Prefix: {prefix}")
    view = HelpView(prefix, ctx)
    view.message = await ctx.send(embed=e, view=view)

# ═══════════════════════════════════════════════════════════════
#  MODERATION
# ═══════════════════════════════════════════════════════════════
@bot.command()
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.top_role >= ctx.author.top_role:
        return await ctx.send(embed=err("You cannot ban someone with an equal or higher role."))
    await member.ban(reason=f"{ctx.author}: {reason}", delete_message_days=1)
    await ctx.send(embed=ok(f"**{member}** was banned.\n**Reason:** {reason}"))

@bot.command()
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def unban(ctx, user_id: int):
    try:
        user = await bot.fetch_user(user_id)
        await ctx.guild.unban(user)
        await ctx.send(embed=ok(f"**{user}** was unbanned."))
    except discord.NotFound:
        await ctx.send(embed=err("User not found or wasn't banned."))

@bot.command()
@commands.has_permissions(kick_members=True)
@commands.bot_has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.top_role >= ctx.author.top_role:
        return await ctx.send(embed=err("You cannot kick someone with an equal or higher role."))
    await member.kick(reason=f"{ctx.author}: {reason}")
    await ctx.send(embed=ok(f"**{member}** was kicked.\n**Reason:** {reason}"))

@bot.command()
@commands.has_permissions(moderate_members=True)
@commands.bot_has_permissions(moderate_members=True)
async def mute(ctx, member: discord.Member, *, reason="No reason provided"):
    await member.timeout(datetime.timedelta(minutes=10), reason=f"{ctx.author}: {reason}")
    await ctx.send(embed=ok(f"**{member}** timed out for 10 minutes.\n**Reason:** {reason}"))

@bot.command()
@commands.has_permissions(moderate_members=True)
@commands.bot_has_permissions(moderate_members=True)
async def unmute(ctx, member: discord.Member):
    await member.timeout(None)
    await ctx.send(embed=ok(f"**{member}**'s timeout removed."))

@bot.command()
@commands.has_permissions(kick_members=True)
async def warn(ctx, member: discord.Member, *, reason="No reason provided"):
    data = load_warnings()
    uid  = str(member.id)
    data.setdefault(uid, []).append({
        "reason": reason, "by": str(ctx.author),
        "time": str(datetime.datetime.utcnow())
    })
    save_warnings(data)
    await ctx.send(embed=ok(f"**{member}** warned. (#{len(data[uid])})\n**Reason:** {reason}"))

@bot.command(name="warnings")
async def warnings_cmd(ctx, member: discord.Member):
    data = load_warnings().get(str(member.id), [])
    if not data:
        return await ctx.send(embed=inf("Warnings", f"**{member}** has no warnings."))
    lines = [f"**{i+1}.** {w['reason']} — by {w['by']}" for i, w in enumerate(data)]
    await ctx.send(embed=inf(f"⚠️ Warnings — {member}", "\n".join(lines)))

@bot.command()
@commands.has_permissions(kick_members=True)
async def clearwarns(ctx, member: discord.Member):
    data = load_warnings()
    data.pop(str(member.id), None)
    save_warnings(data)
    await ctx.send(embed=ok(f"Cleared all warnings for **{member}**."))

@bot.command()
@commands.has_permissions(manage_messages=True)
@commands.bot_has_permissions(manage_messages=True)
async def purge(ctx, amount: int):
    if not 1 <= amount <= 100:
        return await ctx.send(embed=err("Amount must be 1–100."))
    deleted = await ctx.channel.purge(limit=amount + 1)
    msg = await ctx.send(embed=ok(f"Deleted **{len(deleted)-1}** messages."))
    await msg.delete(delay=4)

# ═══════════════════════════════════════════════════════════════
#  VOICE
# ═══════════════════════════════════════════════════════════════
@bot.command()
async def joinvc(ctx, *, channel_name: str = None):
    try:
        if channel_name:
            channel = discord.utils.get(ctx.guild.voice_channels, name=channel_name)
            if not channel:
                return await ctx.send(embed=err(f"Voice channel `{channel_name}` not found."))
        elif ctx.author.voice:
            channel = ctx.author.voice.channel
        else:
            return await ctx.send(embed=err("Join a voice channel first, or type `!joinvc ChannelName`"))
        if ctx.voice_client:
            await ctx.voice_client.move_to(channel)
        else:
            await channel.connect()
        await ctx.send(embed=ok(f"Joined **{channel.name}** 🎙️"))
    except Exception as e:
        print(f"joinvc error: {e}")
        await ctx.send(embed=err(f"Could not join: {e}"))

@bot.command()
async def leave(ctx):
    if not ctx.voice_client:
        return await ctx.send(embed=err("I'm not in a voice channel."))
    name = ctx.voice_client.channel.name
    await ctx.voice_client.disconnect()
    await ctx.send(embed=ok(f"Left **{name}**."))

@bot.command()
@commands.has_permissions(move_members=True)
@commands.bot_has_permissions(move_members=True)
async def move(ctx, member: discord.Member, *, channel: discord.VoiceChannel):
    if not member.voice:
        return await ctx.send(embed=err(f"**{member}** is not in a voice channel."))
    await member.move_to(channel)
    await ctx.send(embed=ok(f"Moved **{member}** → **{channel.name}**."))

@bot.command()
@commands.has_permissions(mute_members=True)
@commands.bot_has_permissions(mute_members=True)
async def vcmute(ctx, member: discord.Member):
    if not member.voice:
        return await ctx.send(embed=err(f"**{member}** is not in a voice channel."))
    toggled = not member.voice.mute
    await member.edit(mute=toggled)
    await ctx.send(embed=ok(f"**{member}** {'muted' if toggled else 'unmuted'}."))

@bot.command()
@commands.has_permissions(deafen_members=True)
@commands.bot_has_permissions(deafen_members=True)
async def vcdeafen(ctx, member: discord.Member):
    if not member.voice:
        return await ctx.send(embed=err(f"**{member}** is not in a voice channel."))
    toggled = not member.voice.deaf
    await member.edit(deafen=toggled)
    await ctx.send(embed=ok(f"**{member}** {'deafened' if toggled else 'undeafened'}."))

# ═══════════════════════════════════════════════════════════════
#  CHANNEL
# ═══════════════════════════════════════════════════════════════
@bot.command()
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_channels=True)
async def slowmode(ctx, seconds: int):
    if not 0 <= seconds <= 21600:
        return await ctx.send(embed=err("Slowmode must be 0–21600 seconds."))
    await ctx.channel.edit(slowmode_delay=seconds)
    label = "off" if seconds == 0 else f"**{seconds}s**"
    await ctx.send(embed=ok(f"Slowmode {label} in {ctx.channel.mention}."))

@bot.command()
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_roles=True)
async def lock(ctx, channel: Optional[discord.TextChannel] = None):
    ch = channel or ctx.channel
    ow = ch.overwrites_for(ctx.guild.default_role)
    ow.send_messages = False
    await ch.set_permissions(ctx.guild.default_role, overwrite=ow)
    await ctx.send(embed=ok(f"🔒 {ch.mention} locked."))

@bot.command()
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_roles=True)
async def unlock(ctx, channel: Optional[discord.TextChannel] = None):
    ch = channel or ctx.channel
    ow = ch.overwrites_for(ctx.guild.default_role)
    ow.send_messages = None
    await ch.set_permissions(ctx.guild.default_role, overwrite=ow)
    await ctx.send(embed=ok(f"🔓 {ch.mention} unlocked."))

@bot.command()
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_channels=True)
async def topic(ctx, *, text: str):
    await ctx.channel.edit(topic=text)
    await ctx.send(embed=ok("Channel topic updated."))

# ═══════════════════════════════════════════════════════════════
#  INFO
# ═══════════════════════════════════════════════════════════════
@bot.command()
async def userinfo(ctx, member: Optional[discord.Member] = None):
    m     = member or ctx.author
    roles = [r.mention for r in m.roles[1:]] or ["None"]
    e     = discord.Embed(title=f"👤 {m}", color=m.color, timestamp=datetime.datetime.utcnow())
    e.set_thumbnail(url=m.display_avatar.url)
    e.add_field(name="ID",              value=m.id)
    e.add_field(name="Nickname",        value=m.nick or "None")
    e.add_field(name="Bot?",            value="Yes" if m.bot else "No")
    e.add_field(name="Account Created", value=discord.utils.format_dt(m.created_at, "D"))
    e.add_field(name="Joined Server",   value=discord.utils.format_dt(m.joined_at,  "D"))
    e.add_field(name=f"Roles ({len(m.roles)-1})", value=" ".join(roles[-5:]), inline=False)
    await ctx.send(embed=e)

@bot.command()
async def serverinfo(ctx):
    g = ctx.guild
    e = discord.Embed(title=f"🏰 {g.name}", color=discord.Color.blurple(), timestamp=datetime.datetime.utcnow())
    if g.icon:
        e.set_thumbnail(url=g.icon.url)
    e.add_field(name="Owner",              value=g.owner.mention)
    e.add_field(name="Members",            value=g.member_count)
    e.add_field(name="Channels",           value=len(g.channels))
    e.add_field(name="Roles",              value=len(g.roles))
    e.add_field(name="Boosts",             value=g.premium_subscription_count)
    e.add_field(name="Boost Level",        value=g.premium_tier)
    e.add_field(name="Created",            value=discord.utils.format_dt(g.created_at, "D"))
    e.add_field(name="Verification Level", value=str(g.verification_level).title())
    await ctx.send(embed=e)

@bot.command()
async def avatar(ctx, member: Optional[discord.Member] = None):
    m = member or ctx.author
    e = discord.Embed(title=f"🖼️ {m.display_name}'s Avatar", color=discord.Color.blurple())
    e.set_image(url=m.display_avatar.url)
    await ctx.send(embed=e)

@bot.command()
async def ping(ctx):
    await ctx.send(embed=inf("🏓 Pong!", f"Latency: **{round(bot.latency*1000)}ms**"))

@bot.command()
async def prefix(ctx):
    p = get_prefix(bot, ctx.message)
    await ctx.send(embed=inf("⚙️ Prefix", f"The current prefix is `{p}`"))

_start = datetime.datetime.utcnow()

@bot.command()
async def uptime(ctx):
    d    = datetime.datetime.utcnow() - _start
    h, r = divmod(int(d.total_seconds()), 3600)
    m, s = divmod(r, 60)
    await ctx.send(embed=inf("⏱️ Uptime", f"**{h}h {m}m {s}s**"))

# ═══════════════════════════════════════════════════════════════
#  START
# ═══════════════════════════════════════════════════════════════
