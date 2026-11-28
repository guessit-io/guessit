---
description: "Reference of every property GuessIt can return (type, title, season, episode, screen size, source, codecs, languages…) and their possible values."
---

Properties
==========

Guessed values are cleaned up and given in a readable format which may not match exactly the raw filename.

So, for instance,

-   `DVDSCR` will be guessed as `source` = `DVD` + `other` = `Screener`
-   `1920x1080` will be guessed as `screen_size` = `1080p`
-   `DD5.1` will be guessed as `audio_codec` = `Dolby Digital` + `audio_channels` = `5.1`

A machine-readable description of every property is available:

-   `guessit.schema(options=None)` — a Python mapping of each property to its type,
    cardinality and (for closed vocabularies) allowed values. Without options, it
    describes the default configuration and reads no configuration file. With options,
    even an empty dict, it describes the effective configuration: `schema({})` is the
    one in use, configuration files included. (`guessit.GUESSIT_SCHEMA`, the
    default-configuration snapshot, is deprecated in favour of `schema()`.)
-   `guessit.json_schema(options=None)` — the same information as a
    [JSON Schema](https://json-schema.org/) (draft-07) describing guessit's output,
    for the same configuration. The default-configuration snapshot is shipped as
    `guessit/data/output-schema.json`.

The frozen defaults are generated from the rules by `scripts/gen_schema.py`; a test
fails if they drift. `screen_size` and `container` have no list of allowed values there:
guessit returns any `<width>x<height>` and any split volume extension (`.r01`), and
`guessit.properties()` lists the values it knows. Every property accepts one value or a list of
values, except `type`, `mimetype`, `date`, `proper_count`, `bonus_title` and `film_title`, which
have a single one. The list below is the human-friendly
counterpart.

Main properties
---------------

-   **type**

    Type of the file.

    -   `episode`, `movie`
-   **title**

    Title of movie or episode.

-   **alternative\_title**

    Other titles found for movie.

-   **container**

    Container of the file.

    -   video / subtitle / info / torrent / nzb: `3g2`, `3gp`, `3gp2`, `asf`, `ass`, `avi`, `divx`, `flv`, `idx`, `iso`, `m2ts`, `m4v`, `mk2`, `mk3d`, `mkv`, `mka`, `mov`, `mp4`, `mp4a`, `mpeg`, `mpg`, `nfo`, `nzb`, `ogg`, `ogm`, `ogv`, `qt`, `ra`, `ram`, `rm`, `srt`, `ssa`, `strm`, `sub`, `torrent`, `ts`, `vob`, `vtt`, `wav`, `webm`, `wma`, `wmv`
    -   archive (incl. split `.rNN` volumes): `rar`, `zip`, `7z`, `tar`, `gz`, `bz2`, `tgz`, `ace`, `arj`, `cbr`, `cbz`, `cb7`
    -   image: `jpg`, `jpeg`, `png`, `gif`, `bmp`, `tbn`, `webp`
-   **mimetype**

    Mime type of the related container. Guessed values may vary based on OS native support of mime type.

-   **date**

    Date found in filename.

-   **year**

    Year of movie (or episode).

-   **week**

    Week number, from 1 to 52, of episode.

-   **release\_group**

    Name of (non)scene group that released the file.

-   **website**

    Name of website contained in the filename.

-   **streaming\_service**

    Name of the streaming service.

    -   `9Now`, `A&E`, `ABC`, `ABC Australia`, `Adult Swim`, `Al Jazeera English`, `Amazon Prime`, `AMC`, `America's Test Kitchen`, `Animal Planet`, `Anime Digital Network`, `AnimeLab`, `AOL`, `AppleTV`, `ARD`, `BBC iPlayer`, `Binge`, `Blackpills`, `BluTV`, `Boomerang`, `BravoTV`, `Canal+`, `Cartoon Network`, `CBC`, `CBS`, `Channel 4`, `Channel 5`, `CHRGD`, `Cinemax`, `CNBC`, `Comedians in Cars Getting Coffee`, `Comedy Central`, `Country Music Television`, `Crackle`, `Crave`, `Crunchy Roll`, `CSpan`, `CTV`, `CuriosityStream`, `CWSeed`, `Daisuki`, `DC Universe`, `Deadhouse Films`, `Digiturk Diledigin Yerde`, `Discovery`, `Discovery Plus`, `Disney`, `Disney+`, `DIY Network`, `Doc Club`, `DPlay`, `DramaFever`, `E!`, `El Trece`, `ePix`, `ESPN`, `Esquire`, `Facebook Watch`, `Family`, `Family Jr`, `Fandor`, `Food Network`, `Fox`, `Fox Premium`, `Foxtel`, `Freeform`, `FYI Network`, `GagaOOLala`, `Global`, `GloboSat Play`, `Hallmark`, `HBO Go`, `HBO Max`, `HGTV`, `History`, `hoichoi`, `Hulu`, `IFC`, `iflix`, `Investigation Discovery`, `iQIYI`, `iTunes`, `ITV`, `Knowledge Network`, `Lifetime`, `Max`, `MBC`, `Motor Trend OnDemand`, `MSNBC`, `MTV`, `MUBI`, `National Audiovisual Institute`, `National Film Board`, `National Geographic`, `NBA TV`, `NBC`, `Netflix`, `NFL`, `NFL Now`, `NHL GameCenter`, `Nickelodeon`, `Norsk Rikskringkasting`, `NowTV`, `OnDemandKorea`, `Oprah Winfrey Network`, `Opto`, `Paramount+`, `PBS`, `PBS Kids`, `Peacock`, `Playstation Network`, `Pluzz`, `PokerGO`, `Rakuten TV`, `RTE One`, `RUUTU`, `SBS`, `Science Channel`, `SeeSo`, `Shomi`, `Showtime`, `Sony`, `Spike`, `Spike TV`, `Sportsnet`, `Sprout`, `Stan`, `Starz`, `Sveriges Television`, `SwearNet`, `Syfy`, `TBS`, `TFou`, `The CW`, `The Roku Channel`, `TLC`, `TubiTV`, `TV Land`, `TV3 Ireland`, `TV4 Sweeden`, `TVING`, `TVNZ`, `UFC`, `UFC Fight Pass`, `UKTV`, `Univision`, `USA Network`, `Velocity`, `VH1`, `Viceland`, `Viki`, `Vimeo`, `VRV`, `W Network`, `WatchMe`, `WWE Network`, `Xbox Video`, `Yahoo`, `YouTube Red`, `ZDF`

Episode properties
------------------

-   **season**

    Season number. (Can be a list if several are found)

-   **episode**

    Episode number. (Can be a list if several are found)

-   **episode\_title**

    Title of the episode.

-   **absolute\_episode**

    Absolute episode number, mainly used by anime for continuous numbering
    across seasons. (Can be a list if several are found)

-   **disc**

    Disc number. (Can be a list if several are found)

-   **episode\_count**

    Total number of episodes.

-   **season\_count**

    Total number of seasons.

-   **episode\_details**

    Some details about the episode.

    -   `Final`, `Pilot`, `Special`, `Unaired`
-   **episode\_format**

    Episode format of the series.

    -   `Minisode`
-   **part**

    Part number of the video. (Can be a list if several are found)

-   **version**

    Version of the episode.

    -   In anime fansub scene, new versions are released with tag `<episode>v[0-9]`.
    -   Also applies to opening/ending credit sequences (e.g. `ED2v2`).
-   **credits\_number**

    Ordinal of an opening/ending credit sequence (see `Opening Credits` /
    `Ending Credits` in `other`). Kept as a string because of the variant-letter
    forms (e.g. `2` in `OP02`, `4a` in `OP4a`).

Video properties
----------------

-   **source**

    Source of the release

    -   `Analog HDTV`, `Blu-ray`, `Camera`, `Digital Master`, `Digital TV`, `DVD`, `HD Camera`, `HD Telecine`, `HD Telesync`, `HD-DVD`, `HDTV`, `Laserdisc`, `Pay-per-view`, `Satellite`, `Telecine`, `Telesync`, `TV`, `Ultra HD Blu-ray`, `Ultra HDTV`, `VHS`, `Video on Demand`, `Web`, `Workprint`
-   **screen\_size**

    Resolution of video.

    -   `<width>x<height>`, `360i`, `360p`, `368p`, `480i`, `480p`, `540i`, `540p`, `576i`, `576p`, `720p`, `900i`, `900p`, `1080i`, `1080p`, `1440p`, `2160p`, `4320p`
-   **aspect\_ratio**

    Aspect ratio of video. Calculated using width and height from `screen_size`

-   **width**

    Pixel width parsed from an explicit `<width>x<height>` resolution. A
    component used to compute `screen_size`; rarely emitted on its own.

-   **height**

    Pixel height parsed from the resolution. A component used to compute
    `screen_size`; rarely emitted on its own.

-   **scan\_type**

    Scan type component of `screen_size`: `i` (interlaced) or `p` (progressive).

-   **video\_codec**

    Codec used for video.

    -   `AV1`, `DivX`, `H.263`, `H.264`, `H.265`, `MPEG-2`, `RealVideo`, `VC-1`, `VP7`, `VP8`, `VP9`, `Xvid`
-   **video\_profile**

    Codec profile used for video.

    - `Baseline`, `High`, `High 10`, `High 4:2:2`, `High 4:4:4 Predictive`, `Main`, `Extended`, `Scalable Video Coding`, `Advanced Video Codec High Definition`, `High Efficiency Video Coding`

-   **color\_depth**

    Bit depth used for video.
    -   `8-bit`, `10-bit`, `12-bit`
-   **video\_api**

    API used for the video.

    -   `DXVA`
-   **video\_bit\_rate**

    Video bit rate (Mbps). Examples: `25Mbps` (`<BitRate [25Mbps]>`), `40Mbps` (`<BitRate [40Mbps]>`).

    -   `[<guessit.BitRate>]` (object has `magnitude` and `units`)
-   **frame\_rate**

    Video frame rate (frames per second). Examples: `25fps` (`<FrameRate [25fps]>`), `60fps` (`<FrameRate [60fps]>`).

    -   `[<guessit.FrameRate>]` (object has `magnitude` and `units`)

Audio properties
----------------

-   **audio\_channels**

    Number of channels for audio.

    -   `1.0`, `2.0`, `5.1`, `7.1`
-   **audio\_codec**

    Codec used for audio.

    -   `AAC`, `Dolby Atmos`, `Dolby Digital`, `Dolby Digital Plus`, `Dolby TrueHD`, `DTS`, `DTS-HD`, `DTS:X`, `FLAC`, `LPCM`, `MP2`, `MP3`, `Opus`, `PCM`, `Vorbis`
-   **audio\_profile**

    The codec profile used for audio.

    -   `Extended Surround`, `EX`, `High Efficiency`, `High Quality`, `High Resolution Audio`, `Low Complexity`, `Master Audio`
-   **audio\_bit\_rate**

    Audio bit rate (Kbps, Mbps). Examples: `448Kbps` (`<BitRate [448Kbps]>`), `1.5Mbps` (`<BitRate [1.5Mbps]>`).

    -   `[<guessit.BitRate>]` (object has `magnitude` and `units`)

Localization properties
-----------------------

In Python, these values are [babelfish](https://github.com/Diaoul/babelfish) objects.
The JSON output of the command line gives their name (`French`, `FRANCE`), and its YAML
output their code (`fr`, `FR`).

-   **country**

    Country(ies) of content. Often found in series, `Shameless (US)` for instance.

    -   `[<babelfish.Country>]` (This class equals name and iso code)
-   **language**

    Language(s) of the audio soundtrack.

    -   `[<babelfish.Language>]` (This class equals name and iso code)
-   **language\_variant**

    Variant(s) of the audio language, from release tags that tell regional or
    original-version variants apart. Currently defined for French: `VFF`, `VFQ`,
    `VFB`, `VFI`, `VOF`, `VOQ`, `VQ`, `VF2`.

    -   `[<str>]`
-   **subtitle\_language**

    Language(s) of the subtitles.

    -   `[<babelfish.Language>]` (This class equals name and iso code)

Other properties
----------------

-   **bonus**

    Bonus number.

-   **bonus\_title**

    Bonus title.

-   **cd**

    CD number.

-   **cd\_count**

    Total count of CD.

-   **crc32**

    CRC32 of the file.

-   **proper\_count**

    Number of `Proper` / `Repack` markers found (see `Proper` in `other`),
    counting how many times the release was re-issued.

-   **uuid**

    Volume identifier (UUID).

-   **volume**

    Volume number for multi-volume releases (manga/anime/music box sets). Examples: `vol127`, `vol.3`, `volume 12`.

-   **imdb\_id**

    IMDb identifier found in the filename (e.g. `tt1234567`).

-   **tmdb\_id**

    TMDb identifier (e.g. `{tmdb-12345}`).

-   **tvdb\_id**

    TVDb identifier (e.g. `[tvdbid-12345]`).

-   **size**

    Size (MB, GB, TB). Examples: `1.2GB` (`<Size [1.2GB]>`), `430MB` (`<Size [430MB]>`).

    -   `[<guessit.Size>]` (object has `magnitude` and `units`)
-   **edition**

    Edition of the movie.

    -   `Alternative Cut`, `Collector`, `Criterion`, `Deluxe`, `Director's Cut`, `Director's Definitive Cut`, `Extended`, `Fan`, `Festival`, `IMAX`, `Remastered`, `Restored`, `Special`, `Limited`, `Theatrical`, `Ultimate`, `Uncensored`, `Uncut`, `Unrated`
-   **film**

    Film number of this movie.

-   **film\_title**

    Film title of this movie.

-   **another**

    Internal secondary tag (e.g. `Reencoded` found alongside a source) that is
    always renamed to `other` before output. Advertised for completeness; it
    does not appear as a standalone property in results.

-   **other**

    Other property will appear under this property.

    -   `2in1`, `3D`, `Audio Fixed`, `Banner`, `Bonus`, `BT.2020`, `Classic`, `Clear Art`, `Clear Logo`, `Colorized`, `Complete`, `Converted`, `Cover`, `Creditless`, `Disc Art`, `Documentary`, `Dolby Vision`, `Dual Audio`, `East Coast Feed`, `Ending Credits`, `Extras`, `Fan Subtitled`, `Fanart`, `Fast Subtitled`, `Fix`, `Full HD`, `Half Over Under`, `Half Side By Side`, `Hardcoded Subtitles`, `HD`, `HDR10`, `HDR10+`, `High Frame Rate`, `High Quality`, `High Resolution`, `Hybrid`, `Internal`, `Landscape`, `Line Audio`, `Line Dubbed`, `Logo`, `Low Definition`, `Mic Dubbed`, `Micro HD`, `Mux`, `NTSC`, `Obfuscated`, `Open Matte`, `Opening Credits`, `Original Animated Video`, `Original Animation DVD`, `Original Aspect Ratio`, `Original Net Animation`, `Original Video`, `Over Under`, `PAL`, `Poster`, `Preair`, `Proof`, `Proper`, `PS Vita`, `Read NFO`, `Reencoded`, `Region 5`, `Region C`, `Remux`, `Repost`, `Retail`, `Rip`, `Sample`, `Screener`, `SECAM`, `Side By Side`, `Standard Dynamic Range`, `Straight to Video`, `Sync Fixed`, `Thumbnail`, `Trailer`, `Ultra HD`, `Upscaled`, `Variable Frame Rate`, `Virtual Reality`, `West Coast Feed`, `Widescreen`, `XXX`

