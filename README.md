# GameKeeper

A personal game launcher for Windows with its own achievement system, built
for keeping a game collection playable and tracked without depending on a
store client.

- **Library**: add games one at a time by picking their folder. GameKeeper
  finds the right `.exe` and skips installers, crash handlers and redistributables.
- **Collections**: make your own lists (Retro, Emulated, Backlog...). A game
  can be in several. The sidebar groups your games like Steam: Favorites, each
  collection, then Uncategorized, each with a +/- to expand or collapse it.
  Click a group's name to show just that group.
- **Ratings and reviews**: rate games out of 10 stars, half stars included, and write your thoughts.
- **Playtime**: tracked like Steam does, per game, saved every minute so a
  crash doesn't lose it. Your existing Steam playtime can be imported.
- **Achievements**: pulled from Steam for a game when you choose to (e.g. when
  you start a new playthrough). Unlocks pop up over the game, with icons,
  unlock dates and global rarity.
- **Retro and Android games**: ROMs run through the emulators you already use
  (Dolphin, PCSX2, DuckStation, PPSSPP...), with box art and achievements from
  RetroAchievements. Android games open in BlueStacks, LDPlayer or MuMu Player.

## Getting started

1. Install [Python 3.11+](https://www.python.org/downloads/). Tick "Add python.exe to PATH".
2. In this folder, run:

   ```bash
   py -m pip install -r requirements.txt
   ```

3. Start it with `py main.py`, or double-click `GameKeeper.bat`.
4. On first start GameKeeper offers to put a shortcut on your desktop. After
   that, just double-click the shortcut. You can also create desktop and
   Start menu shortcuts any time in **Settings → Shortcuts**.

If `python` or `py` gives "The system cannot find the path specified", Windows is
using its Microsoft Store placeholder instead of a real Python. Install Python
from python.org, then turn off *App Installer (python.exe / python3.exe)* under
Settings → *Manage app execution aliases*, and open a new terminal.

Everything GameKeeper stores (library, covers, achievements, playtime,
settings) goes in the `data/` folder next to `main.py`. Back up that folder
and you've backed up everything.

## Adding a game

Click **+ Add game → PC game**, pick the game's folder, and check the suggested
executable. Search Steam to link the game if it's a Steam game; that's what
gives it cover art and achievements. (Retro and Android games have their own
entries in the same menu; see below.)

Don't have the game files (for example, to keep a record of a game you own
on Steam)? Tick **I don't have the game files** and just pick the game from
the Steam search. It's added with its artwork, achievements and badge, shown
as *Files not found*, and you can add the files later with **Locate game**.

Untick "Download cover art and achievements now" if you'd rather pull the data
later from the game's page (**Manage → Steam data**).

## Retro games (ROMs)

First tell GameKeeper about your emulators: **Settings → Manage emulators...**,
**+ Add emulator**, pick one from the list and choose its `.exe`. The presets
fill in the right command line and the systems each emulator runs:

| Emulator | Systems | Command line |
|---|---|---|
| Dolphin | GameCube, Wii | `-b -e "{rom}"` |
| PCSX2 | PlayStation 2 | `-batch -- "{rom}"` |
| DuckStation | PlayStation | `-batch -- "{rom}"` |
| PPSSPP | PSP | `"{rom}"` |
| BizHawk | most retro systems (NES to PS1) | `"{rom}"` |
| RetroArch (Genesis Plus GX) | Genesis, Master System, Game Gear, Sega CD | `-L "cores\genesis_plus_gx_libretro.dll" "{rom}"` |
| RPCS3, mGBA, Snes9x, Mesen, Project64, simple64, melonDS, Azahar/Citra, Cemu, Ryujinx, Flycast, BlastEm, Kega Fusion, xemu | ... | see the preset |

`{rom}` is replaced by the game's ROM. Anything else can be added as
"Other emulator" with your own command line.

**Arcade games** (MAME / FinalBurn Neo romsets such as `dkong.zip`) are
recognized as *Arcade*: a zip holding several chip dumps instead of one game
file. Use the **RALibretro (Arcade - FinalBurn Neo)** preset (RetroAchievements
built in; install the FinalBurn Neo core once in RALibretro under Settings →
Manage Cores; without it RALibretro says "Could not load fbneo_libretro") or
**RetroArch (Arcade - FinalBurn Neo)**. Keep the romset's file name exactly as
it is (`dkong.zip`, not `Donkey Kong.zip`): the emulator and RetroAchievements
both identify the game by it. RetroAchievements only supports the sets listed
under *Supported Game Files* on each game's page. Donkey Kong, for example,
supports `dkong` (US set 1) but not the Japanese `dkongj`, so that set loads
but earns no achievements.

Then add games in either of two ways:

- **+ Add game → Retro game (ROM)...**: pick one ROM or disc image. The system is
  worked out from the file type (and the folder it's in, for types like `.iso`
  that several consoles use), and the game is looked up on RetroAchievements.
- **+ Add game → Import a ROM folder...**: pick a folder and every ROM inside it
  (sub-folders too) is listed with its system and RetroAchievements match.
  Untick what you don't want, fix a system if it guessed wrong, and add them
  all at once. Multi-disc games with an `.m3u` playlist, and `.bin` tracks
  belonging to a `.cue`, are added once. ROMs already in your library are skipped.

Play time is tracked the same way as for PC games. Each game's emulator,
system and ROM can be changed under **Edit game**.

### RetroAchievements

Add your RetroAchievements username and **Web API key** under **Settings →
Retro and Android games** (find the key on retroachievements.org → Settings →
Keys). GameKeeper then:

- recognises ROMs by the same fingerprint RetroAchievements uses (cartridge
  systems), or by name (disc systems), and you can always search by hand;
- downloads box art, a title-screen banner, the icon and every achievement
  with its badge and how rare it is;
- shows your RetroAchievements unlocks in the game's list, checking for new
  ones while you play.

To earn achievements, log in to RetroAchievements inside the emulator itself
(Dolphin, PCSX2, DuckStation and PPSSPP have it built in). GameKeeper reads
your unlocks from your account every 30 seconds while you play, so they appear
in GameKeeper with a popup, and checks once more when the game closes.

Only emulators with RetroAchievements built in can earn achievements: Dolphin,
PCSX2, DuckStation, PPSSPP, BizHawk, RetroArch and Flycast, among others.
Emulators such as BlastEm, Kega Fusion, mGBA, Snes9x or melonDS run games fine
but can't earn them. The Emulators window shows which kind each one is, and
GameKeeper warns before you play a RetroAchievements game in one that can't.

If nothing unlocks:

- Check the emulator shows its own RetroAchievements popup when you unlock
  something. If it doesn't, it isn't logged in, or it doesn't recognise your ROM
  (it says so when the game starts).
- If your unlocks go to a different version of the game on RetroAchievements
  (another region or release), GameKeeper notices and, when you close the game,
  offers to link it to that version.
- Every check is written to `data/logs/retroachievements.log`.

Use your own dumps of games you own.

## Android games

Set up your Android emulator in **Manage emulators** (BlueStacks, LDPlayer or
MuMu Player presets). Install the game inside the emulator as usual, then
**+ Add game → Android game...** and paste its Google Play link. GameKeeper gets
the name, icon and a screenshot for the banner from Google Play.

**Play** starts the emulator first, waits until Android has finished starting,
then opens the game, and tracks your play time. For the most exact wait, turn on
**Android Debug Bridge (ADB)** in the emulator's own settings (BlueStacks:
Settings → Advanced); without it GameKeeper waits the emulator's *Start-up
time* (40 seconds unless you change it). If the emulator is already open, the
game opens straight away.

For BlueStacks, `{instance}` in the command line means your main BlueStacks
instance, read from BlueStacks' own settings (instances are named after their
Android version, e.g. `Pie64` or `Baklava64_u1`). The Emulators window lists the
instances on your PC; write one's name instead of `{instance}` to use another. If BlueStacks'
instance list can't be found, no instance is named and BlueStacks opens its default one.

**BlueStacks Desktop** (version 16 and newer, installed as `BlueStacks_polar`)
is recognised automatically and needs no extra setup: pick its `HD-Player.exe`
with the BlueStacks preset. It starts with
`--guest --present=embed --chrome=windows --vm={instance}` and opens the game
with `--launch-package={package}`, also when BlueStacks is already open; a
BlueStacks 5 command line (`--instance ... --cmd launchApp`) is converted when the
game starts. GameKeeper knows Android has started from BlueStacks' own log, so
ADB doesn't have to be turned on. If the game isn't installed in BlueStacks,
GameKeeper says so (BlueStacks itself would just stay on its home screen).

Play time stops when the emulator's window is closed (BlueStacks' ADB server
and updater, which keep running in the background, don't count).

Each Android start is written to `data/logs/android_launch.log` (what was found,
what was run), which helps when a game doesn't open.

### Android achievements

Google Play doesn't share achievement lists with other programs, so you make
your own: on an Android game's page click **Add achievements** (or ⚙ → **Edit
achievement list...**).

The quickest way is **Import from Exophase...**: a small browser window opens
(searching for the game), you open the game's achievements page on Exophase,
and click **Import this page**. Names, descriptions, icons and the percentage
of Exophase players who have each one (its rarity, which decides its points)
are added in one go; achievements already in your list get those filled in.
The browser keeps its own data in `data/browser`.

You can also add them one by one, or **Paste list...**: select a
game's achievements on a website in your browser, copy, and paste. GameKeeper
understands one per line (`Name - Description`), blocks separated by empty
lines, and website text where each achievement ends with its percentage (that
becomes its rarity, which decides its points). You can give each one an icon.
The same list editor is available for PC games not on Steam and retro games not
on RetroAchievements.

Unlock them by right-clicking, as with any game. There's also an **experimental
automatic unlock**: with **ADB** turned on in the emulator's settings,
GameKeeper watches Android's log while you play. Every line mentioning an
achievement goes to `data/logs/android_achievements.log`. When a line contains
an achievement's Play Games id (`CgkI...`, which you can copy from that log into
the list's *Play Games id* column), or its name together with "unlocked", the
achievement unlocks. Whether a game logs anything at all depends on the game.

## PlayStation games

PlayStation exclusives you play on PC (a PC port, or through an emulator) can be
kept as their own kind: **+ Add game → PlayStation game...** (or pick a **Kind**
such as *PlayStation: PS5* when adding or editing any PC game). They launch like
any PC game, from their folder and `.exe`, and get a PS5 / PS4 / ... tag on their
cover; searching for "ps5" or "playstation" finds them.

Their trophies come from **Exophase**, the same way as Android achievements:
after adding the game its trophy list opens (or ⚙ → **Edit achievement
list...**). Click **Import from Exophase...**, open the game's trophy list in
the browser window (its address ends in `/trophies/`; pick the right
PlayStation version if there are several) and click **Import this page**.
Every trophy comes in with its icon, grade (platinum, gold, silver, bronze) and
rarity. Unlock them by right-clicking, as with any game. If a page won't load,
the reason is written to `data/logs/browser.log`.

The import also offers the game's own artwork from the page (for Android games
too): its image becomes the icon and the cover, and the page's background
becomes the banner on the game's page. Artwork you set yourself is kept.

### Trophies from RPCS3 and shadPS4

PlayStation games played through **RPCS3** (PS3) or **shadPS4** (PS4) unlock their
trophies in GameKeeper by themselves. This works when GameKeeper starts the game
through the emulator: as a PlayStation game whose `.exe` is `rpcs3.exe` /
`shadPS4.exe` (with the game in its launch options), or as a retro PS3 game with
the RPCS3 emulator profile.

- In the trophy list (⚙ → **Edit achievement list...**), **Import from
  emulator...** reads the game's trophies straight from the emulator's files:
  names, descriptions, grades and icons, plus the trophies you've already earned.
  Start the game in the emulator once first, so it creates its trophy files.
- Lists imported from Exophase work too: trophies are matched by name.
- GameKeeper finds the game's trophy files by its title, or by the files that
  change while you play, and remembers them. If the emulator isn't the game's
  `.exe`, **Import from emulator...** asks for its folder.
- New trophies pop up while you play; ones earned before are added quietly with
  their own dates.

**Faster importing** (Android and PlayStation games):

- A game's Exophase page is read by itself as soon as it opens in the import
  window; just click the right search result.
- Paste the game's Exophase link when adding it (the *Exophase link* field), or
  in the list window (⚙ → **Edit achievement list...**), to skip the search.
- Adding an Android or PlayStation game runs the import straight away; its
  artwork is used where the game has none yet.
- GameKeeper remembers each game's Exophase page: ⚙ → **Refresh from Exophase**
  re-reads it, adding new achievements and updating rarity while keeping your
  unlocks.
- **+ Add game → Import lists from Exophase (several games)...** imports a list
  of ticked games one after another (with *Skip this game* and *Stop*).

## Achievements

### Getting the achievement list

Pulling a game's data from Steam needs no Steam account or API key. You get
cover art and the full achievement list: names, descriptions, icons, hidden
flags and how many players have each one.

Optional: to bring over achievements you've already earned and your Steam
playtime, add a free Steam Web API key (<https://steamcommunity.com/dev/apikey>)
and your Steam ID in **Settings**, then use **Manage → Steam data → Import my
unlocks and playtime**. Your Steam profile's *Game details* need to be public.

### Automatic unlocks while playing

GameKeeper reads a supported game's own save files while you play and unlocks
achievements when the save shows you've earned them. It doesn't change any
game files. Progress you made before adding the game is picked up too, quietly,
without popups.

Each game's rules are a small Python file kept **locally** in
`data/triggers/` (for example `data/triggers/stardew_valley.py`). They're not
part of this repository, and `data/` is never uploaded. For games without
rules, right-click an achievement to unlock it by hand.

Rule files are code that GameKeeper runs, so only put files there that you
trust. A broken rule file is skipped and doesn't stop GameKeeper.

### Helping set up a new game

Rules for a new game are worked out by comparing saves made before and after
known events. To collect them without any fuss, open **Edit game**, choose the
game's **Save file** and tick **Keep a copy of every save while playing**.
GameKeeper then copies the save, timestamped, each time it changes during play
(to `data/save_copies/`). Play normally, jot down roughly when you did what,
and send the copies along.

### Run as administrator

Tick **Run as administrator** when adding a game or under **Edit**. Windows
shows its permission prompt each time the game starts. If a game needs admin
rights and the box isn't ticked, GameKeeper notices and offers to turn it on.

### Popups

The popup appears in the bottom-right corner over windowed and borderless
games. Exclusive fullscreen games draw over everything, so switch those to
borderless to see it. Sound and duration are in Settings.

## Importing your Steam library

**IMPORT FROM STEAM** (top bar) lists every game on your Steam account with
the hours you've played and when you last played it. Tick the games you want
(there are quick picks for all, none, played, 1+ hours and not-yet-imported)
and choose whether to import:

- **unlocked achievements** (marked "imported from Steam"),
- **playtime** (shown on top of time played in GameKeeper),
- **artwork and achievement lists**,
- **your reviews** (text only; read from your public Steam profile). Games
  that already have a review in GameKeeper are left alone, and ratings stay
  yours to set.

New games are added without game files, shown as *Files not found*, and can
go straight into a collection. Games already in GameKeeper are updated rather
than added twice. The import runs in the background; progress shows in the
status bar.

It needs a Steam Web API key and your Steam ID under **Settings → Steam
account**, and your Steam profile's *Game details* set to Public.

## Artwork

Linking a game to Steam downloads its cover, background, logo and small icon,
the same artwork Steam's library uses. Games added before an artwork type was
supported get it automatically the next time you open their page.

To use your own images (handy for retro and non-Steam games), use
**⚙ → Artwork → Set custom cover / background / logo / icon**. Custom artwork
is never overwritten by Steam data; **Use Steam artwork again** undoes it.

## Wishlist

**WISHLIST** (top bar) keeps games you'd like. **+ ADD TO WISHLIST** searches
Steam; each game is listed with its icon, the date you added it and its
regular Steam price (plus the sale price when it's discounted). Search by name,
sort by date, name, price or discount, and switch between EUR, USD and CZK
(Steam sells in EUR in Czechia, so CZK is converted at the day's ECB rate).
Right-click a game to open it on Steam, refresh its price, remove it, or
**Move to library** once you've got it.

## Expenses

**EXPENSES** (top bar) shows how much you saved by not buying games.
**Choose games...** lets you tick whole collections (games added to them later
count too) and individual games. Each counted game is valued at its
**key-shop historical low** from gg.deals. Key shops sell Steam keys, so
giveaways and sales on Epic, GOG and other stores don't count; games no key
shop sells fall back to their current Steam store price. The price is
fetched once when the game is first counted, and its USD and CZK value is
frozen at that day's exchange rate, so totals never drift. Right-click a game
to set its price by hand (e.g. games not on Steam) or to fetch today's
historical low on purpose.

This needs a free gg.deals API key (create a gg.deals account and get it at
<https://gg.deals/api/>) under **Settings → Prices**.

## Badges and your GameKeeper level

Every game has a 5-level badge. Games with Steam trading cards use their real
Steam badge names and images (looked up on SteamCardExchange); other games get
a GameKeeper badge (bronze to diamond).

Badge levels are crafted with **achievement points** from that game's own
achievements, on the game's **BADGE** tab:

| Achievement rarity | Points |
|---|---|
| under 5% of players | 50 |
| under 10% | 40 |
| under 20% | 30 |
| under 50% | 20 |
| 50% or more | 10 |

Each level costs a fifth of the game's total points, so unlocking every
achievement is exactly enough for level 5; rare achievements get you there
faster. Excluded and deleted achievements don't count.

Each crafted level gives 100 XP toward your **GameKeeper level** (shown in the
top bar), like Steam: 100 XP per level up to level 10, 200 per level up to 20,
and so on. The **BADGES** page shows your level and every game's badge, with
games that have a level ready to craft first.

## Ratings and reviews

On a game's page, open the **REVIEW** tab to rate it from half a star to 10
stars (click the left half of a star for a half star) and write a review. Your rating shows on the game's page and under its cover, and
the library can be sorted by it. The **DETAILS** tab has the game's info and a
notes box.

## Your records are kept safe

- **Removing a game** moves it to the **Archive** (top bar) with its playtime,
  achievements, rating and review. Restore it any time, exactly as it was.
- **If a game's files disappear**, it stays in your library, greyed out and
  marked *Files not found*, with nothing lost. Use **Locate game** to point
  GameKeeper to its new location.
- **Daily backups**: once a day GameKeeper zips up all your records (keeping
  the last 30). Set the folder in **Settings → Backups**, ideally on another
  drive or a cloud-synced folder.

## Excluding achievements

For achievements you can't or won't do (multiplayer, online, removed DLC),
right-click them and choose **Exclude from this game**. Excluded achievements
leave the list and stop counting toward your progress, so 100% means 100% of
what's left. They're kept in the background: the **Excluded** filter shows
them, and **Include again** brings one back. Refreshing data from Steam keeps
your exclusions.

To exclude several at once, Ctrl+click or Shift+click to select them. Or type
in the achievement search (e.g. *multiplayer*), right-click a result and
choose **Exclude all matching**.

### Deleting achievements permanently

If you'd rather not see them at all, right-click and choose **Delete
permanently** (also works on a selection, on everything matching a search, or
on all excluded ones via ⚙). Deleted achievements vanish from the list and
the counts, and refreshing from Steam won't bring them back. If you ever
change your mind, **⚙ → Restore deleted achievements** downloads them again.

## Resetting achievements

Under the ⚙ button on a game's page:

- **Lock achievements unlocked by hand** locks only the ones you unlocked
  yourself, and keeps automatic unlocks and Steam imports.
- **Lock all achievements** starts fresh. Ones the game's saves still show as
  earned unlock again at the next check.

## Changing the look

All styling lives in `gamekeeper/ui/theme.qss`, written in Qt Style Sheets
(Qt's version of CSS). The colour variables at the top (`@bg`, `@accent`,
`@gold`...) are used everywhere, including the parts drawn in code, so
changing one there recolours the whole app. Restart GameKeeper to see changes.

## Tray and popups

Closing the window keeps GameKeeper running in the system tray, still tracking
any game you're playing. Click the tray icon to bring the window back, or
right-click it to launch a recent game or quit. Turn this off under
**Settings → Window**. Starting GameKeeper again while it's in the tray just
brings the window back.

Achievement popups rise into the bottom-right corner of the screen, just above
the taskbar, like Steam's: up to three at a time, stacked right on top of each
other; any more wait their turn. Click a popup to dismiss it.

The unlock sound and its volume are set under **Settings → Achievement popups**:
*Soft chime* (the default), *Retro blip* or *Classic chime*, all quiet and made
by GameKeeper itself. Or pick **Choose a sound file...** to use your own (mp3,
m4a, wav, ogg...): it's copied into `data/sounds`, which stays on your PC.

## Keyboard shortcuts

| Keys | Action |
|---|---|
| Ctrl+F | Search games, or achievements on a game's page |
| Ctrl+N | Add a game (PC, retro or Android) |
| Ctrl+, | Settings |
| Esc / Backspace | Back to the library (or clear the search box) |

## Project layout

```
main.py                 entry point
gamekeeper/
  storage.py            data folder, library, games, achievements
  scanner.py            finding the game .exe in a folder
  steam.py              Steam search, artwork, achievement data, imports
  platforms.py          retro systems, emulator profiles, ROM fingerprints, launching
  retroach.py           RetroAchievements matching, artwork, achievements, unlocks
  android.py            Android game info from Google Play
  androidlaunch.py      starting the Android emulator, then the game
  android_ach.py        experimental: Android unlocks from the emulator's log
  ps_trophies.py        trophies earned in RPCS3 and shadPS4
  custom_ach.py         your own achievement lists, reading pasted lists
  ui/exophase_import.py importing a list from an Exophase page in a built-in browser
  ui/exophase_batch.py  picking several games to import from Exophase
  triggers/             loads per-game save-file rules from data/triggers/
  tracking.py           combines unlock sources for a game
  runner.py             launching games, playtime, watching for unlocks
  winlaunch.py          starting games, including as administrator
  shortcut.py           creating desktop / Start menu shortcuts
  backup.py             daily zip backups of your records
  sounds.py             the unlock sounds, generated on the fly
  badges.py             achievement points, badge levels, profile XP
  wishlist.py           the wishlist and its Steam prices
  expenses.py           what counts toward expenses, frozen historical lows
  prices.py             Steam prices, gg.deals historical lows, exchange rates
  ui/                   the Qt interface
  ui/theme.qss          all colours and styling (Qt's CSS)
```
