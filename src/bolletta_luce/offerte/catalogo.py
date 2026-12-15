"""Caricamento di scenari locali (offerta attuale, proposta di rinnovo, offerte custom) da YAML/JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from bolletta_luce.modelli import OffertaLuce, ParametriARERA


class ConfigurazioneScenario(BaseModel):
    """File dichiarativo YAML/JSON con offerta attuale, rinnovo proposto e offerte extra."""

    offerta_attuale: OffertaLuce | None = None
    offerta_rinnovo: OffertaLuce | None = None
    offerte_personalizzate: list[OffertaLuce] = Field(default_factory=list)
    parametri_arera: ParametriARERA | None = None
    note_utente: str = ""


def carica_scenario(percorso: Path | str) -> ConfigurazioneScenario:
    """Legge uno scenario YAML o JSON."""
    p = Path(percorso)
    if not p.exists():
        raise FileNotFoundError(f"File scenario non trovato: {p}")
    testo = p.read_text(encoding="utf-8")
    dati: dict[str, Any] = (
        json.loads(testo) if p.suffix.lower() == ".json" else (yaml.safe_load(testo) or {})
    )
    return ConfigurazioneScenario.model_validate(dati)
