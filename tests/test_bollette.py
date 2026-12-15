"""Test del parser bollette italiane (testo PDF ARERA 2.0 e YAML)."""

from pathlib import Path

import pytest

from bolletta_luce.bollette.parser import (
    carica_bolletta,
    estrai_bolletta_da_testo,
    offerta_attuale_da_bolletta,
    profilo_da_bollette,
)


def test_estrai_bolletta_arera_testo() -> None:
    testo = """
    BOLLETTA LUCE | Octopus Energy Italia
    Domestico Residente
    PERIODO DI RIFERIMENTO: dal 01/11/2026 al 30/11/2026
    CONSUMO FATTURATO: 106 kWh
    Consumo annuo
    1886 kWh/anno
    NOME OFFERTA: Octopus Fissa 12M v112
    DATA DI SCADENZA DELL'OFFERTA: 12/01/2027
    POTENZA IMPEGNATA: 3.00 kW
    POD: IT001E84950118
    Materia prima:
    0,113300 €/kWh
    6,000000 €/mese
    CORRISPETTIVO CdispD: 0,014642 €/kWh
    TOTALE BOLLETTA 35,73 €
    """
    b = estrai_bolletta_da_testo(testo)
    assert b.fornitore == "Octopus Energy Italia"
    assert b.residente is True
    assert b.potenza_kw == 3.0
    assert b.consumo_annuo_kwh == 1886.0
    assert b.prezzo_energia_f1_kwh == pytest.approx(0.1133)
    assert b.pcv_annuo_eur == 72.0
    assert b.scadenza_offerta == "12/01/2027"

    off = offerta_attuale_da_bolletta(b)
    assert off is not None
    assert off.pcv_annuo_eur == 72.0
    assert off.prezzo_f1_kwh == pytest.approx(0.1133)


def test_carica_bolletta_yaml_esempio() -> None:
    b = carica_bolletta(Path("esempi/bolletta_esempio.yaml"))
    p = profilo_da_bollette([b])
    assert p.kwh_annui_totali == 1900.0
    assert p.potenza_kw == 3.0
    assert p.residente is True
