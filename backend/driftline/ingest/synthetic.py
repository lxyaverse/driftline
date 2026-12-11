"""Synthetic dataset generator, in the GRID envelope format.

Why this exists
---------------
The GRID starter dataset is proprietary and licensed only to registered
participants, so it cannot be committed and will not be present on a reviewer's
machine. Driftline therefore ships a generator that writes files in the same
format the real loader consumes: ``events_{seriesId}_grid.jsonl.zst``, envelopes
with ``sequenceNumber`` and ``occurredAt``, events typed ``actor-action-target``,
and state delivered as an initial ``seriesState`` followed by
``seriesStateDelta`` patches. The pipeline that runs on synthetic data is the
pipeline that runs on GRID data; only the directory changes.

Everything it produces is tagged ``SYNTHETIC`` end to end. Teams and champions
are invented, so no figure can be mistaken for a real team's tendency.

What it simulates
-----------------
The generator is not noise. It builds a league with properties Driftline is
designed to find, which is also how the analytics are tested:

* **Stable tendencies.** Each team has latent propensities (first herald
  contest, first drake, first blood, early tower, blue-side first-pick role,
  ban concentration) that persist across matches.
* **Real change points.** A scripted subset of ``(team, metric)`` pairs shift
  propensity on a known date. Ground truth is written to
  ``changepoints.json`` so the detector can be scored against it rather than
  eyeballed.
* **Fearless draft pressure.** Champions used by either team earlier in a
  series are unavailable later in it, so games three to five genuinely draft
  out of a thinner pool, and the depletion is the cause rather than a label.
* **A learnable result.** Game outcome is a function of team strength, draft
  composition balance and side, so a draft model has signal to find and an
  honest ceiling it cannot beat.
"""

from __future__ import annotations

import json
import logging
import math
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger("driftline.ingest.synthetic")

SEASON_START = datetime(2026, 1, 17, 17, 0, tzinfo=UTC)

# ---------------------------------------------------------------------------
# Invented league
# ---------------------------------------------------------------------------

TEAMS: list[tuple[str, str, str]] = [
    ("1001", "Vanta Collective", "VNT"),
    ("1002", "Halcyon Esports", "HAL"),
    ("1003", "Ironbark Gaming", "IRB"),
    ("1004", "Solstice Union", "SOL"),
    ("1005", "Nimbus Vanguard", "NMB"),
    ("1006", "Quartz Dynamo", "QTZ"),
    ("1007", "Everline Esports", "EVR"),
    ("1008", "Kestrel Academy", "KES"),
    ("1009", "Pyrewood Athletic", "PYR"),
    ("1010", "Tidalworks", "TDL"),
    ("1011", "Umbra Syndicate", "UMB"),
    ("1012", "Cobalt Meridian", "CBM"),
]

#: The team the application treats as "your team" for the self-scout view when
#: running on synthetic data. With GRID data this is a real Cloud9 roster id.
HOME_TEAM_ID = "1001"

ROLES = ["top", "jungle", "mid", "bot", "support"]

# (id, name, role, class). Invented champions: no real game's intellectual
# property appears anywhere in this repository.
CHAMPIONS: list[tuple[str, str, str, str]] = [
    ("2001", "Ashgrove", "top", "juggernaut"),
    ("2002", "Bastveil", "top", "tank"),
    ("2003", "Cragstone", "top", "tank"),
    ("2004", "Drelmaw", "top", "fighter"),
    ("2005", "Emberblade", "top", "fighter"),
    ("2006", "Forgereach", "top", "juggernaut"),
    ("2007", "Grimhast", "top", "fighter"),
    ("2008", "Hollowbane", "top", "tank"),
    ("2009", "Ironspire", "top", "tank"),
    ("2010", "Jorsel", "top", "juggernaut"),
    ("2011", "Keencrest", "top", "fighter"),
    ("2012", "Lumengrove", "top", "tank"),
    ("2013", "Marrowveil", "top", "juggernaut"),
    ("2014", "Noctstone", "top", "tank"),
    ("2015", "Oakenmaw", "top", "tank"),
    ("2016", "Prowlblade", "top", "fighter"),
    ("2017", "Quarrreach", "top", "fighter"),
    ("2018", "Ravelhast", "top", "juggernaut"),
    ("2019", "Sablebane", "top", "fighter"),
    ("2020", "Thornspire", "top", "tank"),
    ("2021", "Ursasel", "top", "tank"),
    ("2022", "Vexcrest", "top", "juggernaut"),
    ("2101", "Ashfen", "jungle", "fighter"),
    ("2102", "Bastvane", "jungle", "assassin"),
    ("2103", "Cragbriar", "jungle", "tank"),
    ("2104", "Drelclaw", "jungle", "assassin"),
    ("2105", "Emberlash", "jungle", "fighter"),
    ("2106", "Forgetrack", "jungle", "tank"),
    ("2107", "Grimowe", "jungle", "assassin"),
    ("2108", "Hollowfang", "jungle", "fighter"),
    ("2109", "Ironshade", "jungle", "tank"),
    ("2110", "Jorhunt", "jungle", "mage"),
    ("2111", "Keenprowl", "jungle", "fighter"),
    ("2112", "Lumenfen", "jungle", "assassin"),
    ("2113", "Marrowvane", "jungle", "fighter"),
    ("2114", "Noctbriar", "jungle", "assassin"),
    ("2115", "Oakenclaw", "jungle", "tank"),
    ("2116", "Prowllash", "jungle", "assassin"),
    ("2117", "Quarrtrack", "jungle", "fighter"),
    ("2118", "Ravelowe", "jungle", "tank"),
    ("2119", "Sablefang", "jungle", "assassin"),
    ("2120", "Thornshade", "jungle", "fighter"),
    ("2121", "Ursahunt", "jungle", "tank"),
    ("2122", "Vexprowl", "jungle", "mage"),
    ("2201", "Alderfrost", "mid", "mage"),
    ("2202", "Brightbloom", "mid", "mage"),
    ("2203", "Cindrember", "mid", "mage"),
    ("2204", "Duskalis", "mid", "assassin"),
    ("2205", "Elarelle", "mid", "mage"),
    ("2206", "Fathomweave", "mid", "mage"),
    ("2207", "Glassiss", "mid", "assassin"),
    ("2208", "Hexsong", "mid", "mage"),
    ("2209", "Inktide", "mid", "mage"),
    ("2210", "Jadecoil", "mid", "assassin"),
    ("2211", "Kyrrune", "mid", "mage"),
    ("2212", "Lanternfrost", "mid", "mage"),
    ("2213", "Arrowbloom", "mid", "mage"),
    ("2214", "Brackember", "mid", "mage"),
    ("2215", "Calderalis", "mid", "mage"),
    ("2216", "Dartelle", "mid", "assassin"),
    ("2217", "Everweave", "mid", "mage"),
    ("2218", "Flintiss", "mid", "mage"),
    ("2219", "Gullsong", "mid", "assassin"),
    ("2220", "Harrowtide", "mid", "mage"),
    ("2221", "Ivorycoil", "mid", "mage"),
    ("2222", "Jetrune", "mid", "assassin"),
    ("2301", "Arrowmoth", "bot", "marksman"),
    ("2302", "Bracksight", "bot", "marksman"),
    ("2303", "Caldergale", "bot", "marksman"),
    ("2304", "Dartan", "bot", "marksman"),
    ("2305", "Everrel", "bot", "marksman"),
    ("2306", "Flintsting", "bot", "marksman"),
    ("2307", "Gullquill", "bot", "marksman"),
    ("2308", "Harrowvolley", "bot", "marksman"),
    ("2309", "Ivorybolt", "bot", "marksman"),
    ("2310", "Jetwind", "bot", "marksman"),
    ("2311", "Kestarc", "bot", "marksman"),
    ("2312", "Loammoth", "bot", "marksman"),
    ("2313", "Almssight", "bot", "marksman"),
    ("2314", "Bellgale", "bot", "marksman"),
    ("2315", "Coalan", "bot", "marksman"),
    ("2316", "Dawnrel", "bot", "marksman"),
    ("2317", "Ebbsting", "bot", "marksman"),
    ("2318", "Faithquill", "bot", "marksman"),
    ("2319", "Gloamvolley", "bot", "marksman"),
    ("2320", "Hearthbolt", "bot", "marksman"),
    ("2321", "Iriswind", "bot", "marksman"),
    ("2322", "Jubilarc", "bot", "marksman"),
    ("2401", "Almsward", "support", "support"),
    ("2402", "Bellant", "support", "support"),
    ("2403", "Coalvigil", "support", "tank"),
    ("2404", "Dawnescent", "support", "support"),
    ("2405", "Ebbgrace", "support", "support"),
    ("2406", "Faithlamp", "support", "support"),
    ("2407", "Gloamtide", "support", "tank"),
    ("2408", "Hearthhaven", "support", "support"),
    ("2409", "Irisweal", "support", "support"),
    ("2410", "Jubilvow", "support", "tank"),
    ("2411", "Knelllull", "support", "support"),
    ("2412", "Larchward", "support", "support"),
    ("2413", "Almsant", "support", "support"),
    ("2414", "Bellvigil", "support", "support"),
    ("2415", "Coalescent", "support", "tank"),
    ("2416", "Dawngrace", "support", "support"),
    ("2417", "Ebblamp", "support", "support"),
    ("2418", "Faithtide", "support", "support"),
    ("2419", "Gloamhaven", "support", "tank"),
    ("2420", "Hearthweal", "support", "support"),
    ("2421", "Irisvow", "support", "support"),
    ("2422", "Jubillull", "support", "tank"),
]

CHAMPIONS_BY_ROLE: dict[str, list[tuple[str, str, str, str]]] = {
    role: [c for c in CHAMPIONS if c[2] == role] for role in ROLES
}

SPLITS = [
    ("3001", "LCX Winter Split 2026", SEASON_START, 11),
    ("3002", "LCX Spring Split 2026", SEASON_START + timedelta(days=84), 11),
    ("3003", "LCX Summer Split 2026", SEASON_START + timedelta(days=175), 11),
]

PATCHES = ["2026.1", "2026.3", "2026.5", "2026.7", "2026.9", "2026.11"]

#: How strongly a champion's own power contributes to the result, in logits.
CHAMPION_POWER_WEIGHT = 0.55

#: How much of a champion's power carries across a patch boundary. Below one,
#: so the meta genuinely moves and a team's comfort pick can fall out of it.
META_PERSISTENCE = 0.72


def build_champion_meta(rng: random.Random) -> dict[str, dict[str, float]]:
    """Per-patch champion power levels.

    Champions in a real game are not interchangeable, and which ones are strong
    changes every patch. Without this the simulated result depends only on team
    strength and class balance, draft carries almost no information, and a
    draft model trained on the output is correctly unable to beat a coin flip:
    an early revision measured a test AUC of 0.55 because there was nothing
    there to learn. Modelling champion power gives draft real stakes, and
    letting it move between patches creates the meta drift a scouting tool
    should be able to see.
    """
    meta: dict[str, dict[str, float]] = {}
    previous: dict[str, float] = {
        champion[0]: rng.gauss(0.0, 0.35) for champion in CHAMPIONS
    }
    for patch in PATCHES:
        current = {
            character_id: META_PERSISTENCE * power
            + math.sqrt(max(0.0, 1.0 - META_PERSISTENCE**2)) * rng.gauss(0.0, 0.35)
            for character_id, power in previous.items()
        }
        meta[patch] = current
        previous = current
    return meta

#: Binomial tendencies the simulator drives directly. Keys line up with the
#: metric registry in ``analytics.metrics`` so ground truth is comparable.
TENDENCIES = [
    "grub_control",
    "first_drake",
    "first_blood",
    "first_tower",
    "blue_first_pick_top",
    "ban_concentration",
]

#: Scripted regime changes: (team_id, tendency, trigger game index, new rate).
#: These are the change points the detector is expected to recover.
#:
#: The values are deliberately near the extremes. Contested first events run
#: through :func:`_duel`, where the opponent's propensity matters too, so a
#: latent swing of 0.40 compresses to roughly 0.17 in the rate actually
#: observed. Modelling a real strategic decision (a team that *starts*
#: contesting grubs goes from rarely to usually, not from 40% to 55%) needs the
#: latent swing to be large, and it keeps the validation honest: the detector is
#: scored against changes of the size coaching staffs actually make.
SCRIPTED_CHANGES: list[tuple[str, str, int, float]] = [
    ("1002", "grub_control", 34, 0.85),
    ("1004", "blue_first_pick_top", 30, 0.12),
    ("1006", "first_drake", 40, 0.22),
    ("1009", "ban_concentration", 28, 0.85),
    ("1003", "first_blood", 44, 0.80),
    ("1011", "first_tower", 36, 0.20),
]

#: How far a scripted team's starting rate sits from its post-change rate.
SCRIPTED_SWING = 0.60


# ---------------------------------------------------------------------------
# Team profiles
# ---------------------------------------------------------------------------


@dataclass
class TeamProfile:
    team_id: str
    name: str
    code: str
    strength: float
    tendencies: dict[str, float]
    pool: dict[str, list[tuple[str, float]]]
    tempo: float
    games_played: int = 0
    changes_applied: set[str] = field(default_factory=set)

    def rate(self, tendency: str) -> float:
        return self.tendencies.get(tendency, 0.5)

    def apply_due_changes(self) -> list[dict[str, Any]]:
        """Apply any scripted regime change whose trigger this game reaches."""
        fired: list[dict[str, Any]] = []
        for team_id, tendency, trigger, new_rate in SCRIPTED_CHANGES:
            if team_id != self.team_id or tendency in self.changes_applied:
                continue
            if self.games_played >= trigger:
                fired.append(
                    {
                        "team_id": self.team_id,
                        "team_name": self.name,
                        "metric": tendency,
                        "team_game_index": self.games_played,
                        "rate_before": round(self.tendencies[tendency], 4),
                        "rate_after": round(new_rate, 4),
                    }
                )
                self.tendencies[tendency] = new_rate
                self.changes_applied.add(tendency)
        return fired


def _build_pool(rng: random.Random) -> dict[str, list[tuple[str, float]]]:
    """Give a team a weighted champion pool per role, deeper in some roles."""
    pool: dict[str, list[tuple[str, float]]] = {}
    for role in ROLES:
        available = CHAMPIONS_BY_ROLE[role]
        depth = rng.randint(6, min(11, len(available)))
        picked = rng.sample(available, depth)
        # Zipf-ish weights so a team has clear comfort picks and fillers. This
        # is what makes Fearless depletion bite in games three to five.
        weights = [1.0 / (position + 1) ** rng.uniform(0.9, 1.5) for position in range(depth)]
        total = sum(weights)
        pool[role] = [(champ[0], weight / total) for champ, weight in zip(picked, weights, strict=False)]
    return pool


def build_profiles(rng: random.Random) -> dict[str, TeamProfile]:
    profiles: dict[str, TeamProfile] = {}
    for team_id, name, code in TEAMS:
        tendencies = {
            "grub_control": rng.uniform(0.30, 0.68),
            "first_drake": rng.uniform(0.34, 0.66),
            "first_blood": rng.uniform(0.38, 0.62),
            "first_tower": rng.uniform(0.35, 0.65),
            "blue_first_pick_top": rng.uniform(0.18, 0.62),
            "ban_concentration": rng.uniform(0.25, 0.62),
        }
        # Give scripted-change teams a starting rate far enough from the post
        # change rate that the shift is a real effect rather than a small-sample
        # coincidence. Moving away from the midpoint guarantees the full 0.40
        # swing instead of letting the clamp eat it, which is what made two of
        # the six scripted changes undetectable in an earlier revision.
        for scripted_team, tendency, _trigger, new_rate in SCRIPTED_CHANGES:
            if scripted_team == team_id:
                offset = SCRIPTED_SWING if new_rate <= 0.5 else -SCRIPTED_SWING
                tendencies[tendency] = round(min(0.90, max(0.10, new_rate + offset)), 3)
        profiles[team_id] = TeamProfile(
            team_id=team_id,
            name=name,
            code=code,
            strength=rng.uniform(-0.55, 0.55),
            tendencies=tendencies,
            pool=_build_pool(rng),
            tempo=rng.uniform(0.85, 1.15),
        )
    return profiles


# ---------------------------------------------------------------------------
# Draft simulation
# ---------------------------------------------------------------------------

#: Standard tournament draft. ``side`` is who acts; order matches the live
#: pick/ban sequence the Draft Board also implements.
BAN_PHASE_1 = ["blue", "red", "blue", "red", "blue", "red"]
PICK_PHASE_1 = ["blue", "red", "red", "blue", "blue", "red"]
BAN_PHASE_2 = ["red", "blue", "red", "blue"]
PICK_PHASE_2 = ["red", "blue", "blue", "red"]

CLASS_BALANCE_TARGET = {"tank": 1.0, "fighter": 1.0, "mage": 1.0, "marksman": 1.0, "support": 1.0}
CHAMPION_INDEX = {champ[0]: champ for champ in CHAMPIONS}


def _weighted_choice(
    rng: random.Random, candidates: list[tuple[str, float]], unavailable: set[str]
) -> str | None:
    options = [(cid, w) for cid, w in candidates if cid not in unavailable]
    if not options:
        return None
    total = sum(w for _, w in options)
    if total <= 0:
        return rng.choice([cid for cid, _ in options])
    roll = rng.uniform(0, total)
    running = 0.0
    for cid, weight in options:
        running += weight
        if roll <= running:
            return cid
    return options[-1][0]


def _any_champion(rng: random.Random, role: str, unavailable: set[str]) -> str | None:
    """Any available champion for a role, falling back to any role at all.

    By game five of a Fearless series a role's pool can be empty. Without the
    fallback the simulator emitted a handful of incomplete drafts, which then
    showed up downstream as a spurious model feature.
    """
    options = [c[0] for c in CHAMPIONS_BY_ROLE[role] if c[0] not in unavailable]
    if options:
        return rng.choice(options)
    anywhere = [c[0] for c in CHAMPIONS if c[0] not in unavailable]
    return rng.choice(anywhere) if anywhere else None


def simulate_draft(
    rng: random.Random,
    blue: TeamProfile,
    red: TeamProfile,
    fearless_blocked: set[str],
    recent_picks: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """Produce an ordered list of draft actions for one game.

    Returns dicts with ``side``, ``action`` (``pick``/``ban``), ``character_id``
    and ``role``. Fearless-blocked champions are excluded throughout, which is
    the mechanism that forces later games in a series off comfort picks.

    ``recent_picks`` maps a team id to the champions it has picked in its recent
    games, most frequent first. A team with a prepared ban phase bans what the
    opponent has actually been playing, so that is what the simulator models;
    targeting the opponent's *latent* pool instead left the behaviour and the
    measurement only loosely coupled, and the measured rates barely separated
    teams that prepare from teams that ban the meta.
    """
    actions: list[dict[str, Any]] = []
    used: set[str] = set(fearless_blocked)
    profiles = {"blue": blue, "red": red}
    roles_left = {"blue": list(ROLES), "red": list(ROLES)}
    recent = recent_picks or {}

    def ban(side: str) -> None:
        actor = profiles[side]
        opponent = profiles["red" if side == "blue" else "blue"]
        # ban_concentration is the chance the team spends this ban on the
        # opponent's most-played remaining champion rather than a meta threat.
        target: str | None = None
        if rng.random() < actor.rate("ban_concentration"):
            target = next(
                (cid for cid in recent.get(opponent.team_id, []) if cid not in used), None
            )
            if target is None:
                ranked: list[tuple[str, float]] = []
                for role in ROLES:
                    ranked.extend(opponent.pool[role])
                ranked.sort(key=lambda item: -item[1])
                target = next((cid for cid, _ in ranked if cid not in used), None)
        else:
            role = rng.choice(ROLES)
            target = _any_champion(rng, role, used)
        if target is None:
            return
        used.add(target)
        actions.append(
            {
                "side": side,
                "action": "ban",
                "character_id": target,
                "role": CHAMPION_INDEX[target][2],
            }
        )

    def pick(side: str) -> None:
        actor = profiles[side]
        remaining = roles_left[side]
        if not remaining:
            return
        if len(actions) and side == "blue" and not any(a["action"] == "pick" for a in actions):
            # Blue's first pick: blue_first_pick_top is the tendency under test.
            role = "top" if rng.random() < actor.rate("blue_first_pick_top") else rng.choice(
                [r for r in remaining if r != "top"] or remaining
            )
            role = role if role in remaining else remaining[0]
        else:
            role = rng.choice(remaining)
        target = _weighted_choice(rng, actor.pool[role], used)
        if target is None:
            target = _any_champion(rng, role, used)
        if target is None:
            return
        used.add(target)
        remaining.remove(role)
        actions.append(
            {"side": side, "action": "pick", "character_id": target, "role": role}
        )

    for side in BAN_PHASE_1:
        ban(side)
    for side in PICK_PHASE_1:
        pick(side)
    for side in BAN_PHASE_2:
        ban(side)
    for side in PICK_PHASE_2:
        pick(side)
    return actions


def _composition_score(picks: list[str]) -> float:
    """Reward a balanced class spread. Gives the draft model real signal."""
    counts: dict[str, int] = {}
    for cid in picks:
        klass = CHAMPION_INDEX[cid][3]
        klass = {"juggernaut": "fighter", "assassin": "fighter"}.get(klass, klass)
        counts[klass] = counts.get(klass, 0) + 1
    score = 0.0
    for klass in CLASS_BALANCE_TARGET:
        score -= abs(counts.get(klass, 0) - CLASS_BALANCE_TARGET[klass]) * 0.11
    if counts.get("tank", 0) == 0:
        score -= 0.18
    if counts.get("marksman", 0) == 0:
        score -= 0.14
    return score


# ---------------------------------------------------------------------------
# Game simulation
# ---------------------------------------------------------------------------


@dataclass
class SimulatedGame:
    game_number: int
    blue: TeamProfile
    red: TeamProfile
    draft: list[dict[str, Any]]
    winner_side: str
    duration_s: int
    patch: str
    objectives: list[dict[str, Any]]
    kills: list[dict[str, Any]]
    #: The generative margin and its parts, for validation only. Never written
    #: into the event stream: a model must infer these, not read them.
    truth: dict[str, float] = field(default_factory=dict)


def simulate_game(
    rng: random.Random,
    blue: TeamProfile,
    red: TeamProfile,
    game_number: int,
    fearless_blocked: set[str],
    patch: str,
    recent_picks: dict[str, list[str]] | None = None,
    champion_power: dict[str, float] | None = None,
) -> SimulatedGame:
    draft = simulate_draft(rng, blue, red, fearless_blocked, recent_picks)
    power = champion_power or {}
    blue_picks = [a["character_id"] for a in draft if a["action"] == "pick" and a["side"] == "blue"]
    red_picks = [a["character_id"] for a in draft if a["action"] == "pick" and a["side"] == "red"]

    # Early-game events, each driven by the acting team's own tendency so that
    # the rates Driftline measures are the rates that generated the data.
    objectives: list[dict[str, Any]] = []
    kills: list[dict[str, Any]] = []

    first_blood_side = "blue" if rng.random() < _duel(blue, red, "first_blood") else "red"
    kills.append({"side": first_blood_side, "clock_s": rng.randint(130, 540)})

    grub_side = "blue" if rng.random() < _duel(blue, red, "grub_control") else "red"
    grub_clock = rng.randint(330, 430)
    for index in range(rng.randint(2, 3)):
        objectives.append(
            {
                "side": grub_side if rng.random() < 0.8 else _flip(grub_side),
                "objective": "grub",
                "subtype": "voidgrub",
                "clock_s": grub_clock + index * rng.randint(6, 16),
            }
        )

    drake_side = "blue" if rng.random() < _duel(blue, red, "first_drake") else "red"
    objectives.append(
        {
            "side": drake_side,
            "objective": "drake",
            "subtype": rng.choice(["infernal", "mountain", "ocean", "cloud", "hextech"]),
            "clock_s": rng.randint(480, 660),
        }
    )

    tower_side = "blue" if rng.random() < _duel(blue, red, "first_tower") else "red"
    objectives.append(
        {
            "side": tower_side,
            "objective": "tower",
            "subtype": rng.choice(["outer_top", "outer_mid", "outer_bot"]),
            "clock_s": rng.randint(480, 900),
        }
    )

    herald_side = grub_side if rng.random() < 0.62 else _flip(grub_side)
    objectives.append(
        {"side": herald_side, "objective": "herald", "subtype": "herald", "clock_s": rng.randint(840, 1080)}
    )

    # Result: team strength, draft composition, side advantage, early leads.
    champion_edge = sum(power.get(c, 0.0) for c in blue_picks) - sum(
        power.get(c, 0.0) for c in red_picks
    )
    composition_edge = _composition_score(blue_picks) - _composition_score(red_picks)
    strength_edge = (blue.strength - red.strength) * 1.35
    draft_edge = champion_edge * CHAMPION_POWER_WEIGHT + composition_edge * 1.6
    event_edge = (
        (0.22 if drake_side == "blue" else -0.22)
        + (0.26 if tower_side == "blue" else -0.26)
        + (0.10 if first_blood_side == "blue" else -0.10)
    )
    noise = rng.gauss(0, 0.9)

    margin = strength_edge + draft_edge + 0.16 + event_edge + noise
    blue_win_prob = 1.0 / (1.0 + math.exp(-margin))
    winner_side = "blue" if rng.random() < blue_win_prob else "red"

    base_length = 1_850 / ((blue.tempo + red.tempo) / 2)
    duration_s = int(max(1_080, min(2_900, rng.gauss(base_length, 230))))

    # Mid and late game kills, skewed toward the eventual winner.
    for _ in range(rng.randint(14, 34)):
        clock = rng.randint(560, duration_s)
        bias = 0.62 if winner_side == "blue" else 0.38
        kills.append({"side": "blue" if rng.random() < bias else "red", "clock_s": clock})

    for objective, window in (("baron", (1_250, 2_100)), ("inhibitor", (1_300, 2_400))):
        if rng.random() < 0.78:
            objectives.append(
                {
                    "side": winner_side if rng.random() < 0.72 else _flip(winner_side),
                    "objective": objective,
                    "subtype": objective,
                    "clock_s": min(duration_s - 20, rng.randint(*window)),
                }
            )

    objectives.append(
        {"side": winner_side, "objective": "base", "subtype": "nexus", "clock_s": duration_s}
    )
    objectives.sort(key=lambda row: row["clock_s"])
    kills.sort(key=lambda row: row["clock_s"])

    return SimulatedGame(
        game_number=game_number,
        blue=blue,
        red=red,
        draft=draft,
        winner_side=winner_side,
        duration_s=duration_s,
        patch=patch,
        objectives=objectives,
        kills=kills,
        truth={
            "margin": round(margin, 5),
            "strength_edge": round(strength_edge, 5),
            "draft_edge": round(draft_edge, 5),
            "champion_edge": round(champion_edge * CHAMPION_POWER_WEIGHT, 5),
            "composition_edge": round(composition_edge * 1.6, 5),
            "event_edge": round(event_edge, 5),
            "side_edge": 0.16,
            "noise": round(noise, 5),
            "blue_win_prob": round(blue_win_prob, 5),
            "blue_won": 1.0 if winner_side == "blue" else 0.0,
        },
    )


def _duel(blue: TeamProfile, red: TeamProfile, tendency: str) -> float:
    """Blue's probability of winning a contested first event.

    Both teams' propensities matter, so a high-contest team facing another
    high-contest team does not simply get its base rate.
    """
    b, r = blue.rate(tendency), red.rate(tendency)
    denominator = b + r
    return 0.5 if denominator <= 0 else b / denominator


def _flip(side: str) -> str:
    return "red" if side == "blue" else "blue"


def _recent_pool(history: list[list[str]], window: int = 10) -> list[str]:
    """A team's recently played champions, most frequent first.

    Mirrors what the ``ban_concentration`` metric measures, so the simulated
    behaviour and the measurement are two views of the same thing.
    """
    frequency: dict[str, int] = {}
    for picks in history[-window:]:
        for character_id in picks:
            frequency[character_id] = frequency.get(character_id, 0) + 1
    return [cid for cid, _ in sorted(frequency.items(), key=lambda item: (-item[1], item[0]))]


# ---------------------------------------------------------------------------
# Envelope writing
# ---------------------------------------------------------------------------


class _EnvelopeWriter:
    """Writes GRID-shaped envelopes for one series."""

    def __init__(self, series_id: str, start: datetime) -> None:
        self.series_id = series_id
        self.clock = start
        self.sequence = 0
        self.lines: list[str] = []

    def _next(self, advance_s: float) -> str:
        self.sequence += 1
        self.clock += timedelta(seconds=max(0.4, advance_s))
        return self.clock.isoformat().replace("+00:00", "Z")

    def emit(
        self,
        event_type: str,
        actor: dict[str, Any],
        target: dict[str, Any],
        *,
        state: dict[str, Any] | None = None,
        delta: dict[str, Any] | None = None,
        advance_s: float = 2.0,
    ) -> None:
        occurred_at = self._next(advance_s)
        body: dict[str, Any] = {
            "type": event_type,
            "actor": actor,
            "target": target,
            "includesFullState": state is not None,
        }
        if state is not None:
            body["seriesState"] = state
        else:
            body["seriesStateDelta"] = delta or {}
        envelope = {
            "id": f"{self.series_id}-{self.sequence:06d}",
            "correlationId": f"corr-{self.series_id}",
            "occurredAt": occurred_at,
            "seriesId": self.series_id,
            "sequenceNumber": self.sequence,
            "events": [body],
        }
        self.lines.append(json.dumps(envelope, separators=(",", ":")))

    def write(self, path: Path) -> int:
        payload = ("\n".join(self.lines) + "\n").encode("utf-8")
        try:
            from compression import zstd  # type: ignore[import-not-found]

            with zstd.open(path, "wb") as handle:  # type: ignore[arg-type]
                handle.write(payload)
        except ImportError:
            import zstandard

            compressor = zstandard.ZstdCompressor(level=10)
            path.write_bytes(compressor.compress(payload))
        return len(self.lines)


def _team_node(profile: TeamProfile, side: str) -> dict[str, Any]:
    return {
        "id": profile.team_id,
        "name": profile.name,
        "nameShortened": profile.code,
        "side": side,
        "won": False,
        "score": 0,
        "players": [],
    }


def _game_node(game: SimulatedGame, started: bool, finished: bool) -> dict[str, Any]:
    return {
        "id": f"g{game.game_number}",
        "sequenceNumber": game.game_number,
        "type": "esports",
        "started": started,
        "finished": finished,
        "patch": game.patch,
        "map": {"name": "Standard Map"},
        "clock": {"currentSeconds": 0, "ticking": started and not finished},
        "teams": [_team_node(game.blue, "blue"), _team_node(game.red, "red")],
    }


def write_series_file(
    out_dir: Path,
    series_id: str,
    tournament: tuple[str, str],
    games: list[SimulatedGame],
    start: datetime,
    rng: random.Random,
) -> tuple[Path, int]:
    """Write one ``events_{seriesId}_grid.jsonl.zst`` file."""
    writer = _EnvelopeWriter(series_id, start)
    tournament_id, tournament_name = tournament
    teams = [games[0].blue, games[0].red]

    full_state: dict[str, Any] = {
        "id": series_id,
        "format": "best-of-five" if len(games) > 3 else "best-of-three",
        "started": True,
        "finished": False,
        "tournament": {"id": tournament_id, "name": tournament_name},
        "teams": [
            {"id": t.team_id, "name": t.name, "nameShortened": t.code, "score": 0} for t in teams
        ],
        "games": [_game_node(games[0], started=True, finished=False)],
    }
    writer.emit(
        "series-started-series",
        {"type": "series", "id": series_id},
        {"type": "series", "id": series_id},
        state=full_state,
        advance_s=1.0,
    )

    for position, game in enumerate(games):
        if position > 0:
            writer.emit(
                "game-started-game",
                {"type": "game", "id": f"g{game.game_number}"},
                {"type": "game", "id": f"g{game.game_number}"},
                delta={"games": _games_delta(games, position, started=True, finished=False)},
                advance_s=240.0,
            )

        _emit_draft(writer, game, rng)
        _emit_play(writer, game, rng)
        _emit_game_end(writer, games, position)

    return _finalise(writer, out_dir, series_id)


def _games_delta(
    games: list[SimulatedGame], position: int, *, started: bool, finished: bool
) -> list[dict[str, Any]]:
    """Build a games-array patch that names every game up to ``position``.

    Deltas carry ids, which is what lets the reader's list merge match on id
    rather than index. Earlier games are included as id-only stubs so the merge
    keeps them and ``game_index()`` resolves the live game correctly.
    """
    patch: list[dict[str, Any]] = []
    for index in range(position):
        patch.append({"id": f"g{games[index].game_number}", "finished": True, "started": True})
    patch.append(_game_node(games[position], started=started, finished=finished))
    return patch


def _clock_delta(game: SimulatedGame, clock_s: float) -> dict[str, Any]:
    return {
        "games": [
            {
                "id": f"g{game.game_number}",
                "clock": {"currentSeconds": int(clock_s), "ticking": True},
            }
        ]
    }


def _emit_draft(writer: _EnvelopeWriter, game: SimulatedGame, rng: random.Random) -> None:
    sides = {"blue": game.blue, "red": game.red}
    for position, action in enumerate(game.draft):
        profile = sides[action["side"]]
        champion = CHAMPION_INDEX[action["character_id"]]
        event_type = (
            "team-banned-character" if action["action"] == "ban" else "team-picked-character"
        )
        actor = {"type": "team", "id": profile.team_id, "state": {"name": profile.name}}
        target = {
            "type": "character",
            "id": champion[0],
            "name": champion[1],
            "state": {"name": champion[1], "role": champion[2]},
        }
        writer.emit(
            event_type,
            actor,
            target,
            delta={"games": [{"id": f"g{game.game_number}", "draftIndex": position}]},
            advance_s=rng.uniform(8, 26),
        )

        # Occasional provider correction, so the reversal path is exercised by
        # real data rather than only by unit tests: the same action is reversed
        # and immediately re-sent.
        if rng.random() < 0.012:
            writer.emit(
                event_type.replace("-banned-", "-!banned-").replace("-picked-", "-!picked-"),
                actor,
                target,
                delta={},
                advance_s=1.0,
            )
            writer.emit(event_type, actor, target, delta={}, advance_s=1.0)


def _emit_play(writer: _EnvelopeWriter, game: SimulatedGame, rng: random.Random) -> None:
    sides = {"blue": game.blue, "red": game.red}
    objective_types = {
        "grub": "team-killed-grub",
        "drake": "team-killed-drake",
        "herald": "team-killed-herald",
        "baron": "team-killed-baron",
        "tower": "team-destroyed-tower",
        "inhibitor": "team-destroyed-inhibitor",
        "base": "team-destroyed-base",
    }

    timeline: list[tuple[float, str, dict[str, Any]]] = []
    for row in game.objectives:
        timeline.append((row["clock_s"], "objective", row))
    for row in game.kills:
        timeline.append((row["clock_s"], "kill", row))
    timeline.sort(key=lambda item: item[0])

    previous_clock = 0.0
    for clock_s, kind, row in timeline:
        profile = sides[row["side"]]
        opponent = sides[_flip(row["side"])]
        advance = max(0.5, (clock_s - previous_clock) * 0.35)
        previous_clock = clock_s

        if kind == "objective":
            writer.emit(
                objective_types.get(row["objective"], f"team-killed-{row['objective']}"),
                {"type": "team", "id": profile.team_id},
                {
                    "type": row["objective"],
                    "id": f"{row['objective']}-{int(clock_s)}",
                    "state": {"type": row["subtype"]},
                },
                delta=_clock_delta(game, clock_s),
                advance_s=advance,
            )
        else:
            writer.emit(
                "player-killed-player",
                {
                    "type": "player",
                    "id": f"{profile.team_id}-p{rng.randint(1, 5)}",
                    "teamId": profile.team_id,
                },
                {
                    "type": "player",
                    "id": f"{opponent.team_id}-p{rng.randint(1, 5)}",
                    "teamId": opponent.team_id,
                },
                delta=_clock_delta(game, clock_s),
                advance_s=advance,
            )


def _emit_game_end(writer: _EnvelopeWriter, games: list[SimulatedGame], position: int) -> None:
    game = games[position]
    winner = game.blue if game.winner_side == "blue" else game.red
    loser = game.red if game.winner_side == "blue" else game.blue
    node = _game_node(game, started=True, finished=True)
    node["clock"] = {"currentSeconds": game.duration_s, "ticking": False}
    node["duration"] = game.duration_s
    node["winner"] = {"type": "team", "id": winner.team_id}
    for team in node["teams"]:
        team["won"] = team["id"] == winner.team_id
        team["score"] = 1 if team["id"] == winner.team_id else 0

    patch = [
        {"id": f"g{games[index].game_number}", "finished": True, "started": True}
        for index in range(position)
    ]
    patch.append(node)
    writer.emit(
        "game-ended-game",
        {"type": "team", "id": winner.team_id},
        {"type": "game", "id": f"g{game.game_number}"},
        delta={"games": patch},
        advance_s=6.0,
    )
    _ = loser


def _finalise(writer: _EnvelopeWriter, out_dir: Path, series_id: str) -> tuple[Path, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"events_{series_id}_grid.jsonl.zst"
    count = writer.write(path)
    return path, count


# ---------------------------------------------------------------------------
# Top-level generation
# ---------------------------------------------------------------------------


def generate(
    out_dir: Path,
    series_count: int = 220,
    seed: int = 20260112,
    force: bool = False,
) -> dict[str, Any]:
    """Generate a synthetic league and write it in GRID format.

    Returns a manifest describing what was produced, including the ground-truth
    change points so the detector can be scored rather than trusted.
    """
    out_dir = Path(out_dir)
    manifest_path = out_dir / "synthetic_manifest.json"
    if manifest_path.exists() and not force:
        existing = json.loads(manifest_path.read_text())
        if existing.get("series_count") == series_count and existing.get("seed") == seed:
            LOGGER.info("synthetic dataset already present at %s; reusing", out_dir)
            return existing

    if out_dir.exists():
        for stale in out_dir.glob("events_*_grid.jsonl*"):
            stale.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    profiles = build_profiles(rng)
    champion_meta = build_champion_meta(rng)
    team_ids = [team_id for team_id, _, _ in TEAMS]

    ground_truth: list[dict[str, Any]] = []
    series_rows: list[dict[str, Any]] = []
    total_games = 0
    total_events = 0
    #: Each team's picks, one list per game, in chronological order. Used to
    #: give prepared ban phases something real to target.
    pick_history: dict[str, list[list[str]]] = {team_id: [] for team_id, _, _ in TEAMS}
    #: game_key -> the generative margin and its parts. Written to a separate
    #: file so ``driftline validate`` can measure how much of the outcome was
    #: knowable at draft time, and therefore how close the draft model gets to
    #: the information actually available to it.
    game_truth: dict[str, dict[str, float]] = {}

    # Round-robin style scheduling across three splits, playoffs at the end of
    # each split as best-of-five.
    schedule: list[tuple[datetime, str, str, bool, str, str]] = []
    for tournament_id, tournament_name, split_start, weeks in SPLITS:
        for week in range(weeks):
            rng.shuffle(team_ids)
            for index in range(0, len(team_ids) - 1, 2):
                when = split_start + timedelta(days=week * 7, hours=index * 2)
                schedule.append(
                    (when, team_ids[index], team_ids[index + 1], False, tournament_id, tournament_name)
                )
        playoff_start = split_start + timedelta(days=weeks * 7 + 3)
        for index in range(0, 8, 2):
            schedule.append(
                (
                    playoff_start + timedelta(days=index // 2),
                    team_ids[index],
                    team_ids[index + 1],
                    True,
                    tournament_id,
                    f"{tournament_name} Playoffs",
                )
            )

    schedule.sort(key=lambda row: row[0])
    schedule = schedule[:series_count]

    for position, (when, team_a, team_b, is_playoff, tournament_id, tournament_name) in enumerate(
        schedule
    ):
        series_id = f"90{position:04d}"
        blue_first, red_first = (
            (profiles[team_a], profiles[team_b])
            if position % 2 == 0
            else (profiles[team_b], profiles[team_a])
        )
        best_of = 5 if is_playoff else 3
        needed = best_of // 2 + 1
        patch = PATCHES[min(len(PATCHES) - 1, (when - SEASON_START).days // 42)]

        # Fearless: every champion used by either team in this series is locked
        # out of later games in it.
        blocked: set[str] = set()
        wins = {blue_first.team_id: 0, red_first.team_id: 0}
        games: list[SimulatedGame] = []

        for game_number in range(1, best_of + 1):
            # Sides alternate after game one, as they do in practice.
            if game_number == 1:
                blue, red = blue_first, red_first
            else:
                previous = games[-1]
                loser = previous.red if previous.winner_side == "blue" else previous.blue
                winner = previous.blue if previous.winner_side == "blue" else previous.red
                blue, red = loser, winner

            for profile in (blue, red):
                profile.games_played += 1
                for fired in profile.apply_due_changes():
                    fired["series_id"] = series_id
                    fired["occurred_at"] = when.isoformat().replace("+00:00", "Z")
                    ground_truth.append(fired)

            recent = {
                profile.team_id: _recent_pool(pick_history[profile.team_id])
                for profile in (blue, red)
            }
            game = simulate_game(
                rng, blue, red, game_number, blocked, patch, recent, champion_meta[patch]
            )
            games.append(game)
            game_truth[f"{series_id}:{game_number}"] = {
                **game.truth,
                "blue_team_id": blue.team_id,
                "red_team_id": red.team_id,
                "patch": patch,
            }
            blocked.update(a["character_id"] for a in game.draft if a["action"] == "pick")

            for side, profile in (("blue", blue), ("red", red)):
                pick_history[profile.team_id].append(
                    [
                        a["character_id"]
                        for a in game.draft
                        if a["action"] == "pick" and a["side"] == side
                    ]
                )

            winner_profile = blue if game.winner_side == "blue" else red
            wins[winner_profile.team_id] += 1
            if max(wins.values()) >= needed:
                break

        _path, line_count = write_series_file(
            out_dir, series_id, (tournament_id, tournament_name), games, when, rng
        )
        total_games += len(games)
        total_events += line_count
        series_rows.append(
            {
                "series_id": series_id,
                "tournament_id": tournament_id,
                "tournament_name": tournament_name,
                "start_time": when.isoformat().replace("+00:00", "Z"),
                "format": f"best-of-{best_of}",
                "fearless": True,
                "team_a_id": blue_first.team_id,
                "team_b_id": red_first.team_id,
                "games": len(games),
            }
        )

    _write_meta(out_dir, series_rows)
    (out_dir / "changepoints.json").write_text(json.dumps(ground_truth, indent=2))
    (out_dir / "game_truth.json").write_text(json.dumps(game_truth, indent=2))

    manifest = {
        "source": "SYNTHETIC",
        "generator_version": "1.0.0",
        "seed": seed,
        "series_count": len(series_rows),
        "game_count": total_games,
        "envelope_count": total_events,
        "team_count": len(TEAMS),
        "champion_count": len(CHAMPIONS),
        "home_team_id": HOME_TEAM_ID,
        "ground_truth_changepoints": len(ground_truth),
        "patches": list(PATCHES),
        "champion_power_weight": CHAMPION_POWER_WEIGHT,
        "meta_persistence": META_PERSISTENCE,
        "generated_at": datetime.now(UTC).isoformat(),
        "notice": (
            "Synthetic data in GRID envelope format. Teams and champions are invented. "
            "Not GRID data and must never be presented as GRID data."
        ),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2))
    LOGGER.info(
        "generated %d series / %d games / %d envelopes into %s",
        len(series_rows),
        total_games,
        total_events,
        out_dir,
    )
    return manifest


def _write_meta(out_dir: Path, series_rows: list[dict[str, Any]]) -> None:
    """Write ``meta/`` CSVs mirroring the starter repository's layout."""
    import csv

    meta = out_dir / "meta"
    meta.mkdir(parents=True, exist_ok=True)

    with (meta / "teams.csv").open("w", newline="", encoding="utf-8") as handle:
        out = csv.writer(handle)
        out.writerow(["team_id", "name", "name_shortened"])
        out.writerows([[tid, name, code] for tid, name, code in TEAMS])

    with (meta / "characters.csv").open("w", newline="", encoding="utf-8") as handle:
        out = csv.writer(handle)
        out.writerow(["character_id", "name", "role", "class"])
        out.writerows([list(c) for c in CHAMPIONS])

    with (meta / "tournaments.csv").open("w", newline="", encoding="utf-8") as handle:
        out = csv.writer(handle)
        out.writerow(["tournament_id", "name", "start_date"])
        out.writerows(
            [[tid, name, start.date().isoformat()] for tid, name, start, _ in SPLITS]
        )

    with (meta / "series.csv").open("w", newline="", encoding="utf-8") as handle:
        fields = [
            "series_id",
            "tournament_id",
            "tournament_name",
            "start_time",
            "format",
            "fearless",
            "team_a_id",
            "team_b_id",
            "games",
        ]
        out = csv.DictWriter(handle, fieldnames=fields)
        out.writeheader()
        out.writerows(series_rows)
