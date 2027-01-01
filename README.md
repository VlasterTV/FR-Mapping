# FR Mapping

Bot Discord de la communauté UEFN France : `/setup` crée les rôles, les salons, les permissions et les messages.

La catégorie **L'INDUSTRIE** (vocaux) est invisible, sauf pour le rôle **🏭 French Worker**, que tu donnes à la main, et pour les admins.

## 1. Discord

1. [Portail développeur](https://discord.com/developers/applications) → **New Application** → `FR Mapping`.
2. Onglet **Bot** → active **Server Members Intent** → **Save Changes**.
3. Même onglet → **Reset Token** → **Copy**. Ne le partage avec personne et ne le mets jamais dans ce repo.

## 2. Render (gratuit)

1. Ouvre [ce lien](https://render.com/deploy?repo=https://github.com/VlasterTV/FR-Mapping).
2. Colle le token dans `DISCORD_BOT_TOKEN`, puis valide.

À la main : **New → Web Service**, plan **Free**, build `pip install -r requirements.txt`, start `python bot.py`, variable `DISCORD_BOT_TOKEN`.

Les 750 heures gratuites par mois sont partagées entre tous les services d'un même espace Render : cela couvre un seul bot allumé en permanence.

## 3. Ping toutes les 5 minutes

Render endort un service gratuit après 15 minutes sans visite.
[UptimeRobot](https://dashboard.uptimerobot.com) → **New monitor** → **Keyword** → l'adresse `https://….onrender.com` du service → mot-clé `FR Mapping` → **Start incident when keyword does not exist** → **5 minutes**.

Ne prends pas le type HTTP(s) : en gratuit il envoie des requêtes `HEAD`, et elles n'ont pas réveillé le service quand il s'est arrêté.

## 4. Inviter et installer

1. Dans les logs Render, ouvre la ligne **Lien d'invitation** et choisis ton serveur.
2. Sur Discord, tape `/setup`.

Tu peux relancer `/setup` quand tu veux : il répare ce qui manque sans créer de doublons.

## Commandes

| Commande | Pour qui |
|---|---|
| `/map`, `/playtest` | membres vérifiés |
| `/annonce`, `/confirmer`, `/add`, `/clear`, `/lockdown` | staff |
| `/setup` | administrateurs |
