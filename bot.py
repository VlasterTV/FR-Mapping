"""
FR MAPPING — bot communautaire UEFN France

Lancement : python bot.py
Variable d'environnement obligatoire : DISCORD_BOT_TOKEN
(PORT est fourni automatiquement par Render.)

Le bot ne stocke aucun fichier : il retrouve ses salons et ses rôles par leur
nom. Un redémarrage ou un redéploiement ne casse donc ni les tickets, ni les logs.
"""

import asyncio
import os
import re
import threading
import time
import traceback
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Optional, Set

import discord
from discord import app_commands
from discord.ext import commands


def log(*args) -> None:
    """print() sans tampon, sinon rien ne s'affiche dans les logs Render."""
    print(*args, flush=True)


# ======================================================================
#  CONFIGURATION
# ======================================================================

TOKEN = (os.getenv("DISCORD_BOT_TOKEN") or os.getenv("DISCORD_TOKEN") or "").strip()
BOT_NAME = "FR Mapping"
ASSETS = Path(__file__).resolve().parent / "assets"

# --- Rôles ---
R_ADMIN = "👑 Admin"
R_MODO = "🛡️ Modérateur"
R_CONFIRME = "💎 Créateur Confirmé"
R_CREATEUR = "🎮 Créateur"
R_WORKER = "🏭 French Worker"  # ouvre L'INDUSTRIE, à donner à la main
R_UNVERIFIED = "🌑 Non vérifié"

# --- Couleurs, reprises du logo ---
C_BLEU = 0x0538F8
C_ROUGE = 0xF90610
C_CLAIR = 0x7FA2FF
C_ORANGE = 0xF4A261
C_GRIS = 0x4E5058

# --- Salons dont le bot a besoin ---
CH_VERIF = "╰✅・vérification"
CH_WELCOME = "├👋・bienvenue"
CH_RULES = "├📜・règlement"
CH_NEWS = "├📣・annonces"
CH_RESSOURCES = "╰📚・ressources"
CH_PRESENTATIONS = "├🙋・présentations"
CH_MAPS = "├🗺️・vos-maps"
CH_PLAYTEST = "├🧪・playtest"
CH_TICKET = "╰📩・créer-un-ticket"
CH_STAFF = "├🔒・staff-chat"
CH_LOGS = "├📊・logs"
CAT_SUPPORT = "🎟️・SUPPORT"

# --- Anti-raid ---
MIN_ACCOUNT_AGE_DAYS = 3
RAID_JOIN_COUNT = 8
RAID_JOIN_WINDOW = 20
LOCKDOWN_DURATION = 300

PANEL_MARK = f"{BOT_NAME} — "  # début du pied de page des messages gérés par /setup

# ======================================================================
#  OUTILS
# ======================================================================


def norm(name: str) -> str:
    """Compare les noms sans se soucier des majuscules, espaces et variantes d'emoji."""
    return name.replace("\ufe0f", "").strip().lower().replace(" ", "-")


def find(items, name: str):
    target = norm(name)
    return next((i for i in items if norm(i.name) == target), None)


def get_role(guild: discord.Guild, name: str) -> Optional[discord.Role]:
    return find(guild.roles, name)


def get_text(guild: discord.Guild, name: str) -> Optional[discord.TextChannel]:
    return find(guild.text_channels, name)


def is_staff(member: discord.Member) -> bool:
    staff = {norm(R_ADMIN), norm(R_MODO)}
    return member.guild_permissions.administrator or any(norm(r.name) in staff for r in member.roles)


def embed(title: Optional[str], text: str = "", colour: int = C_BLEU) -> discord.Embed:
    return discord.Embed(title=title, description=text, colour=colour)


def with_logo(e: discord.Embed, guild: discord.Guild) -> discord.Embed:
    icon = guild.icon or bot.user.display_avatar
    e.set_thumbnail(url=icon.url)
    return e


async def log_event(guild: discord.Guild, e: discord.Embed) -> None:
    channel = get_text(guild, CH_LOGS)
    if channel:
        e.timestamp = discord.utils.utcnow()
        try:
            await channel.send(embed=e)
        except discord.HTTPException as exc:
            log(f"[LOGS] envoi impossible : {exc}")


async def reply(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


# ======================================================================
#  BOT
# ======================================================================

intents = discord.Intents.default()
intents.members = True  # seul intent privilégié nécessaire


class FRMappingBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, help_command=None)
        self.join_log: Dict[int, deque] = {}
        self.lockdown: Dict[int, float] = {}
        self.opening: Set[int] = set()
        self.building: Set[int] = set()
        self.synced: Set[int] = set()

    async def setup_hook(self):
        self.add_view(VerifyView())
        self.add_view(TicketPanelView())
        self.add_view(TicketControlView())

    async def sync_guild(self, guild: discord.Guild) -> None:
        """Commandes disponibles tout de suite, sans avoir à configurer l'ID du serveur."""
        if guild.id in self.synced:
            return
        try:
            self.tree.copy_global_to(guild=guild)
            done = await self.tree.sync(guild=guild)
            self.synced.add(guild.id)
            log(f"→ {len(done)} commandes sur « {guild.name} » : {', '.join('/' + c.name for c in done)}")
        except discord.HTTPException as exc:
            log(f"[SYNC] échec sur « {guild.name} » : {exc}")


bot = FRMappingBot()


def invite_url() -> str:
    return discord.utils.oauth_url(
        bot.user.id,
        permissions=discord.Permissions(administrator=True),
        scopes=("bot", "applications.commands"),
    )


@bot.event
async def on_ready():
    log(f"→ Connecté : {bot.user}")
    log(f"→ Lien d'invitation : {invite_url()}")
    for guild in bot.guilds:
        await bot.sync_guild(guild)
    if not bot.guilds:
        log("→ Sur aucun serveur pour l'instant : ouvre le lien ci-dessus.")
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="la scène UEFN FR 🇫🇷")
    )
    if bot.user.avatar is None:
        try:
            await bot.user.edit(
                avatar=(ASSETS / "logo.png").read_bytes(),
                banner=(ASSETS / "banner_bienvenue.png").read_bytes(),
            )
            log("→ Logo appliqué au profil du bot")
        except (discord.HTTPException, OSError) as exc:
            log(f"[LOGO] profil non modifié : {exc}")


@bot.event
async def on_guild_join(guild: discord.Guild):
    await bot.sync_guild(guild)


# ======================================================================
#  VÉRIFICATION
# ======================================================================


class VerifyView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Rejoindre la communauté", emoji="🎮",
        style=discord.ButtonStyle.success, custom_id="frmapping:verify",
    )
    async def verify(self, interaction: discord.Interaction, _: discord.ui.Button):
        guild, member = interaction.guild, interaction.user
        role = get_role(guild, R_CREATEUR)
        old = get_role(guild, R_UNVERIFIED)

        if role is None:
            return await reply(interaction, "⚠️ Rôle introuvable. Un admin doit relancer `/setup`.")
        if role in member.roles:
            return await reply(interaction, "✅ Tu as déjà accès au serveur.")
        if bot.lockdown.get(guild.id, 0) > time.time():
            return await reply(
                interaction, "🛡️ Le serveur est en **mode protection**. Réessaie dans quelques minutes."
            )

        age = (discord.utils.utcnow() - member.created_at).days
        if age < MIN_ACCOUNT_AGE_DAYS:
            await reply(
                interaction,
                f"🚫 Ton compte Discord est trop récent. Il faut au moins **{MIN_ACCOUNT_AGE_DAYS} jours** "
                "d'ancienneté : reviens un peu plus tard.",
            )
            return await log_event(
                guild, embed("🚫 Vérification refusée", f"{member.mention} : compte de {age} jour(s).", C_ROUGE)
            )

        await interaction.response.defer(ephemeral=True)
        try:
            await member.add_roles(role, reason="Vérification réussie")
            if old and old in member.roles:
                await member.remove_roles(old, reason="Vérification réussie")
        except discord.Forbidden:
            return await reply(
                interaction, "⚠️ Je ne peux pas te donner le rôle. Un admin doit placer mon rôle plus haut."
            )

        pres = get_text(guild, CH_PRESENTATIONS)
        await reply(
            interaction,
            f"🎉 **Bienvenue sur {guild.name} !** Tout le serveur est ouvert."
            + (f" Tu peux te présenter dans {pres.mention}." if pres else ""),
        )

        # L'accueil public part ici, pas à l'arrivée : un raid ne peut pas inonder le salon.
        welcome = get_text(guild, CH_WELCOME)
        if welcome:
            e = embed("🎮  Un nouveau créateur nous rejoint", f"Bienvenue à {member.mention} !")
            e.set_thumbnail(url=member.display_avatar.url)
            try:
                await welcome.send(embed=e)
            except discord.HTTPException:
                pass
        await log_event(guild, embed("✅ Membre vérifié", f"{member.mention} (`{member}`), compte de {age} jours."))


# ======================================================================
#  TICKETS
# ======================================================================

TICKET_TYPES = {
    "aide": {
        "label": "Aide / question", "emoji": "❓", "desc": "Une question sur le serveur",
        "intro": (
            "Pose ta question ici, l'équipe te répond dès que possible.\n\n"
            "Pour une question technique UEFN ou Verse, les salons d'entraide sont souvent plus rapides."
        ),
    },
    "confirme": {
        "label": "Devenir Créateur Confirmé", "emoji": "💎", "desc": "Rôle réservé aux créateurs publiés",
        "intro": (
            "Pour obtenir le rôle **Créateur Confirmé**, envoie :\n"
            "> **1.** Ton pseudo de créateur Epic\n"
            "> **2.** Le ou les codes de tes îles publiées\n"
            "> **3.** Une capture qui montre que l'île est à toi"
        ),
    },
    "collab": {
        "label": "Proposer une collaboration", "emoji": "🤝", "desc": "Projet, recrutement ou partenariat",
        "intro": (
            "Décris ton projet :\n"
            "> **1.** Qui tu cherches (Verse, build, 3D, test…)\n"
            "> **2.** Le projet en quelques lignes\n"
            "> **3.** Les conditions (bénévole, partage, rémunéré)"
        ),
    },
    "signalement": {
        "label": "Signalement", "emoji": "🚨", "desc": "Un problème avec un membre ou un contenu",
        "intro": (
            "Merci de nous prévenir. Indique :\n"
            "> **1.** La personne concernée\n"
            "> **2.** Ce qui s'est passé\n"
            "> **3.** Des captures ou des liens de messages"
        ),
    },
}


def ticket_owner(channel) -> Optional[int]:
    m = re.fullmatch(r"ticket-owner:(\d+)", getattr(channel, "topic", None) or "")
    return int(m.group(1)) if m else None


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.select(
        placeholder="📩 Choisis le motif de ton ticket…", custom_id="frmapping:ticket_select",
        options=[
            discord.SelectOption(label=v["label"], value=k, emoji=v["emoji"], description=v["desc"])
            for k, v in TICKET_TYPES.items()
        ],
    )
    async def open_ticket(self, interaction: discord.Interaction, select: discord.ui.Select):
        guild, member = interaction.guild, interaction.user
        cfg = TICKET_TYPES[select.values[0]]
        await interaction.response.defer(ephemeral=True, thinking=True)

        if member.id in bot.opening:
            return await reply(interaction, "⏳ Ton ticket est déjà en cours de création.")
        bot.opening.add(member.id)
        try:
            existing = next((c for c in guild.text_channels if ticket_owner(c) == member.id), None)
            if existing:
                return await reply(interaction, f"⚠️ Tu as déjà un ticket ouvert : {existing.mention}")
            category = find(guild.categories, CAT_SUPPORT)
            if category is None:
                return await reply(interaction, "⚠️ Catégorie introuvable. Un admin doit relancer `/setup`.")

            admin, modo = get_role(guild, R_ADMIN), get_role(guild, R_MODO)
            access = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True,
                attach_files=True, embed_links=True,
            )
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                guild.me: access,
                member: access,
            }
            overwrites.update({r: access for r in (admin, modo) if r})

            channel = await guild.create_text_channel(
                name=f"{cfg['emoji']}・{select.values[0]}-{member.name}"[:95],
                category=category, overwrites=overwrites,
                topic=f"ticket-owner:{member.id}", reason=f"Ticket ouvert par {member}",
            )

            e = with_logo(embed(f"{cfg['emoji']}  {cfg['label']}", cfg["intro"]), guild)
            e.set_footer(text=f"Ouvert par {member.display_name}", icon_url=member.display_avatar.url)
            team = modo if modo and modo.members else admin
            await channel.send(
                content=" ".join(x.mention for x in (member, team) if x), embed=e, view=TicketControlView(),
                allowed_mentions=discord.AllowedMentions(users=True, roles=True),
            )
            await reply(interaction, f"✅ Ton ticket est ouvert : {channel.mention}")
            await log_event(guild, embed("🎟️ Ticket ouvert", f"**{cfg['label']}** par {member.mention} : {channel.mention}"))
        finally:
            bot.opening.discard(member.id)


class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Prendre en charge", emoji="🙋",
        style=discord.ButtonStyle.primary, custom_id="frmapping:ticket_claim",
    )
    async def claim(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not is_staff(interaction.user):
            return await reply(interaction, "⛔ Réservé au staff.")
        # Vue neuve : modifier self changerait aussi les boutons des autres tickets.
        view = TicketControlView()
        view.claim.disabled = True
        view.claim.label = f"Pris en charge par {interaction.user.display_name}"[:80]
        await interaction.response.edit_message(view=view)
        await interaction.followup.send(
            embed=embed(None, f"🙋 {interaction.user.mention} s'occupe de ce ticket.", C_CLAIR)
        )

    @discord.ui.button(
        label="Fermer", emoji="🔒",
        style=discord.ButtonStyle.danger, custom_id="frmapping:ticket_close",
    )
    async def close(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.send_message(
            embed=embed(None, "⚠️ **Fermer ce ticket ?** Le salon et ses messages seront supprimés.", C_ROUGE),
            view=ConfirmCloseView(),
        )


class ConfirmCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)

    @discord.ui.button(label="Oui, fermer", emoji="✅", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: discord.ui.Button):
        if ticket_owner(interaction.channel) is None:
            return await reply(interaction, "⛔ Ce salon n'est pas un ticket.")
        await interaction.response.edit_message(
            embed=embed(None, "🔒 Fermeture dans 5 secondes…", C_ROUGE), view=None
        )
        await log_event(
            interaction.guild,
            embed("🔒 Ticket fermé", f"`{interaction.channel.name}` fermé par {interaction.user.mention}", C_GRIS),
        )
        await asyncio.sleep(5)
        try:
            await interaction.channel.delete(reason=f"Ticket fermé par {interaction.user}")
        except discord.NotFound:
            pass

    @discord.ui.button(label="Annuler", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.edit_message(embed=embed(None, "Fermeture annulée.", C_GRIS), view=None)


# ======================================================================
#  ARRIVÉES ET DÉPARTS
# ======================================================================


@bot.event
async def on_member_join(member: discord.Member):
    if member.bot:
        return
    guild, now = member.guild, time.time()
    joins = bot.join_log.setdefault(guild.id, deque())
    joins.append(now)
    while now - joins[0] > RAID_JOIN_WINDOW:
        joins.popleft()

    if len(joins) >= RAID_JOIN_COUNT and bot.lockdown.get(guild.id, 0) < now:
        bot.lockdown[guild.id] = now + LOCKDOWN_DURATION
        await log_event(guild, embed(
            "🛡️ Protection anti-raid activée",
            f"{len(joins)} arrivées en {RAID_JOIN_WINDOW} s. Vérification bloquée {LOCKDOWN_DURATION // 60} min.",
            C_ROUGE,
        ))

    role = get_role(guild, R_UNVERIFIED)
    if role:
        try:
            await member.add_roles(role, reason="Nouvelle arrivée")
        except discord.HTTPException as exc:
            log(f"[ARRIVÉE] rôle non attribué : {exc}")
    age = (discord.utils.utcnow() - member.created_at).days
    await log_event(guild, embed("📥 Arrivée", f"{member.mention} (`{member}`), compte de {age} jour(s).", C_CLAIR))


@bot.event
async def on_member_remove(member: discord.Member):
    if member.id != bot.user.id:
        await log_event(member.guild, embed("📤 Départ", f"`{member}` a quitté le serveur.", C_GRIS))


# ======================================================================
#  /setup
# ======================================================================

BASE_PERMS = dict(
    view_channel=True, send_messages=True, read_message_history=True, attach_files=True,
    embed_links=True, add_reactions=True, use_external_emojis=True, use_external_stickers=True,
    use_application_commands=True,  # sans ça, les membres ne voient ni /map ni /playtest
    create_public_threads=True, send_messages_in_threads=True, change_nickname=True,
    connect=True, speak=True, stream=True, use_voice_activation=True, send_voice_messages=True,
)


def role_specs():
    membre = discord.Permissions(**BASE_PERMS)
    modo = discord.Permissions(
        **BASE_PERMS, manage_messages=True, manage_threads=True, moderate_members=True,
        kick_members=True, mute_members=True, move_members=True, create_instant_invite=True,
    )
    return [  # du plus haut au plus bas
        (R_ADMIN, C_ROUGE, discord.Permissions(administrator=True), True),
        (R_MODO, C_ORANGE, modo, True),
        (R_CONFIRME, C_BLEU, membre, True),
        (R_CREATEUR, C_CLAIR, membre, True),
        (R_WORKER, C_ORANGE, discord.Permissions.none(), False),
        (R_UNVERIFIED, C_GRIS, discord.Permissions.none(), False),
    ]


def layout(mode):
    """(catégorie, accès, [(type, nom, accès particulier)])"""
    return [
        ("🔓・ACCÈS", mode["verif"], [("text", CH_VERIF, None)]),
        ("📌・INFORMATIONS", mode["read"], [
            ("text", CH_WELCOME, None), ("text", CH_RULES, None),
            ("text", CH_NEWS, None), ("text", CH_RESSOURCES, None),
        ]),
        ("💬・COMMUNAUTÉ", mode["talk"], [
            ("text", "├🗨️・discussion", None), ("text", CH_PRESENTATIONS, None),
            ("text", "╰🎲・hors-sujet", None),
        ]),
        ("🧩・ENTRAIDE UEFN", mode["talk"], [
            ("text", "├❓・aide-générale", None), ("text", "├🧩・aide-verse", None),
            ("text", "├⚡・optimisation", None), ("text", "╰🎨・assets-et-design", None),
        ]),
        ("🚀・CRÉATIONS", mode["talk"], [
            ("text", CH_MAPS, None), ("text", CH_PLAYTEST, None), ("text", "╰🤝・collaborations", None),
        ]),
        (CAT_SUPPORT, mode["read"], [("text", CH_TICKET, None)]),
        ("🔊・VOCAUX", mode["talk"], [
            ("voice", "├🎙️・Général", None), ("voice", "├💻・Co-working", None), ("voice", "╰🧪・Playtest", None),
        ]),
        ("🏭・L'INDUSTRIE", mode["industrie"], [
            ("voice", "├⚙️・La Salle des Machines", None), ("voice", "├🔥・La Fonderie", None),
            ("voice", "├🔩・L'Atelier", None), ("voice", "├🌙・L'Équipe de Nuit", None),
            ("voice", "├💼・Le Bureau du Patron", None), ("voice", "╰☕・La Pause Café", None),
        ]),
        ("🔐・STAFF", mode["staff"], [
            ("text", CH_STAFF, None), ("text", CH_LOGS, None), ("voice", "╰🔊・Vocal Staff", None),
        ]),
    ]


def panels(guild: discord.Guild, ch):
    """(salon, bannière, embed, vue) pour chaque message permanent."""
    return [
        (CH_VERIF, "acces", embed(
            None,
            f"Bienvenue sur **{guild.name}**, le serveur des créateurs UEFN francophones.\n\n"
            "Clique sur le bouton pour ouvrir tous les salons.\n\n"
            f"> ⏳ Ton compte Discord doit avoir au moins **{MIN_ACCOUNT_AGE_DAYS} jours**\n"
            "> 🎮 Tu reçois automatiquement le rôle **Créateur**",
        ), VerifyView()),
        (CH_WELCOME, "bienvenue", embed(
            f"👋  Bienvenue sur {guild.name}",
            "Ici on crée des maps Fortnite avec UEFN, et on s'entraide.\n\n"
            f"> **1.** Lis le {ch[CH_RULES].mention}\n"
            f"> **2.** Présente-toi dans {ch[CH_PRESENTATIONS].mention}\n"
            f"> **3.** Montre tes maps dans {ch[CH_MAPS].mention} avec `/map`\n"
            f"> **4.** Cherche des testeurs dans {ch[CH_PLAYTEST].mention} avec `/playtest`\n\n"
            f"Une question pour l'équipe ? {ch[CH_TICKET].mention}",
        ), None),
        (CH_RULES, "reglement", embed(
            None,
            "**1. Respect**\nPas d'insultes, de discrimination ni de harcèlement.\n\n"
            "**2. Pas de spam ni de pub**\nNi en salon, ni en message privé. Tes maps vont dans "
            f"{ch[CH_MAPS].mention}.\n\n"
            "**3. Le bon salon**\nLes réponses restent faciles à retrouver pour tout le monde.\n\n"
            "**4. Contenu**\nRien de NSFW ou d'illégal, pas d'assets volés, pas de map copiée.\n\n"
            "**5. Collaborations**\nMettez-vous d'accord par écrit avant de commencer. "
            "Le staff n'arbitre pas les litiges d'argent.\n\n"
            "**6. Discord et Epic**\nLeurs conditions d'utilisation s'appliquent aussi ici.",
        ), None),
        (CH_NEWS, "annonces", embed(
            None, "Événements, nouveautés du serveur et infos UEFN importantes.\n\n"
            "🔔 Active les notifications de ce salon pour ne rien rater.",
        ), None),
        (CH_RESSOURCES, "ressources", embed(
            None,
            "📖 [Documentation UEFN](https://dev.epicgames.com/documentation/fr-fr/fortnite/"
            "discover-the-resources-waiting-for-you-as-a-fortnite-creator)\n"
            "🧩 [Débuter avec Verse](https://dev.epicgames.com/documentation/fr-fr/uefn/"
            "modify-and-run-your-first-verse-program-in-unreal-editor-for-fortnite)\n"
            "📚 [Glossaire Verse](https://dev.epicgames.com/documentation/fr-fr/uefn/verse-glossary)\n"
            "🛠️ [Outils pour développeurs Fortnite](https://www.fortnite.com/developer/tools?lang=fr)\n\n"
            f"Une ressource à ajouter ? Propose-la dans {ch[CH_TICKET].mention}.",
        ), None),
        (CH_MAPS, "maps", embed(
            None, "Tape `/map` : le bot met en forme ta fiche, avec une image si tu veux.\n\n"
            "> 🔁 Une fiche par map, plus une à chaque grosse mise à jour\n"
            "> 💬 Donne un avis aux autres, ils te le rendront",
        ), None),
        (CH_PLAYTEST, "playtest", embed(
            None, "Tape `/playtest` : le bot publie ta session et ouvre un fil pour les retours.\n\n"
            "Réagis avec 👍 pour participer à celle d'un autre.",
        ), None),
        (CH_TICKET, "support", embed(
            None, "Choisis un motif dans le menu : un salon privé s'ouvre avec le staff.\n\n"
            + "\n".join(f"{v['emoji']} **{v['label']}** : {v['desc'].lower()}" for v in TICKET_TYPES.values())
            + "\n\n> 🔒 Visible uniquement par toi et le staff\n> ☝️ Un seul ticket ouvert à la fois",
        ), TicketPanelView()),
        (CH_STAFF, None, embed(
            "🔐  Commandes du staff",
            "`/annonce` publie une annonce\n"
            "`/confirmer` donne le rôle Créateur Confirmé\n"
            "`/add` ajoute quelqu'un au ticket en cours\n"
            "`/clear` supprime des messages\n"
            "`/lockdown` bloque ou débloque la vérification\n"
            "`/setup` répare la structure et met à jour ces messages",
        ), None),
    ]


async def publish_panel(channel, banner, main, view) -> None:
    """Met à jour le message permanent s'il existe déjà, sinon le publie."""
    main.set_footer(text=PANEL_MARK + "communauté UEFN France")
    embeds, files = [main], []
    if banner:
        name = f"banner_{banner}.png"
        files = [discord.File(ASSETS / name, filename=name)]
        top = discord.Embed(colour=main.colour)
        top.set_image(url=f"attachment://{name}")
        embeds = [top, main]

    old = []
    async for msg in channel.history(limit=50, oldest_first=True):
        if msg.author.id == bot.user.id and any(
            (e.footer.text or "").startswith(PANEL_MARK) for e in msg.embeds
        ):
            old.append(msg)
    if old:
        await old[0].edit(embeds=embeds, attachments=files, view=view)
        for extra in old[1:]:
            await extra.delete()
    elif view:
        await channel.send(embeds=embeds, files=files, view=view)
    else:
        await channel.send(embeds=embeds, files=files)


async def build_server(guild: discord.Guild, author: discord.Member) -> None:
    # 1. Rôles
    roles: Dict[str, discord.Role] = {}
    for name, colour, perms, hoist in role_specs():
        role = get_role(guild, name)
        if role is None:
            role = await guild.create_role(
                name=name, colour=discord.Colour(colour), permissions=perms, hoist=hoist, reason="Setup"
            )
        elif role.permissions != perms or role.colour.value != colour or role.hoist != hoist:
            await role.edit(permissions=perms, colour=discord.Colour(colour), hoist=hoist, reason="Setup")
        roles[name] = role
    if roles[R_ADMIN] not in author.roles:
        await author.add_roles(roles[R_ADMIN], reason="A lancé /setup")

    # 2. Accès
    everyone = guild.default_role
    PO = discord.PermissionOverwrite
    hidden = PO(view_channel=False)
    read = PO(view_channel=True, send_messages=False, create_public_threads=False, send_messages_in_threads=False)
    talk = PO(view_channel=True)
    team = PO(view_channel=True, send_messages=True)
    staff = {roles[R_ADMIN]: team, roles[R_MODO]: team}
    mode = {
        # Visible par @everyone : marche aussi si le bot dormait à l'arrivée du membre.
        "verif": {
            everyone: PO(view_channel=True, read_message_history=True, send_messages=False),
            roles[R_CREATEUR]: hidden, **staff,
        },
        "read": {everyone: hidden, roles[R_CREATEUR]: read, roles[R_CONFIRME]: read, **staff},
        "talk": {everyone: hidden, roles[R_CREATEUR]: talk, roles[R_CONFIRME]: talk, **staff},
        "staff": {everyone: hidden, **staff},
        # Le rôle n'a aucune permission : tout est donné ici, donc il marche même sans le rôle Créateur.
        "industrie": {everyone: hidden, roles[R_WORKER]: PO(
            view_channel=True, connect=True, speak=True, stream=True, use_voice_activation=True,
            send_messages=True, read_message_history=True, attach_files=True, embed_links=True,
            add_reactions=True,
        )},
    }

    # 3. Catégories et salons
    ch: Dict[str, discord.abc.GuildChannel] = {}
    for cat_name, access, items in layout(mode):
        cat = find(guild.categories, cat_name)
        if cat is None:
            cat = await guild.create_category(cat_name, overwrites=access, reason="Setup")
        elif cat.overwrites != access:
            await cat.edit(overwrites=access, reason="Setup")
        for kind, name, _ in items:
            pool = guild.text_channels if kind == "text" else guild.voice_channels
            channel = find(pool, name)
            if channel is None:
                create = guild.create_text_channel if kind == "text" else guild.create_voice_channel
                channel = await create(name, category=cat, overwrites=access, reason="Setup")
            elif channel.overwrites != access or channel.category_id != cat.id:
                await channel.edit(category=cat, overwrites=access, reason="Setup")
            ch[name] = channel

    # 4. Messages, puis seulement ensuite fermeture de @everyone
    for name, banner, main, view in panels(guild, ch):
        await publish_panel(ch[name], banner, main, view)
    if everyone.permissions.value != 0:
        await everyone.edit(permissions=discord.Permissions.none(), reason="Setup : accès par rôle")

    # 5. Logo du serveur, sans écraser une icône existante
    if guild.icon is None:
        await guild.edit(icon=(ASSETS / "logo.png").read_bytes(), reason="Setup")


@bot.tree.command(name="setup", description="Crée ou répare tout le serveur : rôles, salons, messages.")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
@app_commands.guild_only()
async def setup_cmd(interaction: discord.Interaction):
    guild = interaction.guild
    if not guild.me.guild_permissions.administrator:
        return await reply(
            interaction, f"⚠️ Il me manque la permission **Administrateur**. Réinvite-moi : {invite_url()}"
        )
    high = [r.name for r in (get_role(guild, n[0]) for n in role_specs()) if r and r >= guild.me.top_role]
    if high:
        return await reply(
            interaction,
            f"⚠️ Dans *Paramètres → Rôles*, place mon rôle au-dessus de : {', '.join(high)}. Puis relance `/setup`.",
        )
    if guild.id in bot.building:
        return await reply(interaction, "⏳ Une installation est déjà en cours.")

    bot.building.add(guild.id)
    try:
        await reply(interaction, "⚙️ Je construis le serveur, ça prend environ une minute…")
        await build_server(guild, interaction.user)
        await reply(
            interaction,
            "✅ **Serveur prêt.** Tu as reçu le rôle Admin.\n"
            f"Les membres déjà présents doivent cliquer sur le bouton de {get_text(guild, CH_VERIF).mention}.",
        )
    finally:
        bot.building.discard(guild.id)


# ======================================================================
#  COMMANDES DE LA COMMUNAUTÉ
# ======================================================================


def clean_code(raw: str) -> Optional[str]:
    digits = re.sub(r"[\s-]", "", raw)
    return f"{digits[:4]}-{digits[4:8]}-{digits[8:]}" if re.fullmatch(r"[0-9]{12}", digits) else None


BAD_CODE = "⚠️ Un code d'île contient 12 chiffres, par exemple `1234-5678-9012`."


@bot.tree.command(name="map", description="Publie la fiche de ta map dans le salon vos-maps.")
@app_commands.describe(
    nom="Nom de la map", code="Code de l'île (1234-5678-9012)", description="En une ou deux phrases",
    genre="Box Fight, Tycoon, Deathrun…", image="Miniature ou capture",
)
@app_commands.guild_only()
async def map_cmd(
    interaction: discord.Interaction,
    nom: app_commands.Range[str, 1, 100],
    code: str,
    description: app_commands.Range[str, 1, 1000],
    genre: Optional[app_commands.Range[str, 1, 50]] = None,
    image: Optional[discord.Attachment] = None,
):
    island = clean_code(code)
    channel = get_text(interaction.guild, CH_MAPS)
    if island is None:
        return await reply(interaction, BAD_CODE)
    if channel is None:
        return await reply(interaction, "⚠️ Salon introuvable. Un admin doit relancer `/setup`.")
    if not channel.permissions_for(interaction.user).send_messages:
        return await reply(interaction, "⛔ Tu dois d'abord passer la vérification.")
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
    kind = ext.get((image.content_type or "").split(";")[0]) if image else None
    if image and (kind is None or image.size > 8_000_000):
        return await reply(interaction, "⚠️ L'image doit être en PNG, JPG, WEBP ou GIF, et faire moins de 8 Mo.")

    await interaction.response.defer(ephemeral=True)
    e = embed(f"🗺️  {nom}", description)
    e.add_field(name="Code de l'île", value=f"```{island}```", inline=False)
    if genre:
        e.add_field(name="Genre", value=genre)
    e.set_author(name=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)
    files = []
    if image:
        # Renvoyée par le bot : le lien d'origine d'une pièce jointe expire.
        files = [await image.to_file(filename=f"map.{kind}")]
        e.set_image(url=f"attachment://map.{kind}")
    else:
        with_logo(e, interaction.guild)
    msg = await channel.send(embed=e, files=files)
    await msg.add_reaction("🔥")
    await reply(interaction, f"✅ Fiche publiée : {msg.jump_url}")


@bot.tree.command(name="playtest", description="Cherche des testeurs pour ta map.")
@app_commands.describe(
    nom="Nom de la map", code="Code de l'île (1234-5678-9012)", quand="Maintenant, ce soir 21h…",
    joueurs="Nombre de joueurs voulu", retour="Ce sur quoi tu veux un avis",
)
@app_commands.guild_only()
async def playtest_cmd(
    interaction: discord.Interaction,
    nom: app_commands.Range[str, 1, 80],
    code: str,
    quand: app_commands.Range[str, 1, 100],
    joueurs: Optional[app_commands.Range[int, 1, 100]] = None,
    retour: Optional[app_commands.Range[str, 1, 500]] = None,
):
    island = clean_code(code)
    channel = get_text(interaction.guild, CH_PLAYTEST)
    if island is None:
        return await reply(interaction, BAD_CODE)
    if channel is None:
        return await reply(interaction, "⚠️ Salon introuvable. Un admin doit relancer `/setup`.")
    if not channel.permissions_for(interaction.user).send_messages:
        return await reply(interaction, "⛔ Tu dois d'abord passer la vérification.")

    await interaction.response.defer(ephemeral=True)
    e = with_logo(embed(f"🧪  Playtest : {nom}", "Réagis avec 👍 si tu participes.", C_ROUGE), interaction.guild)
    e.add_field(name="Quand", value=quand)
    if joueurs:
        e.add_field(name="Joueurs", value=str(joueurs))
    e.add_field(name="Code de l'île", value=f"```{island}```", inline=False)
    if retour:
        e.add_field(name="Avis recherché", value=retour, inline=False)
    e.set_author(name=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)
    msg = await channel.send(embed=e)
    await msg.add_reaction("👍")
    await msg.create_thread(name=f"Retours : {nom}"[:100])
    await reply(interaction, f"✅ Session publiée : {msg.jump_url}")


# ======================================================================
#  COMMANDES DU STAFF
# ======================================================================


def staff_only():
    async def check(interaction: discord.Interaction) -> bool:
        if is_staff(interaction.user):
            return True
        raise app_commands.CheckFailure()
    return app_commands.check(check)


@bot.tree.command(name="annonce", description="Publie une annonce dans le salon annonces.")
@app_commands.describe(titre="Titre", message="Écris \\n pour aller à la ligne", ping="Prévenir tout le monde")
@app_commands.default_permissions(manage_messages=True)
@staff_only()
@app_commands.guild_only()
async def annonce_cmd(
    interaction: discord.Interaction,
    titre: app_commands.Range[str, 1, 200],
    message: app_commands.Range[str, 1, 3500],
    ping: bool = False,
):
    channel = get_text(interaction.guild, CH_NEWS)
    if channel is None:
        return await reply(interaction, "⚠️ Salon introuvable. Un admin doit relancer `/setup`.")
    await interaction.response.defer(ephemeral=True)
    e = with_logo(embed(f"📣  {titre}", message.replace("\\n", "\n")), interaction.guild)
    e.set_footer(text=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)
    e.timestamp = discord.utils.utcnow()
    msg = await channel.send(
        content="@everyone" if ping else None, embed=e,
        allowed_mentions=discord.AllowedMentions(everyone=ping),
    )
    await reply(interaction, f"✅ Annonce publiée : {msg.jump_url}")


@bot.tree.command(name="confirmer", description="Donne le rôle Créateur Confirmé à un membre.")
@app_commands.default_permissions(manage_messages=True)
@staff_only()
@app_commands.guild_only()
async def confirmer_cmd(interaction: discord.Interaction, membre: discord.Member):
    role = get_role(interaction.guild, R_CONFIRME)
    if role is None:
        return await reply(interaction, "⚠️ Rôle introuvable. Un admin doit relancer `/setup`.")
    await membre.add_roles(role, reason=f"Confirmé par {interaction.user}")
    await interaction.response.send_message(
        embed=embed(None, f"💎 {membre.mention} est maintenant **Créateur Confirmé** !")
    )


@bot.tree.command(name="add", description="Ajoute un membre au ticket en cours.")
@app_commands.default_permissions(manage_messages=True)
@staff_only()
@app_commands.guild_only()
async def add_cmd(interaction: discord.Interaction, membre: discord.Member):
    if ticket_owner(interaction.channel) is None:
        return await reply(interaction, "⛔ À utiliser dans un ticket.")
    await interaction.channel.set_permissions(
        membre, view_channel=True, send_messages=True, read_message_history=True, attach_files=True
    )
    await interaction.response.send_message(f"✅ {membre.mention} a été ajouté au ticket.")


@bot.tree.command(name="clear", description="Supprime les derniers messages du salon.")
@app_commands.default_permissions(manage_messages=True)
@app_commands.checks.has_permissions(manage_messages=True)
@app_commands.guild_only()
async def clear_cmd(interaction: discord.Interaction, nombre: app_commands.Range[int, 1, 100]):
    await interaction.response.defer(ephemeral=True)
    # Les messages permanents de /setup sont épargnés.
    done = await interaction.channel.purge(
        limit=nombre,
        check=lambda m: not (m.author.id == bot.user.id
                             and any((e.footer.text or "").startswith(PANEL_MARK) for e in m.embeds)),
    )
    await reply(interaction, f"✅ {len(done)} message(s) supprimé(s).")


@bot.tree.command(name="lockdown", description="Bloque ou débloque la vérification des nouveaux.")
@app_commands.default_permissions(manage_messages=True)
@staff_only()
@app_commands.guild_only()
async def lockdown_cmd(interaction: discord.Interaction):
    gid, now = interaction.guild.id, time.time()
    if bot.lockdown.get(gid, 0) > now:
        bot.lockdown[gid] = 0
        return await reply(interaction, "🔓 Protection désactivée.")
    bot.lockdown[gid] = now + LOCKDOWN_DURATION
    await reply(interaction, f"🛡️ Vérification bloquée pendant {LOCKDOWN_DURATION // 60} minutes.")


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.CheckFailure):
        text = "⛔ Tu n'as pas la permission d'utiliser cette commande."
    else:
        cause = getattr(error, "original", error)
        log("[ERREUR]", "".join(traceback.format_exception(cause)))
        text = f"⚠️ Erreur : `{str(cause)[:300] or type(cause).__name__}`"
    try:
        await reply(interaction, text)
    except discord.HTTPException:
        pass


# ======================================================================
#  PAGE WEB (pour Render et le ping toutes les 5 minutes)
# ======================================================================


class KeepAlive(BaseHTTPRequestHandler):
    def do_GET(self, body: bool = True):
        state = "en ligne" if bot.is_ready() else "démarrage" if TOKEN else "en attente du token"
        data = f"{BOT_NAME} : {state}".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if body:
            self.wfile.write(data)

    def do_HEAD(self):
        self.do_GET(body=False)

    def log_message(self, *args):
        pass


def main() -> None:
    port = int(os.getenv("PORT", "10000"))
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", port), KeepAlive).serve_forever, daemon=True).start()
    log(f"→ Page web ouverte sur le port {port}")
    if not TOKEN:
        # Render redémarre le service dès que la variable est ajoutée.
        log("⏳ En attente : ajoute la variable DISCORD_BOT_TOKEN dans Render → Environment.")
        threading.Event().wait()
    try:
        bot.run(TOKEN)
    except discord.LoginFailure:
        raise SystemExit("❌ Token refusé par Discord : régénère-le et recolle-le dans Render.")
    except discord.PrivilegedIntentsRequired:
        raise SystemExit("❌ Portail Discord → Bot → active « Server Members Intent », puis redéploie.")


if __name__ == "__main__":
    main()
