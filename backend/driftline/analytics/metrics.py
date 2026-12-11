"""The metric registry: the atoms every other module reasons about.

A *metric* is one measurable macro tendency, evaluated once per team per game.
Keeping them in a registry rather than scattering SQL through the codebase buys
three things: the UI can list what is available without hardcoding it, a metric
that cannot be computed on a given dataset can be withheld cleanly rather than
returning a wrong number, and the change-point detector, the Fearless arc model
and the persistence backtest all consume exactly the same definition, so three
screens can never disagree about what "first drake rate" means.

Binomial metrics record a success and a trial count per game. A metric that does
not apply to a game simply has no row, which keeps denominators honest without
any special-case code: ``blue_first_pick_top`` exists only for games the team
played on blue side, so its rate is automatically over blue-side games.

Every metric declares ``requires``, the dataset capabilities it depends on. The
feature builder checks those against what the ingested data actually contains
and skips metrics it cannot support, recording why. This is how Driftline
handles the parts of the GRID schema that are documented but not guaranteed to
be populated for every tournament: it measures first and degrades explicitly,
rather than assuming and reporting a zero.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Family = Literal["binomial", "continuous"]
Direction = Literal["higher_is_aggressive", "higher_is_slower", "neutral"]


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    family: Family
    group: str
    description: str
    #: Shown next to a drift flag, phrased as what the change means in practice.
    interpretation: str
    requires: tuple[str, ...] = ()
    direction: Direction = "neutral"
    unit: str | None = None
    #: Lower bound on games before the metric is scored at all.
    min_sample: int = 8

    def as_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "family": self.family,
            "group": self.group,
            "description": self.description,
            "interpretation": self.interpretation,
            "requires": list(self.requires),
            "direction": self.direction,
            "unit": self.unit,
            "min_sample": self.min_sample,
        }


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------

#: Capability keys a dataset may or may not provide. Determined by inspection
#: of the ingested warehouse, never assumed.
CAP_OBJECTIVES = "objectives"
CAP_KILLS = "kills"
CAP_DRAFT = "draft"
CAP_CHAMPION_ROLES = "champion_roles"
CAP_WINNERS = "winners"
CAP_DURATION = "duration"
CAP_MEASURED_CLOCK = "measured_clock"

CAPABILITY_LABELS = {
    CAP_OBJECTIVES: "Objective events (drake, grub, tower, baron)",
    CAP_KILLS: "Kill events",
    CAP_DRAFT: "Pick and ban events",
    CAP_CHAMPION_ROLES: "Champion role metadata",
    CAP_WINNERS: "Game winner in series state",
    CAP_DURATION: "Game duration",
    CAP_MEASURED_CLOCK: "In-game clock from series state",
}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

METRICS: tuple[Metric, ...] = (
    Metric(
        key="grub_control",
        label="Grub majority",
        family="binomial",
        group="Early jungle",
        description=(
            "Took more than half of the game's void grubs. One trial per game."
        ),
        interpretation=(
            "A rise means they are committing the jungler and a lane to the first "
            "grub spawn. Expect earlier two-versus-two pressure on that side of the map."
        ),
        requires=(CAP_OBJECTIVES,),
        direction="higher_is_aggressive",
    ),
    Metric(
        key="first_drake",
        label="First drake",
        family="binomial",
        group="Early jungle",
        description="Secured the first drake of the game.",
        interpretation=(
            "A rise means they are prioritising the drake timer over the opposite "
            "side of the map. A fall usually means they have traded it for grubs or a lane swap."
        ),
        requires=(CAP_OBJECTIVES,),
        direction="higher_is_aggressive",
    ),
    Metric(
        key="first_tower",
        label="First tower",
        family="binomial",
        group="Lane pressure",
        description="Destroyed the first tower of the game.",
        interpretation=(
            "A rise means they are converting lane leads into plates and map control "
            "rather than holding for a later teamfight window."
        ),
        requires=(CAP_OBJECTIVES,),
        direction="higher_is_aggressive",
    ),
    Metric(
        key="first_blood",
        label="First blood",
        family="binomial",
        group="Lane pressure",
        description="Scored the first kill of the game.",
        interpretation=(
            "A rise means more early skirmishing. Pair it with the grub rate to tell "
            "a jungle-led change from a solo-lane one."
        ),
        requires=(CAP_KILLS,),
        direction="higher_is_aggressive",
    ),
    Metric(
        key="first_baron",
        label="First baron",
        family="binomial",
        group="Mid game",
        description="Secured the first baron of the game.",
        interpretation=(
            "A rise means they are willing to commit to the baron timer, often a sign "
            "of a composition change rather than a habit change."
        ),
        requires=(CAP_OBJECTIVES,),
        direction="higher_is_aggressive",
    ),
    Metric(
        key="blue_first_pick_top",
        label="Blue first pick on top lane",
        family="binomial",
        group="Draft",
        description=(
            "On blue side, used the first pick of the draft on a top-lane champion."
        ),
        interpretation=(
            "A rise means they are prioritising the top-lane matchup with first pick. "
            "It is the clearest single read on what they value most in draft."
        ),
        requires=(CAP_DRAFT, CAP_CHAMPION_ROLES),
    ),
    Metric(
        key="ban_concentration",
        label="Targeted bans",
        family="binomial",
        group="Draft",
        description=(
            "Share of the team's bans aimed at the opponent's ten most-picked "
            "champions from their previous ten games."
        ),
        interpretation=(
            "A rise means they are banning the player rather than the meta. It tells "
            "you their bans are prepared, so your comfort picks are unlikely to survive."
        ),
        requires=(CAP_DRAFT,),
    ),
    Metric(
        key="blue_side_win",
        label="Blue-side result",
        family="binomial",
        group="Result",
        description="Won the game while on blue side.",
        interpretation=(
            "Context rather than a tendency. Use it to check whether a drift in draft "
            "behaviour has actually changed results yet."
        ),
        requires=(CAP_WINNERS,),
    ),
    Metric(
        key="game_length_min",
        label="Game length",
        family="continuous",
        group="Tempo",
        description="Game duration in minutes.",
        interpretation=(
            "A fall means they are closing games faster, which usually follows a "
            "change in how early they take the first tower."
        ),
        requires=(CAP_DURATION,),
        direction="higher_is_slower",
        unit="min",
    ),
    Metric(
        key="first_drake_clock_min",
        label="First drake timing",
        family="continuous",
        group="Tempo",
        description="Minutes into the game when the team took its first drake.",
        interpretation=(
            "An earlier timing means the bot lane is getting priority sooner. Read it "
            "with the grub rate to see which side of the map they are starting on."
        ),
        requires=(CAP_OBJECTIVES, CAP_MEASURED_CLOCK),
        direction="higher_is_slower",
        unit="min",
    ),
)

METRICS_BY_KEY: dict[str, Metric] = {metric.key: metric for metric in METRICS}

#: Metrics shown on the drift radar by default: behavioural tendencies a coach
#: can prepare against, rather than results or context.
DEFAULT_DRIFT_METRICS = (
    "grub_control",
    "first_drake",
    "first_tower",
    "first_blood",
    "blue_first_pick_top",
    "ban_concentration",
    "game_length_min",
)


@dataclass
class MetricAvailability:
    """Which metrics a given dataset can support, and why the rest cannot."""

    available: list[str] = field(default_factory=list)
    withheld: dict[str, list[str]] = field(default_factory=dict)
    capabilities: dict[str, bool] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "available": self.available,
            "withheld": {
                key: [CAPABILITY_LABELS.get(cap, cap) for cap in caps]
                for key, caps in self.withheld.items()
            },
            "capabilities": {
                CAPABILITY_LABELS.get(key, key): value for key, value in self.capabilities.items()
            },
        }


def resolve_availability(capabilities: dict[str, bool]) -> MetricAvailability:
    """Split the registry into supported and withheld metrics."""
    result = MetricAvailability(capabilities=dict(capabilities))
    for metric in METRICS:
        missing = [cap for cap in metric.requires if not capabilities.get(cap, False)]
        if missing:
            result.withheld[metric.key] = missing
        else:
            result.available.append(metric.key)
    return result


def get_metric(key: str) -> Metric:
    try:
        return METRICS_BY_KEY[key]
    except KeyError as exc:
        raise KeyError(f"unknown metric '{key}'") from exc
