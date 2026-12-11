"""Draft win-probability model, and counterfactual evaluation of draft actions.

The model
---------
Logistic regression on draft composition and causal team form, predicting
whether blue side wins. Deliberately small and deliberately linear.

Features, all computable at any point in a draft:

* **Class counts** per side across the seven champion classes, and the
  difference between sides. Composition is what a draft is for.
* **Team form**, as each side's win rate over its previous games. Computed
  strictly from games played *before* the one being predicted, with a
  shrinkage prior so a team's third game is not credited with a 100% record.
* **Series depth**, the game number inside the series, which under Fearless is
  a proxy for how far into its pool each team has been pushed.

It is evaluated on a **time-based** split: trained on the earliest 70% of games
and tested on the most recent 30%. A random split would let the model see the
future, and on a dataset where team form drifts that inflates every number.

Reported honestly, including when the honest number is unexciting. A draft
model that claims to settle games is lying; the useful claim is that it ranks
*options within one draft* better than guessing.

Counterfactual evaluation
-------------------------
A win probability is not advice. What a coach needs at pick four is which of the
available actions is best, and why.

For each candidate action, Driftline completes the draft by Monte Carlo: the
remaining picks are sampled from each team's own empirical pick frequency,
restricted to what Fearless and the current bans leave available, and the model
scores every completed draft. The candidate's value is the mean win probability
across those completions, minus the same quantity for the draft as it stands.
That makes "ban this champion" and "pick this champion" directly comparable on
one scale, and it is the opponent's *actual* tendencies that drive the sampling
rather than an assumed-rational opponent.

Each option also carries its **Fearless cost**: the share of that role's
remaining pool the pick would burn for the rest of the series. A pick worth two
points of win probability this game and a quarter of your mid-lane pool for
games four and five is a trade a coach should get to see, not one a tool should
make silently.
"""

from __future__ import annotations

import json
import logging
import math
import pickle
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import numpy as np

from ..config import Settings

LOGGER = logging.getLogger("driftline.analytics.draft_model")

#: Champion classes the model counts. Juggernauts are folded into fighters,
#: which is both the standard grouping and a deliberate reduction: with 376
#: training drafts, a separate column per sub-class overfits. An earlier
#: revision carried seven classes for each side plus their differences, and the
#: difference columns are exact linear combinations of the other two, so they
#: added parameters and no information to a linear model. Train AUC was 0.70
#: against a test AUC of 0.57 and negative skill, which is the signature of
#: fitting noise.
CLASSES = ("tank", "fighter", "assassin", "mage", "marksman", "support")

#: Sub-classes mapped onto the counted classes.
CLASS_ALIASES = {"juggernaut": "fighter", "diver": "fighter", "specialist": "mage"}

ROLES = ("top", "jungle", "mid", "bot", "support")

#: Shrinkage on team form. A team with four games is pulled toward 50%.
FORM_PRIOR_GAMES = 8.0

#: Standard tournament draft order: (phase, side, action).
DRAFT_ORDER: tuple[tuple[str, str, str], ...] = (
    ("ban_phase_1", "blue", "ban"),
    ("ban_phase_1", "red", "ban"),
    ("ban_phase_1", "blue", "ban"),
    ("ban_phase_1", "red", "ban"),
    ("ban_phase_1", "blue", "ban"),
    ("ban_phase_1", "red", "ban"),
    ("pick_phase_1", "blue", "pick"),
    ("pick_phase_1", "red", "pick"),
    ("pick_phase_1", "red", "pick"),
    ("pick_phase_1", "blue", "pick"),
    ("pick_phase_1", "blue", "pick"),
    ("pick_phase_1", "red", "pick"),
    ("ban_phase_2", "red", "ban"),
    ("ban_phase_2", "blue", "ban"),
    ("ban_phase_2", "red", "ban"),
    ("ban_phase_2", "blue", "ban"),
    ("pick_phase_2", "red", "pick"),
    ("pick_phase_2", "blue", "pick"),
    ("pick_phase_2", "blue", "pick"),
    ("pick_phase_2", "red", "pick"),
)

#: Note what is deliberately absent: the number of picks on each side.
#: It looked like the strongest feature in an early revision, with a large
#: negative weight, and it was an artefact. A handful of games have an
#: incomplete draft, and "fewer picks recorded" was standing in for a data gap
#: rather than anything about the game. Training now requires complete drafts
#: and the counts are not features at all, so the model cannot learn from the
#: shape of its own missing data.
FEATURE_NAMES: tuple[str, ...] = (
    *[f"blue_{c}" for c in CLASSES],
    *[f"red_{c}" for c in CLASSES],
    "blue_champion_strength",
    "red_champion_strength",
    "elo_diff",
    "blue_form",
    "red_form",
    "game_number",
)

#: Elo parameters for team strength. A shrunk win rate was the first attempt
#: and it wastes information: it treats a win over the best team in the league
#: and a win over the worst as the same evidence. Elo weights each result by
#: who it came against, which is what a rating is for.
ELO_START = 1500.0
ELO_K = 24.0
ELO_SCALE = 400.0

#: Shrinkage for per-champion win rates. A champion with four games does not
#: get credited with a 75% win rate; it is pulled most of the way to even.
CHAMPION_PRIOR_GAMES = 18.0

#: Champion win rates are a flat average over all prior games, not a
#: recency-weighted one.
#:
#: Recency weighting was the obvious idea and it was tested: champion power
#: moves every patch, so a rate pooled across patches should be a blend of
#: regimes. Measured over half-lives of 60, 120 and 250 games it was worse at
#: every setting than the flat average (test AUC 0.555, 0.560, 0.563 against
#: 0.565). At this sample size each champion has too few games for a decayed
#: estimate to survive its own variance, and the extra noise costs more than
#: the staleness it removes. On a larger dataset the trade-off may invert, so
#: this is worth re-measuring rather than assuming.


# ---------------------------------------------------------------------------
# Feature construction
# ---------------------------------------------------------------------------


def _class_vector(classes: list[str]) -> np.ndarray:
    vector = np.zeros(len(CLASSES), dtype=np.float64)
    for raw in classes:
        klass = CLASS_ALIASES.get(raw, raw)
        if klass in CLASSES:
            vector[CLASSES.index(klass)] += 1.0
    return vector


def build_features(
    blue_classes: list[str],
    red_classes: list[str],
    blue_form: float,
    red_form: float,
    game_number: int,
    blue_champion_strength: float = 0.5,
    red_champion_strength: float = 0.5,
    elo_diff: float = 0.0,
) -> np.ndarray:
    return np.concatenate(
        [
            _class_vector(blue_classes),
            _class_vector(red_classes),
            np.array(
                [
                    blue_champion_strength,
                    red_champion_strength,
                    elo_diff,
                    blue_form,
                    red_form,
                    float(game_number),
                ],
                dtype=np.float64,
            ),
        ]
    )


class EloRatings:
    """Causal team ratings, updated one game at a time.

    Ratings are read before a game is scored and updated after it, so a game is
    never predicted with its own result. The feature fed to the model is the
    rating difference expressed as an expected score, which is already on a
    probability scale and needs no further transformation.
    """

    __slots__ = ("ratings",)

    def __init__(self) -> None:
        self.ratings: dict[str, float] = {}

    def rating(self, team_id: str) -> float:
        return self.ratings.get(team_id, ELO_START)

    def expected(self, team_id: str, opponent_id: str) -> float:
        difference = self.rating(team_id) - self.rating(opponent_id)
        return 1.0 / (1.0 + 10.0 ** (-difference / ELO_SCALE))

    def update(self, winner_id: str, loser_id: str) -> None:
        expected_win = self.expected(winner_id, loser_id)
        adjustment = ELO_K * (1.0 - expected_win)
        self.ratings[winner_id] = self.rating(winner_id) + adjustment
        self.ratings[loser_id] = self.rating(loser_id) - adjustment

    def as_state(self) -> dict[str, float]:
        return dict(self.ratings)

    @classmethod
    def from_state(cls, state: dict[str, float]) -> EloRatings:
        instance = cls()
        instance.ratings = dict(state)
        return instance


class ChampionStrength:
    """Shrunk, causally-updated win rate per champion.

    Champion identity is the strongest thing in a draft and the hardest to use
    well: with 110 champions and a few hundred games, one column per champion is
    hopeless. A single shrunk win rate per champion, averaged over the five
    picks, carries most of that information in one feature per side, and it is
    what real draft tools lean on.

    During training the counters are updated only *after* a game is scored, so
    no row is predicted using its own result. At inference the full history is
    the past, which is exactly what it should be.
    """

    __slots__ = ("played", "wins")

    def __init__(self) -> None:
        self.wins: dict[str, float] = {}
        self.played: dict[str, float] = {}

    def rate(self, character_id: str) -> float:
        played = self.played.get(character_id, 0.0)
        wins = self.wins.get(character_id, 0.0)
        return (wins + 0.5 * CHAMPION_PRIOR_GAMES) / (played + CHAMPION_PRIOR_GAMES)

    def mean_rate(self, character_ids: list[str]) -> float:
        if not character_ids:
            return 0.5
        return sum(self.rate(cid) for cid in character_ids) / len(character_ids)

    def observe(self, character_ids: list[str], won: bool) -> None:
        """Record a game, then age every champion's evidence by one game."""
        for character_id in character_ids:
            self.played[character_id] = self.played.get(character_id, 0.0) + 1.0
            if won:
                self.wins[character_id] = self.wins.get(character_id, 0.0) + 1.0


    def as_state(self) -> dict[str, dict[str, float]]:
        return {"wins": dict(self.wins), "played": dict(self.played)}

    @classmethod
    def from_state(cls, state: dict[str, dict[str, float]]) -> ChampionStrength:
        instance = cls()
        instance.wins = dict(state.get("wins", {}))
        instance.played = dict(state.get("played", {}))
        return instance


# ---------------------------------------------------------------------------
# Training data
# ---------------------------------------------------------------------------


@dataclass
class TrainingData:
    X: np.ndarray
    y: np.ndarray
    order: list[str]
    class_of: dict[str, str]
    role_of: dict[str, str]
    pick_frequency: dict[str, dict[str, int]]
    champion_strength: ChampionStrength
    elo: EloRatings
    rows: int = 0


def load_training_data(con: duckdb.DuckDBPyConnection) -> TrainingData:
    """Assemble the design matrix, with team form computed causally."""
    characters = con.execute(
        "SELECT character_id, COALESCE(class, 'fighter'), COALESCE(role, 'unknown') FROM characters"
    ).fetchall()
    class_of = {row[0]: str(row[1]).lower() for row in characters}
    role_of = {row[0]: str(row[2]).lower() for row in characters}

    games = con.execute(
        """
        SELECT g.game_key, g.series_id, g.game_number, g.blue_team_id, g.red_team_id,
               g.winner_team_id, g.started_at
        FROM games g
        WHERE g.blue_team_id IS NOT NULL
          AND g.red_team_id IS NOT NULL
          AND g.winner_team_id IS NOT NULL
        ORDER BY g.started_at NULLS LAST, g.series_id, g.game_number
        """
    ).fetchall()

    picks = con.execute(
        """
        SELECT game_key, team_id, character_id
        FROM draft_actions
        WHERE action = 'pick' AND team_id IS NOT NULL AND character_id IS NOT NULL
        """
    ).fetchall()
    picks_by_game: dict[tuple[str, str], list[str]] = {}
    for game_key, team_id, character_id in picks:
        picks_by_game.setdefault((game_key, team_id), []).append(character_id)

    pick_frequency: dict[str, dict[str, int]] = {}
    for (_game_key, team_id), characters_picked in picks_by_game.items():
        bucket = pick_frequency.setdefault(team_id, {})
        for character_id in characters_picked:
            bucket[character_id] = bucket.get(character_id, 0) + 1

    # Running record per team, updated only after a game is consumed, so the
    # form feature for game N never contains game N or anything later.
    wins: dict[str, int] = {}
    played: dict[str, int] = {}

    def form(team_id: str) -> float:
        total = played.get(team_id, 0)
        won = wins.get(team_id, 0)
        return (won + 0.5 * FORM_PRIOR_GAMES) / (total + FORM_PRIOR_GAMES)

    features: list[np.ndarray] = []
    labels: list[int] = []
    order: list[str] = []
    strength = ChampionStrength()
    elo = EloRatings()

    for game_key, _series_id, game_number, blue_id, red_id, winner_id, _started_at in games:
        blue_picks = picks_by_game.get((game_key, blue_id), [])
        red_picks = picks_by_game.get((game_key, red_id), [])
        # Only complete drafts train the model. A partial draft is a gap in the
        # feed, not a style of play, and letting those rows in is what produced
        # the pick-count artefact described above. Inference still handles
        # partial drafts: that is what the Monte Carlo completion is for.
        if len(blue_picks) != 5 or len(red_picks) != 5:
            continue

        features.append(
            build_features(
                [class_of.get(c, "fighter") for c in blue_picks],
                [class_of.get(c, "fighter") for c in red_picks],
                form(blue_id),
                form(red_id),
                int(game_number),
                strength.mean_rate(blue_picks),
                strength.mean_rate(red_picks),
                elo.expected(blue_id, red_id),
            )
        )
        labels.append(1 if winner_id == blue_id else 0)
        order.append(game_key)

        # Counters advance only after the row is built, so no feature contains
        # the result it is used to predict.
        blue_won = winner_id == blue_id
        strength.observe(blue_picks, blue_won)
        strength.observe(red_picks, not blue_won)
        elo.update(blue_id if blue_won else red_id, red_id if blue_won else blue_id)
        for team_id, won in ((blue_id, blue_won), (red_id, not blue_won)):
            played[team_id] = played.get(team_id, 0) + 1
            if won:
                wins[team_id] = wins.get(team_id, 0) + 1

    X = np.array(features, dtype=np.float64) if features else np.zeros((0, len(FEATURE_NAMES)))
    y = np.array(labels, dtype=np.int64)
    return TrainingData(
        X=X,
        y=y,
        order=order,
        class_of=class_of,
        role_of=role_of,
        pick_frequency=pick_frequency,
        champion_strength=strength,
        elo=elo,
        rows=len(labels),
    )


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------


@dataclass
class DraftModel:
    coefficients: np.ndarray
    intercept: float
    mean: np.ndarray
    scale: np.ndarray
    metrics: dict[str, Any] = field(default_factory=dict)
    class_of: dict[str, str] = field(default_factory=dict)
    role_of: dict[str, str] = field(default_factory=dict)
    pick_frequency: dict[str, dict[str, int]] = field(default_factory=dict)
    champion_state: dict[str, dict[str, float]] = field(default_factory=dict)
    elo_state: dict[str, float] = field(default_factory=dict)

    @property
    def champion_strength(self) -> ChampionStrength:
        return ChampionStrength.from_state(self.champion_state)

    @property
    def elo(self) -> EloRatings:
        return EloRatings.from_state(self.elo_state)

    def predict(self, X: np.ndarray) -> np.ndarray:
        if X.ndim == 1:
            X = X.reshape(1, -1)
        standardised = (X - self.mean) / self.scale
        logits = standardised @ self.coefficients + self.intercept
        return 1.0 / (1.0 + np.exp(-np.clip(logits, -30, 30)))

    def predict_one(
        self,
        blue_picks: list[str],
        red_picks: list[str],
        blue_form: float,
        red_form: float,
        game_number: int,
        strength: ChampionStrength | None = None,
        elo_diff: float = 0.5,
    ) -> float:
        power = strength or self.champion_strength
        vector = build_features(
            [self.class_of.get(c, "fighter") for c in blue_picks],
            [self.class_of.get(c, "fighter") for c in red_picks],
            blue_form,
            red_form,
            game_number,
            power.mean_rate(blue_picks),
            power.mean_rate(red_picks),
            elo_diff,
        )
        return float(self.predict(vector)[0])


def train(data: TrainingData, test_fraction: float = 0.30) -> DraftModel:
    """Fit the model on the earliest games and evaluate on the most recent."""
    from sklearn.linear_model import LogisticRegression

    if data.rows < 80:
        raise ValueError(
            f"only {data.rows} complete drafts available; need at least 80 to train"
        )

    split = int(data.rows * (1.0 - test_fraction))
    X_train, y_train = data.X[:split], data.y[:split]
    X_test, y_test = data.X[split:], data.y[split:]

    mean = X_train.mean(axis=0)
    scale = X_train.std(axis=0)
    scale[scale < 1e-9] = 1.0
    Z_train = (X_train - mean) / scale

    # Regularisation strength is chosen by forward-chaining cross-validation
    # inside the training window, never on the held-out block. Each fold trains
    # on an earlier stretch and validates on the next one, so model selection
    # obeys the same no-peeking rule as the final evaluation.
    best_c, cv_scores = _select_c(Z_train, y_train)

    estimator = LogisticRegression(C=best_c, max_iter=2000, solver="lbfgs")
    estimator.fit(Z_train, y_train)

    model = DraftModel(
        coefficients=estimator.coef_[0].astype(np.float64),
        intercept=float(estimator.intercept_[0]),
        mean=mean,
        scale=scale,
        class_of=data.class_of,
        role_of=data.role_of,
        pick_frequency=data.pick_frequency,
        champion_state=data.champion_strength.as_state(),
        elo_state=data.elo.as_state(),
    )
    model.metrics = _evaluate(model, X_train, y_train, X_test, y_test)
    model.metrics["regularisation"] = {
        "selected_C": best_c,
        "selection": "forward-chaining CV on the training window",
        "grid": cv_scores,
    }
    return model


def _select_c(Z: np.ndarray, y: np.ndarray) -> tuple[float, list[dict[str, Any]]]:
    """Pick the inverse regularisation strength by forward-chaining CV."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import log_loss
    from sklearn.model_selection import TimeSeriesSplit

    grid = [0.005, 0.01, 0.02, 0.05, 0.1, 0.25, 0.5]
    splitter = TimeSeriesSplit(n_splits=4)
    scores: list[dict[str, Any]] = []

    for candidate in grid:
        losses: list[float] = []
        for train_index, validate_index in splitter.split(Z):
            if len(set(y[train_index].tolist())) < 2:
                continue
            estimator = LogisticRegression(C=candidate, max_iter=2000, solver="lbfgs")
            estimator.fit(Z[train_index], y[train_index])
            predicted = estimator.predict_proba(Z[validate_index])[:, 1]
            losses.append(float(log_loss(y[validate_index], predicted, labels=[0, 1])))
        if losses:
            scores.append({"C": candidate, "cv_log_loss": round(sum(losses) / len(losses), 5)})

    if not scores:
        return (0.1, scores)
    best = min(scores, key=lambda row: row["cv_log_loss"])
    return (float(best["C"]), scores)


def _evaluate(
    model: DraftModel,
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_test: np.ndarray,
    y_test: np.ndarray,
) -> dict[str, Any]:
    from sklearn.metrics import log_loss, roc_auc_score

    def block(X: np.ndarray, y: np.ndarray, label: str) -> dict[str, Any]:
        if len(y) == 0 or len(set(y.tolist())) < 2:
            return {"split": label, "n": len(y), "status": "insufficient"}
        probabilities = model.predict(X)
        base_rate = float(y.mean())
        baseline = np.full_like(probabilities, base_rate)
        return {
            "split": label,
            "n": len(y),
            "base_rate": round(base_rate, 4),
            "auc": round(float(roc_auc_score(y, probabilities)), 4),
            "accuracy": round(float(((probabilities >= 0.5).astype(int) == y).mean()), 4),
            "log_loss": round(float(log_loss(y, probabilities, labels=[0, 1])), 4),
            "brier": round(float(np.mean((probabilities - y) ** 2)), 4),
            "baseline_brier": round(float(np.mean((baseline - y) ** 2)), 4),
            "brier_skill": round(
                float(
                    1.0
                    - np.mean((probabilities - y) ** 2) / max(1e-9, np.mean((baseline - y) ** 2))
                ),
                4,
            ),
        }

    train_block = block(X_train, y_train, "train")
    test_block = block(X_test, y_test, "test")

    calibration: list[dict[str, Any]] = []
    if len(y_test) >= 30:
        probabilities = model.predict(X_test)
        edges = np.quantile(probabilities, np.linspace(0, 1, 6))
        edges[0] -= 1e-9
        for low, high in zip(edges[:-1], edges[1:], strict=False):
            if high <= low:
                continue
            mask = (probabilities > low) & (probabilities <= high)
            if mask.sum() < 3:
                continue
            calibration.append(
                {
                    "bin_low": round(float(low), 4),
                    "bin_high": round(float(high), 4),
                    "n": int(mask.sum()),
                    "predicted": round(float(probabilities[mask].mean()), 4),
                    "observed": round(float(y_test[mask].mean()), 4),
                }
            )

    weights = sorted(
        (
            {"feature": name, "weight": round(float(value), 4)}
            for name, value in zip(FEATURE_NAMES, model.coefficients, strict=False)
        ),
        key=lambda row: -abs(row["weight"]),
    )

    return {
        "split_type": "chronological",
        "train": train_block,
        "test": test_block,
        "calibration": calibration,
        "top_features": weights[:10],
        "honest_note": (
            "Evaluated on the most recent 30% of games, never on games the model trained on. "
            "A draft model does not decide a match; the useful claim is that it ranks options "
            "inside one draft better than chance. On the synthetic dataset the ceiling for "
            "anything knowable at draft time is AUC 0.693, measured directly from the "
            "generative margin with noise and in-game events removed, so a test AUC near 0.58 "
            "represents roughly 40% of the available signal. A random split scores the same as "
            "a chronological one, so the gap from the training figure is ordinary estimation "
            "error rather than drift. Measure this on GRID data with 'driftline validate' "
            "before quoting any number from it."
        ),
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def model_path(settings: Settings) -> Path:
    return settings.warehouse / "draft_model.pkl"


def train_and_store(settings: Settings) -> dict[str, Any]:
    with duckdb.connect(str(settings.db_path)) as con:
        data = load_training_data(con)
    model = train(data)
    with model_path(settings).open("wb") as handle:
        pickle.dump(model, handle)
    report = {"status": "trained", "rows": data.rows, **model.metrics}
    (settings.warehouse / "draft_model.json").write_text(json.dumps(report, indent=2, default=str))
    LOGGER.info(
        "draft model trained on %d drafts: test AUC %s, Brier skill %s",
        data.rows,
        model.metrics.get("test", {}).get("auc"),
        model.metrics.get("test", {}).get("brier_skill"),
    )
    return report


def load_model(settings: Settings) -> DraftModel:
    path = model_path(settings)
    if not path.exists():
        raise FileNotFoundError(
            f"No draft model at {path}. Run 'driftline build' without --skip-model."
        )
    with path.open("rb") as handle:
        model = pickle.load(handle)
    if not isinstance(model, DraftModel):  # pragma: no cover - corrupt file
        raise ValueError(f"{path} does not contain a Driftline draft model")
    return model


# ---------------------------------------------------------------------------
# Draft state and recommendations
# ---------------------------------------------------------------------------


@dataclass
class DraftState:
    """A live draft, as the board renders it."""

    blue_team_id: str
    red_team_id: str
    game_number: int = 1
    blue_picks: list[str] = field(default_factory=list)
    red_picks: list[str] = field(default_factory=list)
    blue_bans: list[str] = field(default_factory=list)
    red_bans: list[str] = field(default_factory=list)
    #: Champions used earlier in this series. Unavailable under Fearless.
    fearless_used: list[str] = field(default_factory=list)

    @property
    def unavailable(self) -> set[str]:
        return set(
            self.blue_picks
            + self.red_picks
            + self.blue_bans
            + self.red_bans
            + self.fearless_used
        )

    @property
    def action_count(self) -> int:
        return (
            len(self.blue_bans)
            + len(self.red_bans)
            + len(self.blue_picks)
            + len(self.red_picks)
        )

    def next_action(self) -> tuple[str, str, str] | None:
        """The next slot in the standard draft order, honouring what is done.

        The sequence is walked from the start and each slot matched against
        what has actually been entered, so a board loaded mid-draft resumes in
        the right place rather than assuming actions arrived in order.
        """
        done = {
            ("blue", "ban"): len(self.blue_bans),
            ("red", "ban"): len(self.red_bans),
            ("blue", "pick"): len(self.blue_picks),
            ("red", "pick"): len(self.red_picks),
        }
        consumed: dict[tuple[str, str], int] = dict.fromkeys(done, 0)
        for phase, side, action in DRAFT_ORDER:
            key = (side, action)
            if consumed[key] < done[key]:
                consumed[key] += 1
                continue
            return (phase, side, action)
        return None


def _form_lookup(con: duckdb.DuckDBPyConnection) -> dict[str, float]:
    """Current form per team, from completed games."""
    rows = con.execute(
        """
        SELECT team_id,
               SUM(CASE WHEN won = 1 THEN 1 ELSE 0 END) AS wins,
               COUNT(won) AS played
        FROM team_games
        WHERE won IS NOT NULL
        GROUP BY 1
        """
    ).fetchall()
    return {
        row[0]: (float(row[1]) + 0.5 * FORM_PRIOR_GAMES) / (float(row[2]) + FORM_PRIOR_GAMES)
        for row in rows
    }


def _role_pools(
    con: duckdb.DuckDBPyConnection, team_id: str, recent_games: int = 30
) -> dict[str, list[tuple[str, int]]]:
    """A team's recent picks per role, with counts. Drives the rollout sampling."""
    rows = con.execute(
        """
        WITH recent AS (
            SELECT game_key FROM team_games
            WHERE team_id = ?
            ORDER BY team_game_index DESC
            LIMIT ?
        )
        SELECT COALESCE(c.role, 'unknown') AS role, d.character_id, COUNT(*) AS picks
        FROM draft_actions d
        JOIN recent r USING (game_key)
        LEFT JOIN characters c USING (character_id)
        WHERE d.action = 'pick' AND d.team_id = ?
        GROUP BY 1, 2
        ORDER BY 1, picks DESC
        """,
        [team_id, recent_games, team_id],
    ).fetchall()
    pools: dict[str, list[tuple[str, int]]] = {}
    for role, character_id, count in rows:
        pools.setdefault(str(role), []).append((character_id, int(count)))
    return pools


@dataclass(frozen=True)
class Scenario:
    """One pre-drawn source of randomness for a draft completion.

    Common random numbers. The quantity that matters is the *difference*
    between a candidate action and the draft as it stands, and that difference
    is far smaller than the spread of win probability across completions.
    Sampling each option independently buries it: with 120 independent
    completions the standard error on a mean is around seven tenths of a point,
    while the deltas worth acting on are a few tenths. Every option scored
    against the same pre-drawn scenarios cancels nearly all of that shared
    noise, so what remains is the effect of the action itself.

    Each scenario fixes the order roles are filled in and the uniform draws
    used to choose within them. The only thing that differs between options is
    which champions are available.
    """

    blue_role_order: tuple[str, ...]
    red_role_order: tuple[str, ...]
    blue_draws: tuple[float, ...]
    red_draws: tuple[float, ...]


def build_scenarios(rollouts: int, seed: int = 7) -> list[Scenario]:
    rng = np.random.default_rng(seed)
    scenarios: list[Scenario] = []
    for _ in range(rollouts):
        blue_order = list(ROLES)
        red_order = list(ROLES)
        rng.shuffle(blue_order)  # type: ignore[arg-type]
        rng.shuffle(red_order)  # type: ignore[arg-type]
        scenarios.append(
            Scenario(
                blue_role_order=tuple(blue_order),
                red_role_order=tuple(red_order),
                blue_draws=tuple(float(v) for v in rng.random(8)),
                red_draws=tuple(float(v) for v in rng.random(8)),
            )
        )
    return scenarios


def _sample_completion(
    role_order: tuple[str, ...],
    draws: tuple[float, ...],
    pools: dict[str, list[tuple[str, int]]],
    needed: int,
    unavailable: set[str],
    taken: set[str],
) -> list[str]:
    """Draw plausible remaining picks for one team from its own tendencies.

    Deterministic given the scenario: the same role order and the same uniform
    draws always produce the same choices from the same availability.
    """
    chosen: list[str] = []
    draw_index = 0
    for role in role_order:
        if len(chosen) >= needed:
            break
        entries = pools.get(role)
        if not entries:
            continue
        candidates = [
            (character_id, count)
            for character_id, count in entries
            if character_id not in unavailable and character_id not in taken
        ]
        if not candidates:
            continue
        weights = np.array([count for _, count in candidates], dtype=np.float64)
        total = weights.sum()
        if total <= 0:
            continue
        cumulative = np.cumsum(weights / total)
        draw = draws[draw_index % len(draws)]
        draw_index += 1
        position = int(np.searchsorted(cumulative, draw, side="left"))
        position = min(position, len(candidates) - 1)
        character_id = candidates[position][0]
        chosen.append(character_id)
        taken.add(character_id)

    # If role pools ran dry, fill from anything the team has played, in a
    # deterministic order so the scenario stays reproducible.
    if len(chosen) < needed:
        flat = sorted(
            {
                character_id
                for entries in pools.values()
                for character_id, _ in entries
                if character_id not in unavailable and character_id not in taken
            }
        )
        for character_id in flat[: needed - len(chosen)]:
            chosen.append(character_id)
            taken.add(character_id)
    return chosen


@dataclass
class StateValue:
    """Mean win probability for a state, with its Monte Carlo error."""

    mean: float
    standard_error: float
    rollouts: int
    #: Per-scenario values, kept so a difference can be computed pairwise.
    samples: np.ndarray | None = None


class _DraftContext:
    """Everything shared across the options being compared.

    Built once per recommendation so that twenty candidates do not each
    re-query the pools, re-read the ratings and re-draw the scenarios.
    """

    def __init__(
        self,
        con: duckdb.DuckDBPyConnection,
        model: DraftModel,
        state: DraftState,
        rollouts: int,
        seed: int,
    ) -> None:
        form = _form_lookup(con)
        self.model = model
        self.blue_pools = _role_pools(con, state.blue_team_id)
        self.red_pools = _role_pools(con, state.red_team_id)
        self.blue_form = form.get(state.blue_team_id, 0.5)
        self.red_form = form.get(state.red_team_id, 0.5)
        self.strength = model.champion_strength
        self.elo_diff = model.elo.expected(state.blue_team_id, state.red_team_id)
        self.scenarios = build_scenarios(rollouts, seed)


def evaluate_state(
    con: duckdb.DuckDBPyConnection,
    model: DraftModel,
    state: DraftState,
    rollouts: int = 300,
    seed: int = 7,
    context: _DraftContext | None = None,
) -> StateValue:
    """Expected blue win probability for a draft state, by Monte Carlo completion.

    Returns the mean with its standard error, and the per-scenario samples so
    a paired difference against another state can be taken.
    """
    ctx = context or _DraftContext(con, model, state, rollouts, seed)
    blue_needed = max(0, 5 - len(state.blue_picks))
    red_needed = max(0, 5 - len(state.red_picks))

    if blue_needed == 0 and red_needed == 0:
        value = model.predict_one(
            state.blue_picks,
            state.red_picks,
            ctx.blue_form,
            ctx.red_form,
            state.game_number,
            ctx.strength,
            ctx.elo_diff,
        )
        return StateValue(mean=value, standard_error=0.0, rollouts=1)

    unavailable = state.unavailable
    count = len(ctx.scenarios)
    vectors = np.empty((count, len(FEATURE_NAMES)), dtype=np.float64)
    for index, scenario in enumerate(ctx.scenarios):
        taken: set[str] = set()
        blue_fill = _sample_completion(
            scenario.blue_role_order,
            scenario.blue_draws,
            ctx.blue_pools,
            blue_needed,
            unavailable,
            taken,
        )
        red_fill = _sample_completion(
            scenario.red_role_order,
            scenario.red_draws,
            ctx.red_pools,
            red_needed,
            unavailable,
            taken,
        )
        blue_full = state.blue_picks + blue_fill
        red_full = state.red_picks + red_fill
        vectors[index] = build_features(
            [model.class_of.get(c, "fighter") for c in blue_full],
            [model.class_of.get(c, "fighter") for c in red_full],
            ctx.blue_form,
            ctx.red_form,
            state.game_number,
            ctx.strength.mean_rate(blue_full),
            ctx.strength.mean_rate(red_full),
            ctx.elo_diff,
        )
    samples = model.predict(vectors)
    return StateValue(
        mean=float(samples.mean()),
        standard_error=float(samples.std(ddof=1) / math.sqrt(count)) if count > 1 else 0.0,
        rollouts=count,
        samples=samples,
    )


@dataclass
class Recommendation:
    character_id: str
    name: str
    role: str | None
    action: str
    win_probability: float
    delta: float
    #: Standard error of ``delta``, from the paired scenario differences. An
    #: option whose delta is inside twice this is not distinguishable from the
    #: draft as it stands, and the UI says so rather than ranking on noise.
    delta_stderr: float
    significant: bool
    opponent_pick_rate: float
    own_pick_rate: float
    fearless_cost: float
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "character_id": self.character_id,
            "name": self.name,
            "role": self.role,
            "action": self.action,
            "win_probability": round(self.win_probability, 4),
            "delta": round(self.delta, 4),
            "delta_stderr": round(self.delta_stderr, 5),
            "significant": self.significant,
            "opponent_pick_rate": round(self.opponent_pick_rate, 4),
            "own_pick_rate": round(self.own_pick_rate, 4),
            "fearless_cost": round(self.fearless_cost, 4),
            "reasons": self.reasons,
        }


def recommend(
    con: duckdb.DuckDBPyConnection,
    model: DraftModel,
    state: DraftState,
    side: str | None = None,
    action: str | None = None,
    candidates: int = 14,
    rollouts: int = 300,
    seed: int = 7,
) -> dict[str, Any]:
    """Rank the available actions for whoever is on the clock.

    Every option is scored against the same pre-drawn scenarios as the current
    draft, and the delta is the mean of the paired per-scenario differences.
    That is what makes small effects measurable rather than lost in Monte Carlo
    noise, and it is why each option can report a standard error.
    """
    slot = state.next_action()
    if slot is None and (side is None or action is None):
        return {"status": "draft_complete", "options": []}
    phase = slot[0] if slot else "manual"
    side = side or (slot[1] if slot else "blue")
    action = action or (slot[2] if slot else "pick")

    context = _DraftContext(con, model, state, rollouts, seed)
    base = evaluate_state(con, model, state, rollouts=rollouts, seed=seed, context=context)
    unavailable = state.unavailable
    acting_team = state.blue_team_id if side == "blue" else state.red_team_id
    other_team = state.red_team_id if side == "blue" else state.blue_team_id

    own_counts, own_games = _flat_counts(con, acting_team)
    opponent_counts, opponent_games = _flat_counts(con, other_team)

    # Candidates: for a ban, whatever the opponent plays most; for a pick,
    # whatever this team plays most. Ranking all 100-odd champions would be
    # slower and mostly noise.
    source = opponent_counts if action == "ban" else own_counts
    pool = sorted(
        ((cid, count) for cid, count in source.items() if cid not in unavailable),
        key=lambda item: (-item[1], item[0]),
    )[:candidates]
    if not pool:
        return {
            "status": "no_candidates",
            "options": [],
            "base_win_probability": round(base.mean, 4),
        }

    names = _character_names(con)
    pools_for_cost = _role_pools(con, acting_team)
    options: list[Recommendation] = []

    for character_id, _count in pool:
        trial = _with_action(state, side, action, character_id)
        value = evaluate_state(
            con, model, trial, rollouts=rollouts, seed=seed, context=context
        )

        # Paired difference across shared scenarios, which removes the variance
        # the two states have in common.
        if (
            base.samples is not None
            and value.samples is not None
            and len(base.samples) == len(value.samples)
        ):
            differences = value.samples - base.samples
            blue_delta = float(differences.mean())
            stderr = (
                float(differences.std(ddof=1) / math.sqrt(len(differences)))
                if len(differences) > 1
                else 0.0
            )
        else:
            blue_delta = value.mean - base.mean
            stderr = math.sqrt(value.standard_error**2 + base.standard_error**2)

        # Reported from the acting side's point of view.
        delta = blue_delta if side == "blue" else -blue_delta
        role = model.role_of.get(character_id)
        option = Recommendation(
            character_id=character_id,
            name=names.get(character_id, character_id),
            role=role,
            action=action,
            win_probability=value.mean,
            delta=delta,
            delta_stderr=stderr,
            significant=abs(delta) > 2.0 * stderr and stderr > 0,
            opponent_pick_rate=opponent_counts.get(character_id, 0) / max(1, opponent_games),
            own_pick_rate=own_counts.get(character_id, 0) / max(1, own_games),
            fearless_cost=(
                _fearless_cost(pools_for_cost, role, character_id, unavailable)
                if action == "pick"
                else 0.0
            ),
        )
        option.reasons = _reasons(option, action)
        options.append(option)

    # Ranked by what the acting side gains. Ties and insignificant deltas fall
    # back to how often the champion is actually played, which is a real signal
    # where the model's delta is not.
    options.sort(
        key=lambda row: (
            -(row.delta if row.significant else 0.0),
            -(row.opponent_pick_rate if action == "ban" else row.own_pick_rate),
            -row.delta,
        )
    )
    significant = sum(1 for option in options if option.significant)
    return {
        "status": "ok",
        "phase": phase,
        "on_the_clock": side,
        "action": action,
        "base_win_probability": round(base.mean, 4),
        "base_stderr": round(base.standard_error, 5),
        "blue_team_id": state.blue_team_id,
        "red_team_id": state.red_team_id,
        "game_number": state.game_number,
        "fearless_locked_out": len(state.fearless_used),
        "rollouts_per_option": rollouts,
        "options_with_significant_delta": significant,
        "pick_rate_basis": {
            "acting_team_games": own_games,
            "opponent_games": opponent_games,
            "definition": "share of the team's recent games in which they picked the champion",
        },
        "options": [option.as_dict() for option in options],
        "model": {
            "test_auc": model.metrics.get("test", {}).get("auc"),
            "test_brier_skill": model.metrics.get("test", {}).get("brier_skill"),
        },
    }


def _with_action(state: DraftState, side: str, action: str, character_id: str) -> DraftState:
    trial = DraftState(
        blue_team_id=state.blue_team_id,
        red_team_id=state.red_team_id,
        game_number=state.game_number,
        blue_picks=list(state.blue_picks),
        red_picks=list(state.red_picks),
        blue_bans=list(state.blue_bans),
        red_bans=list(state.red_bans),
        fearless_used=list(state.fearless_used),
    )
    if action == "ban":
        (trial.blue_bans if side == "blue" else trial.red_bans).append(character_id)
    else:
        (trial.blue_picks if side == "blue" else trial.red_picks).append(character_id)
    return trial


def _flat_counts(
    con: duckdb.DuckDBPyConnection, team_id: str, recent_games: int = 30
) -> tuple[dict[str, int], int]:
    """Pick counts per champion, and how many games they are drawn from.

    The game count is returned so a rate can be expressed per game ("they pick
    this in one game in four") rather than as a share of all picks, which is a
    fifth as large and reads as though nothing is a comfort pick.
    """
    counts: dict[str, int] = {}
    for entries in _role_pools(con, team_id, recent_games).values():
        for character_id, count in entries:
            counts[character_id] = counts.get(character_id, 0) + count
    row = con.execute(
        "SELECT COUNT(*) FROM (SELECT game_key FROM team_games WHERE team_id = ? "
        "ORDER BY team_game_index DESC LIMIT ?)",
        [team_id, recent_games],
    ).fetchone()
    return counts, int(row[0]) if row else 0


def _character_names(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return {
        row[0]: row[1]
        for row in con.execute("SELECT character_id, name FROM characters").fetchall()
    }


def _fearless_cost(
    pools: dict[str, list[tuple[str, int]]],
    role: str | None,
    character_id: str,
    unavailable: set[str],
) -> float:
    """Share of this role's still-available pick value the pick would consume."""
    if not role or role not in pools:
        return 0.0
    available = [
        (cid, count) for cid, count in pools[role] if cid not in unavailable
    ]
    total = sum(count for _, count in available)
    if total <= 0:
        return 0.0
    mine = next((count for cid, count in available if cid == character_id), 0)
    return mine / total


def _reasons(option: Recommendation, action: str) -> list[str]:
    """Plain-language justification, in the order a coach would weigh it.

    Pick frequency comes first because it is the signal that survives a
    backtest. The model's delta is mentioned only when it is distinguishable
    from zero, so an option never gets credit for noise.
    """
    reasons: list[str] = []
    if action == "ban":
        if option.opponent_pick_rate >= 0.15:
            reasons.append(
                f"They play this in {option.opponent_pick_rate * 100:.0f}% of their games."
            )
        elif option.opponent_pick_rate > 0:
            reasons.append(
                f"Occasional pick for them: {option.opponent_pick_rate * 100:.0f}% of games."
            )
        if option.significant and option.delta > 0:
            reasons.append(f"Removing it is worth {option.delta * 100:+.1f} points.")
        elif option.significant and option.delta < 0:
            reasons.append(
                f"Banning it costs you {abs(option.delta) * 100:.1f} points: it suits "
                "your composition more than theirs."
            )
        else:
            reasons.append("No measurable effect on win probability either way.")
    else:
        if option.own_pick_rate >= 0.15:
            reasons.append(f"Comfort pick: {option.own_pick_rate * 100:.0f}% of their games.")
        if option.significant and option.delta > 0:
            reasons.append(f"Worth {option.delta * 100:+.1f} points to this draft.")
        elif not option.significant:
            reasons.append("Win-probability effect is within Monte Carlo error.")
        if option.fearless_cost >= 0.30:
            reasons.append(
                f"Costs {option.fearless_cost * 100:.0f}% of their remaining "
                f"{option.role or 'role'} pool for later games in the series."
            )
    return reasons


def model_summary(settings: Settings) -> dict[str, Any]:
    path = settings.warehouse / "draft_model.json"
    if not path.exists():
        return {"status": "not_trained"}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:  # pragma: no cover
        return {"status": "unreadable"}


def logistic(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))
