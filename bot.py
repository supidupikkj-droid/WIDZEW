import os
import json
import sqlite3
import asyncio
import discord
from discord import app_commands
from discord.ext import commands

# --- KONFIGURACJA ŚCIEŻEK (WSPARCIE DLA RAILWAY VOLUME) ---
DATA_DIR = os.getenv("DATA_DIR", ".")
os.makedirs(DATA_DIR, exist_ok=True)
DB_FILE = os.path.join(DATA_DIR, "bot_data.db")
APPS_FILE = os.path.join(DATA_DIR, "applications.json")

activity_lock = asyncio.Lock()

# --- KOLORY DO WYBORU ---
COLOR_CHOICES = [
    app_commands.Choice(name="Czerwony", value="red"),
    app_commands.Choice(name="Niebieski", value="blue"),
    app_commands.Choice(name="Zielony", value="green"),
    app_commands.Choice(name="Złoty", value="gold"),
    app_commands.Choice(name="Fioletowy", value="purple"),
    app_commands.Choice(name="Czarny / Ciemny", value="dark"),
]

def get_discord_color(color_name: str | None) -> discord.Color:
    mapping = {
        "red": discord.Color.red(),
        "blue": discord.Color.blue(),
        "green": discord.Color.green(),
        "gold": discord.Color.gold(),
        "purple": discord.Color.purple(),
        "dark": discord.Color.from_rgb(30, 31, 34),
    }
    return mapping.get(color_name or "blue", discord.Color.blue())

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
                image_url TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity_users (
                guild_id INTEGER,
                user_id INTEGER,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        conn.commit()

def set_activity_state(guild_id: int, channel_id: int, message_id: int, title: str, text: str, color: str, image_url: str | None, reset_users: bool = True):
    with sqlite3.connect(DB_FILE) as conn:
        if reset_users:
            conn.execute("DELETE FROM activity_users WHERE guild_id = ?", (guild_id,))
        conn.execute("""
            INSERT INTO activity_state (guild_id, channel_id, message_id, title, text, color, image_url)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                channel_id=excluded.channel_id,
                message_id=excluded.message_id,
                title=excluded.title,
                text=excluded.text,
                color=excluded.color,
                image_url=excluded.image_url
        """, (guild_id, channel_id, message_id, title, text, color, image_url))
        conn.commit()

def get_activity_state(guild_id: int) -> dict | None:
    with sqlite3.connect(DB_FILE) as conn:
        row = conn.execute(
            "SELECT guild_id, channel_id, message_id, title, text, color, image_url FROM activity_state WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()
    if not row:
        return None
    return {
        "guild_id": row[0],
        "channel_id": row[1],
        "message_id": row[2],
        "title": row[3] or "Sprawdzanie aktywności",
        "text": row[4] or "",
        "color": row[5] or "green",
        "image_url": row[6]
    }

def get_latest_guild_id() -> int | None:
    with sqlite3.connect(DB_FILE) as conn:
        row = conn.execute("SELECT guild_id FROM activity_state LIMIT 1").fetchone()
    return row[0] if row else None

def add_activity_user(guild_id: int, user_id: int) -> tuple[bool, int]:
    """Zwraca (czy_nowy, laczna_liczba)."""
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
    """Dodaje sztuczne wpisy (ujemne user_id) do licznika aktywności."""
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

def build_activity_embed(title: str, text: str, total: int, color_name: str = "green", image_url: str | None = None) -> discord.Embed:
    embed = discord.Embed(
        title=title or "Sprawdzanie aktywności",
        description=text or "Kliknij przycisk poniżej, aby potwierdzić aktywność!",
        color=get_discord_color(color_name)
    )
    if image_url:
        embed.set_image(url=image_url)
    embed.set_footer(text=f"Łącznie potwierdzono: {total} osób")
    return embed

async def update_activity_channel_message(guild_id: int):
    state = get_activity_state(guild_id)
    if not state or not state["channel_id"] or not state["message_id"]:
        return
    try:
        channel = bot.get_channel(state["channel_id"]) or await bot.fetch_channel(state["channel_id"])
        msg = await channel.fetch_message(state["message_id"])
        total = get_activity_count(guild_id)
        embed = build_activity_embed(
            state["title"], state["text"], total, state["color"], state["image_url"]
        )
        await msg.edit(embed=embed, view=ActivityButtonView(guild_id))
    except Exception as e:
        print(f"Błąd aktualizacji embeda aktywności: {e}")

# Intenty
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

# --- WIDOK: PRZYCISK AKTYWNOŚCI (DM + KANAŁ) ---
class ActivityButtonView(discord.ui.View):
    def __init__(self, guild_id: int | None = None):
        super().__init__(timeout=None)
        cid = f"activity_check_btn:{guild_id}" if guild_id else "activity_check_btn"
        btn = discord.ui.Button(
            label="Kliknij aktywność",
            style=discord.ButtonStyle.success,
            custom_id=cid,
            emoji="✅"
        )
        btn.callback = self.check_activity
        self.add_item(btn)

    async def check_activity(self, interaction: discord.Interaction):
        async with activity_lock:
            custom_id = interaction.data.get("custom_id", "")
            guild_id = None
            if ":" in custom_id:
                try:
                    guild_id = int(custom_id.split(":")[1])
                except ValueError:
                    guild_id = None
            if guild_id is None:
                guild_id = interaction.guild_id or get_latest_guild_id()

            if not guild_id:
                await interaction.response.send_message(
                    "Nie znaleziono aktywnego testu aktywności.", ephemeral=True
                )
                return

            user_id = interaction.user.id
            added, total = add_activity_user(guild_id, user_id)

            if not added:
                await interaction.response.send_message(
                    f"Już wcześniej potwierdziłeś swoją aktywność! Łącznie potwierdziło: **{total}** osób.",
                    ephemeral=True
                )
                return

            # Jeśli kliknięto na PV (DM)
            if interaction.guild is None:
                for child in self.children:
                    child.disabled = True
                    child.label = "Aktywność potwierdzona"
                await interaction.response.edit_message(view=self)
                await interaction.followup.send(
                    f"Dzięki! Twoja aktywność została zapisana. Łącznie potwierdziło już: **{total}** osób.",
                    ephemeral=True
                )
                await update_activity_channel_message(guild_id)
            else:
                state = get_activity_state(guild_id)
                if state:
                    embed = build_activity_embed(
                        state["title"], state["text"], total, state["color"], state["image_url"]
                    )
                    await interaction.response.edit_message(embed=embed, view=ActivityButtonView(guild_id))
                else:
                    await interaction.response.defer(ephemeral=True)
                await interaction.followup.send(
                    f"Dzięki! Twoja aktywność została zapisana. Łącznie potwierdziło już: **{total}** osób.",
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
            title="Nowy Ticket",
            description=f"Cześć {interaction.user.mention}! Opisz swoją sprawę, administracja wkrótce odpowie.",
            color=discord.Color.blue()
        )
        await ticket_channel.send(embed=embed, view=CloseTicketView())
        await interaction.response.send_message(
            f"Twój ticket został utworzony: {ticket_channel.mention}", ephemeral=True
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

        if member:
            try:
                await member.send(
                    f"🎉 Twoje podanie na **{sub['nazwa']}** na serwerze **{guild.name}** zostało **PRZYJĘTE**!"
                )
            except (discord.Forbidden, discord.HTTPException) as e:
                print(f"[PV APP ACCEPT ERROR] {member} ({member.id}): {e}")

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

        guild = interaction.guild
        member = guild.get_member(sub["user_id"])
        if member:
            try:
                await member.send(
                    f"😔 Twoje podanie na **{sub['nazwa']}** na serwerze **{guild.name}** zostało **ODRZUCONE**."
                )
            except (discord.Forbidden, discord.HTTPException) as e:
                print(f"[PV APP REJECT ERROR] {member} ({member.id}): {e}")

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
            title=f"Nowe podanie: {self.position_data['label']}",
            color=discord.Color.gold()
        )
        embed.set_author(
            name=f"{interaction.user} ({interaction.user.id})",
            icon_url=interaction.user.display_avatar.url
        )
        for label, ti in self.inputs:
            embed.add_field(name=label, value=ti.value, inline=False)
        if role_id:
            embed.set_footer(text=f"Rola do nadania: ID {role_id}")

        log_msg = await log_channel.send(embed=embed, view=ApplicationReviewView())

        apps = load_apps()
        apps["submissions"][str(log_msg.id)] = {
            "user_id": interaction.user.id,
            "role_id": role_id,
            "nazwa": self.position_data["label"]
        }
        save_apps(apps)

        await interaction.response.send_message(
            f"✅ Twoje podanie na **{self.position_data['label']}** zostało wysłane! Otrzymasz wiadomość na PV po rozpatrzeniu.",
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
        bot.add_view(ActivityButtonView(gid))

    try:
        synced = await bot.tree.sync()
        print(f"Zalogowano jako {bot.user} | Zsynchronizowano {len(synced)} komend. | DB: {DB_FILE}")
    except Exception as e:
        print(f"Błąd synchronizacji komend: {e}")

# --- KOMENDA: /activitycheck ---
@bot.tree.command(name="activitycheck", description="Wysyła spersonalizowany test aktywności z trwałym zapisem w bazie danych")
@app_commands.describe(
    wiadomosc="Treść wiadomości na kanale i na PV",
    gdzie="Gdzie wysłać test aktywności?",
    tytul="Własny tytuł embeda (opcjonalnie)",
    kolor="Kolor ramki embeda (opcjonalnie)",
    zdjecie="Opcjonalne zdjęcie/baner do załączenia"
)
@app_commands.choices(
    gdzie=[
        app_commands.Choice(name="Ten kanał + PV do wszystkich", value="oba"),
        app_commands.Choice(name="Tylko ten kanał", value="kanal"),
    ],
    kolor=COLOR_CHOICES
)
@app_commands.checks.has_permissions(administrator=True)
async def activitycheck(
    interaction: discord.Interaction,
    wiadomosc: str,
    gdzie: app_commands.Choice[str] | None = None,
    tytul: str = "Sprawdzanie aktywności",
    kolor: app_commands.Choice[str] | None = None,
    zdjecie: discord.Attachment | None = None
):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    color_val = kolor.value if kolor else "green"
    mode = gdzie.value if gdzie else "oba"
    image_url = None

    if zdjecie is not None:
        if zdjecie.content_type and zdjecie.content_type.startswith("image/"):
            image_url = zdjecie.url
        else:
            await interaction.followup.send("Załączony plik musi być zdjęciem lub GIF-em!", ephemeral=True)
            return

    embed = build_activity_embed(tytul, wiadomosc, 0, color_val, image_url)
    view = ActivityButtonView(guild.id)
    channel_msg = await interaction.channel.send(embed=embed, view=view)

    set_activity_state(
        guild_id=guild.id,
        channel_id=interaction.channel.id,
        message_id=channel_msg.id,
        title=tytul,
        text=wiadomosc,
        color=color_val,
        image_url=image_url,
        reset_users=True
    )
    bot.add_view(view)

    sent = 0
    failed = 0
    if mode == "oba":
        dm_embed = discord.Embed(
            title=tytul,
            description=f"{wiadomosc}\n\n*(Serwer: **{guild.name}**)*",
            color=get_discord_color(color_val)
        )
        if image_url:
            dm_embed.set_image(url=image_url)

        for member in guild.members:
            if member.bot:
                continue
            try:
                await member.send(embed=dm_embed, view=ActivityButtonView(guild.id))
                sent += 1
                await asyncio.sleep(2.0)
            except discord.Forbidden as e:
                print(f"[PV BLOCKED] {member} ({member.id}): {e.code} - {e.text}")
                failed += 1
            except discord.HTTPException as e:
                print(f"[PV HTTP ERROR] {member} ({member.id}): {e.status} / {e.code} - {e.text}")
                failed += 1

    if mode == "kanal":
        await interaction.followup.send("✅ Test aktywności został wysłany na ten kanał!", ephemeral=True)
    else:
        await interaction.followup.send(
            f"✅ Test aktywności wysłany na kanał i rozesłany na PV!\n✅ Wysłano PV: **{sent}**\n❌ Zablokowane PV: **{failed}**",
            ephemeral=True
        )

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
    await interaction.response.send_message(
        f"📊 Łącznie aktywność potwierdziło: **{count}** osób (licznik na kanale został odświeżony).", ephemeral=True
    )

# --- KOMENDA: /tiktok ---
@bot.tree.command(name="tiktok", description="Wysyła własną wiadomość i link do TikToka każdemu na PV")
@app_commands.describe(
    wiadomosc="Twoja wiadomość, która przyjdzie przed linkiem",
    link="Link do filmu lub profilu na TikToku"
)
@app_commands.checks.has_permissions(administrator=True)
async def tiktok(interaction: discord.Interaction, wiadomosc: str, link: str):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    sent = 0
    failed = 0

    for member in guild.members:
        if member.bot:
            continue
        try:
            await member.send(f"{wiadomosc}\n{link}\n*(Serwer: **{guild.name}**)*")
            sent += 1
            await asyncio.sleep(2.0)
        except discord.Forbidden as e:
            print(f"[PV BLOCKED] {member} ({member.id}): {e.code} - {e.text}")
            failed += 1
        except discord.HTTPException as e:
            print(f"[PV HTTP ERROR] {member} ({member.id}): {e.status} / {e.code} - {e.text}")
            failed += 1

    await interaction.followup.send(
        f"Wysłano wiadomość i link do TikToka!\n✅ Wysłano: **{sent}**\n❌ Zablokowane PV: **{failed}**",
        ephemeral=True
    )

# --- KOMENDA: /ticketsetup ---
@bot.tree.command(name="ticketsetup", description="Wysyła spersonalizowany panel do otwierania ticketów na tym kanale")
@app_commands.describe(
    tytul="Tytuł panelu ticketów",
    opis="Opis na panelu ticketów",
    kolor="Kolor ramki embeda"
)
@app_commands.choices(kolor=COLOR_CHOICES)
@app_commands.checks.has_permissions(administrator=True)
async def ticketsetup(
    interaction: discord.Interaction,
    tytul: str = "System Ticketów",
    opis: str = "Potrzebujesz pomocy lub masz sprawę do administracji?\nKliknij przycisk poniżej, aby utworzyć prywatny kanał.",
    kolor: app_commands.Choice[str] | None = None
):
    embed = discord.Embed(
        title=tytul,
        description=opis,
        color=get_discord_color(kolor.value if kolor else "blue")
    )
    await interaction.channel.send(embed=embed, view=TicketSetupView())
    await interaction.response.send_message("✅ Panel ticketów został wysłany!", ephemeral=True)

# --- KOMENDA: /wiadomosc ---
@bot.tree.command(name="wiadomosc", description="Wysyła spersonalizowaną wiadomość (z tytułem, kolorem i zdjęciem)")
@app_commands.describe(
    tresc="Treść wiadomości dla użytkowników",
    gdzie="Gdzie wysłać wiadomość?",
    tytul="Opcjonalny tytuł embeda",
    kolor="Kolor ramki embeda",
    zdjecie="Opcjonalne zdjęcie lub GIF do załączenia"
)
@app_commands.choices(
    gdzie=[
        app_commands.Choice(name="Tylko ten kanał", value="kanal"),
        app_commands.Choice(name="Tylko PV do wszystkich", value="pv"),
        app_commands.Choice(name="Ten kanał + PV do wszystkich", value="oba")
    ],
    kolor=COLOR_CHOICES
)
@app_commands.checks.has_permissions(administrator=True)
async def wiadomosc(
    interaction: discord.Interaction,
    tresc: str,
    gdzie: app_commands.Choice[str],
    tytul: str | None = None,
    kolor: app_commands.Choice[str] | None = None,
    zdjecie: discord.Attachment | None = None
):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    embed = discord.Embed(
        title=tytul,
        description=tresc,
        color=get_discord_color(kolor.value if kolor else "blue")
    )
    embed.set_footer(text=f"Wysłane z serwera: {guild.name}")

    if zdjecie is not None:
        if zdjecie.content_type and zdjecie.content_type.startswith("image/"):
            embed.set_image(url=zdjecie.url)
        else:
            await interaction.followup.send("Załączony plik musi być zdjęciem lub GIF-em!", ephemeral=True)
            return

    if gdzie.value in ("kanal", "oba"):
        await interaction.channel.send(embed=embed)

    sent = 0
    failed = 0
    if gdzie.value in ("pv", "oba"):
        for member in guild.members:
            if member.bot:
                continue
            try:
                await member.send(embed=embed)
                sent += 1
                await asyncio.sleep(2.0)
            except discord.Forbidden as e:
                print(f"[PV BLOCKED] {member} ({member.id}): {e.code} - {e.text}")
                failed += 1
            except discord.HTTPException as e:
                print(f"[PV HTTP ERROR] {member} ({member.id}): {e.status} / {e.code} - {e.text}")
                failed += 1

    if gdzie.value == "kanal":
        await interaction.followup.send("✅ Wiadomość została wysłana na ten kanał!", ephemeral=True)
    elif gdzie.value == "pv":
        await interaction.followup.send(
            f"Zakończono wysyłkę na PV!\n✅ Wysłano: **{sent}**\n❌ Zablokowane PV: **{failed}**",
            ephemeral=True
        )
    else:
        await interaction.followup.send(
            f"✅ Wysłano na kanał i na PV!\n✅ PV wysłane: **{sent}**\n❌ Zablokowane PV: **{failed}**",
            ephemeral=True
        )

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

    embed = discord.Embed(title="Zapisane stanowiska podań", color=discord.Color.blue())
    for key, data in positions.items():
        role_txt = f"<@&{data['role_id']}>" if data.get("role_id") else "brak"
        q_list = "\n".join([f"• {q['label']}" for q in data["questions"]])
        embed.add_field(
            name=f"{data.get('emoji', '📝')} {data['label']}",
            value=f"**Rola:** {role_txt}\n**Pytania:**\n{q_list}",
            inline=False
        )
    await interaction.response.send_message(embed=embed, ephemeral=True)

# --- KOMENDA: /podaniesetup ---
@bot.tree.command(name="podaniesetup", description="Wysyła spersonalizowany panel podań z menu wszystkich dodanych stanowisk")
@app_commands.describe(
    kanal_logow="Kanał, na który będą przychodzić wypełnione podania do akceptacji",
    tytul="Tytuł panelu podań",
    opis="Opis na panelu podań",
    kolor="Kolor ramki embeda",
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
        title=tytul,
        description=opis,
        color=get_discord_color(kolor.value if kolor else "blue")
    )
    if baner is not None and baner.content_type and baner.content_type.startswith("image/"):
        embed.set_image(url=baner.url)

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
