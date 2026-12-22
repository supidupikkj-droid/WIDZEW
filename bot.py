import os
import json
import asyncio
import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = "data.json"
APPS_FILE = "applications.json"
activity_lock = asyncio.Lock()

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"activity_users": [], "channel_id": None, "message_id": None, "text": ""}

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

def load_apps():
    if os.path.exists(APPS_FILE):
        with open(APPS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"configs": {}, "submissions": {}}

def save_apps(data):
    with open(APPS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

def build_activity_embed(text: str, total: int) -> discord.Embed:
    embed = discord.Embed(
        title="Sprawdzanie aktywności",
        description=text or "Kliknij przycisk poniżej, aby potwierdzić aktywność!",
        color=discord.Color.green()
    )
    embed.set_footer(text=f"Łącznie potwierdzono: {total} osób")
    return embed

async def update_activity_channel_message(data: dict):
    if not data.get("channel_id") or not data.get("message_id"):
        return
    try:
        channel = bot.get_channel(data["channel_id"]) or await bot.fetch_channel(data["channel_id"])
        msg = await channel.fetch_message(data["message_id"])
        total = len(data["activity_users"])
        embed = build_activity_embed(data.get("text", ""), total)
        await msg.edit(embed=embed, view=ActivityButtonView())
    except Exception as e:
        print(f"Błąd aktualizacji embeda aktywności: {e}")

# Intenty wymagane do pobierania listy członków
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

# --- WIDOK: PRZYCISK AKTYWNOŚCI (DM + KANAŁ) ---
class ActivityButtonView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Kliknij aktywność",
        style=discord.ButtonStyle.success,
        custom_id="activity_check_btn",
        emoji="✅"
    )
    async def check_activity(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with activity_lock:
            data = load_data()
            user_id = interaction.user.id

            if user_id in data["activity_users"]:
                await interaction.response.send_message(
                    f"Już wcześniej potwierdziłeś swoją aktywność! Łącznie potwierdziło: **{len(data['activity_users'])}** osób.",
                    ephemeral=True
                )
                return

            data["activity_users"].append(user_id)
            save_data(data)
            total = len(data["activity_users"])

            # Jeśli kliknięto na PV (DM)
            if interaction.guild is None:
                button.disabled = True
                button.label = "Aktywność potwierdzona"
                await interaction.response.edit_message(view=self)
                await interaction.followup.send(
                    f"Dzięki! Twoja aktywność została zapisana. Łącznie potwierdziło już: **{total}** osób.",
                    ephemeral=True
                )
                await update_activity_channel_message(data)
            else:
                # Jeśli kliknięto na kanale — od razu aktualizujemy embed bezpośrednio w odpowiedzi
                embed = build_activity_embed(data.get("text", ""), total)
                await interaction.response.edit_message(embed=embed, view=ActivityButtonView())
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
        role = guild.get_role(sub["role_id"])

        role_info = ""
        if member and role:
            try:
                await member.add_roles(role, reason=f"Podanie przyjęte przez {interaction.user}")
                role_info = f"\nNadano rolę: {role.mention}"
            except discord.Forbidden:
                role_info = "\n⚠️ Nie udało się nadać roli (sprawdź hierarchię ról bota!)."

            try:
                await member.send(
                    f"🎉 Twoje podanie na **{sub['nazwa']}** na serwerze **{guild.name}** zostało **PRZYJĘTE**!"
                )
            except (discord.Forbidden, discord.HTTPException):
                pass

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
            except (discord.Forbidden, discord.HTTPException):
                pass

        for child in self.children:
            child.disabled = True

        embed = interaction.message.embeds[0]
        embed.color = discord.Color.red()
        embed.add_field(name="Status", value=f"❌ Odrzucone przez {interaction.user.mention}", inline=False)

        await interaction.response.edit_message(embed=embed, view=self)
        apps["submissions"].pop(msg_id, None)
        save_apps(apps)

# --- FORMULARZ PODANIA (MODAL) ---
class ApplicationModal(discord.ui.Modal):
    def __init__(self, config: dict):
        super().__init__(title=f"Podanie: {config['nazwa'][:35]}")
        self.config = config

        self.name_age = discord.ui.TextInput(
            label="Imię i wiek",
            placeholder="np. Kuba, 16 lat",
            required=True,
            max_length=100
        )
        self.why_you = discord.ui.TextInput(
            label="Dlaczego chcesz dołączyć?",
            style=discord.TextStyle.paragraph,
            placeholder="Napisz coś o sobie i dlaczego mamy Cię wybrać...",
            required=True,
            max_length=1000
        )
        self.experience = discord.ui.TextInput(
            label="Doświadczenie",
            style=discord.TextStyle.paragraph,
            placeholder="Czy pełniłeś już taką rolę wcześniej?",
            required=True,
            max_length=1000
        )

        self.add_item(self.name_age)
        self.add_item(self.why_you)
        self.add_item(self.experience)

    async def on_submit(self, interaction: discord.Interaction):
        log_channel = interaction.guild.get_channel(self.config["log_channel_id"])
        if not log_channel:
            await interaction.response.send_message(
                "Błąd: kanał do sprawdzania podań nie istnieje!", ephemeral=True
            )
            return

        embed = discord.Embed(
            title=f"Nowe podanie: {self.config['nazwa']}",
            color=discord.Color.gold()
        )
        embed.set_author(
            name=f"{interaction.user} ({interaction.user.id})",
            icon_url=interaction.user.display_avatar.url
        )
        embed.add_field(name="Imię i wiek", value=self.name_age.value, inline=False)
        embed.add_field(name="Dlaczego Ty?", value=self.why_you.value, inline=False)
        embed.add_field(name="Doświadczenie", value=self.experience.value, inline=False)
        embed.set_footer(text=f"Rola do nadania: ID {self.config['role_id']}")

        log_msg = await log_channel.send(embed=embed, view=ApplicationReviewView())

        apps = load_apps()
        apps["submissions"][str(log_msg.id)] = {
            "user_id": interaction.user.id,
            "role_id": self.config["role_id"],
            "nazwa": self.config["nazwa"]
        }
        save_apps(apps)

        await interaction.response.send_message(
            f"✅ Twoje podanie na **{self.config['nazwa']}** zostało wysłane! Otrzymasz wiadomość na PV po rozpatrzeniu.",
            ephemeral=True
        )

# --- PRZYCISK OTWARCIA FORMULARZA PODANIA ---
class ApplicationPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Złóż podanie",
        style=discord.ButtonStyle.primary,
        custom_id="app_open_modal_btn",
        emoji="📝"
    )
    async def open_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        apps = load_apps()
        config = apps["configs"].get(str(interaction.message.id))
        if not config:
            await interaction.response.send_message("Konfiguracja tego podania nie została znaleziona.", ephemeral=True)
            return

        await interaction.response.send_modal(ApplicationModal(config))

# --- EVENT: ON_READY ---
@bot.event
async def on_ready():
    bot.add_view(ActivityButtonView())
    bot.add_view(TicketSetupView())
    bot.add_view(CloseTicketView())
    bot.add_view(ApplicationPanelView())
    bot.add_view(ApplicationReviewView())

    try:
        synced = await bot.tree.sync()
        print(f"Zalogowano jako {bot.user} | Zsynchronizowano {len(synced)} komend.")
    except Exception as e:
        print(f"Błąd synchronizacji komend: {e}")

# --- KOMENDA: /testaktywnosci ---
@bot.tree.command(name="testaktywnosci", description="Wysyła test aktywności z własną wiadomością na ten kanał i na PV")
@app_commands.describe(wiadomosc="Treść wiadomości, która pokaże się na kanale i na PV")
@app_commands.checks.has_permissions(administrator=True)
async def testaktywnosci(interaction: discord.Interaction, wiadomosc: str):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    embed = build_activity_embed(wiadomosc, 0)
    channel_msg = await interaction.channel.send(embed=embed, view=ActivityButtonView())

    save_data({
        "activity_users": [],
        "channel_id": interaction.channel.id,
        "message_id": channel_msg.id,
        "text": wiadomosc
    })

    sent = 0
    failed = 0
    dm_embed = discord.Embed(
        title="Sprawdzanie aktywności",
        description=f"{wiadomosc}\n\n*(Serwer: **{guild.name}**)*",
        color=discord.Color.green()
    )

    for member in guild.members:
        if member.bot:
            continue
        try:
            await member.send(embed=dm_embed, view=ActivityButtonView())
            sent += 1
            await asyncio.sleep(1.2)
        except (discord.Forbidden, discord.HTTPException):
            failed += 1

    await interaction.followup.send(
        f"Test aktywności wysłany na kanał i rozesłany na PV!\n✅ Wysłano PV: **{sent}**\n❌ Zablokowane PV: **{failed}**",
        ephemeral=True
    )

# --- KOMENDA: /aktywnosc_wyniki ---
@bot.tree.command(name="aktywnosc_wyniki", description="Pokazuje ile osób kliknęło przycisk aktywności i odświeża licznik na kanale")
@app_commands.checks.has_permissions(administrator=True)
async def aktywnosc_wyniki(interaction: discord.Interaction):
    data = load_data()
    count = len(data["activity_users"])
    await update_activity_channel_message(data)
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
            await member.send(
                f"{wiadomosc}\n{link}\n*(Serwer: **{guild.name}**)*"
            )
            sent += 1
            await asyncio.sleep(1.2)
        except (discord.Forbidden, discord.HTTPException):
            failed += 1

    await interaction.followup.send(
        f"Wysłano wiadomość i link do TikToka!\n✅ Wysłano: **{sent}**\n❌ Zablokowane PV: **{failed}**",
        ephemeral=True
    )

# --- KOMENDA: /ticketsetup ---
@bot.tree.command(name="ticketsetup", description="Wysyła panel do otwierania ticketów na tym kanale")
@app_commands.checks.has_permissions(administrator=True)
async def ticketsetup(interaction: discord.Interaction):
    embed = discord.Embed(
        title="System Ticketów",
        description="Potrzebujesz pomocy lub masz sprawę do administracji?\nKliknij przycisk poniżej, aby utworzyć prywatny kanał.",
        color=discord.Color.blue()
    )
    await interaction.channel.send(embed=embed, view=TicketSetupView())
    await interaction.response.send_message("Panel ticketów został wysłany!", ephemeral=True)

# --- KOMENDA: /wiadomosc ---
@bot.tree.command(name="wiadomosc", description="Wysyła własną wiadomość (z opcjonalnym zdjęciem) na kanał i/lub na PV")
@app_commands.describe(
    tresc="Treść wiadomości dla użytkowników",
    gdzie="Gdzie wysłać wiadomość?",
    zdjecie="Opcjonalne zdjęcie lub GIF do załączenia"
)
@app_commands.choices(gdzie=[
    app_commands.Choice(name="Tylko ten kanał", value="kanal"),
    app_commands.Choice(name="Tylko PV do wszystkich", value="pv"),
    app_commands.Choice(name="Ten kanał + PV do wszystkich", value="oba")
])
@app_commands.checks.has_permissions(administrator=True)
async def wiadomosc(
    interaction: discord.Interaction,
    tresc: str,
    gdzie: app_commands.Choice[str],
    zdjecie: discord.Attachment | None = None
):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    embed = discord.Embed(
        description=tresc,
        color=discord.Color.blue()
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
                await asyncio.sleep(1.2)
            except (discord.Forbidden, discord.HTTPException):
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

# --- KOMENDA: /podaniesetup ---
@bot.tree.command(name="podaniesetup", description="Wysyła panel do składania podań z rolą do nadania i kanałem logów")
@app_commands.describe(
    nazwa="Nazwa podania (np. Moderator, Helper, Członek)",
    rola="Rola, którą bot nada po przyjęciu podania",
    kanal_logow="Kanał, na który będą przychodzić wypełnione podania do akceptacji",
    opis="Opcjonalny opis na panelu podania"
)
@app_commands.checks.has_permissions(administrator=True)
async def podaniesetup(
    interaction: discord.Interaction,
    nazwa: str,
    rola: discord.Role,
    kanal_logow: discord.TextChannel,
    opis: str = "Kliknij przycisk poniżej, aby wypełnić formularz podania."
):
    embed = discord.Embed(
        title=f"Podanie: {nazwa}",
        description=f"{opis}\n\n**Rola po przyjęciu:** {rola.mention}",
        color=discord.Color.blue()
    )
    panel_msg = await interaction.channel.send(embed=embed, view=ApplicationPanelView())

    apps = load_apps()
    apps["configs"][str(panel_msg.id)] = {
        "nazwa": nazwa,
        "role_id": rola.id,
        "log_channel_id": kanal_logow.id
    }
    save_apps(apps)

    await interaction.response.send_message(
        f"✅ Panel podania **{nazwa}** wysłany! Podania będą trafiać na {kanal_logow.mention}.",
        ephemeral=True
    )

# --- URUCHOMIENIE ---
TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    raise ValueError("Brak zmiennej środowiskowej DISCORD_TOKEN!")

bot.run(TOKEN)
