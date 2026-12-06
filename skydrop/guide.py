"""The radar guide card (press i on the Radar screen): what everything on the
radar means and what every control does."""

from .palettes import PALETTE_DIR
from .paths import pretty_path
from .text import wrap

# (heading, [(term, explanation)]) -- terms may be "" for a plain paragraph
RADAR_GUIDE = [
    ("What you're looking at", [
        ("", "skydrop shows radar two ways. Site radar is one radar's own products: a NEXRAD (WSR-88D) or an "
             "airport TDWR, in the National Weather Service's Level 3 products (every elevation, velocity, "
             "dual-polarization fields, storm tracking and more) or the radar's own Level 2 scans at full "
             "resolution, every tilt. Mosaic is NOAA's national composite of all radars: smoother and wider, "
             "but with less detail. Switch with m or the Site radar / Mosaic chips."),
        ("Corner card", "radar ID, product, elevation angle and the time of the frame on screen."),
        ("Timeline", "the line under the map: its buttons play, pause, step and jump; each dot is a scan in the "
                     "loop and ● is the one on screen (click a dot to show it); then the scan's time and age "
                     "('latest' within a minute). LIVE, ARCHIVE or FILE says what plays: click it to switch "
                     "views or close the file. The loop replays the last few scans so you can see movement."),
        ("◆ and rings", "the orange diamond, with rings around it, marks the radar shown on site radar and "
                        "moves on to the next radar as the map roams; on the mosaic it marks your location. "
                        "The yellow outline is your ZIP code."),
    ]),
    ("The toolbox", [
        ("Cards", "the sidebar is a stack of cards: Radar (which radar, or the mosaic), Product, Elevation, "
                  "Loop, Map (background, opacity, smoothing, turn, panes), Layers and Tools, then what's under "
                  "the mouse, storm cells, alerts in view and the nowcast."),
        ("▾ ▸", "a click on a card's title bar (its arrow) rolls the card up into the bar, which then sums it "
                "up, and down again. They stay as you leave them (Settings > Radar > Toolbox)."),
        ("Chips", "pick one of several: product, elevation, panes, site radar or mosaic. The filled, "
                  "brightly colored chip is the one in use; click another to switch."),
        ("■ □", "switches: the layers, smoothing, Auto and Inspect. ■ is on, □ is off; click to flip."),
        ("Keys", "one-shot actions (drawn as keycaps): ◀ ▶ step to another radar or scan, − + change a number, the "
                      "timeline keys play, pause and jump."),
        ("Row keys", "the key after a row's caption steps through that row (Shift, or the key beside it, steps "
                     "back); the key after a switch or a button does what a click on it does; a card's title "
                     "shows the keys that work across the card. All of them follow Settings > Radar > Keys."),
        ("Auto", "on: the radar nearest the middle of the map is used, and it changes as you pan. Turn it "
                 "off, or step with ◀ ▶, to stay on one radar."),
        ("Home, Sites", "Home goes to your home radar (Settings > Radar > Home radar). Sites… lists every "
                        "radar, your starred ones (★) first: * there stars one, s shows only those, h makes one "
                        "your home radar."),
        ("Lists", "cards that open over the map: Sites (every radar, with a filter), Layers, Alerts, "
                  "Placefiles, Markers, Radar data, Keys, Color tables, Warning colors and GPS. Arrows or a "
                  "click pick a row, enter does its main thing, letters do the rest, / finds, Esc closes. What "
                  "a card changes is saved at once."),
    ]),
    ("Products (Level 3)", [
        ("REF  Reflectivity", "how much energy bounces back, in dBZ: how heavy the rain, snow or hail is. "
                              "Blue and green are light, yellow moderate, orange and red heavy, magenta "
                              "and white extreme (usually hail). Composite shows the highest value in the "
                              "whole column above each point."),
        ("VEL  Velocity", "wind blowing toward the radar (green) or away from it (red), measured along the "
                          "beam. Bright green right next to bright red is a 'couplet': rotation, the sign "
                          "of a possible tornado. Purple means range folded (the radar couldn't tell)."),
        ("SRM  Storm-relative motion", "velocity with the average storm motion taken out, so rotation "
                                       "inside a moving storm stands out better."),
        ("CC  Correlation coefficient", "how alike the targets in the beam are. Near 1 (red, pink) is "
                                        "uniform rain or snow; 0.8-0.95 is mixed: hail, melting snow. Low "
                                        "values (blue, purple) are non-weather: birds, bugs, smoke, ground "
                                        "clutter, or tornado debris. A low-CC blob on a velocity couplet is "
                                        "a debris signature: a tornado on the ground."),
        ("ZDR  Differential reflectivity", "the shape of what's in the beam. Positive (yellow to red) "
                                           "means flattened big raindrops; near zero is hail, snow or "
                                           "drizzle; very high values are huge drops or insects."),
        ("KDP  Specific differential phase", "how much liquid water is packed in. High KDP (yellow and "
                                             "warmer) means very heavy rain and a flash-flood risk."),
        ("HC  Hydrometeor classification", "the radar's best guess of what it sees: rain, heavy rain, big "
                                           "drops, hail, graupel, wet or dry snow, ice crystals, "
                                           "biological, clutter. Hybrid blends the lowest usable beams."),
        ("VIL  Vertically integrated liquid", "all the water in a storm's column, in kg/m². Above 40-50 "
                                              "points to strong storms and hail."),
        ("ET  Echo tops", "how tall the storms are, in thousands of feet. Tops above 40,000-50,000 ft "
                          "mean strong thunderstorms."),
        ("ACC  Precipitation", "Rate is how hard it's raining right now (inches per hour); 1-hour, 3-hour, "
                               "24-hour and Storm total are what has already fallen, estimated by the radar."),
        ("SW  Spectrum width", "how much the winds vary inside each beam: high values mean turbulence, "
                               "shear, or a strong rotation's edge."),
        ("TDWR", "the airport radars' own reflectivity and velocity, short range and fast; TZL is their long "
                 "range reflectivity."),
    ]),
    ("Products (Level 2)", [
        ("", "Level 2 is the radar's whole scan as it measured it: every tilt at full resolution (a scan is 4 "
             "to 20 MB, every 4 to 6 minutes). REF, VEL, SW, ZDR and RHO (the same as CC) as above, plus PHI, "
             "differential phase, and CFP, the power the clutter filter took out. The newest scan comes in "
             "pieces as it is made, so the loop's last frame can be a few seconds old."),
    ]),
    ("Elevation (tilts)", [
        ("", "The radar scans at several angles, lowest first: about 0.5°, 0.9°, 1.3°, 1.8°, 2.4° and "
             "3.1° in Level 3, and every angle of the scan in Level 2; the scan strategy sets the exact "
             "angles and the corner card shows the real one. Some radars also scan lower than 0.5°: Level 3 "
             "calls those tilts X, Y and Z, first in the toolbox (dimmed where the radar has none). The "
             "lowest sees closest to the ground near the "
             "radar, but the beam climbs with distance; Inspect shows how high it is. Higher tilts look into "
             "the middle of storms: hail cores and rotation aloft. VIL, echo tops, rainfall and composite use "
             "the whole scan, so they have no tilts."),
    ]),
    ("Radar status", [
        ("VCP", "the scan strategy number (for example 215 or 35)."),
        ("Precipitation mode", "fast scans for storms. Clear air mode scans slowly and very "
                               "sensitively, so it shows insects, birds and dust on calm days."),
        ("Status dot", "green: newest scan under 5 minutes old; yellow: under 30; red: older (the radar "
                       "may be down for maintenance; try another with n)."),
    ]),
    ("Storm symbols (site radar)", [
        ("○ R6", "a storm cell tracked by the radar's SCIT algorithm, with its ID."),
        ("Gray dots", "where the cell has been (past track)."),
        ("White line •─•", "where it's forecast to be every 15 minutes, up to an hour ahead. 'reaches "
                           "you ~7:52 PM' in the cell list means that track passes within 4 miles of home."),
        ("▲ yellow", "probable severe hail (POSH 50% or more), with the largest expected size."),
        ("△ green", "hail likely, probably not severe."),
        ("◎ yellow ring", "a mesocyclone: a rotating updraft found by the MDA algorithm; thicker is "
                          "stronger."),
        ("▼ red", "a tornado vortex signature (TVS): strong rotation near the ground. Outlined only: an "
                  "elevated TVS, rotation higher up."),
    ]),
    ("Warning boxes", [
        ("Red", "Tornado Warning. Thicker with OBSERVED: a tornado has been confirmed. Pink PDS: "
                "particularly dangerous situation. Purple: TORNADO EMERGENCY."),
        ("Yellow", "Severe Thunderstorm Warning; orange when a tornado is possible or the damage threat "
                   "is destructive."),
        ("Green", "Flash Flood Warning (pink for a flash flood emergency)."),
        ("Others", "orange: special marine warning; violet: snow squall; pink: extreme wind; tan: dust storm. "
                   "Settings > Radar > Warnings sets which kinds show, and the Warning colors card each one's "
                   "color, width, border and fill."),
        ("Dashed lines", "SPC watches: red for a tornado watch, gold for a severe thunderstorm watch."),
        ("White arrow", "where the warned storm is headed over the next 15 minutes, from the warning text."),
    ]),
    ("Layers", [
        ("Tracks", "storm cells, tracks, hail, mesocyclone and TVS symbols."),
        ("Warnings", "warning boxes and watch outlines."),
        ("Cities / Temps", "place names; the newest temperature at nearby weather stations."),
        ("Range", "rings every 50 km (31 mi) around the radar, and the edge of this product's coverage."),
        ("Sites", "every radar on the map; click one to switch to it, middle-click for the nearest NEXRAD."),
        ("Markers", "your own places (the Markers card): @ adds one at the mouse (m with the WASD keys; Keys "
                    "below has yours), M shows or hides them."),
        ("Placefiles", "GRLevelX placefiles (spotters, lightning and more) from the Placefiles card."),
        ("Layers card", "every layer in drawing order, top first: move one up or down, turn it off, or show "
                        "it in only some panes."),
    ]),
    ("Panes", [
        ("1, 2, 4", "linked maps showing the same place and time; two can sit side by side or stacked. Each "
                    "pane has its own product, tilt, background and smoothing: click a pane (or V) to make it "
                    "the active one, and the toolbox changes it. Drag a divider to resize them. Hold Ctrl (or "
                    "set Pane cursor to always) for a cursor in every pane at the mouse's place."),
    ]),
    ("Timeline and archive", [
        ("Loop", "the last Length minutes of scans, up to Frames of them, played at Speed (minutes of radar "
                 "time a second) and holding the last frame for Pause: the Loop card's rows, and Settings > "
                 "Radar > Timeline."),
        ("Archive", "A shows the radar of another time: the loop ends at the archive time; { and } step it "
                    "an hour, PgUp and PgDn a day. Level 3 goes back to 2020, Level 2 to the 1990s."),
        ("Open file", "O opens a radar file (Level 2 or Level 3, from disk or an address): the map goes to "
                      "its radar and the timeline says FILE; Esc closes it. A saved warning text opens too: "
                      "its outline goes on the map and its text in the Alerts reader."),
    ]),
    ("The map", [
        ("Turn", "right-drag turns the map (or the turn keys); the compass shows north. ^ puts north back up."),
        ("Zoom and pan", "the wheel zooms at the mouse, drag pans, the arrow keys pan, + and - zoom."),
        ("Crosshair", "C draws a crosshair at the map's center; X copies the coordinates under it."),
        ("GPS", "with a GPS set (Settings > Radar > Location), G keeps the map on your position."),
    ]),
    ("Alerts", [
        ("Alerts card", "every storm-based warning in the country, nearest the map center first: its kind, "
                        "office, number, times, distance and counties. Enter goes there (or shows its text: "
                        "Settings > Radar > Warnings), v shows the full text with every update, a shows the "
                        "last six hours' too."),
    ]),
    ("Inspect and hover", [
        ("Click the map", "puts a crosshair there and shows the value, distance and direction from the "
                          "radar, how high the beam is, and where the point is. Or press x and move the "
                          "crosshair with the arrows; x or Esc stops."),
        ("Hover", "the value under the mouse pointer shows as you move it, in the sidebar or in a box by "
                  "the mouse (Settings > Radar > Hover text), with the warnings it's in. Over a placefile "
                  "icon or line you also get its details, over a radar site icon its name."),
        ("Drag", "pans the map; a right-drag turns it. The wheel zooms, a double-click zooms in (a right "
                 "double-click out), a right click centers the map there and a middle click shows the "
                 "nearest NEXRAD."),
    ]),
    ("Your own colors", [
        ("", "Every product uses a GRLevelX-style color table (.pal). To change one, use the Color tables "
             "card (Settings > Radar > Color tables: a file or an address for each product), or put a file "
             "named ref.pal, vel.pal, sw.pal, cc.pal, zdr.pal, kdp.pal, phi.pal, hc.pal, et.pal, vil.pal, "
             "rate.pal or precip.pal in " + pretty_path(PALETTE_DIR) + "."),
    ]),
    ("Where the data comes from", [
        ("Radar products", "NOAA's open NEXRAD Level 3 and Level 2 archives on Amazon Web Services and the "
                           "Level 2 real-time feed, with the NWS tgftp server for the newest storm-tracking "
                           "products."),
        ("Storm details", "the Iowa Environmental Mesonet (cell attributes, warning boxes, warning texts, "
                          "storm reports)."),
        ("Radar list and alerts", "the National Weather Service API (the TDWR list too)."),
        ("More", "I (or Info… in the Tools card) opens the data and technology card: where each picture's "
                 "data comes from, how skydrop decodes it and how the picture is built and sent to the terminal."),
    ]),
]


def guide_lines(width, ascii_only=False, keys=None, own_keys=False):
    """The guide as styled lines wrapped to width; keys: [(keys, what they do)] for its Keys part
    (the layout in use, with your own keys). own_keys: the WASD layout or keys of your own, which
    the guide's text (written for skydrop's layout) says at its top."""
    sections = list(RADAR_GUIDE)
    if own_keys and keys:
        head, rows = sections[0]
        sections[0] = (head, [("", "The keys this guide names are skydrop's own layout; you use the WASD "
                                   "layout or keys of your own, and Keys, near the end, lists the ones that "
                                   "work now.")] + list(rows))
    if keys:
        at = next((i for i, (h, _r) in enumerate(sections) if h == "Your own colors"), len(sections))
        sections.insert(at, ("Keys", list(keys) + [("", "Settings > Radar > Keys picks skydrop's layout or "
                                                        "WASD, and the Keys card sets your own key for any of "
                                                        "these.")]))
    return section_lines(sections, width, ascii_only)


def section_lines(sections, width, ascii_only=False, hyphens=True):
    """[(heading, [(term, text)])] as styled lines wrapped to width: each heading in capitals, each
    term in a column with its text beside it (a long term on a line of its own). hyphens=False
    never breaks a line at a hyphen."""
    out = []
    term_w = max(14, min(24, width // 4))
    for heading, rows in sections:
        if out:
            out.append([])
        out.append([(heading.upper(), "paneltitle")])
        for term, text in rows:
            if ascii_only:
                term = (term.replace("○", "o").replace("▲", "^").replace("△", "^").replace("◎", "O")
                        .replace("▼", "V").replace("•─•", "*-*"))
            if not term:
                out += [[(ln[0][0], "panel")] for ln in wrap(text, width, "panel", 0, hyphens)]
                continue
            if len(term) > term_w:
                out.append([(term, "panellabel")])
                for ln in wrap(text, width - 4, "panel", 0, hyphens):
                    out.append([("    ", "panel")] + [(t, "panel") for t, _s in ln])
                continue
            lines = wrap(text, width - term_w - 1, "panel", 0, hyphens)
            for k, ln in enumerate(lines or [[("", "panel")]]):
                head = (term if k == 0 else "").ljust(term_w)[:term_w]
                out.append([(head + " ", "panellabel" if k == 0 else "panel")] + [(t, "panel") for t, _s in ln])
    return out
