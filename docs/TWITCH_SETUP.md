# Twitch integration setup

SpryteAI uses one Twitch developer application and one shared SpryteAI Twitch bot identity. Each Discord community can authorize its own broadcaster and receives separate EventSub connections and configuration.

## Deployment credentials

Register the Twitch application with this callback unless TWITCH_REDIRECT_URI is changed in the bot environment:

~~~text
http://localhost:8765/twitch/callback
~~~

Set the deployment credentials in the bot's local environment:

~~~dotenv
TWITCH_CLIENT_ID=your_client_id
TWITCH_CLIENT_SECRET=your_client_secret
TWITCH_REDIRECT_URI=http://localhost:8765/twitch/callback
~~~

Never place the Client Secret or OAuth access/refresh tokens in community configuration.

## Authorize the shared bot account

The deployment owner runs /twitch authorize account:bot and signs into the separate Twitch account used by SpryteAI chat.

Required bot scopes:

~~~text
user:read:chat
user:write:chat
user:bot
~~~

## Authorize each broadcaster

A Discord Administrator in each community runs /twitch authorize account:broadcaster and signs into that community's broadcaster Twitch account. The token is stored as broadcaster:<community_id> and is bound to that community.

Broadcaster scopes:

~~~text
channel:bot
channel:manage:broadcast
channel:read:subscriptions
bits:read
channel:manage:redemptions
moderator:read:followers
moderator:manage:announcements
moderator:manage:shoutouts
moderator:manage:banned_users
channel:manage:polls
clips:edit
~~~

Check the current community with /twitch status and reconnect with /twitch reconnect.

## Discord commands

~~~text
/twitch status
/twitch authorize
/twitch reconnect
/twitch say
/twitch title
/twitch game
/twitch announcement
/twitch shoutout
/twitch clip
/twitch poll
/twitch timeout
/twitch ban
/twitch unban
/twitch link
/twitch unlink
/twitch syncroles
~~~

Community-management commands require Discord Administrator permission; the deployment owner also has access. Linking and unlinking are available to members for their own identity.

## Twitch chat commands

~~~text
!commands
!discord
!socials
!uptime
!followage
!lurk
!link CODE
!catch <pokemon name>
!pokemon
!list
!dex
~~~

Broadcasters and moderators can also use:

~~~text
!title <title>
!game <category>
!so <streamer>
!clip
~~~

The command prefix and static replies come from that community's merged twitch.chat configuration.

## Account linking and Pokécord

A Discord member runs /twitch link and enters the returned one-time code in the bound Twitch channel with !link CODE. Codes are community-bound. If the Twitch viewer caught Pokémon before linking, SpryteAI merges that Twitch-only player into the Discord player and preserves game data.

Twitch chat cannot render Discord spawn attachments, so wild-Pokémon announcements include official artwork links by default. A community can disable those links through /community config-set path:twitch.chat.pokecord_image_links value:false. Discord and Twitch catch attempts use the same active spawn and capture lock.

Administrators can override safe settings, for example:

~~~text
/community config-set path:twitch.chat.prefix value:"?"
/community config-set path:twitch.discord.announce_subs value:true
/community config-set path:twitch.discord.announce_follows value:false
/community feature feature:twitch enabled:false
~~~

## Token storage

OAuth tokens remain in the deployment's git-ignored token store. Keys are bot and broadcaster:<community_id>. A legacy broadcaster token is migrated to the first eligible community when possible.
