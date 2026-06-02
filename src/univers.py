import yaml
import pandas as pd
from pathlib import Path
from src.state import TickerState

CONFIG_DIR = Path(__file__).parent.parent / "config"


def charger_univers() -> dict[str, list[TickerState]]:
    with open(CONFIG_DIR / "univers.yaml") as f:
        data = yaml.safe_load(f)

    result = {}
    for categorie, items in data.items():
        result[categorie] = [
            TickerState(ticker=item["ticker"], nom=item["nom"])
            for item in items
        ]
    return result


def charger_positions() -> dict[str, dict]:
    df = pd.read_csv(CONFIG_DIR / "positions_clients.csv")
    return {
        row["ticker"]: {
            "nom": row["nom"],
            "poids_pct": row["poids_pct"],
            "seuil_alerte_pct": row["seuil_alerte_pct"],
        }
        for _, row in df.iterrows()
    }


def marquer_positions_clients(
    tickers: list[TickerState], positions: dict[str, dict]
) -> list[TickerState]:
    for t in tickers:
        if t.ticker in positions:
            t.est_position_client = True
    return tickers
