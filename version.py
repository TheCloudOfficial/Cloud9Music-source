"""Cloud9Music's version, in one place (the app, its window title and the Mac app's Info.plist read it).

0.x was the Alpha, while the app was being built. Beta 1.0 (2026-11-23) is the first version for testers; fixes count
up to 1.0.1. 1.1 is the first public release. Shown in the window title and the app.

0.1  Downloader: YouTube / SoundCloud links → tagged MP3 or original audio, playlists, best quality picked automatically
0.2  Browser sign-in for best quality; locked tracks: YouTube fallback, "Where to get it", printable list
0.3  Mac app: its own window, everything bundled, yt-dlp keeps itself up to date
0.4  Playlists tab: BPM, key, energy and genre analysis; Your downloads; file tags; export groups to rekordbox
0.5  Set builder: your live rekordbox library, harmonic ordering, moved-file finder, export to rekordbox
0.6  Dated download folders with genre names, "Saving to" picker; new look (Lilita One)
0.7  Set editing: drag to reorder, energy ideas, Journey view, 30-second drop previews,
     energy middle + range, leaving genres out / only the genres you picked
0.8  Analyze tab: re-analyze a download folder or a rekordbox playlist in one batch: BPM and beat grid
     (Normal, or Electronic music with tempo changes), bar 1, key, energy; export the grids to rekordbox
0.9  Stems tab (split songs into vocals, drums, bass and melody), Set ID tab (which songs a DJ set plays, which
     you have, where to get the rest), Spotify and Apple Music links in the Downloader
0.10 History by date (a calendar) for downloads, sets, stems and Cloud Catch; genres filled in by themselves;
     genre bubbles; Set ID renamed Cloud Catch

Patch notes (every change bumps the last number; the user guide's "Patch notes" tab has the same list):
0.7.1  Disco, Disco House and Nu Disco are always offered as set-builder genres; "Nu-Disco" and
       Beatport's "Nu Disco / Disco" tags count as Nu Disco
0.7.2  New energy formula, tuned on your library and your ratings: drop loudness, how squashed the drop
       is, tempo, kick punch and grit. Scores spread across 1-10 instead of bunching at 7-9; tracks you
       already downloaded are re-scored in the background
0.8.0  New Analyze tab, separate from the rest of the app. Pick a download folder (or any folder) or a
       rekordbox playlist and analyze it in one go, with every option at once: BPM / beat grid, Normal
       (one steady BPM) or Electronic music (tempo changes allowed, variable beat grid), BPM range, high
       precision, a memory cue on bar 1, key and energy. Export the grids as rekordbox XML (several
       tempos per track when it changes), or write BPM and key into the files. Also: an empty rekordbox
       database is no longer mistaken for your library, and the app's own exported XML files are no
       longer picked up as your rekordbox library
0.8.1  Analyze tab: rekordbox playlist folders can be analyzed whole (every track in the playlists
       under them, each once); the list follows rekordbox's sidebar, and search shows each playlist's
       folder path so playlists with the same name can be told apart; intelligent playlists are listed,
       with their tracks picked by their rules
0.8.2  Analyze tab: every track gets one steady BPM, never a tempo change mid-track (Electronic music locks
       it to the whole number the track was made at; an edit with a part at another tempo follows its main
       tempo and gets a note). BPM ranges are rekordbox's list (70-180 first). New Phrase analysis (Intro,
       Up, Chorus, Down, Outro, as in rekordbox) and Vocal analysis (where the vocals are); the rekordbox
       export carries the phrases as coloured, named memory cues
0.8.3  Analyze tab player: ▶ on any analyzed track opens a player docked at the bottom, with a colour waveform,
       the beat grid (bar 1 in red, bar numbers), phrases and vocals, zoom, click-to-seek, bar / phrase / track
       skipping, and a metronome click to hear whether the grid sits on the kicks
0.8.4  Analyze tab accuracy, checked against rekordbox's own analysis of 600 tracks in your library: the
       tempo now matches rekordbox on 96% of tracks (was 79%: hip hop and trap no longer come out at half or
       2/3 speed), beats sit on the kick's attack (WAV: 80% within 10 ms of rekordbox, was 24%), grids no
       longer lock onto the offbeat bass, and bar 1 matches on 83% (was 70%). MP3s: the rekordbox export
       allows for rekordbox's decoder starting gapless MP3s 25 ms later. Phrases retrained on 218 tracks.
       Grid editing in the player (nudge, BPM, half / double, beat here, bar 1 here, undo, reset), saved per
       file; phrases are redone on your grid and the export uses it. The player now plays from memory (instant
       seeking, metronome on the music's clock) and draws the waveform from cached tiles, so zooming and
       skipping bars while playing stay smooth
0.8.5  Phrases can be fixed by hand: drag the line between two colours in the player's phrase bars (snaps to
       bar 1s, Option for any beat); saved per file, kept through grid edits, used in the export, with Undo and
       Reset phrases. Grids: the tempo is fitted again on the kicks' attacks, and loose fits close to a whole
       BPM lock to it, so grids drift off the beat far less often over a track (37 tracks in a 584-track check,
       down from 65); the choosers for the beat's quarter, bar 1 and tempo were refitted on 2,500 more tracks
       (bar 1 right on 75% of tracks, up from 73%)
0.8.6  Playlists of any size: requests to SoundCloud and YouTube are paced. The first ~50 tracks go at full
       speed, then the app settles to a steady pace under the site's limit. If a site still says "too many
       requests", its downloads pause (1 min, then longer if it keeps happening) and continue on their own,
       slower, and the slower pace is remembered. Tracks caught by a limit wait and retry automatically
       instead of failing; a banner in Downloads shows the pause. A track whose connection drops or times
       out tries again by itself (up to 3 times) before it counts as failed
0.8.7  Send to rekordbox: one button writes a batch straight into your rekordbox library (with rekordbox
       closed): the beat grid into rekordbox's own analysis files, the phrases as rekordbox's real phrase
       colour strip, BPM and key, and "Bar 1" / "Vocal" memory cues. Your library and the files it changes are
       backed up first, and Undo puts them back. Export as XML is still there
0.8.8  Beat grids: MP3 timing fixed (files with large cover art got no correction; a header frame rekordbox
       plays as audio is now allowed for), grids sit on the kick's click, the tempo is measured once more from
       the clicks, and the tempo chooser was refitted: same tempo and beat position as rekordbox on 85% of
       584 test tracks (was 79%), within 15 ms on 82% (was 52%). Set builder: the source slider is labelled
       (Your downloads ↔ rekordbox), its ends are strict ("Only rekordbox" / "Only your downloads") and in
       between it keeps the exact share; rekordbox entries whose files are your downloads count as downloads.
       Fixes: web pages can no longer send the app commands; two different songs with the same title are
       both kept; settings are saved safely; Send to rekordbox skips old analyses with tempo changes
0.8.9  New look: a deep night-blue background, the app icon's orange for main buttons, big tab names with an
       orange bar under the open tab, and clearer body text (the Mac's rounded system font; Lilita One stays
       for the name, tabs and headings). Panels, lists and tables have fewer outlines and more even spacing;
       numbers line up in columns. The Analyze player looks like a deck screen, with BPM, key and bar in large
       type. Everything works as before
0.8.10 On Cloud 9 colours: Midnight Navy, Deep Sky, Sky, Day Sky, Ice and Cloud White. Dark mode (night sky) and a
       light mode (day sky), switched with the sun / moon button at the top right and remembered between launches.
       Rounder, bubblier shapes: pill buttons, chips and tabs, softer panels, a cloud next to the app name. Energy
       colours run from sky to sunset (calm Day Sky, Sky, dusk lavender, sunset pink, sunset coral at peak)
0.8.11 New app icon in the Cloud colours: a white cloud with a navy "9" on a Deep Sky to Midnight Navy tile
0.9.0  Stems tab: split any song into vocals, drums, bass and melody (or vocals + instrumental) as WAV, FLAC or
       MP3 320, about 20-30 s a song on Apple silicon, nothing to download. Each song gets a stem desk: every stem
       as a coloured waveform, one play button, mute and solo per stem, click to jump. Set ID tab: paste a link to
       a DJ set or drop in a recording; the app lists each song with the time it comes in (unrecognised stretches
       show as "ID"), checks the set's posted tracklist, shows which songs you already have (rekordbox, this Mac,
       connected drives, other versions flagged), and for the rest a "Where to get it" list and a Download button;
       a timeline of the set you can click to listen, Save playlist (M3U8) and Copy tracklist. Both tabs take
       YouTube / SoundCloud links, files dropped on the window or chosen, and a search of this Mac, your drives
       and rekordbox. Downloader: Spotify and Apple Music links (songs, albums, public playlists): each song is
       found on YouTube (same artist, title and length) and downloaded; songs it can't match get "Where to get it"
0.9.1  Download tab: the link box's example lines include an Apple Music link too
0.9.2  The Mac app is signed the same way in every build, so macOS remembers its permissions (your Downloads
       folder, drives) after an update instead of asking again, and the app no longer waits on that question
0.10.0 History: a History button in Download, Playlists (Set history), Stems and Cloud Catch opens a calendar; days
       with something are marked with how many, and clicking a day lists what was done: downloads (with Show,
       Open page, Download again), sets built (their tracks, the saved playlist), songs split, sets caught. Earlier
       downloads and saved sets are filled in from your folders. "Remove from list" in Stems and Cloud Catch now
       only hides an entry; History can put it back. Genres fill in by themselves: a tag that isn't a genre (like an
       artist name) is ignored, the same song in your rekordbox library gives its genre, and otherwise the app
       listens to the song and compares it with your library's genres (it learns them once in the background);
       when it isn't sure it suggests genres instead. Set genre is now a set of bubbles: suggestions ("Sounds
       like") first, then every genre in your downloads and library with counts, plus a box to type a new one.
       Set ID is now called Cloud Catch. Stem files no longer show up in Your downloads
0.10.1 The smaller buttons (History, Show, Open folder, Retry, Clear finished and the like) now sit in a soft
       bubble that brightens when you point at it, so it's clear they can be clicked. Set genre is a bubble too,
       with a dashed outline while a song has no genre
0.10.2 Set builder: the length now counts only the part of each song you play, not the whole file, so a 60-minute
       set gets enough songs. "How much of each song" picks it: Auto (a mix of whole songs, halves and quarters,
       about half on average, a bit less of long extended mixes, more of short edits), whole songs, about three
       quarters, half or a quarter. Each song shows how much of it is counted, and Length shows the music behind it
0.11   Analyze & Prep: the Analyze tab is now Analyze & Prep and sets hot cues A-H on every track
0.11.0 Hot cues are placed from the beat grid, phrases and vocals, the way DJs cue tracks for mixing in: the first
       beat, counting into the drop every 8 bars, the drop, 8 bars after it, the breakdown, the second drop and the
       outro, always on a bar line; H stays free. Each has a name and colour (green start, blue count-in, red drops,
       purple breakdown, orange outro, yellow vocal). In the player, click a pad to play from it or put a cue on an
       empty pad, drag a cue's flag to move it, rename it, pick any of rekordbox's 62 cue colours, delete it, or go
       back to the automatic cues; keys 1-8 play pads A-H. Send to rekordbox puts them on the pads, never over a
       cue of yours (a pad you already use, or a spot you already cued, keeps yours); sending again replaces the
       app's earlier cues and Undo takes them back. The XML export carries them too
0.11.1 Hot cue loops: "Loop" in the cue editor turns any cue into a loop, of any length: ¼ to 32 beats with one
       click, any number of beats typed in (3, 6, 1.5...), or an end set at the playhead or dragged on the waveform
       (snaps to beats; Option: anywhere). A loop pad loops seamlessly in the player; click it again to let the
       track run on. Loops go to rekordbox and the XML export as hot cue loops on their pads
0.11.2 Fixes: a day's download folder gets its genres added to its name once only, so songs you already
       imported into rekordbox no longer go missing when later downloads change the top genres. History finds
       downloads after their folder is renamed (earlier days are repaired on launch). BPM, key and genre can now
       be written into AIFF and WAV files. A loop dragged past the end of a track stops at the end instead of
       stopping your cue edits from saving. Sending to rekordbox again keeps any of the app's cues you changed in
       rekordbox. Files dropped into the browser version are cleared after a week
0.11.3 Fix: History no longer lists a song twice when its file was replaced by the same song in another format
       (an old .m4a now an .mp3); those extra entries are removed on launch
0.11.4 Stems and Cloud Catch take links from Mixcloud, TikTok, Instagram, Twitch (videos and clips), X and
       Facebook, as well as YouTube and SoundCloud. One post, video or set per link: a profile or channel
       page is turned away before anything downloads. Browser sign-in also covers these sites
0.11.5 Behind the scenes: the Download tab's code has its own files (downloader.py, static/downloader.js),
       like the other tabs. Nothing changes in how it works
0.11.6 Fix: 0.11.5 didn't open its window (the server started, then the window step stopped)
0.11.7 A YouTube link copied while a Mix was playing (list=RD…) downloads just that song, in a second or two,
       instead of reading YouTube's endless Mix (thousands of songs) for a minute and downloading them all.
       A link shows as "Reading link…" right away, instead of only once its songs were found
0.11.8 Download tab: Cancel on a playlist / set / album while it downloads (songs not started are skipped, the
       one downloading stops and its partial file goes; finished songs stay). Links to a profile, channel, tag
       or "likes" page are left out with a note, since they'd download everything posted there.
       Cloud Catch: "Download the N you don't have" takes all N in one click and shows "Finding N songs on
       YouTube…" while it works, instead of coming back with a smaller number as if it had stopped
0.11.9 The top bar blends in: no line under it, the open tab is a soft pill like the rest of the app, and in a
       narrow window the tabs move to their own row instead of pushing the light / dark switch off the edge
0.11.10 The window's title bar takes the app's colour (navy, or ice-white in light mode) instead of grey, and
        changes with the light / dark switch. The name and version stay in the app's own header
0.11.11 Fix: Analyze & Prep works again. Since 0.11.2 every track stopped with "Couldn't analyze: name '_TRACE'
        is not defined" (a code clean-up removed lines the beat grid engine still needed). Run the batch again:
        tracks that failed are analyzed, ones that worked are kept
0.11.12 Hot cues you placed or changed by hand are always sent to rekordbox, even in a batch analyzed with
        "Hot cues" unticked (that box now only decides the automatic ones). In the player, making the cue
        you're playing from a loop, or changing its length, starts looping it at once
0.11.13 Send to rekordbox puts the hot cues on every copy of a song in your collection (same title, artist and
        length), each placed for its own file, not only the copy that was analyzed. Same-title songs by other
        artists, or of another length, are left alone
0.11.14 Set Builder can build from one folder: every song in it in the best order (slowest to fastest, keys
        that mix), with its BPM range shown and ideas from your library between songs. Downloads without a
        genre get one from online music stores (iTunes, then Deezer), and a YouTube upload's real artist and
        title are read from "Artist - Title". A download that stalls is fetched again with a fresh link
        instead of sitting on a percentage
0.11.15 Energy gets a level per genre, from 240 songs you rated by ear: within 1 point of your rating 60% of
        the time on songs left out of the fit (46% before). Each song that's waiting or downloading has its
        own Cancel (Retry brings it back)
0.11.16 Send to Serato: a crate in Serato DJ (Pro, Lite, Scratch Live) from a group of downloads (for example a
        folder) or a built set, under a "Cloud9Music" crate. Songs new to Serato are added to its library; a
        backup is made first and Undo puts it back. Serato must be closed while it runs
0.11.17 Analyze & Prep reads your Serato crates (on this Mac and on drives) and sends the results to Serato DJ:
        a locked beat grid, hot cues and loops with their names and colours, BPM and key. Your own cues and
        loops stay; the app's only go on empty pads, never within a bar of yours. MP3, WAV and AIFF; the old
        tags are backed up first and Undo puts them back exactly. Serato must be closed while it runs
0.11.18 Stems: Merge download saves the stems you pick (with S or M) layered into one file, e.g. Vocals + Melody.
        Your rekordbox library is ready within seconds of opening the app (it waited for a full scan of your
        drives before); moved files are found in the background. Settings: Text size (Default, Large, Larger).
        The app keeps an error log for bug reports
0.11.19 Settings › Help make Cloud9Music better: Report a bug, Send feedback, and Rate your genres' energy (rate
        30 seconds of a few of your own songs per genre, 1-10, to help tune energy for every genre). They go
        straight to the Cloud9Music team
1.0     Beta 1.0: the first version for beta testers. Everything above, plus a personal code for each tester (asked
        once, works on one Mac)
1.0.1   Explicit or Clean on every new download: the app separates the song's vocals and Whisper listens to them on
        this Mac (English, Spanish and Portuguese words; about 10-30 s a song, after BPM and key). The badge shows on
        the song in Download and Your downloads (hover Explicit for when the words come); the file gets the advisory
        tag Apple Music uses and Explicit / Clean in Grouping, a column rekordbox and Serato can show (a Grouping you
        typed yourself is kept). On by default; Settings › Explicit lyrics turns it off. The lyrics model (about
        480 MB) downloads with the first check.
        Fix: Cloud Catch could fail to save its list ("setid.tmp -> setid.json: No such file or directory") when two
        saves happened at once, for example a set finishing while you pressed Cancel or Remove, and that set's
        result could be lost. Saves now wait their turn; Stems had the same weakness and is fixed too
        Security: the file picker's prompt can no longer carry script commands; "Open folder" and History's
        "Show" stay inside the folders the app made and never launch an app. ffmpeg updated to 9.1 (security fixes). Files are never shown as a
        different type than the app says (nosniff), and dropped files are capped at 4 GB. The window
        loads scripts only from the app itself (Content-Security-Policy)
        Beta codes: a code works once; activation gives this Mac its own device key, which proves it from then on
        (Macs activated with Beta 1.0 get theirs on their next start). A beta build keeps working offline for
        14 days after its last check, then asks to connect once. Every line in the app log starts with its time.
        New codes are longer (26 characters: copy and paste yours from the email), the app talks to Cloud9Music
        at its own address (api.cloud9musicbeta.com) and only over TLS 1.3, and text in the app log can't pose as a separate entry
        From day 10 without internet, a beta build warns how many days are left before it locks at 14. The app's
        own server now refuses anything another website asks of it, even just showing one of its files. Links to
        other sites (stores, labels, a set's page) ask "Open <site> in your browser?" first
        Easier to use: a built set has Undo (or Cmd-Z) for every drag, removed track and added idea. The Analyze &
        Prep player is shorter, scrolls the playing track into view, and folds away its grid and hot cue rows
        (Hide grid & cues; small windows start folded). The minute arrows, genre tags and player buttons work from
        the keyboard, Tab stays inside History while it's open, and screen readers hear which tab you're on
        Build a set: pick the keys to use (one by one or a range) and the keys to leave out. Add a song puts any song
        from your downloads or rekordbox into the set, where it mixes best. The form starts with set type, length and
        genres; the rest is under More options. A dragged track follows the pointer, and the list keeps scrolling
        while you hold it at the edge; Esc cancels
        Analyze & Prep player: drag the waveform to move through the track, and pick 3-Band, RGB or Blue colours
        Fix: with Hot cues off, automatic cues still showed in the player, and changing one saved and sent them all.
        Off now means only the cues you placed or changed yourself, everywhere
        Easier to read: darker small text in light mode, fewer text sizes, one style of tag and play button. Results
        of a send, export or undo show on the batch instead of in a pop-up
        Cloud Catch: "In this set's sound" lists the tracks in your downloads and rekordbox library that sound
        closest to the songs in a set (rhythm, bass, texture, harmony, energy; groove counts double), with which
        song in the set each is like. Each "ID" shows the three tracks it sounds closest to. Your library is
        measured once, on this Mac, and saved; only new or changed files are measured again
        Writing tags always puts Cloud9Music's values in the files, over any BPM, key or genre they already have, in
        Playlists and in Analyze & Prep (BPM and key). The buttons ask once first and say so
        Send to rekordbox also finds songs that rekordbox has in another folder, by title, artist and length, as long
        as the audio is identical. A song it can't match is skipped, and the batch says why
        Analyze & Prep has a "Build from a specific folder" button: pick any folder on this Mac or an external drive
        and the Set Builder makes a set of every song in it, in the best order. A folder that's new to the app is
        analyzed first and its set appears by itself, instead of "No tracks fit". Songs from the folder say Folder,
        and files that can't be read are counted
        Fix: hot cues sent to other copies of a song could sit a few hundredths of a second off when the copy is a
        different file. They now move to where the song starts in that copy, and a different recording with the
        same name no longer gets them
        Fix: beat grids and cues you fixed by hand could be lost after the file's tags were written or it was sent to
        Serato. They now stay with the file
        Cloud Catch: play 30 seconds of any song under "In this set's sound", and jump there from the top of the set
        The arrow keys move between the main tabs, and History's calendar leaves room for the day's songs in a small window
        Bug reports: links, file names, folders and anything in quotes are taken out of the error log before it's sent
        Fix: a genre you picked by hand stays when its file is read again
        Clearer names, the same everywhere: Export rekordbox playlist, Write BPM, key + genre to tags, Show in
        Finder, Remove from list, Save as one file (was Merge download), Update downloader. Error messages say what
        to do next, and a problem inside the app is written to the app log so a bug report can carry it
        Easier to use without a mouse: genre buttons and Build set keep your place, a track opened with the keyboard
        moves you into its player (Esc goes back), and the arrow keys jump 5 seconds in a song's stems
        Easier to see and hit: stronger colors in light mode, bigger small buttons and tick boxes, and the Analyze &
        Prep table fits the smallest window. A cover that can't load shows a plain square
        Tidier look: even spacing and corners on every screen. Buttons react the moment you press them, and panels
        and messages fade in and out softly (Reduce Motion on your Mac keeps only the fades)
        Easier beat grid fixes in the player. Snap to kick (S) finds the kick nearest the playhead and shows where
        the beat would land; press again to keep it. New one-press fixes move bar 1 a beat earlier or later, or the
        grid half a beat. Zoom in to 2 or 1 seconds, with a sharper waveform from 4 seconds in. Small nudges save
        at once instead of redoing the phrases, and bigger ones no longer wait for a batch that's running
        Fix: the previous / next track buttons work on a track without a beat grid
        A full menu bar: File, Edit, View, Track, Grid, Library, Window and Help hold everything you can do, with its
        shortcut. Items turn gray when there's nothing to use them on
        Your own shortcuts: Help > Keyboard Shortcuts (also in Settings) lists every one. Click a shortcut and press the
        keys you'd like, leave it without one, or put it back. If the keys are taken, it says by what and asks first
        Redo (Shift-Cmd-Z) for the player and for sets, Open Recent for folders you picked, and View > Match System to
        follow your Mac's light or dark look
        Closing the window keeps downloads and analysis going: click the Dock icon to come back. Quit asks first when
        something is running, and waits while your files are being written. Your Mac stays awake until the work is done
        A first-time welcome: pick a folder of songs, see whether rekordbox or Serato was found, try one song
        Help > Cloud9Music Help opens the guide in the app, with a search box; What's New shows the patch notes
        The window's size and place, the last tab and the set view and folder come back next time
        A bar on the Dock icon while work runs, and a Mac notification when work of 30 s or more ends in the background
        Songs opened with Open With > Cloud9Music or dropped on the Dock icon are analyzed; their files aren't changed
        No more beta codes: the app never asks for one and never locks. Reports no longer carry an ID of your Mac
        If the app closed unexpectedly, the next start shows a report and asks. Nothing is sent unless you press Send
        A notice when a newer version is out, with a Download button, and Check for Updates in the Cloud9Music menu
        Nothing installs by itself
        Signed with an Apple developer certificate and checked by Apple, so it opens like any other app. macOS asks once
        more whether it may use your Downloads folder and drives. It needs macOS 15 or newer
        The app's source code is public: Help > Acknowledgements links to it
        Help > Privacy Policy and Help > Acknowledgements, with every license text
        File > Back Up saves grids, hot cues, song analysis, history, the Stems and Cloud Catch lists and settings in one
        file. File > Restore from Backup brings them back, and a restore can be undone
1.1     New look: black, white and grey, in dark and light. Color is only for DJ data (waveforms, phrases, hot cues, energy,
        keys, stems). On = filled in, left out = crossed out, messages carry a check, a warning sign or a lock. The app
        icon matches, and Increase Contrast makes text and outlines stronger
        Fix: the app opens when macOS doesn't allow the Downloads folder, one drive it can't read no longer empties the
        lists in Analyze & Prep and Playlists, and a song that can't be saved shows as failed instead of waiting forever
        Fix: a very long title no longer hides the BPM, key, bar and time in the player; clearer drums and melody
        waveforms in light mode; Playlists fits the smallest window with larger text; Help shows the topic you're on
        Better with VoiceOver: it follows the keyboard from the first key press, keeps up when you change
        pages, reads messages out, and says which song a genre button belongs to
        Fix: file and folder windows open ready for the keyboard, Esc closes Help and What's New, and slider handles
        show in light mode
        Clearer messages when there's no internet, the disk is full, a link isn't supported or macOS blocks a folder,
        in Stems and Cloud Catch too. Links that couldn't be read have a Retry button
        The colors for a hot cue are twice the size. Undo, Reset grid and Reset phrases stay together, and the player
        scrolls when the window is too short for it
        Cloud Catch says so when there's no internet while it listens, and goes on by itself when it's back
        The Download button in the notice about a newer version opens cloud9tool.com
        The privacy policy covers the website too, and the app no longer says Beta
        Security: Stems only plays and saves files from its own Stems folder, even after restoring a changed backup
1.1.1   A song shows up in its folder only once it's fully downloaded, so the app no longer starts analyzing one that's still
        coming in, and a cancelled download leaves nothing behind
1.1.2   Security: a file that only pretends to be a song is refused before it's analyzed
        Security: the Download tab opens links only on sites it knows. A direct link to a file on another website no longer
        works, and neither does a Bandcamp page on an artist's own web address (their bandcamp.com link does)
        Security: browser sign-in reads cookies only from the sites it uses
        The privacy policy changed: reports you send are now kept for 30 days instead of a year
        Full disk: Stems works again as soon as there's room, where new songs stayed queued until the app was reopened.
        Every tab now says when the disk is full
        Stems: a song's folder appears only once all its stems are saved, so quitting halfway no longer leaves a partial
        folder and a second one named (2)
        A set whose drive is unplugged during a Cloud Catch scan no longer counts as finished: the app says so, keeps the
        songs it found, and Try again carries on once the drive is back
        A download that breaks off partway is tried again by itself
        Analyze & Prep: the window no longer freezes at every update while a long playlist is analyzed, and Hide tracks
        works on the newest analysis, whose list used to open again by itself
1.1.3   Hot cues: every pad has one job, the same on every song. A start, B mix in, C drop, D breakdown, E second drop,
        F mix out; G and H stay free, and a pad stays empty when the song has no such moment. Before, a pad's job changed
        from song to song
        Hot cues use rekordbox's own pad colors, and the color picker shows those and bright green instead of 62 colors.
        Cues you placed or changed keep their place and color
1.1.4   Undo of a crate sent to Serato DJ never deletes a drive's Serato library. Before, when the send had made that
        library, Undo removed all of it, with everything Serato DJ had added since. When the library changed after the send,
        Undo now leaves it alone and says so, and a second Undo goes on to the send before it. The Undo button in Playlists
        stays when an Undo is refused
        Send to Serato: new WAV, AIF and M4A songs get the file type names Serato DJ itself uses
1.1.5   Working out a song's genre from its sound can no longer close the app: that part now runs on its own, and if it
        fails, everything else keeps going
        Genre from sound works again. Its model couldn't be opened, so songs without a genre only got one from rekordbox
        or the online stores
        Several new songs arriving at once share one set of analysis helpers instead of starting one set each
"""
APP_VERSION = "1.1.5"
