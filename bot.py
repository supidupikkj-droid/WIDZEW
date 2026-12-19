import os
import json
import asyncio
import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = "data.json"

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"activity_users": []}

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

# Intenty wymagane do pobierania listy członków
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

# --- WIDOK: PRZYCISK AKTYWNOŚCI (DM) ---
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
        data = load_data()
        user_id = interaction.user.id

        if user_id in data["activity_users"]:
            await interaction.response.send_message(
                "Już wcześniej potwierdziłeś swoją aktywność!", ephemeral=True
            )
            return

        data["activity_users"].append(user_id)
        save_data(data)

        total = len(data["activity_users"])
        button.disabled = True
        button.label = "Aktywność potwierdzona"
        await interaction.response.edit_message(view=self)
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

        # Sprawdź czy użytkownik nie ma już otwartego ticketu
        existing = discord.utils.get(guild.text_channels, name=channel_name)
        if existing:
            await interaction.response.send_message(
                f"Masz już otwarty ticket: {existing.mention}", ephemeral=True
            )
            return

        # Uprawnienia: widzi tylko autor, bot i admini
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

@bot.event
async def on_ready():
    # Rejestracja przycisków, żeby działały nawet po restarcie bota
    bot.add_view(ActivityButtonView())
    bot.add_view(TicketSetupView())
    bot.add_view(CloseTicketView())

    try:
        synced = await bot.tree.sync()
        print(f"Zalogowano jako {bot.user} | Zsynchronizowano {len(synced)} komend.")
    except Exception as e:
        print(f"Błąd synchronizacji komend: {e}")

# --- KOMENDA: /testaktywnosci ---
@bot.tree.command(name="testaktywnosci", description="Wysyła każdemu na serwerze PV z przyciskiem aktywności")
@app_commands.checks.has_permissions(administrator=True)
async def testaktywnosci(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    # Opcjonalnie: reset poprzednich wyników przy nowym teście
    save_data({"activity_users": []})

    sent = 0
    failed = 0
    embed = discord.Embed(
        title="Sprawdzanie aktywności",
        description=f"Cześć! Na serwerze **{guild.name}** trwa test aktywności.\nKliknij przycisk poniżej, aby potwierdzić, że żyjesz!",
        color=discord.Color.green()
    )

    for member in guild.members:
        if member.bot:
            continue
        try:
            await member.send(embed=embed, view=ActivityButtonView())
            sent += 1
            await asyncio.sleep(1.2)  # Bezpieczne opóźnienie pod limity Discorda
        except (discord.Forbidden, discord.HTTPException):
            failed += 1

    await interaction.followup.send(
        f"Zakończono wysyłkę!\n✅ Wysłano: **{sent}**\n❌ Nie udało się (zablokowane PV): **{failed}**",
        ephemeral=True
    )

# --- KOMENDA: /aktywnosc_wyniki ---
@bot.tree.command(name="aktywnosc_wyniki", description="Pokazuje ile osób kliknęło przycisk aktywności")
@app_commands.checks.has_permissions(administrator=True)
async def aktywnosc_wyniki(interaction: discord.Interaction):
    data = load_data()
    count = len(data["activity_users"])
    await interaction.response.send_message(
        f"📊 Łącznie aktywność potwierdziło: **{count}** osób.", ephemeral=True
    )

# --- KOMENDA: /tiktok ---
@bot.tree.command(name="tiktok", description="Wysyła link do TikToka każdemu na PV")
@app_commands.describe(link="Link do filmu lub profilu na TikToku")
@app_commands.checks.has_permissions(administrator=True)
async def tiktok(interaction: discord.Interaction, link: str):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    sent = 0
    failed = 0

    for member in guild.members:
        if member.bot:
            continue
        try:
            await member.send(
                f"🔥 Nowy TikTok z serwera **{guild.name}**!\nSprawdź tutaj: {link}"
            )
            sent += 1
            await asyncio.sleep(1.2)
        except (discord.Forbidden, discord.HTTPException):
            failed += 1

    await interaction.followup.send(
        f"Wysłano link do TikToka!\n✅ Wysłano: **{sent}**\n❌ Zablokowane PV: **{failed}**",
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

# --- URUCHOMIENIE ---
TOKEN = os.getenv("MTU4Mzk1ODM4Njc4Mzk0NDg4OA.GAQxCw.JXouD3ZFmxVDdQtPUIvvP-g4VtZMg6rM8dmE7A")
if not TOKEN:
    raise ValueError("Brak zmiennej środowiskowej DISCORD_TOKEN!")

bot.run(TOKEN)
