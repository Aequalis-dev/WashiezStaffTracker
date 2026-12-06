import os
import json
import threading
import requests
import discord
from discord import app_commands
from discord.ext import tasks
from flask import Flask
import time

group = 10261023
token = os.environ["DISCORD_TOKEN"]
cfg_file = "cfg.json"

def load_cfg():
    if os.path.exists(cfg_file):
        with open(cfg_file, "r") as f:
            return json.load(f)
    return {"chan": 0, "ping": None, "min_rank": 2}

def save_cfg(data):
    with open(cfg_file, "w") as f:
        json.dump(data, f)

cfg = load_cfg()

app = Flask(__name__)

@app.route("/")
def index():
    return "ok"

def web():
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))

old = {}
boot = True

def get_staff():
    try:
        r_res = requests.get(f"https://roblox.com{group}/roles", timeout=10)
        if r_res.status_code != 200:
            return None
        roles = r_res.json()
    except Exception:
        return None

    res = {}

    for r in roles.get("roles", []):
        if r["rank"] < cfg["min_rank"]:
            continue

        cur = ""
        while True:
            try:
                u = f"https://roblox.com{group}/roles/{r['id']}/users?limit=100&cursor={cur}"
                req = requests.get(u, timeout=10)
                if req.status_code != 200:
                    return None
                d = req.json()
            except Exception:
                return None

            for p in d.get("data", []):
                res[p["userId"]] = {
                    "name": p["username"],
                    "rank": r["rank"],
                    "role": r["name"]
                }

            cur = d.get("nextPageCursor")
            if not cur:
                break
            time.sleep(0.4)

    return res

class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()

bot = Bot()

@bot.tree.command(name="channel", description="Set the log channel")
@app_commands.checks.has_permissions(administrator=True)
async def set_channel(ix: discord.Interaction, channel: discord.TextChannel):
    cfg["chan"] = channel.id
    save_cfg(cfg)
    await ix.response.send_message(f"Logs set to {channel.mention}", ephemeral=True)

@bot.tree.command(name="pingrole", description="Set a role to ping on updates")
@app_commands.checks.has_permissions(administrator=True)
async def set_ping(ix: discord.Interaction, role: discord.Role):
    cfg["ping"] = role.id
    save_cfg(cfg)
    await ix.response.send_message(f"Ping role set to {role.mention}", ephemeral=True)

@bot.tree.command(name="clearping", description="Remove the ping role")
@app_commands.checks.has_permissions(administrator=True)
async def clear_ping(ix: discord.Interaction):
    cfg["ping"] = None
    save_cfg(cfg)
    await ix.response.send_message("Ping role cleared", ephemeral=True)

@bot.tree.command(name="minrank", description="Set minimum Roblox rank number to track")
@app_commands.checks.has_permissions(administrator=True)
async def set_minrank(ix: discord.Interaction, rank: int):
    global boot
    cfg["min_rank"] = rank
    save_cfg(cfg)
    boot = True
    await ix.response.send_message(f"Tracking ranks {rank} and above", ephemeral=True)

@bot.tree.command(name="status", description="Check current bot settings")
async def status(ix: discord.Interaction):
    c = f"<#{cfg['chan']}>" if cfg["chan"] else "Not set"
    p = f"<@&{cfg['ping']}>" if cfg["ping"] else "None"
    await ix.response.send_message(f"Channel: {c}\nPing: {p}\nMin Rank: {cfg['min_rank']}\nTracked: {len(old)}", ephemeral=True)

@bot.tree.command(name="check", description="Force a rank check now")
@app_commands.checks.has_permissions(administrator=True)
async def force_check(ix: discord.Interaction):
    await ix.response.defer(ephemeral=True)
    await run_check()
    await ix.followup.send("Checked", ephemeral=True)

async def run_check():
    global old, boot
    if not cfg["chan"]:
        return
    c = bot.get_channel(cfg["chan"])
    if not c:
        return

        now = get_staff()
    if now is None:
        return


    if boot:
        old = now
        boot = False
        return

    tag = f"<@&{cfg['ping']}> " if cfg["ping"] else ""

    for uid, p in now.items():
        if uid in old:
            prev = old[uid]
            if p["rank"] > prev["rank"]:
                await c.send(f"{tag}**Promoted:** {p['name']} (`{prev['role']}` -> `{p['role']}`)")
            elif p["rank"] < prev["rank"]:
                await c.send(f"{tag}**Demoted:** {p['name']} (`{prev['role']}` -> `{p['role']}`)")
        else:
            await c.send(f"{tag}**New Staff:** {p['name']} (`{p['role']}`)")

    for uid, prev in old.items():
        if uid not in now:
            await c.send(f"{tag}**Demoted / Left:** {prev['name']} (was `{prev['role']}`)")

    old = now

@tasks.loop(minutes=3)
async def loop():
    await run_check()

@bot.event
async def on_ready():
    if not loop.is_running():
        loop.start()

threading.Thread(target=web, daemon=True).start()
bot.run(token)
