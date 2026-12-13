"""AQI breakpoint table structure (data, not logic).

Only a tiny TEST-ONLY table lives here. It is a unit-test fixture and is NOT an
EPA table. The real, versioned table is added after the dataset approval
sequence (task 12.7); no EPA table version is claimed by this module.
"""

from dataclasses import dataclass
from typing import Mapping, Tuple

# (conc_low, conc_high, index_low, index_high)
Breakpoint = Tuple[float, float, int, int]


@dataclass(frozen=True)
class AqiTable:
    """A versioned set of breakpoints with per-pollutant unit, averaging period
    (hours) and truncation decimals applied to the averaged concentration."""

    version: str
    source_note: str
    breakpoints: Mapping[str, Tuple[Breakpoint, ...]]
    units: Mapping[str, str]
    averaging_hours: Mapping[str, int]
    truncation_decimals: Mapping[str, int]

    def pollutants(self):
        return tuple(self.breakpoints)


TEST_TABLE = AqiTable(
    version="test-only",
    source_note=(
        "Unit-test fixture with made-up breakpoints. NOT an EPA table and not "
        "to be used for any real evaluation."
    ),
    breakpoints={
        "pm25": (
            (0.0, 10.0, 0, 50),
            (10.1, 20.0, 51, 100),
            (20.1, 40.0, 101, 200),
        ),
        "o3": (
            (0.0, 50.0, 0, 50),
            (51.0, 100.0, 51, 100),
            (101.0, 200.0, 101, 200),
        ),
    },
    units={"pm25": "ug/m3", "o3": "ppb"},
    averaging_hours={"pm25": 3, "o3": 1},
    truncation_decimals={"pm25": 1, "o3": 0},
)
