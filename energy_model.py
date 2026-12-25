"""Energy model v3: weights and calibration for the 1-10 energy score (used by analysis.energy_score).

Fitted on 3,813 tracks from your music library: 40 songs you rated by ear, plus your low- and
high-energy rekordbox playlists as a lighter guide. Each measurement is scaled by the library's median and
spread (clipped at 3 spreads), weighted and summed. The sum is turned into a library percentile, and that is
mapped onto a bell curve around CENTER, so most songs land between 4 and 8 and only the extremes reach 1-2 or 9-10.
"""
VERSION = 3

FEATURES = ["loud_main", "crest_db", "bpm", "log_centroid", "low_flux", "flatness", "sub_ratio"]
MEDIAN = [50.95630, 7.92085, 128.00000, 5.74373, 0.43913, 0.33479, 0.43261]
SPREAD = [1.82222, 1.60749, 8.90000, 0.78036, 0.24865, 0.09644, 0.25213]
WEIGHTS = [0.19921, -0.26319, 0.15376, -0.01884, -0.21761, 0.09693, 0.00203]
INTERCEPT = 5.86053
BPM_CAP = 135
CENTER = 6.0
WIDTH = 1.75

# The weighted sum at each library percentile, 0 to 100.
QUANTILES = [
    3.6039, 4.2294, 4.4580, 4.5526, 4.6294, 4.7362, 4.8379, 4.9005,
    4.9541, 4.9956, 5.0375, 5.0822, 5.1361, 5.1637, 5.2005, 5.2268,
    5.2506, 5.2716, 5.3058, 5.3324, 5.3556, 5.3787, 5.3976, 5.4170,
    5.4330, 5.4534, 5.4673, 5.4852, 5.5042, 5.5200, 5.5398, 5.5558,
    5.5759, 5.5901, 5.6067, 5.6227, 5.6357, 5.6496, 5.6669, 5.6794,
    5.6906, 5.7034, 5.7143, 5.7268, 5.7385, 5.7500, 5.7609, 5.7712,
    5.7813, 5.7971, 5.8113, 5.8222, 5.8346, 5.8471, 5.8570, 5.8696,
    5.8795, 5.8910, 5.9006, 5.9095, 5.9192, 5.9295, 5.9404, 5.9500,
    5.9604, 5.9702, 5.9804, 5.9915, 5.9997, 6.0110, 6.0251, 6.0400,
    6.0492, 6.0608, 6.0741, 6.0888, 6.1034, 6.1186, 6.1331, 6.1486,
    6.1648, 6.1801, 6.1915, 6.2093, 6.2298, 6.2483, 6.2762, 6.2960,
    6.3141, 6.3337, 6.3610, 6.3913, 6.4162, 6.4484, 6.4782, 6.5215,
    6.5790, 6.6350, 6.7359, 6.8832, 7.4157,
]


# ---------------------------------------------------------------- per-genre correction (2026-11-22)
# Your 240 round-2 ratings, 10 per genre, showed one scale doesn't fit every genre (deep house and melodic
# average about 5.2, electro house and bass about 7.8). Each genre gets its own level and slope on top of the
# v3 score: energy = a + b * v3 + slope * (v3 - 6). Scored on songs left out of the fit, within 1 point of your
# rating 60% of the time (v3 alone: 46%). A genre outside these groups gets the shared correction.
# The store keeps the raw v3 score; the correction is applied when a row is read, so a genre filled in later
# (online, by sound) changes the energy at once.
GROUPS = {
    "Tech House": r"^(tech house|latin tech|jackin house)$",
    "House": r"^(house|future house|dance - house|vocal house)$",
    "Bass House": r"^(bass house)$",
    "Techno": r"^(techno|hard techno|peak time techno|peak time / driving|raw / deep / hypnotic|industrial techno)$",
    "Afro House": r"^(afro house|dance - afro house|amapiano)$",
    "Deep House": r"^(deep house)$",
    "Minimal / Deep Tech": r"^(minimal / deep tech|deep tech|minimal)$",
    "Melodic House & Techno": r"^(melodic house & techno|melodic house|melodic techno|organic house / downtempo)$",
    "Progressive House": r"^(progressive house)$",
    "Indie Dance": r"^(indie dance)$",
    "Hip Hop": r"^(hip hop|hip-hop & rap|hip hop / throwbacks|wall slappers|hip-hop)$",
    "R&B": r"^(r&b|rnb|soul)$",
    "Trap": r"^(trap|future bass)$",
    "Twerk": r"^(twerk)$",
    "Latin": r"^(latin|latin pop|reggaeton|latin trap|moombahton|dancehall|afrobeat)$",
    "Pop": r"^(pop|pop / top 40|top 40|dance pop)$",
    "Dance": r"^(dance|dance & edm|dance / pop|dance / electro pop)$",
    "Electro House": r"^(electro house|big room|mainstage)$",
    "Bass": r"^(bass)$",
    "Dubstep": r"^(dubstep|riddim)$",
    "Disco": r"^(disco|nu disco|disco house)$",
    "Funky House": r"^(funky house)$",
    "UK Garage": r"^(ukg|uk garage|garage|speed garage)$",
    "Drum & Bass": r"^(drum & bass|drum and bass|jungle)$",
}

SHARED = [4.3117, 0.3628]                       # a, b for songs whose genre isn't in a group
GENRE_CAL = {  # group: [a, b, slope]
    'Afro House': [3.991, 0.326, -0.1847],
    'Bass': [5.327, 0.326, -0.0269],
    'Bass House': [4.4865, 0.326, 0.0795],
    'Dance': [5.2163, 0.326, 0.0653],
    'Deep House': [4.0831, 0.326, 0.2086],
    'Disco': [4.7114, 0.326, 0.1596],
    'Drum & Bass': [4.57, 0.326, -0.1018],
    'Dubstep': [4.7842, 0.326, -0.2191],
    'Electro House': [5.3332, 0.326, 0.119],
    'Funky House': [4.8457, 0.326, -0.203],
    'Hip Hop': [4.5237, 0.326, -0.1667],
    'House': [4.4375, 0.326, -0.0632],
    'Indie Dance': [4.6047, 0.326, 0.0245],
    'Latin': [5.0247, 0.326, 0.0837],
    'Melodic House & Techno': [3.8559, 0.326, 0.2169],
    'Minimal / Deep Tech': [3.6872, 0.326, -0.0544],
    'Pop': [4.6748, 0.326, 0.0805],
    'Progressive House': [4.1456, 0.326, 0.5038],
    'R&B': [4.1565, 0.326, -0.0977],
    'Tech House': [4.7941, 0.326, -0.1661],
    'Techno': [3.8149, 0.326, 0.0474],
    'Trap': [4.6584, 0.326, 0.1062],
    'Twerk': [4.4624, 0.326, -0.2438],
    'UK Garage': [4.6759, 0.326, -0.1678],
}


def genre_group(genre):
    import re
    g = (genre or "").strip().lower()
    return next((name for name, pat in GROUPS.items() if re.search(pat, g)), None)


def calibrated(v3, genre):
    """The energy you'd give this song (1-10), from its v3 score and genre."""
    if v3 is None:
        return None
    c = GENRE_CAL.get(genre_group(genre))
    e = c[0] + c[1] * v3 + c[2] * (v3 - 6) if c else SHARED[0] + SHARED[1] * v3
    return round(min(10.0, max(1.0, e)), 1)
