import os
import json
import sqlite3
import asyncio
import datetime
import discord
from discord import app_commands
from discord.ext import commands

# --- KONFIGURACJA ŚCIEŻEK (WSPARCIE DLA RAILWAY VOLUME) ---
DATA_DIR = os.getenv("DATA_DIR", ".")
os.makedirs(DATA_DIR, exist_ok=True)
DB_FILE = os.path.join(DATA_DIR, "bot_data.db")
APPS_FILE = os.path.join(DATA_DIR, "applications.json")

activity_lock = asyncio.Lock()

# --- SPÓJNY NIEBIESKI MOTYW ---
BLUE_PRIMARY = discord.Color.from_rgb(37, 99, 235)   # mocny, czysty niebieski
BLUE_DARK = discord.Color.from_rgb(30, 58, 138)      # ciemny granat
BLUE_LIGHT = discord.Color.from_rgb(56, 189, 248)    # jasny błękit

COLOR_CHOICES = [
    app_commands.Choice(name="Niebieski (domyślny)", value="blue"),
    app_commands.Choice(name="Błękitny", value="light_blue"),
    app_commands.Choice(name="Granatowy", value="dark_blue"),
    app_commands.Choice(name="Zielony", value="green"),
    app_commands.Choice(name="Czerwony", value="red"),
    app_commands.Choice(name="Ciemny", value="dark"),
]

def get_discord_color(color_name: str | None) -> discord.Color:
    mapping = {
        "blue": BLUE_PRIMARY,
        "light_blue": BLUE_LIGHT,
        "dark_blue": BLUE_DARK,
        "green": discord.Color.green(),
        "red": discord.Color.red(),
        "dark": discord.Color.from_rgb(30, 31, 34),
    }
    return mapping.get(color_name or "blue", BLUE_PRIMARY)

def apply_guild_branding(embed: discord.Embed, guild: discord.Guild | None, footer_extra: str | None = None):
    if guild:
        if guild.icon:
            embed.set_author(name=guild.name, icon_url=guild.icon.url)
        else:
            embed.set_author(name=guild.name)
        footer_text = f"{guild.name}"
        if footer_extra:
            footer_text = f"{footer_extra} • {guild.name}"
        embed.set_footer(text=footer_text, icon_url=guild.icon.url if guild.icon else None)
    elif footer_extra:
        embed.set_footer(text=footer_extra)
    embed.timestamp = datetime.datetime.now(datetime.timezone.utc)
    return embed

# --- BAZA DANYCH SQLITE DLA AKTYWNOŚCI ---
def init_db():
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity_state (
                guild_id INTEGER PRIMARY KEY,
                channel_id INTEGER,
                message_id INTEGER,
                title TEXT,
                text TEXT,
                color TEXT,
                image_url TEXT,
                started_at INTEGER DEFAULT 0
            )
        """)
        existing_cols = [r[1] for r in conn.execute("PRAGMA table_info(activity_state)").fetchall()]
        if "started_at" not in existing_cols:
            conn.execute("ALTER TABLE activity_state ADD COLUMN started_at INTEGER DEFAULT 0")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity_users (
                guild_id INTEGER,
                user_id INTEGER,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        conn.commit()

def set_activity_state(
    guild_id: int,
    channel_id: int,
    message_id: int,
    title: str,
    text: str,
    color: str,
    image_url: str | None,
    started_at: int = 0,
    reset_users: bool = True
):
    with sqlite3.connect(DB_FILE) as conn:
        if reset_users:
            conn.execute("DELETE FROM activity_users WHERE guild_id = ?", (guild_id,))
        conn.execute("""
            INSERT INTO activity_state (guild_id, channel_id, message_id, title, text, color, image_url, started_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                channel_id=excluded.channel_id,
                message_id=excluded.message_id,
                title=excluded.title,
                text=excluded.text,
                color=excluded.color,
                image_url=excluded.image_url,
                started_at=excluded.started_at
        """, (guild_id, channel_id, message_id, title, text, color, image_url, started_at))
        conn.commit()

def get_activity_state(guild_id: int) -> dict | None:
    with sqlite3.connect(DB_FILE) as conn:
        row = conn.execute(
            "SELECT guild_id, channel_id, message_id, title, text, color, image_url, started_at FROM activity_state WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()
    if not row:
        return None
    return {
        "guild_id": row[0],
        "channel_id": row[1],
        "message_id": row[2],
        "title": row[3] or "TEST AKTYWNOŚCI",
        "text": row[4] or "",
        "color": row[5] or "blue",
        "image_url": row[6],
        "started_at": row[7] or 0,
    }

def add_activity_user(guild_id: int, user_id: int) -> tuple[bool, int]:
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO activity_users (guild_id, user_id) VALUES (?, ?)",
            (guild_id, user_id)
        )
        added = cursor.rowcount > 0
        total = conn.execute(
            "SELECT COUNT(*) FROM activity_users WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()[0]
        conn.commit()
    return added, total

def bump_activity_count(guild_id: int, amount: int = 1) -> int:
    with sqlite3.connect(DB_FILE) as conn:
        row = conn.execute(
            "SELECT MIN(user_id) FROM activity_users WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()
        current_min = row[0] if (row and row[0] is not None and row[0] < 0) else 0
        for i in range(1, amount + 1):
            conn.execute(
                "INSERT INTO activity_users (guild_id, user_id) VALUES (?, ?)",
                (guild_id, current_min - i)
            )
        total = conn.execute(
            "SELECT COUNT(*) FROM activity_users WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()[0]
        conn.commit()
    return total

def get_activity_count(guild_id: int) -> int:
    with sqlite3.connect(DB_FILE) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM activity_users WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()[0]

# --- DOMYŚLNE STANOWISKO NA START ---
DEFAULT_POSITIONS = {
    "mlynowy": {
        "label": "Młynowy / Capo",
        "description": "Prowadzenie dopingu na sektorze",
        "emoji": "📢",
        "role_id": None,
        "questions": [
            {"label": "Imię i wiek", "style": "short"},
            {"label": "Czy masz doświadczenie jako młynowy/capo?", "style": "paragraph"},
            {"label": "Czy masz sprawny mikrofon?", "style": "short"},
            {"label": "Jakie przyśpiewki znasz / jak rozkręcisz młyn?", "style": "paragraph"},
            {"label": "Ile czasu możesz poświęcić na mecze/akcje?", "style": "short"},
        ]
    }
}

def load_apps():
    if os.path.exists(APPS_FILE):
        with open(APPS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if "positions" not in data:
                data["positions"] = DEFAULT_POSITIONS.copy()
            return data
    return {"positions": DEFAULT_POSITIONS.copy(), "configs": {}, "submissions": {}}

def save_apps(data):
    with open(APPS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

# --- CZYSTY, NIEBIESKI EMBED AKTYWNOŚCI (BEZ PASKA POSTĘPU) ---
def build_activity_embed(
    guild: discord.Guild | None,
    title: str,
    text: str,
    total: int,
    color_name: str = "blue",
    image_url: str | None = None,
    started_at: int = 0
) -> discord.Embed:
    time_line = f"\n⏱️ Rozpoczęto: <t:{started_at}:R>" if started_at else ""

    embed = discord.Embed(
        title=f"⚡ {title or 'TEST AKTYWNOŚCI'}",
        description=(
            f"> {text or 'Kliknij przycisk poniżej, aby potwierdzić swoją aktywność!'}"
            f"{time_line}"
        ),
        color=get_discord_color(color_name)
    )

    embed.add_field(name="👥 Potwierdziło", value=f"**`{total}`** osób", inline=True)
    embed.add_field(name="📡 Status", value="**🟢 Aktywny**", inline=True)

    if guild and guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    if image_url:
        embed.set_image(url=image_url)

    apply_guild_branding(embed, guild, footer_extra=f"Łącznie potwierdzono: {total} osób")
    return embed

async def update_activity_channel_message(guild_id: int):
    state = get_activity_state(guild_id)
    if not state or not state["channel_id"] or not state["message_id"]:
        return
    try:
        guild = bot.get_guild(guild_id)
        channel = bot.get_channel(state["channel_id"]) or await bot.fetch_channel(state["channel_id"])
        msg = await channel.fetch_message(state["message_id"])
        total = get_activity_count(guild_id)
        embed = build_activity_embed(
            guild,
            state["title"],
            state["text"],
            total,
            state["color"],
            state["image_url"],
            state["started_at"]
        )
        await msg.edit(embed=embed, view=ActivityButtonView(guild_id, total))
    except Exception as e:
        print(f"Błąd aktualizacji embeda aktywności: {e}")

# Intenty
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

# --- WIDOK: PRZYCISK AKTYWNOŚCI Z LICZNIKIEM NA ŻYWO ---
class ActivityButtonView(discord.ui.View):
    def __init__(self, guild_id: int | None = None, count: int = 0):
        super().__init__(timeout=None)
        cid = f"activity_check_btn:{guild_id}" if guild_id else "activity_check_btn"
        label = f"Potwierdź aktywność ({count})" if count > 0 else "Potwierdź aktywność"
        btn = discord.ui.Button(
            label=label,
            style=discord.ButtonStyle.primary,
            custom_id=cid,
            emoji="✅"
        )
        btn.callback = self.check_activity
        self.add_item(btn)

    async def check_activity(self, interaction: discord.Interaction):
        async with activity_lock:
            guild_id = interaction.guild_id
            if not guild_id:
                await interaction.response.send_message(
                    "Ten przycisk działa wyłącznie na kanale serwera.", ephemeral=True
                )
                return

            user_id = interaction.user.id
            added, total = add_activity_user(guild_id, user_id)

            if not added:
                await interaction.response.send_message(
                    f"Już wcześniej potwierdziłeś swoją aktywność! Aktualny wynik: **{total}** osób.",
                    ephemeral=True
                )
                return

            state = get_activity_state(guild_id)
            if state:
                embed = build_activity_embed(
                    interaction.guild,
                    state["title"],
                    state["text"],
                    total,
                    state["color"],
                    state["image_url"],
                    state["started_at"]
                )
                await interaction.response.edit_message(embed=embed, view=ActivityButtonView(guild_id, total))
            else:
                await interaction.response.defer(ephemeral=True)

            await interaction.followup.send(
                f"Dzięki {interaction.user.mention}! Twoja aktywność została zapisana.\n"
                f"👥 Łącznie potwierdziło już: **{total}** osób.",
                ephemeral=True
            )

# --- WIDOK: ZAMKNIĘCIE TICKETU ---
class CloseTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Zamknij ticket",
        style=discord.ButtonStyle.danger,
        custom_id="close_ticket_btn",
        emoji="🔒"
    )
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Zamykanie ticketu za 3 sekundy...", ephemeral=True)
        await asyncio.sleep(3)
        await interaction.channel.delete(reason=f"Ticket zamknięty przez {interaction.user}")

# --- WIDOK: OTWARCIE TICKETU ---
class TicketSetupView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Otwórz ticket",
        style=discord.ButtonStyle.primary,
        custom_id="open_ticket_btn",
        emoji="📩"
    )
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        channel_name = f"ticket-{interaction.user.name}".lower().replace(" ", "-")

        existing = discord.utils.get(guild.text_channels, name=channel_name)
        if existing:
            await interaction.response.send_message(
                f"Masz już otwarty ticket: {existing.mention}", ephemeral=True
            )
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)
        }

        category = discord.utils.get(guild.categories, name="TICKETY")
        if not category:
            category = await guild.create_category("TICKETY")

        ticket_channel = await guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites,
            reason=f"Ticket otwarty przez {interaction.user}"
        )

        embed = discord.Embed(
            title="📩 Nowy Ticket",
            description=(
                f"> Cześć {interaction.user.mention}!\n"
                "Opisz swoją sprawę poniżej, a administracja wkrótce się z Tobą skontaktuje."
            ),
            color=BLUE_PRIMARY
        )
        embed.add_field(name="Autor", value=f"{interaction.user.mention} (`{interaction.user.id}`)", inline=True)
        embed.add_field(name="Status", value="🟢 Otwarty", inline=True)
        apply_guild_branding(embed, guild, footer_extra="System Ticketów")

        await ticket_channel.send(content=interaction.user.mention, embed=embed, view=CloseTicketView())
        await interaction.response.send_message(
            f"✅ Twój ticket został utworzony: {ticket_channel.mention}", ephemeral=True
        )

# --- PRZYCISKI PRZYJMIJ / ODRZUĆ PODANIE (DLA ADMINA) ---
class ApplicationReviewView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Przyjmij",
        style=discord.ButtonStyle.success,
        custom_id="app_accept_btn",
        emoji="✅"
    )
    async def accept_app(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("Tylko administracja może rozpatrywać podania!", ephemeral=True)
            return

        apps = load_apps()
        msg_id = str(interaction.message.id)
        sub = apps["submissions"].get(msg_id)
        if not sub:
            await interaction.response.send_message("Nie znaleziono danych tego podania.", ephemeral=True)
            return

        guild = interaction.guild
        member = guild.get_member(sub["user_id"])
        role = guild.get_role(sub["role_id"]) if sub.get("role_id") else None

        role_info = ""
        if member and role:
            try:
                await member.add_roles(role, reason=f"Podanie przyjęte przez {interaction.user}")
                role_info = f"\nNadano rolę: {role.mention}"
            except discord.Forbidden:
                role_info = "\n⚠️ Nie udało się nadać roli (sprawdź hierarchię ról bota!)."

        for child in self.children:
            child.disabled = True

        embed = interaction.message.embeds[0]
        embed.color = discord.Color.green()
        embed.add_field(name="Status", value=f"✅ Przyjęte przez {interaction.user.mention}{role_info}", inline=False)

        await interaction.response.edit_message(embed=embed, view=self)
        apps["submissions"].pop(msg_id, None)
        save_apps(apps)

    @discord.ui.button(
        label="Odrzuć",
        style=discord.ButtonStyle.danger,
        custom_id="app_reject_btn",
        emoji="❌"
    )
    async def reject_app(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("Tylko administracja może rozpatrywać podania!", ephemeral=True)
            return

        apps = load_apps()
        msg_id = str(interaction.message.id)
        sub = apps["submissions"].get(msg_id)
        if not sub:
            await interaction.response.send_message("Nie znaleziono danych tego podania.", ephemeral=True)
            return

        for child in self.children:
            child.disabled = True

        embed = interaction.message.embeds[0]
        embed.color = discord.Color.red()
        embed.add_field(name="Status", value=f"❌ Odrzucone przez {interaction.user.mention}", inline=False)

        await interaction.response.edit_message(embed=embed, view=self)
        apps["submissions"].pop(msg_id, None)
        save_apps(apps)

# --- DYNAMICZNY FORMULARZ PODANIA (MODAL) ---
class ApplicationModal(discord.ui.Modal):
    def __init__(self, position_key: str, position_data: dict, config: dict):
        super().__init__(title=f"Podanie: {position_data['label'][:35]}")
        self.position_key = position_key
        self.position_data = position_data
        self.config = config
        self.inputs = []

        for q in position_data["questions"][:5]:
            style = discord.TextStyle.paragraph if q.get("style") == "paragraph" else discord.TextStyle.short
            ti = discord.ui.TextInput(
                label=q["label"][:45],
                style=style,
                required=True,
                max_length=1000
            )
            self.inputs.append((q["label"], ti))
            self.add_item(ti)

    async def on_submit(self, interaction: discord.Interaction):
        log_channel = interaction.guild.get_channel(self.config["log_channel_id"])
        if not log_channel:
            await interaction.response.send_message(
                "Błąd: kanał do sprawdzania podań nie istnieje!", ephemeral=True
            )
            return

        role_id = self.position_data.get("role_id")

        embed = discord.Embed(
            title=f"📝 Nowe podanie: {self.position_data['label']}",
            color=BLUE_PRIMARY
        )
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        embed.add_field(
            name="Kandydat",
            value=f"{interaction.user.mention} (`{interaction.user.id}`)",
            inline=False
        )
        for label, ti in self.inputs:
            embed.add_field(name=label, value=ti.value, inline=False)
        apply_guild_branding(
            embed,
            interaction.guild,
            footer_extra=f"Rola ID: {role_id}" if role_id else "Brak przypisanej roli"
        )

        log_msg = await log_channel.send(embed=embed, view=ApplicationReviewView())

        apps = load_apps()
        apps["submissions"][str(log_msg.id)] = {
            "user_id": interaction.user.id,
            "role_id": role_id,
            "nazwa": self.position_data["label"]
        }
        save_apps(apps)

        await interaction.response.send_message(
            f"✅ Twoje podanie na **{self.position_data['label']}** zostało wysłane! Administracja wkrótce je sprawdzi.",
            ephemeral=True
        )

# --- ROZWIJANE MENU WYBORU STANOWISKA ---
class ApplicationSelect(discord.ui.Select):
    def __init__(self):
        apps = load_apps()
        positions = apps.get("positions", {})
        options = []
        for key, data in list(positions.items())[:25]:
            options.append(
                discord.SelectOption(
                    label=data["label"][:100],
                    value=key,
                    description=(data.get("description") or "")[:100] or None,
                    emoji=data.get("emoji") or None
                )
            )
        if not options:
            options.append(discord.SelectOption(label="Brak stanowisk", value="none"))

        super().__init__(
            placeholder="Wybierz stanowisko, na które chcesz złożyć podanie...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="app_position_select"
        )

    async def callback(self, interaction: discord.Interaction):
        apps = load_apps()
        config = apps["configs"].get(str(interaction.message.id))
        if not config:
            await interaction.response.send_message(
                "Konfiguracja tego panelu podań nie została znaleziona.", ephemeral=True
            )
            return

        selected_key = self.values[0]
        if selected_key == "none":
            await interaction.response.send_message("Aktualnie nie ma żadnych otwartych podań.", ephemeral=True)
            return

        position_data = apps.get("positions", {}).get(selected_key)
        if not position_data:
            await interaction.response.send_message("To stanowisko nie jest już dostępne.", ephemeral=True)
            return

        await interaction.response.send_modal(ApplicationModal(selected_key, position_data, config))

class ApplicationPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ApplicationSelect())

# --- EVENT: ON_READY ---
@bot.event
async def on_ready():
    init_db()
    bot.add_view(ActivityButtonView())
    bot.add_view(TicketSetupView())
    bot.add_view(CloseTicketView())
    bot.add_view(ApplicationPanelView())
    bot.add_view(ApplicationReviewView())

    with sqlite3.connect(DB_FILE) as conn:
        guild_ids = [r[0] for r in conn.execute("SELECT guild_id FROM activity_state").fetchall()]
    for gid in guild_ids:
        total = get_activity_count(gid)
        bot.add_view(ActivityButtonView(gid, total))

    try:
        synced = await bot.tree.sync()
        print(f"Zalogowano jako {bot.user} | Zsynchronizowano {len(synced)} komend. | DB: {DB_FILE}")
    except Exception as e:
        print(f"Błąd synchronizacji komend: {e}")

# --- KOMENDA: /activitycheck ---
@bot.tree.command(name="activitycheck", description="Wysyła niebieski panel testu aktywności")
@app_commands.describe(
    wiadomosc="Treść wiadomości na panelu aktywności",
    tytul="Własny tytuł panelu",
    ping="Kogo spingować nad wiadomością?",
    kolor="Kolor ramki (domyślnie niebieski)",
    zdjecie="Opcjonalne zdjęcie/baner do załączenia"
)
@app_commands.choices(
    ping=[
        app_commands.Choice(name="Bez pingu", value="none"),
        app_commands.Choice(name="@everyone", value="everyone"),
        app_commands.Choice(name="@here", value="here"),
    ],
    kolor=COLOR_CHOICES
)
@app_commands.checks.has_permissions(administrator=True)
async def activitycheck(
    interaction: discord.Interaction,
    wiadomosc: str,
    tytul: str = "TEST AKTYWNOŚCI",
    ping: app_commands.Choice[str] | None = None,
    kolor: app_commands.Choice[str] | None = None,
    zdjecie: discord.Attachment | None = None
):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    color_val = kolor.value if kolor else "blue"
    started_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    image_url = None

    if zdjecie is not None:
        if zdjecie.content_type and zdjecie.content_type.startswith("image/"):
            image_url = zdjecie.url
        else:
            await interaction.followup.send("Załączony plik musi być zdjęciem lub GIF-em!", ephemeral=True)
            return

    ping_text = None
    if ping:
        if ping.value == "everyone":
            ping_text = "@everyone"
        elif ping.value == "here":
            ping_text = "@here"

    embed = build_activity_embed(guild, tytul, wiadomosc, 0, color_val, image_url, started_ts)
    view = ActivityButtonView(guild.id, 0)
    channel_msg = await interaction.channel.send(content=ping_text, embed=embed, view=view)

    set_activity_state(
        guild_id=guild.id,
        channel_id=interaction.channel.id,
        message_id=channel_msg.id,
        title=tytul,
        text=wiadomosc,
        color=color_val,
        image_url=image_url,
        started_at=started_ts,
        reset_users=True
    )
    bot.add_view(view)

    await interaction.followup.send("✅ Panel aktywności został wysłany!", ephemeral=True)

# --- KOMENDA: /podbij ---
@bot.tree.command(name="podbij", description="Podbija licznik aktywności o +1 (lub wybraną liczbę)")
@app_commands.describe(ile="O ile podbić licznik aktywności? (domyślnie 1)")
@app_commands.checks.has_permissions(administrator=True)
async def podbij(interaction: discord.Interaction, ile: app_commands.Range[int, 1, 100] = 1):
    async with activity_lock:
        guild_id = interaction.guild.id
        state = get_activity_state(guild_id)
        if not state:
            await interaction.response.send_message(
                "Nie ma aktualnie żadnego aktywnego testu aktywności (użyj najpierw `/activitycheck`).",
                ephemeral=True
            )
            return

        total = bump_activity_count(guild_id, ile)
        await update_activity_channel_message(guild_id)
        await interaction.response.send_message(
            f"✅ Podbite o **+{ile}**! Łącznie potwierdzono teraz: **{total}** osób.",
            ephemeral=True
        )

# --- KOMENDA: /aktywnosc_wyniki ---
@bot.tree.command(name="aktywnosc_wyniki", description="Pokazuje wynik aktywności i odświeża licznik na kanale")
@app_commands.checks.has_permissions(administrator=True)
async def aktywnosc_wyniki(interaction: discord.Interaction):
    guild_id = interaction.guild.id
    count = get_activity_count(guild_id)
    await update_activity_channel_message(guild_id)

    embed = discord.Embed(
        title="📊 Wyniki testu aktywności",
        description=(
            f"👥 Potwierdziło: **{count}** osób\n\n"
            "Licznik na kanale został odświeżony."
        ),
        color=BLUE_PRIMARY
    )
    apply_guild_branding(embed, interaction.guild)
    await interaction.response.send_message(embed=embed, ephemeral=True)

# --- KOMENDA: /tiktok ---
@bot.tree.command(name="tiktok", description="Wysyła niebieskie ogłoszenie o nowym TikToku z przyciskiem-linkiem")
@app_commands.describe(
    wiadomosc="Twoja wiadomość na ogłoszeniu",
    link="Link do filmu lub profilu na TikToku",
    ping="Kogo spingować nad wiadomością?",
    zdjecie="Opcjonalne zdjęcie/miniaturka do ogłoszenia"
)
@app_commands.choices(ping=[
    app_commands.Choice(name="Bez pingu", value="none"),
    app_commands.Choice(name="@everyone", value="everyone"),
    app_commands.Choice(name="@here", value="here"),
])
@app_commands.checks.has_permissions(administrator=True)
async def tiktok(
    interaction: discord.Interaction,
    wiadomosc: str,
    link: str,
    ping: app_commands.Choice[str] | None = None,
    zdjecie: discord.Attachment | None = None
):
    await interaction.response.defer(ephemeral=True)
    embed = discord.Embed(
        title="🎵 Nowy TikTok!",
        description=f"> {wiadomosc}\n\n🔗 **Link:** {link}",
        color=BLUE_PRIMARY
    )
    if zdjecie is not None and zdjecie.content_type and zdjecie.content_type.startswith("image/"):
        embed.set_image(url=zdjecie.url)
    apply_guild_branding(embed, interaction.guild, footer_extra="TikTok")

    ping_text = None
    if ping:
        if ping.value == "everyone":
            ping_text = "@everyone"
        elif ping.value == "here":
            ping_text = "@here"

    view = discord.ui.View()
    if link.startswith(("http://", "https://")):
        view.add_item(discord.ui.Button(label="Otwórz na TikToku", url=link, emoji="🎬"))

    await interaction.channel.send(content=ping_text, embed=embed, view=view)
    await interaction.followup.send("✅ Ogłoszenie z TikTokiem zostało wysłane na ten kanał!", ephemeral=True)

# --- KOMENDA: /ticketsetup ---
@bot.tree.command(name="ticketsetup", description="Wysyła niebieski panel do otwierania ticketów na tym kanale")
@app_commands.describe(
    tytul="Tytuł panelu ticketów",
    opis="Opis na panelu ticketów",
    kolor="Kolor ramki (domyślnie niebieski)",
    baner="Opcjonalny baner/zdjęcie na panelu"
)
@app_commands.choices(kolor=COLOR_CHOICES)
@app_commands.checks.has_permissions(administrator=True)
async def ticketsetup(
    interaction: discord.Interaction,
    tytul: str = "System Ticketów",
    opis: str = "Potrzebujesz pomocy lub masz sprawę do administracji?\nKliknij przycisk poniżej, aby utworzyć prywatny kanał.",
    kolor: app_commands.Choice[str] | None = None,
    baner: discord.Attachment | None = None
):
    embed = discord.Embed(
        title=f"🎫 {tytul}",
        description=f"> {opis}",
        color=get_discord_color(kolor.value if kolor else "blue")
    )
    if baner is not None and baner.content_type and baner.content_type.startswith("image/"):
        embed.set_image(url=baner.url)
    apply_guild_branding(embed, interaction.guild, footer_extra="Pomoc")

    await interaction.channel.send(embed=embed, view=TicketSetupView())
    await interaction.response.send_message("✅ Panel ticketów został wysłany!", ephemeral=True)

# --- KOMENDA: /wiadomosc ---
@bot.tree.command(name="wiadomosc", description="Wysyła niebieskie ogłoszenie (z tytułem, kolorem, zdjęciem i pingiem)")
@app_commands.describe(
    tresc="Treść wiadomości dla użytkowników",
    tytul="Opcjonalny tytuł embeda",
    ping="Kogo spingować nad wiadomością?",
    kolor="Kolor ramki (domyślnie niebieski)",
    zdjecie="Opcjonalne zdjęcie lub GIF do załączenia"
)
@app_commands.choices(
    ping=[
        app_commands.Choice(name="Bez pingu", value="none"),
        app_commands.Choice(name="@everyone", value="everyone"),
        app_commands.Choice(name="@here", value="here"),
    ],
    kolor=COLOR_CHOICES
)
@app_commands.checks.has_permissions(administrator=True)
async def wiadomosc(
    interaction: discord.Interaction,
    tresc: str,
    tytul: str | None = None,
    ping: app_commands.Choice[str] | None = None,
    kolor: app_commands.Choice[str] | None = None,
    zdjecie: discord.Attachment | None = None
):
    await interaction.response.defer(ephemeral=True)
    embed = discord.Embed(
        title=tytul,
        description=f"> {tresc}",
        color=get_discord_color(kolor.value if kolor else "blue")
    )
    apply_guild_branding(embed, interaction.guild, footer_extra="Ogłoszenie")

    if zdjecie is not None:
        if zdjecie.content_type and zdjecie.content_type.startswith("image/"):
            embed.set_image(url=zdjecie.url)
        else:
            await interaction.followup.send("Załączony plik musi być zdjęciem lub GIF-em!", ephemeral=True)
            return

    ping_text = None
    if ping:
        if ping.value == "everyone":
            ping_text = "@everyone"
        elif ping.value == "here":
            ping_text = "@here"

    await interaction.channel.send(content=ping_text, embed=embed)
    await interaction.followup.send("✅ Wiadomość została wysłana na ten kanał!", ephemeral=True)

# --- KOMENDA: /podanie_dodaj ---
@bot.tree.command(name="podanie_dodaj", description="Dodaje własne stanowisko do podań z dowolnymi pytaniami (1-5)")
@app_commands.describe(
    nazwa="Nazwa stanowiska (np. Moderator, Grafik, Młynowy)",
    pytanie1="Pytanie 1 (wymagane)",
    rola="Rola, która ma zostać nadana po przyjęciu podania",
    opis="Krótki opis widoczny w rozwijanym menu",
    emoji="Emoji w menu (np. 📢, 🛡️, 🎨)",
    pytanie2="Pytanie 2 (opcjonalne)",
    pytanie3="Pytanie 3 (opcjonalne)",
    pytanie4="Pytanie 4 (opcjonalne)",
    pytanie5="Pytanie 5 (opcjonalne)"
)
@app_commands.checks.has_permissions(administrator=True)
async def podanie_dodaj(
    interaction: discord.Interaction,
    nazwa: str,
    pytanie1: str,
    rola: discord.Role | None = None,
    opis: str = "",
    emoji: str = "📝",
    pytanie2: str | None = None,
    pytanie3: str | None = None,
    pytanie4: str | None = None,
    pytanie5: str | None = None
):
    key = nazwa.lower().replace(" ", "_").replace("/", "_")[:40]
    questions = []
    for p in [pytanie1, pytanie2, pytanie3, pytanie4, pytanie5]:
        if p:
            questions.append({"label": p[:45], "style": "paragraph"})

    apps = load_apps()
    apps["positions"][key] = {
        "label": nazwa[:100],
        "description": opis[:100],
        "emoji": emoji,
        "role_id": rola.id if rola else None,
        "questions": questions
    }
    save_apps(apps)

    role_text = rola.mention if rola else "brak"
    await interaction.response.send_message(
        f"✅ Dodano stanowisko **{nazwa}** (liczba pytań: **{len(questions)}**, rola: {role_text}).\n"
        f"Użyj `/podaniesetup`, żeby wysłać zaktualizowane menu na kanał!",
        ephemeral=True
    )

# --- KOMENDA: /podanie_usun ---
@bot.tree.command(name="podanie_usun", description="Usuwa stanowisko z listy podań")
@app_commands.describe(nazwa="Nazwa stanowiska do usunięcia")
@app_commands.checks.has_permissions(administrator=True)
async def podanie_usun(interaction: discord.Interaction, nazwa: str):
    key = nazwa.lower().replace(" ", "_").replace("/", "_")[:40]
    apps = load_apps()
    if key in apps.get("positions", {}):
        removed = apps["positions"].pop(key)
        save_apps(apps)
        await interaction.response.send_message(
            f"🗑️ Usunięto stanowisko **{removed['label']}** z listy podań.", ephemeral=True
        )
    else:
        await interaction.response.send_message(
            f"Nie znaleziono stanowiska `{nazwa}`. Sprawdź listę komendą `/podanie_lista`.", ephemeral=True
        )

# --- KOMENDA: /podanie_lista ---
@bot.tree.command(name="podanie_lista", description="Pokazuje wszystkie zapisane stanowiska i pytania w podaniach")
@app_commands.checks.has_permissions(administrator=True)
async def podanie_lista(interaction: discord.Interaction):
    apps = load_apps()
    positions = apps.get("positions", {})
    if not positions:
        await interaction.response.send_message("Brak dodanych stanowisk. Użyj `/podanie_dodaj`.", ephemeral=True)
        return

    embed = discord.Embed(title="📋 Zapisane stanowiska podań", color=BLUE_PRIMARY)
    for key, data in positions.items():
        role_txt = f"<@&{data['role_id']}>" if data.get("role_id") else "brak"
        q_list = "\n".join([f"• {q['label']}" for q in data["questions"]])
        embed.add_field(
            name=f"{data.get('emoji', '📝')} {data['label']}",
            value=f"**Rola:** {role_txt}\n**Pytania:**\n{q_list}",
            inline=False
        )
    apply_guild_branding(embed, interaction.guild)
    await interaction.response.send_message(embed=embed, ephemeral=True)

# --- KOMENDA: /podaniesetup ---
@bot.tree.command(name="podaniesetup", description="Wysyła niebieski panel podań z menu wszystkich dodanych stanowisk")
@app_commands.describe(
    kanal_logow="Kanał, na który będą przychodzić wypełnione podania do akceptacji",
    tytul="Tytuł panelu podań",
    opis="Opis na panelu podań",
    kolor="Kolor ramki (domyślnie niebieski)",
    baner="Opcjonalne zdjęcie/baner na panelu podań"
)
@app_commands.choices(kolor=COLOR_CHOICES)
@app_commands.checks.has_permissions(administrator=True)
async def podaniesetup(
    interaction: discord.Interaction,
    kanal_logow: discord.TextChannel,
    tytul: str = "Podania",
    opis: str = "Wybierz z listy poniżej stanowisko, na które chcesz złożyć podanie.",
    kolor: app_commands.Choice[str] | None = None,
    baner: discord.Attachment | None = None
):
    embed = discord.Embed(
        title=f"📋 {tytul}",
        description=f"> {opis}",
        color=get_discord_color(kolor.value if kolor else "blue")
    )
    if baner is not None and baner.content_type and baner.content_type.startswith("image/"):
        embed.set_image(url=baner.url)
    apply_guild_branding(embed, interaction.guild, footer_extra="Rekrutacja")

    panel_msg = await interaction.channel.send(embed=embed, view=ApplicationPanelView())

    apps = load_apps()
    apps["configs"][str(panel_msg.id)] = {
        "log_channel_id": kanal_logow.id
    }
    save_apps(apps)

    await interaction.response.send_message(
        f"✅ Panel podań wysłany! Podania będą trafiać na {kanal_logow.mention}.",
        ephemeral=True
    )

# --- URUCHOMIENIE ---
TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    raise ValueError("Brak zmiennej środowiskowej DISCORD_TOKEN!")

bot.run(TOKEN)
