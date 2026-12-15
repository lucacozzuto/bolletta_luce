"""Motore deterministico di calcolo ARERA e simulatore di scenari/rinnovi."""

from bolletta_luce.calcolo.motore import calcola_anno_offerta, valuta_offerta
from bolletta_luce.calcolo.scenari import (
    analizza_rinnovo,
    analizza_sensibilita,
    confronta_offerte,
    genera_rapporto_comparativo,
)

__all__ = [
    "analizza_rinnovo",
    "analizza_sensibilita",
    "calcola_anno_offerta",
    "confronta_offerte",
    "genera_rapporto_comparativo",
    "valuta_offerta",
]
