"""Where each game is played, for its weather forecast.

Keyed by nflverse's `stadium_id` (games.csv). The roof is kept here rather
than read from games.csv, which marks some open-air venues as domes (the MCG,
Munich, the Stade de France). Retractable roofs are treated like domes: the
roof is usually shut in exactly the weather that would matter, so no forecast
is applied there.
"""

from __future__ import annotations

from typing import Dict, NamedTuple, Optional


class Stadium(NamedTuple):
    lat: float
    lon: float
    roof: str  # "outdoor", "dome" or "retractable"


STADIUMS: Dict[str, Stadium] = {
    "ATL97": Stadium(33.7554, -84.4008, "retractable"),  # Mercedes-Benz Stadium
    "BAL00": Stadium(39.2780, -76.6227, "outdoor"),      # M&T Bank Stadium
    "BOS00": Stadium(42.0909, -71.2643, "outdoor"),      # Gillette Stadium
    "BUF00": Stadium(42.7738, -78.7870, "outdoor"),      # Orchard Park
    "CAR00": Stadium(35.2258, -80.8528, "outdoor"),      # Bank of America Stadium
    "CHI98": Stadium(41.8623, -87.6167, "outdoor"),      # Soldier Field
    "CIN00": Stadium(39.0955, -84.5161, "outdoor"),      # Paycor Stadium
    "CLE00": Stadium(41.5061, -81.6995, "outdoor"),      # Cleveland lakefront
    "DAL00": Stadium(32.7473, -97.0945, "retractable"),  # AT&T Stadium
    "DEN00": Stadium(39.7439, -105.0201, "outdoor"),     # Empower Field
    "DET00": Stadium(42.3400, -83.0456, "dome"),         # Ford Field
    "FRA00": Stadium(50.0686, 8.6455, "retractable"),    # Deutsche Bank Park
    "GER00": Stadium(48.2188, 11.6247, "outdoor"),       # Allianz Arena
    "GNB00": Stadium(44.5013, -88.0622, "outdoor"),      # Lambeau Field
    "HOU00": Stadium(29.6847, -95.4107, "retractable"),  # NRG Stadium
    "IND00": Stadium(39.7601, -86.1639, "retractable"),  # Lucas Oil Stadium
    "JAX00": Stadium(30.3239, -81.6373, "outdoor"),      # Jacksonville
    "KAN00": Stadium(39.0489, -94.4839, "outdoor"),      # Arrowhead
    "LAX01": Stadium(33.9535, -118.3392, "dome"),        # SoFi Stadium (covered)
    "LAX97": Stadium(33.8644, -118.2611, "outdoor"),     # Dignity Health Sports Park
    "LAX99": Stadium(34.0141, -118.2879, "outdoor"),     # LA Memorial Coliseum
    "LON00": Stadium(51.5560, -0.2796, "outdoor"),       # Wembley
    "LON02": Stadium(51.6043, -0.0664, "outdoor"),       # Tottenham Hotspur Stadium
    "MAD01": Stadium(40.4531, -3.6883, "retractable"),   # Bernabeu
    "MEL00": Stadium(-37.8200, 144.9834, "outdoor"),     # Melbourne Cricket Ground
    "MEX00": Stadium(19.3029, -99.1505, "outdoor"),      # Estadio Azteca / Banorte
    "MIA00": Stadium(25.9580, -80.2389, "outdoor"),      # Hard Rock Stadium
    "MIN01": Stadium(44.9737, -93.2581, "dome"),         # U.S. Bank Stadium
    "MUN01": Stadium(48.2188, 11.6247, "outdoor"),       # Allianz Arena
    "NAS00": Stadium(36.1665, -86.7713, "outdoor"),      # Nissan Stadium
    "NOR00": Stadium(29.9511, -90.0812, "dome"),         # Superdome
    "NYC01": Stadium(40.8135, -74.0745, "outdoor"),      # MetLife Stadium
    "OAK00": Stadium(37.7516, -122.2005, "outdoor"),     # Oakland Coliseum
    "PAR00": Stadium(48.9245, 2.3602, "outdoor"),        # Stade de France
    "PHI00": Stadium(39.9008, -75.1675, "outdoor"),      # Lincoln Financial Field
    "PHO00": Stadium(33.5276, -112.2626, "retractable"), # State Farm Stadium
    "PIT00": Stadium(40.4468, -80.0158, "outdoor"),      # Acrisure Stadium
    "RIO00": Stadium(-22.9122, -43.2302, "outdoor"),     # Maracana
    "SAO00": Stadium(-23.5453, -46.4742, "outdoor"),     # Arena Corinthians
    "SEA00": Stadium(47.5952, -122.3316, "outdoor"),     # Lumen Field
    "SFO01": Stadium(37.4033, -121.9694, "outdoor"),     # Levi's Stadium
    "TAM00": Stadium(27.9759, -82.5033, "outdoor"),      # Raymond James Stadium
    "VEG00": Stadium(36.0909, -115.1833, "dome"),        # Allegiant Stadium
    "WAS00": Stadium(38.9077, -76.8645, "outdoor"),      # Landover
}


def get(stadium_id: Optional[str]) -> Optional[Stadium]:
    return STADIUMS.get((stadium_id or "").strip())


def outdoor(stadium_id: Optional[str]) -> bool:
    stadium = get(stadium_id)
    return stadium is not None and stadium.roof == "outdoor"
