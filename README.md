# Leistungsbot

[![unittests](https://github.com/SharedShithosting/Leistungsbot/actions/workflows/unittests.yml/badge.svg)](https://github.com/SharedShithosting/Leistungsbot/actions/workflows/unittests.yml)
[![integrationtests](https://github.com/SharedShithosting/Leistungsbot/actions/workflows/integrationtests.yml/badge.svg)](https://github.com/SharedShithosting/Leistungsbot/actions/workflows/integrationtests.yml)
[![tests](https://sharedshithosting.github.io/Leistungsbot/reports/badges/tests-badge.svg)](https://sharedshithosting.github.io/Leistungsbot/reports.html)
[![coverage](https://sharedshithosting.github.io/Leistungsbot/reports/badges/coverage-badge.svg)](https://sharedshithosting.github.io/Leistungsbot/reports/coverage/)
[![Docker Image CI](https://github.com/SharedShithosting/Leistungsbot/actions/workflows/docker-image.yml/badge.svg)](https://github.com/SharedShithosting/Leistungsbot/actions/workflows/docker-image.yml)
[![pre-commit.ci status](https://results.pre-commit.ci/badge/github/SharedShithosting/Leistungsbot/main.svg)](https://results.pre-commit.ci/latest/github/SharedShithosting/Leistungsbot/main)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

A telegram bot that organises a *leistungstag*: one group chat, one pub, one
poll asking who is coming. It looks the pub up on google places so nobody has
to type an address, keeps the guest list in a database, and remembers where
the group has already been so the next suggestion can be somewhere new.

Written for one chat in particular, in dialect, and it shows.


## What it does

A leistungstag has a short life, and a command for every step of it:

* an admin runs `/leistungspoll`, picks a location and a date. The bot
  searches google places, shows what it found and asks for a yes before it
  publishes anything.
* the poll goes to the leistungschat, pinned, and the leistungstag is written
  to the database with the location, the date and the poll it belongs to.
* `/sendreminder` nudges the chat, `/switcheroo` moves the evening to another
  pub, `/closepoll` ends it and `/purge` deletes it entirely.
* afterwards `/rate_location` records what the pub was worth and `/history`
  looks back at what has already happened.
* the morning after, the admin chat is asked who said yes and did not show up
  (`/noshow` does the same by hand). In the afternoon whoever was there is
  asked for a rating.
* `/statistik` adds it all up - how many leistungstage, the best rated pubs
  and how many people said they would come. `/statistik 2026` does it for one
  year.

Three kinds of leistungstag exist - the normal one, the *konkurrenz* poll and
the *zusatz* poll - which is what `/konkurrenzpoll` and `/zusatzpoll` create.
A fourth one comes once a year: `/jahrespoll` asks the chat which location of
the year was the best, `/close_jahrespoll` counts, and the winner hosts the
*Jahresleistungstag*. With more than ten locations the best rated ones are in
the poll.

Locations are a list of their own: `/add_location` puts a pub forward,
`/show_locations` is everything nobody has been to yet, `/remove_location`
takes one back off the list. Everybody can vote for the ones they want to go
to, and a new poll starts with a few suggestions: the most wanted, the closest
to the last one and the one that has waited longest. Once a month the bot asks
google which of them have closed for good and stops offering those.
`/suche` answers whether the group has been somewhere.

A scheduler does the routine part without being asked - a reminder at noon,
the reservation message on monday, closing the previous poll at seven, and a
copy of the database to the backup chat on sunday morning.

`/help` lists the commands the sender is actually allowed to run: public,
admin of the leistungschat, or one of the `owner_ids` from the config.
`leistungsbot/Commands.py` is where that list lives, and it is the same list
telegram is given for its command menu. The admin commands are only in the
menu of admins: in the leistungschat, in the admin group, and in their
private chat with the bot. Somebody who became an admin, or stopped being
one, while the bot was running gets the right private menu by sending it
`/start` or `/help`.


### Votes

Every answer to a leistungstag's poll is written to the database, the yes and
the no, and a retracted one is taken out again. Telegram only reports a vote
while it happens, so there is nothing to catch up on: polls published before
the bot learned this stay without votes, including one that is still open
during the upgrade. A vote in the name of a channel or by an anonymous admin
does not say who it was, so it is not counted.

What is counted is who *said* they were coming, unless an admin corrected it
with `/noshow`. Names are only listed in the
leistungschat itself, anybody asking from somewhere else gets the numbers.

Once the bot knows who votes, its reminders name only the members who have not
yet, and there is none when everybody has. `/leaderboard` turns attendance,
ratings and suggestions into points; the rules are in
`leistungsbot/leistungs_punkte.py`.


### Ratings

A location is rated in a private chat, by several criteria in one message, and
everybody can leave some out. The overall rating is the mean of them, and it
is what the website, the calendar and the rankings go by. What is rated is the
list `rating_criteria`. Ratings from before there were criteria count as
overall ones.


### Photos, quotes and looking back

Every leistungstag has two official photos: the group and the cook's
signature. The bot asks the admin group for them at nine in the evening and
once more the day after. An admin sends them to the bot in private, or as an
answer to that message, and the bot posts them in the leistungschat.

Whatever people post in the leistungschat on the day, and until noon of the
next one (`evening_ends`), is collected into an album that `/album 12` or the
button in `/history` shows. `/vergiss` as a reply takes a photo out again. For
this the bot has to see the messages of the group, which it does as an admin.
Only what telegram needs to send a photo again is stored, not the photo.

`/zitat` as a reply saves what somebody said, without one it shows a random
quote, and `/zitate 12` shows those of one leistungstag.

`/slideshow 2026` makes a pdf about a year, out of all of this and of the
numbers of `/statistik`. With `slideshow_day` it also goes to the
leistungschat once a year. The image has [Marp](https://marp.app/) and a
browser for it. Without them, the slideshow is sent as Markdown.

`/statistik` draws its map with the Maps Static API of google, if that is
enabled for the key, and without streets otherwise.


### Sharing a location

`@<bot> <name>` in any chat finds a location and shares it as a card with a
map, with the visits and the rating; without a name it offers the latest ones.
Only people in the leistungschat get results. It has to be switched on once:
send [@BotFather](https://telegram.me/BotFather) `/setinline`.


### Membership fees

`membership_fee` is the fee in euros per year. The Kassier, the deputy and the
admins record with `/bezahlt` who has paid: as a reply to somebody, or from a
list, in private or in the admin group. `/bezahlt Alma 10` is for a part of
it, `/bezahlt 2025` for another year. `/kassa` shows who has paid, and
everybody sees their own fee with `/meinbeitrag` in private. The name
is the one telegram shows, the bot does not know usernames. With `fee_reminder: true`
the bot writes to those who owe something on the first of every month but
january, as far as they have ever written to it.


### Members

Whoever votes or rates becomes a member. Rating, voting on the list
and adding to it is for people in the leistungschat. `/mitglied` as a reply to somebody's
message adds them by hand, and `/mitglieder` lists everybody and is where an
admin marks who has left. `/vorstand` shows who holds which office and
`/set_vorstand` changes it.

Anybody can write to the admins: `/kontakt` in a private chat with the bot
passes the next message on to the admin group, at most three per person and
hour. `https://t.me/<bot>?start=kontakt` starts that directly, and is what the
website links to.

`/beitreten`, also in a private chat, is how somebody applies to become a
member; `https://t.me/<bot>?start=beitreten` starts it directly. The
application is posted in the admin group, where the admins of the leistungschat
vote on it. It takes more than half of those who are in the admin group, bots
not counted, and it is turned down once that is out of reach. `/antraege`
posts the undecided ones again, and after 30 days the applicant may replace
one. Applications, votes and outcomes are kept in the tables `applications`
and `application_votes`.

A bot cannot add anybody to a group, so an approved applicant gets a link to
ask for admission, and the bot lets them in when they do. It works for nobody
else. They are listed in `/mitglieder` once they are in. Whoever was turned
down can apply again after 30 days, and an approval nobody used ends after the
same time. For this the bot has to be an admin of the leistungschat with the
right to invite users, and with the right to ban users to let somebody back in
who was removed. It should be an admin of the admin group too, telegram may not
tell it who is in there otherwise.

What the admins do is written down, `/adminlog` shows the latest entries.


### The app

With `webapp_url` set there is also a page inside telegram, behind the menu
button of the private chat with the bot and behind `/app`. Everybody gets the
next leistungstag, the history, the wish list and the statistics. Names,
photos and quotes are only for the people in the leistungschat, and so are
rating, voting and adding a location. The admins of the leistungschat can also
do there what otherwise takes a command: start, close and delete a poll, send
a reminder, move a leistungstag, say who was there, look after the fees and
the locations, send a message or a backup, and read the log. The chat commands
stay.

Telegram only opens an https address, so this needs a reverse proxy that has a
certificate and passes everything on to port 8080 (`web_port`) of the bot:

1. Publish the port to the proxy, see the commented lines in
   `docker-compose.yml`.
2. Set `webapp_url` to the address, for example `https://app.example.com`, and
   `web_proxies: 1`. The latter says how many proxies there are, so that the
   bot can tell the visitors from the proxy.
3. Restart the bot. It sets up the menu button by itself.

Outside of docker the bot only listens on `127.0.0.1`, `web_host` changes
that. Every request is checked: it needs the signature telegram gives to
whoever opens the app, which is good for twelve hours, and the admin part asks
telegram whether that person is an admin. Somebody in the testing mode can look
but not change anything, because nothing in the app is a test.


### The owner console

With `webapp_url` and `owner_ids` set, `/owner` at the same address is a page
for whoever runs the bot, in any browser. It shows everybody the bot knows,
the groups it is in, the admin log, its state and the jobs of the scheduler,
and has the database as a download.

It is also where somebody can be made an admin for the bot, or stop being one,
whatever they are in the leistungschat. That goes for the commands, the
buttons and the app, not for telegram itself.

Logging in works with telegram's login button. Before the first time,
@BotFather has to know the address: `/setdomain`, then the bot, then the
domain from `webapp_url`. A login lasts two hours and ends when the bot
restarts. `console_networks` says from which networks the page can be opened,
which needs the right `web_proxies`. What the console changes is in the admin
log, and so is every login.

### Groups

The bot only stays in chats it is meant to be in: the ones from the
configuration, and those an owner has allowed. An owner allows one by adding
the bot there, or in the console. Added anywhere else it leaves again and
tells the owners. With `group_mode: blacklist` it stays everywhere except
where an owner has blocked it. Groups it was in before it knew these rules are
left alone, until one of them is turned into a supergroup, which looks like a
new one. Telegram does not list them, so blocking one of those in the
console takes its id.

An owner has to have written to the bot once, or it cannot tell them anything.
Then the dev chat hears of it.

### Trying things out

`/testmodus` in a private chat with the bot lets an admin try things out
without anybody noticing, and ends it again. Until then that chat works on a
copy of the database and without the calendar. What the bot would send to
another chat or person arrives in the private chat instead, below a line that
says where it would have gone. A poll published that way can be voted on and
closed like a real one. Messages that are really in the other chats are left
alone, the bot only says what would happen to them.

Everybody else, the groups and the scheduler go on as usual meanwhile. What
was tried out is gone when the mode ends, and its buttons stop working. The
mode stays on when the bot restarts. Only the polls sent before that can no
longer be voted on or closed.

It cannot show what depends on telegram or on other people: whether the bot
has the rights it needs in a group, invite links, and votes by several people.
What the scheduler sends cannot be tried out this way either.


## Running it

The container is the intended way. It needs a config file and a volume for
the database:

```bash
cp BotConfig.example BotConfig.yml   # then fill it in, see below
docker compose up -d
```

Or from PyPI, if you would rather run it next to something else:

```bash
pip install leistungsbot
LEISTUNGSBOT_CONFIG_FILE=BotConfig.yml leistungsbot
```

You can also run `LEISTUNGSBOT_CONFIG_FILE=BotConfig.yml python -m leistungsbot`,
including from a source checkout.


## Configuration

`BotConfig.example` is a complete file with fake values in it. The keys that
have to be set:

| key | what it is |
| --- | --- |
| `bot_token` | the token [@BotFather](https://telegram.me/BotFather) gives you |
| `api_hash`, `api_id` | from <https://my.telegram.org> |
| `google` | a google places api key |
| `leistungschat_id` | the chat the polls are published in |
| `leistungsadmin_id` | the admin chat |
| `chat_id` | where errors are reported |
| `owner_ids` | the telegram user ids of whoever runs the bot, for the maintenance commands and the [owner console](#the-owner-console) |
| `usernames` | deprecated, the same by name while there are no `owner_ids`. Somebody else can get hold of a name |
| `group_mode` | optional, `whitelist` (default) or `blacklist`, see [Groups](#groups) |
| `console_networks` | optional, see [The owner console](#the-owner-console) |
| `sqlite.path` | the database file, `/data/leistungs_db.sqlite` in the image |
| `reservation_margin` | optional, seats to reserve on top of the yes votes |
| `membership_fee`, `fee_reminder` | optional, see [Membership fees](#membership-fees) |
| `rating_criteria` | optional, see [Ratings](#ratings) |
| `evening_ends`, `slideshow_day` | optional, see [above](#photos-quotes-and-looking-back) |
| `webapp_url`, `web_host`, `web_port`, `web_proxies` | optional, see [The app](#the-app) |
| `backupchat_id` | optional, where `/backup` sends the database |
| `calendar` | optional, see below |

Every key can also come from the environment, prefixed and with `__` for the
nesting - `LEISTUNGSBOT_BOT_TOKEN`, `LEISTUNGSBOT_SQLITE__PATH`.
`LEISTUNGSBOT_CONFIG_FILE` says which file to read; without it the config is
looked for in the platform's usual place. A handful of the keys have command
line flags as well, `python -m leistungsbot --help` lists them.


Times are those of the machine, which in a container is UTC unless the
environment variable `TZ` says otherwise. `docker-compose.yml` sets it to
`Europe/Vienna`.


### When it hangs

The bot watches itself: when the loop that talks to telegram or the scheduler
has not moved for ten minutes it reports that to `chat_id` and exits, and
`restart: always` brings it back. `docker ps` shows the same as the
container's health.


## Development

```bash
poetry install --with=dev
poetry run pytest
poetry run pre-commit install
```

`tests/` is mocked end to end - no database, no google, no telegram - which
is the suite `unittests.yml` runs on every pull request, on 3.11 and 3.14.
`integrationtests.yml` is the one that talks to the real services, so it
waits for an environment approval first. Both hold every file to 75%
coverage rather than the project as a whole: `tools/check_coverage.py` is
what fails a module that has no tests at all.

The [coverage report] is published on every push to main, next to the junit
xml and the ruff output - see
<https://sharedshithosting.github.io/Leistungsbot/reports.html>. Badges lag
by up to ten minutes: github serves README images through a cache.

[coverage report]: https://sharedshithosting.github.io/Leistungsbot/reports/coverage/


### Development database

The bot needs a database with something in it before most commands do
anything interesting. `tools/seed_dev_db.py` builds one full of invented
data - pubs that do not exist, telegram ids far below the range telegram
issues, and leistungstage spread around today so `/history`,
`/sendreminder` and the scheduler's reminder window all have something to
find:

```bash
python tools/seed_dev_db.py
LEISTUNGSBOT_SQLITE__PATH=$PWD/leistungs_db.dev.sqlite python -m leistungsbot
```

The same seed always produces the same database, so `--seed 7` gives a
different but equally repeatable set.

To look inside it, `docker compose --profile dev up` starts a SQLite
browser on <https://localhost:3001>.


## Calendar

The bot can keep a calendar in step with the leistungstage: publishing one
creates an entry, closing the poll, moving it to another location or rating
that location updates the entry, and purging it takes the entry away again. It
hangs off the database rather than off the commands, so the scheduler closing a
poll on its own counts too.

An entry carries the average rating of its location. If the calendar is public
so are the ratings, which is where the website gets its list of the best pubs.

At every start the bot also walks the whole `leistungstag` table into the
calendar, oldest first and in a background thread. That is what gets the
leistungstage that predate the calendar in there, and it is safe to
repeat - an entry is identified by the leistungstag it belongs to, so it
is written over rather than duplicated. It reads the calendar once and
then writes only what is missing or says something else, so the usual
start costs a single request. The writes that are left are paced -
google answers a burst of them with "Rate Limit Exceeded" - and five
refusals in a row leave the rest for the next start.

Off unless configured, which is the `calendar` section:

```yaml
calendar:
  provider: "google"
  calendar_id: "abc123@group.calendar.google.com"
  credentials: "/data/google-service-account.json"
  timezone: "Europe/Vienna"
```

`timezone` may be left out, in which case the container's `TZ` decides and
`Europe/Vienna` is the last word. Times go into the calendar as wall clock
plus that zone, so a leistungstag stays at seven in the evening across a
daylight saving change.

`credentials` is the json key of a google [service account] - a bot has
nobody to click through a consent screen. The service account cannot make a
calendar for itself, so make one and share it with the account's email
address as "make changes to events".

Google is the only provider so far. `leistungsbot/leistungs_calendar.py` is
the part that does not know that: a second one is a `Calendar` subclass and
a line in `from_config`.

[service account]: https://cloud.google.com/iam/docs/service-account-overview


## License

Beerware, revision 42. See [LICENSE.md](LICENSE.md).
