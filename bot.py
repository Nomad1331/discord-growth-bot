import discord
from discord.ext import commands, tasks
import json
import os
from datetime import datetime, timedelta
import asyncio
import random
import requests
from flask import Flask
from threading import Thread

# Bot setup
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

# Configuration
CONFIG = {
    "silence_threshold_minutes": 180,  # 3 hours of silence
    "check_interval_minutes": 30,  # Check every 30 minutes
    "quiet_hours_enabled": False,  # Disabled for international servers
    "max_questions_per_day": 2,
    "engagement_cooldown_hours": 6,
    "ping_role_name": "🧸 Chat Revive"  # Role to ping when posting
}

# Memory storage
class BotMemory:
    def __init__(self):
        self.file_path = "bot_memory.json"
        self.data = self.load_memory()
    
    def load_memory(self):
        if os.path.exists(self.file_path):
            with open(self.file_path, 'r') as f:
                return json.load(f)
        return {
            "asked_questions": [],
            "last_message_time": {},
            "last_intervention_time": {},
            "engagement_stats": {},
            "server_tone": {}
        }
    
    def save_memory(self):
        with open(self.file_path, 'w') as f:
            json.dump(self.data, f, indent=2)
    
    def add_asked_question(self, question):
        self.data["asked_questions"].append({
            "question": question,
            "timestamp": datetime.now().isoformat()
        })
        if len(self.data["asked_questions"]) > 100:
            self.data["asked_questions"] = self.data["asked_questions"][-100:]
        self.save_memory()
    
    def question_was_asked_recently(self, question, days=30):
        cutoff = datetime.now() - timedelta(days=days)
        for q in self.data["asked_questions"]:
            q_time = datetime.fromisoformat(q["timestamp"])
            if q_time > cutoff and q["question"].lower().strip() == question.lower().strip():
                return True
        return False
    
    def add_used_line(self, line_type, line_text):
        """Track which opening/closing lines have been used"""
        if "used_lines" not in self.data:
            self.data["used_lines"] = {"opening": [], "closing": []}
        
        self.data["used_lines"][line_type].append({
            "text": line_text,
            "timestamp": datetime.now().isoformat()
        })
        
        # Keep only last 20 of each type
        if len(self.data["used_lines"][line_type]) > 20:
            self.data["used_lines"][line_type] = self.data["used_lines"][line_type][-20:]
        
        self.save_memory()
    
    def line_was_used_recently(self, line_type, line_text, days=7):
        """Check if a line was used in the past X days"""
        if "used_lines" not in self.data:
            return False
        
        cutoff = datetime.now() - timedelta(days=days)
        for line in self.data["used_lines"].get(line_type, []):
            line_time = datetime.fromisoformat(line["timestamp"])
            if line_time > cutoff and line["text"].lower().strip() == line_text.lower().strip():
                return True
        return False
    
    def update_last_message(self, channel_id):
        self.data["last_message_time"][str(channel_id)] = datetime.now().isoformat()
        self.save_memory()
    
    def get_last_message_time(self, channel_id):
        time_str = self.data["last_message_time"].get(str(channel_id))
        if time_str:
            return datetime.fromisoformat(time_str)
        return None
    
    def update_last_intervention(self, channel_id):
        self.data["last_intervention_time"][str(channel_id)] = datetime.now().isoformat()
        self.save_memory()
    
    def get_last_intervention_time(self, channel_id):
        time_str = self.data["last_intervention_time"].get(str(channel_id))
        if time_str:
            return datetime.fromisoformat(time_str)
        return None
    
    def track_engagement(self, channel_id, question, response_count):
        if str(channel_id) not in self.data["engagement_stats"]:
            self.data["engagement_stats"][str(channel_id)] = []
        
        self.data["engagement_stats"][str(channel_id)].append({
            "question": question,
            "responses": response_count,
            "timestamp": datetime.now().isoformat()
        })
        self.save_memory()

memory = BotMemory()

# Question templates with multiple variations
QUESTION_TEMPLATES = {
    "reflection": [
        "What's one small change you've made recently that quietly improved your life?",
        "If you could go back and give yourself advice one year ago, what would it be?",
        "What's a belief you held strongly that you've changed your mind about?",
        "What's something you've learned about yourself in the past month?",
        "What pattern in your life are you trying to break right now?",
    ],
    "growth": [
        "What's one skill you're developing right now, and why does it matter to you?",
        "What does 'being better' mean to you at this stage of your life?",
        "What's a fear you've been facing lately, even in small ways?",
        "What would your life look like if you acted on your values more consistently?",
        "What's one thing you're learning to let go of?",
    ],
    "connection": [
        "Who's someone you've been meaning to reach out to, and what's stopping you?",
        "What's a conversation you've been avoiding that you know you need to have?",
        "How do you know when you're truly being yourself around others?",
        "What kind of person do you want to be in your relationships?",
        "What's something you wish people understood about you?",
    ],
    "purpose": [
        "What would you do differently if you stopped waiting for the 'right time'?",
        "What legacy do you want to leave in the small, daily interactions you have?",
        "If your days were numbered, what would become urgent?",
        "What problem in the world feels personal to you?",
        "What makes you feel most alive?",
    ],
    "mindfulness": [
        "What are you taking for granted right now that you'd miss if it was gone?",
        "When was the last time you felt truly present?",
        "What does rest mean to you, and are you getting enough of it?",
        "What story are you telling yourself that might not be completely true?",
        "What would change if you were more honest with yourself?",
    ]
}

OPENING_LINES = [
    "I've noticed things have quieted down — sometimes that means we're thinking deeply.",
    "The silence here feels contemplative. Maybe we're all processing something.",
    "It's been peaceful here lately. Sometimes the quietest moments hold the most growth.",
    "I sense the stillness. Often that's when the most important realizations happen.",
    "The chat's been resting. Perhaps we're all gathering our thoughts.",
]

CLOSING_INVITATIONS = [
    "If you're up for it, share one thing that's been on your mind lately. No pressure — just space.",
    "Feel free to drop a thought if something resonates. This is a judgment-free zone.",
    "If anything lands for you, share it. Even a small reflection can spark something beautiful.",
    "Your thoughts are welcome here whenever you're ready to share them.",
    "If you feel moved to respond, I'm listening. If not, that's perfectly okay too.",
]

def is_quiet_hours():
    """Check if it's currently during quiet hours"""
    return False  # Always active for international servers

def generate_ai_question():
    """Generate a unique self-improvement question using free AI (Hugging Face)"""
    
    # Try to use free Hugging Face API first
    try:
        API_URL = "https://api-inference.huggingface.co/models/mistralai/Mistral-7B-Instruct-v0.2"
        
        prompt = """Generate one profound, thought-provoking self-improvement question. 
Make it deeply personal and reflective. Examples of good questions:
- "What's one small change you've made recently that quietly improved your life?"
- "What pattern in your life are you trying to break right now?"
- "What would change if you were more honest with yourself?"

Generate ONE similar question (just the question, nothing else):"""

        response = requests.post(
            API_URL,
            headers={"Content-Type": "application/json"},
            json={"inputs": prompt, "parameters": {"max_new_tokens": 100, "temperature": 0.9}},
            timeout=10
        )
        
        if response.status_code == 200:
            result = response.json()
            if isinstance(result, list) and len(result) > 0:
                generated = result[0].get("generated_text", "")
                # Extract just the question
                question = generated.split("Generate ONE similar question")[-1].strip()
                question = question.split("\n")[0].strip('"\'')
                
                if len(question) > 20 and "?" in question:
                    return question
    except Exception as e:
        print(f"AI generation failed: {e}, using fallback")
    
    # Fallback to curated questions
    all_questions = []
    for category in QUESTION_TEMPLATES.values():
        all_questions.extend(category)
    
    available_questions = [q for q in all_questions if not memory.question_was_asked_recently(q)]
    
    if not available_questions:
        available_questions = all_questions
    
    return random.choice(available_questions)

def craft_intervention_message(guild=None):
    """Craft a thoughtful intervention message using AI"""
    
    # Generate question first
    question = generate_ai_question()
    
    # Get ping role if guild provided
    ping_text = ""
    if guild and CONFIG.get("ping_role_name"):
        role = discord.utils.get(guild.roles, name=CONFIG["ping_role_name"])
        if role:
            ping_text = f"{role.mention} "
    
    # Try to generate personalized opening/closing with AI
    ai_success = False
    opening = None
    closing = None
    
    try:
        API_URL = "https://api-inference.huggingface.co/models/mistralai/Mistral-7B-Instruct-v0.2"
        
        prompt = f"""You're a wise, empathetic community presence. The chat has been quiet. Write a warm, brief observation about silence (1 sentence) and a gentle invitation to engage (1 sentence).

Be authentic, not corporate. Examples:
"I've noticed things have quieted down — sometimes that means we're thinking deeply."
"If you're up for it, share one thing that's been on your mind lately. No pressure — just space."

Write 2 sentences (one observation, one invitation):"""

        response = requests.post(
            API_URL,
            headers={"Content-Type": "application/json"},
            json={"inputs": prompt, "parameters": {"max_new_tokens": 100, "temperature": 0.9, "do_sample": True}},
            timeout=10
        )
        
        if response.status_code == 200:
            result = response.json()
            if isinstance(result, list) and len(result) > 0:
                generated = result[0].get("generated_text", "")
                lines = generated.split("Write 2 sentences")[-1].strip().split("\n")
                lines = [l.strip('"\'').strip() for l in lines if l.strip() and len(l.strip()) > 10]
                
                if len(lines) >= 2:
                    opening = lines[0]
                    closing = lines[1]
                    ai_success = True
                    print(f"✅ AI generated unique opening/closing!")
        else:
            print(f"⚠️ Hugging Face API returned status {response.status_code}")
    except Exception as e:
        print(f"⚠️ AI generation failed: {e}, using fallback templates")
    
    # Fallback to curated templates (with memory check)
    if not ai_success or not opening or not closing:
        print("📝 Using curated templates with memory check...")
        
        # Filter out recently used opening lines
        available_openings = [
            line for line in OPENING_LINES 
            if not memory.line_was_used_recently("opening", line, days=7)
        ]
        
        # If all have been used recently, reset and use all
        if not available_openings:
            print("🔄 All opening lines used recently, resetting pool")
            available_openings = OPENING_LINES
        
        opening = random.choice(available_openings)
        memory.add_used_line("opening", opening)
        
        # Filter out recently used closing lines
        available_closings = [
            line for line in CLOSING_INVITATIONS 
            if not memory.line_was_used_recently("closing", line, days=7)
        ]
        
        # If all have been used recently, reset and use all
        if not available_closings:
            print("🔄 All closing lines used recently, resetting pool")
            available_closings = CLOSING_INVITATIONS
        
        closing = random.choice(available_closings)
        memory.add_used_line("closing", closing)
    
    message = f"{ping_text}✨ {opening}\n\n💭 **{question}**\n\n{closing}"
    
    memory.add_asked_question(question)
    return message, question

@bot.event
async def on_ready():
    print(f"🌟 {bot.user} has awakened and is observing with care...")
    if not check_silence.is_running():
        check_silence.start()
    if not keep_alive_ping.is_running():
        keep_alive_ping.start()
    print("✅ All tasks started successfully!")

@bot.event
async def on_disconnect():
    print("⚠️ Bot disconnected from Discord. Will attempt to reconnect...")

@bot.event
async def on_resumed():
    print("✅ Bot reconnected to Discord successfully!")

@tasks.loop(minutes=5)
async def keep_alive_ping():
    """Ping our own web server to prevent Render from spinning down"""
    try:
        response = requests.get("http://localhost:8080/", timeout=5)
        print(f"✅ Keep-alive ping sent - Status: {response.status_code}")
    except Exception as e:
        print(f"⚠️ Keep-alive ping failed: {e}")

@bot.event
async def on_message(message):
    if message.author.bot:
        return
    
    # Track message activity
    memory.update_last_message(message.channel.id)
    
    await bot.process_commands(message)

@tasks.loop(minutes=1)  # Start with 1 minute, will use CONFIG value
async def check_silence():
    """Periodically check for silent channels and intervene thoughtfully"""
    
    if is_quiet_hours():
        return  # Respect quiet hours
    
    for guild in bot.guilds:
        for channel in guild.text_channels:
            # Skip if we don't have permission
            if not channel.permissions_for(guild.me).send_messages:
                continue
            
            last_message_time = memory.get_last_message_time(channel.id)
            last_intervention_time = memory.get_last_intervention_time(channel.id)
            
            # Skip if no activity has ever been tracked
            if not last_message_time:
                continue
            
            # Check if enough time has passed since last message
            silence_duration = datetime.now() - last_message_time
            if silence_duration < timedelta(minutes=CONFIG["silence_threshold_minutes"]):
                continue
            
            # Check cooldown since last intervention
            if last_intervention_time:
                cooldown = datetime.now() - last_intervention_time
                if cooldown < timedelta(hours=CONFIG["engagement_cooldown_hours"]):
                    continue
            
            # Send intervention message
            try:
                intervention_msg, question = craft_intervention_message(guild)
                await channel.send(intervention_msg)
                memory.update_last_intervention(channel.id)
                
                # Track engagement after 1 hour
                await asyncio.sleep(3600)
                # Count responses (simplified - in production you'd track specific replies)
                memory.track_engagement(channel.id, question, 0)
                
            except discord.Forbidden:
                continue
            except Exception as e:
                print(f"Error sending message to {channel.name}: {e}")

def is_mod(ctx):
    """Check if user has moderator permissions"""
    return ctx.author.guild_permissions.manage_messages or ctx.author.guild_permissions.administrator

@bot.command(name="tone")
async def set_tone(ctx, tone: str = None):
    """Adjust the bot's communication style (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    if tone is None:
        await ctx.send("**Available tones:** playful, serious, introspective, motivational\nUsage: `!tone [tone]`")
        return
    
    valid_tones = ["playful", "serious", "introspective", "motivational"]
    if tone.lower() not in valid_tones:
        await ctx.send(f"Please choose from: {', '.join(valid_tones)}")
        return
    
    memory.data["server_tone"][str(ctx.guild.id)] = tone.lower()
    memory.save_memory()
    await ctx.send(f"✨ I'll adjust my presence to be more **{tone}**. Thank you for guiding me.")

@bot.command(name="pause")
async def pause_bot(ctx):
    """Pause the bot's interventions (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    check_silence.cancel()
    await ctx.send("🌙 I'll step back and observe silently for now. Use `!resume` when you'd like me to re-engage.")

@bot.command(name="resume")
async def resume_bot(ctx):
    """Resume the bot's interventions (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    if not check_silence.is_running():
        check_silence.start()
    await ctx.send("✨ I'm back and listening. I'll continue to hold space for meaningful conversations.")

@bot.command(name="stats")
async def show_stats(ctx):
    """Show engagement statistics (Everyone can use)"""
    channel_stats = memory.data["engagement_stats"].get(str(ctx.channel.id), [])
    if not channel_stats:
        await ctx.send("I haven't gathered enough data yet to share insights.")
        return
    
    total_interventions = len(channel_stats)
    avg_responses = sum(s["responses"] for s in channel_stats) / total_interventions if total_interventions > 0 else 0
    
    await ctx.send(f"📊 **Reflection Stats**\n"
                   f"• Total prompts shared: {total_interventions}\n"
                   f"• Average engagement: {avg_responses:.1f} responses\n"
                   f"• Questions asked: {len(memory.data['asked_questions'])}")

@bot.command(name="testnow")
async def test_intervention(ctx):
    """Manually trigger an intervention message for testing (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    intervention_msg, question = craft_intervention_message(ctx.guild)
    await ctx.send(intervention_msg)
    await ctx.send("_✅ This was a manual test. Normal autonomous operation continues._")

@bot.command(name="setcooldown")
async def set_cooldown(ctx, hours: int = None):
    """Change the cooldown between interventions in hours (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    if hours is None:
        current = CONFIG["engagement_cooldown_hours"]
        await ctx.send(f"Current cooldown: **{current} hours**\nUsage: `!setcooldown [hours]`")
        return
    
    if hours < 1 or hours > 24:
        await ctx.send("Please set a cooldown between 1 and 24 hours.")
        return
    
    CONFIG["engagement_cooldown_hours"] = hours
    await ctx.send(f"✨ Cooldown updated to **{hours} hours** between interventions.")

@bot.command(name="setsilence")
async def set_silence(ctx, minutes: int = None):
    """Change how long to wait before intervening (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    if minutes is None:
        current = CONFIG["silence_threshold_minutes"]
        await ctx.send(f"Current silence threshold: **{current} minutes**\nUsage: `!setsilence [minutes]`")
        return
    
    if minutes < 5 or minutes > 1440:
        await ctx.send("Please set a threshold between 5 minutes and 24 hours (1440 minutes).")
        return
    
    CONFIG["silence_threshold_minutes"] = minutes
    await ctx.send(f"✨ Silence threshold updated to **{minutes} minutes**.")

@bot.command(name="setcheckinterval")
async def set_check_interval(ctx, minutes: int = None):
    """Change how often the bot checks for silence (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    if minutes is None:
        await ctx.send(f"ℹ️ The bot currently checks for silence every **1 minute** (this is optimal for responsiveness).\nUsage: `!setcheckinterval [minutes]`")
        return
    
    await ctx.send(f"ℹ️ The check interval is fixed at **1 minute** for optimal performance. You can adjust the silence threshold with `!setsilence [minutes]` instead.")

@bot.command(name="bothelp")
async def bot_help(ctx):
    """Show all available commands (Everyone can use)"""
    is_moderator = is_mod(ctx)
    
    help_text = """🌟 **Growth Companion Commands**

**📊 Available to Everyone:**
• `!stats` - View engagement statistics
• `!joinreflections` - Get pinged when bot posts questions
• `!leavereflections` - Stop getting pinged
• `!bothelp` - Show this help message
"""
    
    if is_moderator:
        help_text += """
**🔧 Moderator Commands:**
• `!testnow` - Instantly trigger a test message
• `!pause` - Pause automatic interventions
• `!resume` - Resume automatic interventions
• `!tone [style]` - Change bot personality (playful/serious/introspective/motivational)
• `!setsilence [minutes]` - Change silence detection threshold
• `!setcooldown [hours]` - Change cooldown between interventions
• `!setpingrole [role name]` - Change which role gets pinged
"""
    else:
        help_text += "\n_🔒 Additional moderator commands are available to server staff._"
    
    await ctx.send(help_text)

@bot.command(name="joinreflections")
async def join_reflections(ctx):
    """Join the reflection pings (Everyone can use)"""
    role_name = CONFIG.get("ping_role_name")
    if not role_name:
        await ctx.send("❌ No ping role has been configured yet. Ask a moderator to set one with `!setpingrole`.")
        return
    
    role = discord.utils.get(ctx.guild.roles, name=role_name)
    
    if not role:
        await ctx.send(f"❌ The role `{role_name}` doesn't exist. Ask a moderator to create it or set a different role with `!setpingrole`.")
        return
    
    if role in ctx.author.roles:
        await ctx.send(f"✨ You're already in **{role.name}**! You'll get pinged when I post reflection questions.")
        return
    
    try:
        await ctx.author.add_roles(role)
        await ctx.send(f"🎉 You've joined **{role.name}**! You'll now be notified when I post reflection questions. Use `!leavereflections` anytime to opt out.")
    except discord.Forbidden:
        await ctx.send("❌ I don't have permission to assign roles. Ask a moderator to check my role permissions.")
    except Exception as e:
        await ctx.send(f"❌ Something went wrong: {e}")

@bot.command(name="leavereflections")
async def leave_reflections(ctx):
    """Leave the reflection pings (Everyone can use)"""
    role_name = CONFIG.get("ping_role_name")
    if not role_name:
        await ctx.send("❌ No ping role has been configured.")
        return
    
    role = discord.utils.get(ctx.guild.roles, name=role_name)
    
    if not role:
        await ctx.send(f"❌ The role `{role_name}` doesn't exist.")
        return
    
    if role not in ctx.author.roles:
        await ctx.send(f"You're not in {role.mention}, so there's nothing to leave!")
        return
    
    try:
        await ctx.author.remove_roles(role)
        await ctx.send(f"👋 You've left {role.mention}. You won't be pinged anymore. Use `!joinreflections` if you change your mind!")
    except discord.Forbidden:
        await ctx.send("❌ I don't have permission to remove roles. Ask a moderator to check my role permissions.")
    except Exception as e:
        await ctx.send(f"❌ Something went wrong: {e}")

@bot.command(name="setpingrole")
async def set_ping_role(ctx, *, role_name: str = None):
    """Set which role to ping when posting questions (Mods only)"""
    if not is_mod(ctx):
        await ctx.send("🔒 This command is only available to moderators.")
        return
    
    if role_name is None:
        current = CONFIG.get("ping_role_name", "Not set")
        await ctx.send(f"Current ping role: **{current}**\nUsage: `!setpingrole [role name]`\nExample: `!setpingrole Chat Revive`")
        return
    
    # Check if role exists
    role = discord.utils.get(ctx.guild.roles, name=role_name)
    if not role:
        await ctx.send(f"❌ I couldn't find a role named `{role_name}`. Make sure it exists first!")
        return
    
    CONFIG["ping_role_name"] = role_name
    await ctx.send(f"✨ Ping role set to {role.mention}! I'll ping this role when posting reflection questions.\n\nMembers can use `!joinreflections` to opt-in and `!leavereflections` to opt-out.")

# Dummy web server for Render's free tier (Discord bots don't need web ports)
app = Flask('')

@app.route('/')
def home():
    return "🌟 Growth Companion is running!"

@app.route('/health')
def health():
    bot_status = "ready" if bot.is_ready() else "starting"
    return {"status": "alive", "bot": bot.user.name if bot.user else "starting", "bot_status": bot_status}

@app.route('/heartbeat')
def heartbeat():
    """External services ping this to keep bot active - simplified version"""
    # Log the heartbeat
    current_time = datetime.now()
    print(f"💓 Heartbeat received at {current_time}")
    
    # Simple response without async complications
    bot_status = "online" if bot.is_ready() else "offline"
    
    return {
        "status": "alive", 
        "heartbeat": current_time.isoformat(),
        "bot_status": bot_status,
        "message": "Bot is being kept awake by external pinger"
    }

def run_web():
    app.run(host='0.0.0.0', port=8080)

def keep_alive():
    t = Thread(target=run_web)
    t.daemon = True
    t.start()

# Run the bot
if __name__ == "__main__":
    TOKEN = os.getenv("DISCORD_BOT_TOKEN")
    if not TOKEN:
        print("❌ Please set DISCORD_BOT_TOKEN environment variable")
        print("Get your token from: https://discord.com/developers/applications")
    else:
        keep_alive()  # Start web server first
        bot.run(TOKEN)
