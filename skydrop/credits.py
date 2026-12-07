"""The credits: everyone whose data, maps, fonts, code, voices and programs skydrop uses, with
the credit each asks for and the terms each comes under. The app shows them on a card (c on
the help card, or Settings > About > Credits), skydrop --credits prints them, and CREDITS.md
in the repository and in every download is made from them:

    python3 -m skydrop.credits > CREDITS.md

(a test keeps the file and this module the same)."""

import sys
import textwrap

from .guide import section_lines
from .music import TRACKS as MUSIC

TITLE = "Credits"

INTRO = ("skydrop is free software under the MIT License, copyright (c) 2026 BravoDeltaThr33. It is built on "
         "the work of many others: the data and maps it shows, the fonts, code and music it carries, the voices "
         "it downloads and the programs it works with. Each is credited here, with the terms it comes under. The "
         "license texts are in LICENSE, skydrop/fonts and skydrop/music beside the program, and skydrop "
         "--licenses prints them all (skydrop.exe's too).")

# [(heading, [(who, what they give and the terms)])]: an empty who is a paragraph of its own
SECTIONS = [
    ("Weather data", [
        ("National Weather Service",
         "forecasts, hourly and gridpoint data, observations, alerts, office products, NOAA Weather Radio "
         "scripts, the forecast maps (the National Digital Forecast Database), the Storm Prediction Center's "
         "and Weather Prediction Center's outlooks, and the station, radar and county lists, from "
         "api.weather.gov, digital.weather.gov and tgftp.nws.noaa.gov. U.S. Government work, in the public "
         "domain."),
        ("NOAA radar and models",
         "NEXRAD Level 2 and Level 3 radar and the HRRR model from NOAA's Open Data Dissemination program on "
         "Amazon Web Services (the radar in Unidata's buckets there), and the MRMS radar mosaic from NOAA's "
         "National Centers for Environmental Prediction. Public domain. skydrop draws these data its own way "
         "(its colors, smoothing and maps), so its pictures are not original NOAA data, and NOAA doesn't "
         "endorse skydrop."),
        ("Iowa Environmental Mesonet",
         "live station networks, the outlooks for your point, storm reports, warning polygons and texts, "
         "storm attributes, the NWS office list and a radar backup, from the Iowa Environmental Mesonet of "
         "Iowa State University (https://mesonet.agron.iastate.edu)."),
        ("ACIS",
         "normals, records and the month's and year's precipitation, from the Applied Climate Information "
         "System of NOAA's Regional Climate Centers (https://www.rcc-acis.org)."),
        ("Open-Meteo",
         "Weather data by Open-Meteo.com (https://open-meteo.com): the 16-day model forecast, the UV index, "
         "the air quality forecast and the place-name search, under Creative Commons Attribution 4.0 (CC BY "
         "4.0, https://creativecommons.org/licenses/by/4.0/). skydrop changes them: it converts units, rounds, "
         "fills gaps in the NWS forecast with them and draws them as charts. Open-Meteo builds on national "
         "weather services' open data (https://open-meteo.com/en/licence lists them). Its free API is for "
         "non-commercial use. The status line names Open-Meteo.com wherever its data show."),
        ("Copernicus",
         "the air quality forecast, through Open-Meteo, contains modified Copernicus Atmosphere Monitoring "
         "Service information. Neither the European Commission nor ECMWF is responsible for any use that may "
         "be made of the Copernicus information or data it contains."),
        ("OpenWeather",
         "Weather data provided by OpenWeather (https://openweathermap.org), with your own key only, under the "
         "Open Database License (ODbL) and the terms of your key's plan."),
        ("RainViewer",
         "Weather data by RainViewer (https://www.rainviewer.com): the radar backup outside the U.S. and when "
         "NOAA's and IEM's mosaics don't answer. Free for personal and educational use. Its credit stays on "
         "the map while its radar shows."),
    ]),
    ("Maps and places", [
        ("U.S. Census Bureau",
         "map lines, city names and ZIP code outlines from TIGERweb (https://tigerweb.geo.census.gov). Public "
         "domain. skydrop isn't endorsed or certified by the Census Bureau."),
        ("USGS",
         "the imagery and topo backgrounds: map services and data available from U.S. Geological Survey, "
         "National Geospatial Program (The National Map). Public domain."),
        ("NASA GIBS",
         "the satellite layer (GOES infrared): we acknowledge the use of imagery provided by services from "
         "NASA's Global Imagery Browse Services (GIBS), part of NASA's Earth Science Data and Information "
         "System (ESDIS)."),
        ("OpenStreetMap",
         "the street map background, off until you turn it on: map data © OpenStreetMap contributors, under "
         "the Open Database License (https://www.openstreetmap.org/copyright). The tiles come from the "
         "OpenStreetMap Foundation's servers, used lightly as their tile usage policy asks. The credit stays "
         "on every map that shows them, small maps too, whatever Settings > Radar > Map credit says."),
        ("GeoNames",
         "the places behind ZIP code and place-name lookups: GeoNames (https://www.geonames.org), under CC BY "
         "4.0, through Zippopotam.us (https://zippopotam.us, MIT License) and Open-Meteo's place search."),
        ("Your own",
         "a map background of your own and the placefiles you add come from the addresses you give, under "
         "their own terms."),
    ]),
    ("Read-aloud voices", [
        ("",
         "Piper voices are downloaded from the Piper project's collection on Hugging Face "
         "(https://huggingface.co/rhasspy/piper-voices) when you pick one. Each is trained on its own "
         "recordings and comes under their license; several are for non-commercial or research use only."),
        ("ryan (the default)", "RyanSpeech, CC BY-NC-SA 4.0: non-commercial."),
        ("lessac", "the Blizzard Challenge 2013 Lessac data, under its own license for research."),
        ("amy", "Mycroft AI's mimic3 voices, under that collection's license, fine-tuned from Hi-Fi TTS "
                "(CC BY 4.0)."),
        ("joe", "CC0, no rights reserved."),
        ("kristin, norman, john", "LibriVox recordings, public domain."),
        ("hfc_female, hfc_male", "the Hi-Fi-CAPTAIN corpus (NICT), CC BY-NC-SA 4.0: non-commercial; hfc_female "
                                 "fine-tuned from Hi-Fi TTS (CC BY 4.0)."),
        ("alan (en_GB)", "Mycroft AI, all rights reserved: not for commercial use."),
        ("Piper", "the speech engine (piper-tts: GPL 3.0 from version 1.3, MIT before it), with ONNX Runtime "
                  "(MIT License). skydrop's installers add it to skydrop's own Python on your computer; none of "
                  "skydrop's downloads carries it."),
    ]),
    ("Music", [
        ("",
         "skydrop's own background music (~, and in Local on the 8s) is four smooth jazz tracks by Kevin MacLeod "
         "(incompetech.com), licensed under Creative Commons: By Attribution 4.0 License "
         "(https://creativecommons.org/licenses/by/4.0/). skydrop trimmed the silence at their ends, made them "
         "all the same loudness, with a limiter on the loudest peaks, and encoded them again as MP3. The license "
         "and the changes: skydrop/music/LICENSE-CC-BY-4.0.txt."),
    ] + [(title, f"{artist} (incompetech.com), {page}") for _file, title, artist, page in MUSIC] + [
        ("Your own music",
         "what you put in your music folder stays yours. skydrop plays it on your computer, and never copies it "
         "or sends it anywhere."),
    ]),
    ("Fonts and code in skydrop", [
        ("DejaVu fonts",
         "DejaVu Sans, Sans Condensed and Sans Mono 2.37: Bitstream Vera Fonts copyright (c) 2003 Bitstream, "
         "Inc. (Bitstream Vera is a trademark of Bitstream, Inc.); Arev Fonts copyright (c) 2006 Tavmjong Bah; "
         "DejaVu's changes are in the public domain. The license: skydrop/fonts/LICENSE-DejaVu.txt. The .deb "
         "uses Debian's fonts-dejavu-core instead."),
        ("JetBrains Mono",
         "2.304, the text of skydrop's own window: copyright 2020 The JetBrains Mono Project Authors, SIL Open "
         "Font License 1.1 (skydrop/fonts/OFL-JetBrainsMono.txt)."),
        ("Noto Color Emoji",
         "the droplet in the title bar of skydrop's own window, from Noto Color Emoji 2.047: copyright 2022 "
         "Google Inc., SIL Open Font License 1.1 (skydrop/fonts/OFL-NotoColorEmoji.txt)."),
        ("Ghostty",
         "skydrop's own window works out its cell size and draws box lines, blocks and braille as Ghostty does, "
         "from Ghostty's font code rewritten in Python: copyright (c) 2024 Mitchell Hashimoto, Ghostty "
         "contributors, MIT License (skydrop/fonts/LICENSE-Ghostty.txt)."),
    ]),
    ("Inside skydrop.exe", [
        ("",
         "The Windows app carries Python and the libraries skydrop uses, each under its own license; "
         "skydrop.exe --licenses prints every one in full."),
        ("Python 3.13",
         "Python Software Foundation License 2, with what Python's Windows build includes (Tcl/Tk, OpenSSL "
         "under the Apache License 2.0, libffi, zlib and the rest its license lists) and the Microsoft Visual "
         "C++ runtime, under Microsoft's terms for it."),
        ("Pillow",
         "MIT-CMU License, with FreeType, HarfBuzz, libjpeg-turbo, libpng, LibTIFF, libwebp, libavif, "
         "OpenJPEG, Little CMS, Brotli, XZ and zlib-ng, each under its own license. Portions of this software "
         "are copyright © 2026 The FreeType Project (https://freetype.org). All rights reserved. This "
         "software is based in part on the work of the Independent JPEG Group."),
        ("NumPy",
         "BSD 3-Clause License, with OpenBLAS and LAPACK (BSD licenses) and the GCC runtime libraries (GPL 3 "
         "with the GCC Runtime Library Exception)."),
        ("tzdata", "Apache License 2.0, with the IANA time zone database (public domain)."),
        ("PyInstaller", "builds skydrop.exe and starts it: GPL 2.0 with its exception for the programs it "
                        "builds."),
    ]),
    ("Programs skydrop works with", [
        ("",
         "skydrop uses these where they're installed. None is part of skydrop's downloads; the installers add "
         "the Python packages to skydrop's own Python."),
        ("Python and its packages",
         "Python runs skydrop (PSF License); Pillow draws every picture (MIT-CMU); NumPy speeds up the future "
         "radar's downloads (BSD 3-Clause); tzdata gives Windows its time zones (Apache License 2.0)."),
        ("Live stream",
         "yt-dlp (Unlicense) finds the stream, with deno (MIT) where YouTube asks for it, and mpv or FFmpeg "
         "plays it, each under its own GPL or LGPL license."),
        ("Speech and sound",
         "eSpeak NG, SVOX Pico, Festival, speech-dispatcher, the macOS and Windows voices, and the players: "
         "PipeWire's, PulseAudio's or ALSA's, afplay or ffplay."),
        ("Music players",
         "mpv, mpg123, FFmpeg's ffplay, PipeWire's pw-play or PulseAudio's paplay (each under its own GPL, LGPL "
         "or MIT license), afplay on a Mac, or Windows' own player."),
        ("Desktop",
         "notify-send (libnotify) for pop-ups on Linux, gpsd for a GPS, and the terminals' picture protocols: "
         "the kitty graphics protocol, sixel and iTerm2's inline images."),
    ]),
    ("Names and formats", [
        ("GRLevelX formats",
         "the color tables (.pal) and placefiles follow the formats of Gibson Ridge Software's GRLevelX "
         "programs."),
        ("Ryan Hall, Y'all",
         "the live stream (&) plays Ryan Hall, Y'all's live coverage on YouTube while its pop-up is open; the "
         "coverage is theirs."),
        ("The Weather Channel",
         "skydrop's look is a tribute to The Weather Channel's WeatherSTAR 4000 and its Local on the 8s. The "
         "Weather Channel, WeatherSTAR and Local on the 8s are trademarks of their owners."),
        ("Not affiliated",
         "skydrop isn't affiliated with or endorsed by The Weather Channel, NOAA, the National Weather "
         "Service or any other data or map provider named here, Ghostty, Gibson Ridge Software, YouTube or "
         "Ryan Hall, Y'all."),
    ]),
    ("In the repository only", [
        ("Test data", "the radar and model samples in tests/data are NOAA data, in the public domain."),
        ("Tools", "the tests and screenshots use pytest (MIT), pyflakes (MIT) and pyte (LGPL 3.0), installed "
                  "on their own; none is part of skydrop."),
    ]),
]

# the few characters past ASCII, for plain-text terminals
ASCII = {"©": "(c)"}


def plain(text):
    for ch, sub in ASCII.items():
        text = text.replace(ch, sub)
    return text


def sections(ascii_only=False):
    """[(heading, [(who, text)])]: the introduction, then every credit."""
    out = [("About skydrop", [("", INTRO)])] + SECTIONS
    if ascii_only:
        out = [(plain(h), [(plain(w), plain(t)) for w, t in rows]) for h, rows in out]
    return out


def card_lines(width, ascii_only=False):
    """The credits card's lines (styled), wrapped to width."""
    return section_lines(sections(ascii_only), width, ascii_only, hyphens=False)


def text(width=78, ascii_only=False):
    """The credits as plain text (skydrop --credits)."""
    lines = [f"SKYDROP {TITLE.upper()}", ""]
    for ln in section_lines(sections(ascii_only), max(40, width), ascii_only, hyphens=False):
        lines.append("".join(t for t, _s in ln).rstrip())
    return "\n".join(lines) + "\n"


def markdown(width=80):
    """CREDITS.md: every credit, as GitHub shows it, its lines wrapped to width for reading in a
    terminal too (never at a hyphen, and an address whole)."""
    def para(text, first="", rest=""):
        return textwrap.wrap(text, width, initial_indent=first, subsequent_indent=rest, break_on_hyphens=False,
                             break_long_words=False)

    out = [f"# {TITLE}", ""]
    out += para(INTRO.replace("LICENSE, skydrop/fonts and skydrop/music",
                              "[LICENSE](LICENSE), [skydrop/fonts](skydrop/fonts) and [skydrop/music](skydrop/music)")
                .replace("skydrop --licenses", "`skydrop --licenses`").replace("skydrop.exe's", "`skydrop.exe`'s"))
    out.append("")
    for heading, rows in SECTIONS:
        out += [f"## {heading}", ""]
        items = False
        for who, what in rows:
            if not who:
                if items:
                    out.append("")
                out += para(what) + [""]
                items = False
            else:
                out += para(f"- **{who}**: {what}", rest="  ")
                items = True
        if items:
            out.append("")
    out += para("The app shows these credits too: press `?`, then `c` (or Settings > About > Credits), or run "
                "`skydrop --credits`.") + [""]
    return "\n".join(out)


if __name__ == "__main__":
    sys.stdout.write(markdown())
