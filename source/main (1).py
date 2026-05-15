import os
import sqlite3
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands



DB_PATH = "police_rp.db"
STAFF_ROLE_IDS = {1485817039787528334, 1485816871205867521}

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
slash_commands_synced = False


def now_text():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def parse_time(time_text):
    return datetime.strptime(time_text, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)


def format_duration(total_seconds):
    total_seconds = max(0, int(total_seconds))
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60

    if hours and minutes:
        return f"{hours}h {minutes}m"
    if hours:
        return f"{hours}h"
    return f"{minutes}m"


def get_db():
    return sqlite3.connect(DB_PATH)


def has_staff_role(member):
    return any(role.id in STAFF_ROLE_IDS for role in getattr(member, "roles", []))


async def require_staff(interaction):
    if not has_staff_role(interaction.user):
        await interaction.response.send_message(
            "You need an Administration or Command Team role to use this.",
            ephemeral=True,
        )
        return False

    return True


def get_shift_totals():
    totals = {}
    usernames = {}

    with get_db() as db:
        shifts = db.execute("SELECT user_id, username, start_time, end_time FROM shifts").fetchall()
        adjustments = db.execute("SELECT user_id, SUM(seconds) FROM shift_adjustments GROUP BY user_id").fetchall()

    current_time = datetime.now(timezone.utc)

    for user_id, username, start_time, end_time in shifts:
        usernames[user_id] = username
        shift_start = parse_time(start_time)
        shift_end = parse_time(end_time) if end_time else current_time
        totals[user_id] = totals.get(user_id, 0) + (shift_end - shift_start).total_seconds()

    for user_id, seconds in adjustments:
        totals[user_id] = totals.get(user_id, 0) + (seconds or 0)

    return totals, usernames


def setup_database():
    with get_db() as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS player_profiles (
                user_id INTEGER PRIMARY KEY,
                discord_name TEXT NOT NULL,
                rp_name TEXT NOT NULL,
                rank TEXT NOT NULL,
                timezone TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS shifts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS shift_adjustments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                seconds INTEGER NOT NULL,
                reason TEXT NOT NULL,
                adjusted_by TEXT NOT NULL,
                adjusted_at TEXT NOT NULL
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS warrants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                suspect TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS loa_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                reason TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                created_at TEXT NOT NULL
            )
            """
        )


@bot.event
async def on_ready():
    global slash_commands_synced

    setup_database()

    if not slash_commands_synced:
        synced = await bot.tree.sync()
        slash_commands_synced = True
        print(f"Synced {len(synced)} slash commands.")

    print(f"{bot.user} is online!")


@bot.command(name="help")
async def help_command(ctx):
    embed = discord.Embed(
        title="Police RP Commands",
        description="Use these commands for department roleplay.",
        color=discord.Color.blue(),
    )
    embed.add_field(name="!shift start", value="Go on duty.", inline=False)
    embed.add_field(name="!shift end", value="Go off duty.", inline=False)
    embed.add_field(name="!shift status", value="Check your current shift.", inline=False)
    embed.add_field(name="!onduty", value="Show officers currently on duty.", inline=False)
    embed.add_field(name="!register <rp name> | <rank> | <timezone>", value="Save your police RP profile.", inline=False)
    embed.add_field(name="!profile", value="Show your saved RP profile.", inline=False)
    embed.add_field(name="!profile @member", value="Show another player's RP profile.", inline=False)
    embed.add_field(name="!profiles", value="List saved player profiles.", inline=False)
    embed.add_field(name="!warrant add <suspect> | <reason>", value="Create a warrant.", inline=False)
    embed.add_field(name="!warrant list", value="List active warrants.", inline=False)
    embed.add_field(name="!warrant clear <id>", value="Clear a warrant.", inline=False)
    embed.add_field(name="!loa <start> <end> <reason>", value="Submit an LOA request.", inline=False)
    embed.add_field(name="!loas", value="List pending LOA requests.", inline=False)
    embed.add_field(name="!database", value="Show database counts.", inline=False)
    await ctx.send(embed=embed)


@bot.command()
async def register(ctx, *, details=None):
    if not details or "|" not in details:
        await ctx.send("Use this format: `!register John Smith | Officer | EST`")
        return

    parts = [part.strip() for part in details.split("|")]
    if len(parts) != 3 or not all(parts):
        await ctx.send("Please include your RP name, rank, and timezone: `!register John Smith | Officer | EST`")
        return

    rp_name, rank, player_timezone = parts

    with get_db() as db:
        db.execute(
            """
            INSERT INTO player_profiles (user_id, discord_name, rp_name, rank, timezone, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                discord_name = excluded.discord_name,
                rp_name = excluded.rp_name,
                rank = excluded.rank,
                timezone = excluded.timezone,
                updated_at = excluded.updated_at
            """,
            (ctx.author.id, str(ctx.author), rp_name, rank, player_timezone, now_text()),
        )

    embed = discord.Embed(title="Profile Saved", color=discord.Color.blue())
    embed.add_field(name="Discord", value=ctx.author.mention, inline=False)
    embed.add_field(name="RP Name", value=rp_name, inline=True)
    embed.add_field(name="Rank", value=rank, inline=True)
    embed.add_field(name="Timezone", value=player_timezone, inline=True)
    await ctx.send(embed=embed)


@bot.command()
async def profile(ctx, member: discord.Member = None):
    member = member or ctx.author

    with get_db() as db:
        row = db.execute(
            """
            SELECT discord_name, rp_name, rank, timezone, updated_at
            FROM player_profiles
            WHERE user_id = ?
            """,
            (member.id,),
        ).fetchone()

    if not row:
        if member == ctx.author:
            await ctx.send("You do not have a profile yet. Use `!register John Smith | Officer | EST`.")
        else:
            await ctx.send("That player does not have a saved RP profile yet.")
        return

    discord_name, rp_name, rank, player_timezone, updated_at = row
    embed = discord.Embed(title="Police RP Profile", color=discord.Color.blue())
    embed.add_field(name="Discord", value=member.mention, inline=False)
    embed.add_field(name="RP Name", value=rp_name, inline=True)
    embed.add_field(name="Rank", value=rank, inline=True)
    embed.add_field(name="Timezone", value=player_timezone, inline=True)
    embed.set_footer(text=f"Last updated: {updated_at} by {discord_name}")
    await ctx.send(embed=embed)


@bot.command()
async def profiles(ctx):
    with get_db() as db:
        rows = db.execute(
            """
            SELECT rp_name, rank, timezone, discord_name
            FROM player_profiles
            ORDER BY rank, rp_name
            LIMIT 25
            """
        ).fetchall()

    if not rows:
        await ctx.send("No player profiles have been saved yet.")
        return

    embed = discord.Embed(title="Player Database", color=discord.Color.blue())
    for rp_name, rank, player_timezone, discord_name in rows:
        embed.add_field(
            name=f"{rank} {rp_name}",
            value=f"Timezone: {player_timezone}\nDiscord: {discord_name}",
            inline=False,
        )
    await ctx.send(embed=embed)


@bot.command()
async def shift(ctx, action=None):
    if action is None:
        await ctx.send("Use `!shift start`, `!shift end`, or `!shift status`.")
        return

    action = action.lower()
    user_id = ctx.author.id
    username = str(ctx.author)

    with get_db() as db:
        active_shift = db.execute(
            "SELECT id, start_time FROM shifts WHERE user_id = ? AND end_time IS NULL",
            (user_id,),
        ).fetchone()

        if action == "start":
            if active_shift:
                await ctx.send(f"{ctx.author.mention}, you are already on duty.")
                return

            db.execute(
                "INSERT INTO shifts (user_id, username, start_time) VALUES (?, ?, ?)",
                (user_id, username, now_text()),
            )
            await ctx.send(f"{ctx.author.mention} is now **on duty**.")
            return

        if action == "end":
            if not active_shift:
                await ctx.send(f"{ctx.author.mention}, you are not currently on duty.")
                return

            db.execute(
                "UPDATE shifts SET end_time = ? WHERE id = ?",
                (now_text(), active_shift[0]),
            )
            await ctx.send(f"{ctx.author.mention} is now **off duty**.")
            return

        if action == "status":
            if active_shift:
                await ctx.send(f"{ctx.author.mention}, you are **on duty** since `{active_shift[1]}`.")
            else:
                await ctx.send(f"{ctx.author.mention}, you are **off duty**.")
            return

    await ctx.send("Unknown shift action. Use `start`, `end`, or `status`.")


@bot.command()
async def onduty(ctx):
    with get_db() as db:
        rows = db.execute(
            "SELECT username, start_time FROM shifts WHERE end_time IS NULL ORDER BY start_time"
        ).fetchall()

    if not rows:
        await ctx.send("No officers are currently on duty.")
        return

    description = "\n".join(f"**{username}** - since `{start_time}`" for username, start_time in rows)
    embed = discord.Embed(title="Officers On Duty", description=description, color=discord.Color.green())
    await ctx.send(embed=embed)


@bot.group(invoke_without_command=True)
async def warrant(ctx):
    await ctx.send("Use `!warrant add <suspect> | <reason>`, `!warrant list`, or `!warrant clear <id>`.")


@warrant.command(name="add")
async def warrant_add(ctx, *, details):
    if "|" not in details:
        await ctx.send("Use this format: `!warrant add John Doe | Evading police`")
        return

    suspect, reason = [part.strip() for part in details.split("|", 1)]
    if not suspect or not reason:
        await ctx.send("Please include both a suspect and a reason.")
        return

    with get_db() as db:
        cursor = db.execute(
            "INSERT INTO warrants (suspect, reason, created_by, created_at) VALUES (?, ?, ?, ?)",
            (suspect, reason, str(ctx.author), now_text()),
        )
        warrant_id = cursor.lastrowid

    embed = discord.Embed(title="Warrant Created", color=discord.Color.red())
    embed.add_field(name="ID", value=warrant_id, inline=True)
    embed.add_field(name="Suspect", value=suspect, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@warrant.command(name="list")
async def warrant_list(ctx):
    with get_db() as db:
        rows = db.execute(
            "SELECT id, suspect, reason, created_by FROM warrants WHERE status = 'ACTIVE' ORDER BY id DESC LIMIT 10"
        ).fetchall()

    if not rows:
        await ctx.send("There are no active warrants.")
        return

    embed = discord.Embed(title="Active Warrants", color=discord.Color.red())
    for warrant_id, suspect, reason, created_by in rows:
        embed.add_field(
            name=f"#{warrant_id} - {suspect}",
            value=f"{reason}\nCreated by: {created_by}",
            inline=False,
        )
    await ctx.send(embed=embed)


@warrant.command(name="clear")
async def warrant_clear(ctx, warrant_id: int):
    with get_db() as db:
        cursor = db.execute(
            "UPDATE warrants SET status = 'CLEARED' WHERE id = ? AND status = 'ACTIVE'",
            (warrant_id,),
        )

    if cursor.rowcount == 0:
        await ctx.send("I could not find an active warrant with that ID.")
        return

    await ctx.send(f"Warrant `#{warrant_id}` has been cleared.")


@bot.command()
async def loa(ctx, start_date=None, end_date=None, *, reason=None):
    if not start_date or not end_date or not reason:
        await ctx.send("Use this format: `!loa 2026-05-10 2026-05-15 Family trip`")
        return

    with get_db() as db:
        cursor = db.execute(
            """
            INSERT INTO loa_requests (user_id, username, reason, start_date, end_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (ctx.author.id, str(ctx.author), reason, start_date, end_date, now_text()),
        )
        loa_id = cursor.lastrowid

    embed = discord.Embed(title="LOA Request Submitted", color=discord.Color.gold())
    embed.add_field(name="ID", value=loa_id, inline=True)
    embed.add_field(name="Officer", value=ctx.author.mention, inline=True)
    embed.add_field(name="Dates", value=f"{start_date} to {end_date}", inline=False)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command()
async def loas(ctx):
    with get_db() as db:
        rows = db.execute(
            """
            SELECT id, username, start_date, end_date, reason
            FROM loa_requests
            WHERE status = 'PENDING'
            ORDER BY id DESC
            LIMIT 10
            """
        ).fetchall()

    if not rows:
        await ctx.send("There are no pending LOA requests.")
        return

    embed = discord.Embed(title="Pending LOA Requests", color=discord.Color.gold())
    for loa_id, username, start_date, end_date, reason in rows:
        embed.add_field(
            name=f"#{loa_id} - {username}",
            value=f"{start_date} to {end_date}\n{reason}",
            inline=False,
        )
    await ctx.send(embed=embed)


@bot.command()
async def database(ctx):
    with get_db() as db:
        profile_count = db.execute("SELECT COUNT(*) FROM player_profiles").fetchone()[0]
        shift_count = db.execute("SELECT COUNT(*) FROM shifts").fetchone()[0]
        active_warrants = db.execute(
            "SELECT COUNT(*) FROM warrants WHERE status = 'ACTIVE'"
        ).fetchone()[0]
        pending_loas = db.execute(
            "SELECT COUNT(*) FROM loa_requests WHERE status = 'PENDING'"
        ).fetchone()[0]

    embed = discord.Embed(title="Police RP Database", color=discord.Color.purple())
    embed.add_field(name="Player Profiles", value=profile_count, inline=True)
    embed.add_field(name="Shift Records", value=shift_count, inline=True)
    embed.add_field(name="Active Warrants", value=active_warrants, inline=True)
    embed.add_field(name="Pending LOAs", value=pending_loas, inline=True)
    await ctx.send(embed=embed)


@bot.command()
async def ping(ctx):
    await ctx.send("Pong!")


@bot.tree.command(name="register", description="Save or update your police RP profile.")
@app_commands.describe(
    rp_name="Your character's RP name",
    rank="Your department rank",
    timezone="Your timezone, like EST, CST, GMT, or UTC+1",
)
async def slash_register(interaction: discord.Interaction, rp_name: str, rank: str, timezone: str):
    with get_db() as db:
        db.execute(
            """
            INSERT INTO player_profiles (user_id, discord_name, rp_name, rank, timezone, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                discord_name = excluded.discord_name,
                rp_name = excluded.rp_name,
                rank = excluded.rank,
                timezone = excluded.timezone,
                updated_at = excluded.updated_at
            """,
            (interaction.user.id, str(interaction.user), rp_name, rank, timezone, now_text()),
        )

    embed = discord.Embed(title="Profile Saved", color=discord.Color.blue())
    embed.add_field(name="Discord", value=interaction.user.mention, inline=False)
    embed.add_field(name="RP Name", value=rp_name, inline=True)
    embed.add_field(name="Rank", value=rank, inline=True)
    embed.add_field(name="Timezone", value=timezone, inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="profile", description="Show a saved police RP profile.")
@app_commands.describe(member="The player profile to view")
async def slash_profile(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user

    with get_db() as db:
        row = db.execute(
            """
            SELECT discord_name, rp_name, rank, timezone, updated_at
            FROM player_profiles
            WHERE user_id = ?
            """,
            (member.id,),
        ).fetchone()

    if not row:
        await interaction.response.send_message("That player does not have a saved RP profile yet.", ephemeral=True)
        return

    discord_name, rp_name, rank, player_timezone, updated_at = row
    embed = discord.Embed(title="Police RP Profile", color=discord.Color.blue())
    embed.add_field(name="Discord", value=member.mention, inline=False)
    embed.add_field(name="RP Name", value=rp_name, inline=True)
    embed.add_field(name="Rank", value=rank, inline=True)
    embed.add_field(name="Timezone", value=player_timezone, inline=True)
    embed.set_footer(text=f"Last updated: {updated_at} by {discord_name}")
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="profiles", description="List saved police RP profiles.")
async def slash_profiles(interaction: discord.Interaction):
    with get_db() as db:
        rows = db.execute(
            """
            SELECT rp_name, rank, timezone, discord_name
            FROM player_profiles
            ORDER BY rank, rp_name
            LIMIT 25
            """
        ).fetchall()

    if not rows:
        await interaction.response.send_message("No player profiles have been saved yet.", ephemeral=True)
        return

    embed = discord.Embed(title="Player Database", color=discord.Color.blue())
    for rp_name, rank, player_timezone, discord_name in rows:
        embed.add_field(
            name=f"{rank} {rp_name}",
            value=f"Timezone: {player_timezone}\nDiscord: {discord_name}",
            inline=False,
        )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="shift", description="Start, end, or check your police RP shift.")
@app_commands.describe(action="What you want to do with your shift")
@app_commands.choices(
    action=[
        app_commands.Choice(name="start", value="start"),
        app_commands.Choice(name="end", value="end"),
        app_commands.Choice(name="status", value="status"),
    ]
)
async def slash_shift(interaction: discord.Interaction, action: app_commands.Choice[str]):
    user_id = interaction.user.id
    username = str(interaction.user)

    with get_db() as db:
        active_shift = db.execute(
            "SELECT id, start_time FROM shifts WHERE user_id = ? AND end_time IS NULL",
            (user_id,),
        ).fetchone()

        if action.value == "start":
            if active_shift:
                await interaction.response.send_message("You are already on duty.", ephemeral=True)
                return

            db.execute(
                "INSERT INTO shifts (user_id, username, start_time) VALUES (?, ?, ?)",
                (user_id, username, now_text()),
            )
            await interaction.response.send_message(f"{interaction.user.mention} is now **on duty**.")
            return

        if action.value == "end":
            if not active_shift:
                await interaction.response.send_message("You are not currently on duty.", ephemeral=True)
                return

            db.execute(
                "UPDATE shifts SET end_time = ? WHERE id = ?",
                (now_text(), active_shift[0]),
            )
            await interaction.response.send_message(f"{interaction.user.mention} is now **off duty**.")
            return

        if active_shift:
            await interaction.response.send_message(f"You are **on duty** since `{active_shift[1]}`.", ephemeral=True)
        else:
            await interaction.response.send_message("You are **off duty**.", ephemeral=True)


@bot.tree.command(name="onduty", description="Show officers currently on duty.")
async def slash_onduty(interaction: discord.Interaction):
    with get_db() as db:
        rows = db.execute(
            "SELECT username, start_time FROM shifts WHERE end_time IS NULL ORDER BY start_time"
        ).fetchall()

    if not rows:
        await interaction.response.send_message("No officers are currently on duty.")
        return

    description = "\n".join(f"**{username}** - since `{start_time}`" for username, start_time in rows)
    embed = discord.Embed(title="Officers On Duty", description=description, color=discord.Color.green())
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="loa", description="Submit a leave of absence request.")
@app_commands.describe(start_date="Start date", end_date="End date", reason="Reason for the LOA")
async def slash_loa(interaction: discord.Interaction, start_date: str, end_date: str, reason: str):
    with get_db() as db:
        cursor = db.execute(
            """
            INSERT INTO loa_requests (user_id, username, reason, start_date, end_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (interaction.user.id, str(interaction.user), reason, start_date, end_date, now_text()),
        )
        loa_id = cursor.lastrowid

    embed = discord.Embed(title="LOA Request Submitted", color=discord.Color.gold())
    embed.add_field(name="ID", value=loa_id, inline=True)
    embed.add_field(name="Officer", value=interaction.user.mention, inline=True)
    embed.add_field(name="Dates", value=f"{start_date} to {end_date}", inline=False)
    embed.add_field(name="Reason", value=reason, inline=False)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="loas", description="List pending LOA requests.")
async def slash_loas(interaction: discord.Interaction):
    with get_db() as db:
        rows = db.execute(
            """
            SELECT id, username, start_date, end_date, reason
            FROM loa_requests
            WHERE status = 'PENDING'
            ORDER BY id DESC
            LIMIT 10
            """
        ).fetchall()

    if not rows:
        await interaction.response.send_message("There are no pending LOA requests.")
        return

    embed = discord.Embed(title="Pending LOA Requests", color=discord.Color.gold())
    for loa_id, username, start_date, end_date, reason in rows:
        embed.add_field(
            name=f"#{loa_id} - {username}",
            value=f"{start_date} to {end_date}\n{reason}",
            inline=False,
        )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="database", description="Show police RP database counts.")
async def slash_database(interaction: discord.Interaction):
    with get_db() as db:
        profile_count = db.execute("SELECT COUNT(*) FROM player_profiles").fetchone()[0]
        shift_count = db.execute("SELECT COUNT(*) FROM shifts").fetchone()[0]
        active_warrants = db.execute(
            "SELECT COUNT(*) FROM warrants WHERE status = 'ACTIVE'"
        ).fetchone()[0]
        pending_loas = db.execute(
            "SELECT COUNT(*) FROM loa_requests WHERE status = 'PENDING'"
        ).fetchone()[0]

    embed = discord.Embed(title="Police RP Database", color=discord.Color.purple())
    embed.add_field(name="Player Profiles", value=profile_count, inline=True)
    embed.add_field(name="Shift Records", value=shift_count, inline=True)
    embed.add_field(name="Active Warrants", value=active_warrants, inline=True)
    embed.add_field(name="Pending LOAs", value=pending_loas, inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="ping", description="Check if the bot is online.")
async def slash_ping(interaction: discord.Interaction):
    await interaction.response.send_message("Pong!")


warrant_group = app_commands.Group(name="warrant", description="Manage police RP warrants.")
staff_group = app_commands.Group(name="staff", description="Administration and command team tools.")


@warrant_group.command(name="add", description="Create a warrant.")
@app_commands.describe(suspect="Suspect name", reason="Reason for the warrant")
async def slash_warrant_add(interaction: discord.Interaction, suspect: str, reason: str):
    with get_db() as db:
        cursor = db.execute(
            "INSERT INTO warrants (suspect, reason, created_by, created_at) VALUES (?, ?, ?, ?)",
            (suspect, reason, str(interaction.user), now_text()),
        )
        warrant_id = cursor.lastrowid

    embed = discord.Embed(title="Warrant Created", color=discord.Color.red())
    embed.add_field(name="ID", value=warrant_id, inline=True)
    embed.add_field(name="Suspect", value=suspect, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await interaction.response.send_message(embed=embed)


@warrant_group.command(name="list", description="List active warrants.")
async def slash_warrant_list(interaction: discord.Interaction):
    with get_db() as db:
        rows = db.execute(
            "SELECT id, suspect, reason, created_by FROM warrants WHERE status = 'ACTIVE' ORDER BY id DESC LIMIT 10"
        ).fetchall()

    if not rows:
        await interaction.response.send_message("There are no active warrants.")
        return

    embed = discord.Embed(title="Active Warrants", color=discord.Color.red())
    for warrant_id, suspect, reason, created_by in rows:
        embed.add_field(
            name=f"#{warrant_id} - {suspect}",
            value=f"{reason}\nCreated by: {created_by}",
            inline=False,
        )
    await interaction.response.send_message(embed=embed)


@warrant_group.command(name="clear", description="Clear an active warrant.")
@app_commands.describe(warrant_id="The warrant ID to clear")
async def slash_warrant_clear(interaction: discord.Interaction, warrant_id: int):
    with get_db() as db:
        cursor = db.execute(
            "UPDATE warrants SET status = 'CLEARED' WHERE id = ? AND status = 'ACTIVE'",
            (warrant_id,),
        )

    if cursor.rowcount == 0:
        await interaction.response.send_message("I could not find an active warrant with that ID.", ephemeral=True)
        return

    await interaction.response.send_message(f"Warrant `#{warrant_id}` has been cleared.")


bot.tree.add_command(warrant_group)


@staff_group.command(name="addtime", description="Add time to a player's shift total.")
@app_commands.describe(member="Player to edit", minutes="Minutes to add", reason="Reason for the adjustment")
async def slash_staff_addtime(
    interaction: discord.Interaction,
    member: discord.Member,
    minutes: app_commands.Range[int, 1, 100000],
    reason: str = "Staff adjustment",
):
    if not await require_staff(interaction):
        return

    seconds = minutes * 60
    with get_db() as db:
        db.execute(
            """
            INSERT INTO shift_adjustments (user_id, username, seconds, reason, adjusted_by, adjusted_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (member.id, str(member), seconds, reason, str(interaction.user), now_text()),
        )

    await interaction.response.send_message(
        f"Added **{format_duration(seconds)}** to {member.mention}'s shift total."
    )


@staff_group.command(name="removetime", description="Remove time from a player's shift total.")
@app_commands.describe(member="Player to edit", minutes="Minutes to remove", reason="Reason for the adjustment")
async def slash_staff_removetime(
    interaction: discord.Interaction,
    member: discord.Member,
    minutes: app_commands.Range[int, 1, 100000],
    reason: str = "Staff adjustment",
):
    if not await require_staff(interaction):
        return

    seconds = minutes * -60
    with get_db() as db:
        db.execute(
            """
            INSERT INTO shift_adjustments (user_id, username, seconds, reason, adjusted_by, adjusted_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (member.id, str(member), seconds, reason, str(interaction.user), now_text()),
        )

    await interaction.response.send_message(
        f"Removed **{format_duration(abs(seconds))}** from {member.mention}'s shift total."
    )


@bot.tree.command(name="leaderboard", description="Show the shift time leaderboard.")
async def slash_leaderboard(interaction: discord.Interaction):
    totals, usernames = get_shift_totals()

    if not totals:
        await interaction.response.send_message("No shift time has been logged yet.")
        return

    with get_db() as db:
        profiles = {
            row[0]: (row[1], row[2])
            for row in db.execute("SELECT user_id, rp_name, rank FROM player_profiles").fetchall()
        }

    ordered_totals = sorted(totals.items(), key=lambda item: item[1], reverse=True)[:10]

    embed = discord.Embed(title="Shift Leaderboard", color=discord.Color.green())
    for place, (user_id, total_seconds) in enumerate(ordered_totals, start=1):
        rp_name, rank = profiles.get(user_id, (usernames.get(user_id, "Unknown"), "Unregistered"))
        embed.add_field(
            name=f"#{place} - {rank} {rp_name}",
            value=f"Total time: **{format_duration(total_seconds)}**",
            inline=False,
        )

    await interaction.response.send_message(embed=embed)


@staff_group.command(name="database-list", description="List players' RP names and ranks.")
async def slash_staff_database_list(interaction: discord.Interaction):
    if not await require_staff(interaction):
        return

    with get_db() as db:
        rows = db.execute(
            """
            SELECT rp_name, rank, timezone, discord_name
            FROM player_profiles
            ORDER BY rank, rp_name
            LIMIT 25
            """
        ).fetchall()

    if not rows:
        await interaction.response.send_message("No player profiles have been saved yet.", ephemeral=True)
        return

    embed = discord.Embed(title="Player Database List", color=discord.Color.blue())
    for rp_name, rank, player_timezone, discord_name in rows:
        embed.add_field(
            name=f"{rank} {rp_name}",
            value=f"Timezone: {player_timezone}\nDiscord: {discord_name}",
            inline=False,
        )

    await interaction.response.send_message(embed=embed)


bot.tree.add_command(staff_group)


if __name__ == "__main__":
    import os
    token = os.environ["DISCORD_TOKEN"]
    setup_database()
    bot.run(token)


