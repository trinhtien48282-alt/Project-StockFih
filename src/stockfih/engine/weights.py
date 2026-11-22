import json
from dataclasses import dataclass, fields
from pathlib import Path

from stockfih.engine.center import ATTACK_CP
from stockfih.engine.development import EARLY_QUEEN_CP, HOME_CP
from stockfih.engine.king_safety import SHIELD_CP
from stockfih.engine.mobility import MOVE_CP
from stockfih.engine.pawn_structure import DOUBLED_CP, ISOLATED_CP, PASSED_CP

# The tunable numbers of the evaluation, as one versioned value (Phase 14.1). The defaults are
# the constants of the evaluation modules, so DEFAULT_WEIGHTS plays exactly like before.
# `version` is a free label ("v1", "v2-more-center"): it names a weight set so two sets can be
# compared (scripts/match.py --a-weights / --b-weights). No GUI and no personality imports.
#
# A weights file is external data, so loading is strict: a bad value raises ValueError instead
# of silently falling back, because a silent fallback would make a comparison meaningless.
# A key missing from a file takes its default, so old files keep loading when a weight is added.
# shortcut: material values and the piece-square tables are not weights yet. Move them in when
# tuning (14.2) shows they matter.

MAX_WEIGHT = 1000  # sanity bound for every number, in centipawns


@dataclass(frozen=True)
class EvalWeights:
    version: str = "v1"
    attack_cp: int = ATTACK_CP  # center_control: per attacker on d4, d5, e4, e5
    move_cp: int = MOVE_CP  # mobility: per extra pseudo-legal move
    shield_cp: int = SHIELD_CP  # king_safety: per pawn in the king's shield
    doubled_cp: int = DOUBLED_CP  # pawn_structure: per extra pawn on a file
    isolated_cp: int = ISOLATED_CP  # pawn_structure: per pawn with no neighbor pawn
    passed_cp: tuple[int, ...] = PASSED_CP  # pawn_structure: bonus by rank, 8 numbers
    home_cp: int = HOME_CP  # development: per minor piece still at home
    early_queen_cp: int = EARLY_QUEEN_CP  # development: early queen move penalty

    def to_json(self) -> str:
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        data["passed_cp"] = list(self.passed_cp)
        return json.dumps(data, indent=2) + "\n"

    @staticmethod
    def from_json(text: str) -> "EvalWeights":
        # ValueError for bad JSON, an unknown key, or a value of the wrong type or range.
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            raise ValueError("Weights are not valid JSON.") from None
        if not isinstance(data, dict):
            raise ValueError("Weights must be a JSON object.")
        unknown = set(data) - {f.name for f in fields(EvalWeights)}
        if unknown:
            raise ValueError(f"Unknown weight(s): {sorted(unknown)}.")
        values: dict[str, object] = {}
        for key, value in data.items():
            if key == "version":
                if not isinstance(value, str) or not value.strip() or len(value) > 40:
                    raise ValueError("version must be short text.")
                values[key] = value.strip()
            elif key == "passed_cp":
                if not isinstance(value, list) or len(value) != 8:
                    raise ValueError("passed_cp must be a list of 8 whole numbers.")
                values[key] = tuple(_number("passed_cp", v) for v in value)
            else:
                values[key] = _number(key, value)
        return EvalWeights(**values)


def _number(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_WEIGHT:
        raise ValueError(f"{name} must be a whole number from 0 to {MAX_WEIGHT}.")
    return value


DEFAULT_WEIGHTS = EvalWeights()


def load_weights(path: Path | str) -> EvalWeights:
    # ValueError if the file cannot be read or is invalid. utf-8-sig: PowerShell and Notepad
    # can add a byte-order mark, which plain utf-8 would reject.
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as error:
        raise ValueError(f"Could not read the weights file: {error}") from None
    return EvalWeights.from_json(text)
