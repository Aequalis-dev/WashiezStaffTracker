import os
import json
import time
import threading
import requests
import discord
from discord import app_commands
from discord.ext import tasks
from flask import Flask

group = 10261023
token = os.environ["DISCORD_TOKEN"]
cfg_file = "cfg.json"

def load_cfg():
    if os.path.exists(cfg_file):
        with open(cfg_file, "r") as f:
            return json.load(f)
    return {"chan": 0, "ping": None, "min_rank": 100}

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
last_err = "None"
scanning = False

def safe_get(url):
    for _ in range(4):
        try:
            r = requests.get(url, timeout=15)
            if r.status_code == 429:
                time.sleep(15)
                continue
            return r
        except Exception:
            time.sleep(3)
    return None

def get_staff():
    global last_err
    host = ".".join(["groups", "roblox", "com"])
    base = f"https://{host}/v1/groups/{group}"
    r_res = safe_get(f"{base}/roles")
    if not r_res or r_res.status_code != 200:
        last_err = f"Roles HTTP {r_res.status_code if r_res else 'err'}"
        return None

    roles = r_res.json()
    res = {}

    for r in roles.get("roles", []):
        if r["rank"] < cfg["min_rank"]:
            continue

        cur = ""
        while True:
            u = base + "/roles/" + str(r["id"]) + "/users?limit=100&cursor=" + cur
            req = safe_get(u)
            if not req or req.status_code != 200:
                last_err = f"Users HTTP {req.status_code if req else 'err'} on {r['name']}"
                return None

            d = req.json()
            for p in d.get("data", []):
                res[p["userId"]] = {
                    "name": p["username"],
                    "rank": r["rank"],
                    "role": r["name"]
                }

            cur = d.get("nextPageCursor")
            if not cur:
                break
            time.sleep(1.2)

    last_err = "OK"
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
    await ix.response.send_message(f"Logs set to {channel.mention}")

@bot.tree.command(name="pingrole", description="Set a role to ping on updates")
@app_commands.checks.has_permissions(administrator=True)
async def set_ping(ix: discord.Interaction, role: discord.Role):
    cfg["ping"] = role.id
    save_cfg(cfg)
    await ix.response.send_message(f"Ping role set to {role.mention}")

@bot.tree.command(name="clearping", description="Remove the ping role")
@app_commands.checks.has_permissions(administrator=True)
async def clear_ping(ix: discord.Interaction):
    cfg["ping"] = None
    save_cfg(cfg)
    await ix.response.send_message("Ping role cleared")

@bot.tree.command(name="minrank", description="Set minimum Roblox rank number to track")
@app_commands.checks.has_permissions(administrator=True)
async def set_minrank(ix: discord.Interaction, rank: int):
    global boot
    cfg["min_rank"] = rank
    save_cfg(cfg)
    boot = True
    await ix.response.send_message(f"Tracking ranks {rank} and above")

@bot.tree.command(name="roles", description="List Washiez roles, rank numbers, and member counts")
async def list_roles(ix: discord.Interaction):
    await ix.response.defer()
    host = ".".join(["groups", "roblox", "com"])
    r = safe_get(f"https://{host}/v1/groups/{group}/roles")
    if not r or r.status_code != 200:
        await ix.followup.send("Could not fetch roles")
        return
    lines = []
    for x in sorted(r.json().get("roles", []), key=lambda i: i["rank"]):
        if x["rank"] > 0:
            lines.append(f"`{x['rank']}` - {x['name']} ({x['memberCount']})")
    await ix.followup.send("\n".join(lines)[:1900])

@bot.tree.command(name="status", description="Check current bot settings")
async def status(ix: discord.Interaction):
    c = f"<#{cfg['chan']}>" if cfg["chan"] else "Not set"
    p = f"<@&{cfg['ping']}>" if cfg["ping"] else "None"
    await ix.response.send_message(f"Channel: {c}\nPing: {p}\nMin Rank: {cfg['min_rank']}\nTracked: {len(old)}\nInfo: {last_err}")

@bot.tree.command(name="check", description="Force a rank check now")
@app_commands.checks.has_permissions(administrator=True)
async def force_check(ix: discord.Interaction):
    await ix.response.defer()
    await run_check()
    await ix.followup.send(f"Checked | Tracked: {len(old)} | Info: {last_err}")

async def run_check():
    global old, boot, scanning
    if scanning or not cfg["chan"]:
        return
    c = bot.get_channel(cfg["chan"])
    if not c:
        return

    scanning = True
    try:
        now = await bot.loop.run_in_executor(None, get_staff)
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
    finally:
        scanning = False

@tasks.loop(minutes=5)
async def loop():
    await run_check()

@bot.event
async def on_ready():
    if not loop.is_running():
        loop.start()

threading.Thread(target=web, daemon=True).start()
bot.run(token)
