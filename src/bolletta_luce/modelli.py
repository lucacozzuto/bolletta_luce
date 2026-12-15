"""Modelli dati (Pydantic v2) per bollette luce italiane, offerte ARERA e simulazioni."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class TipoPrezzo(StrEnum):
    """Tipologia di prezzo della materia energia nel mercato libero italiano."""

    FISSO = "fisso"
    INDICIZZATO_PUN = "indicizzato_pun"


class StrutturaFasce(StrEnum):
    """Struttura a fasce ARERA."""

    MONORARIA = "monoraria"
    BIORARIA = "bioraria"  # F1, F23
    TRIORARIA = "trioraria"  # F1, F2, F3


class ProfiloConsumo(BaseModel):
    """Profilo di consumo annuo domestico italiano (kWh per fasce F1/F2/F3 e potenza)."""

    fonte: str = "bolletta"
    pod: str | None = None
    residente: bool = True
    potenza_kw: float = Field(default=3.0, gt=0.0, le=15.0)
    kwh_annui_totali: float = Field(gt=0.0)
    kwh_f1: float | None = Field(default=None, ge=0.0)
    kwh_f2: float | None = Field(default=None, ge=0.0)
    kwh_f3: float | None = Field(default=None, ge=0.0)
    data_inizio: date | None = None
    data_fine: date | None = None

    @property
    def ripartizione_fasce(self) -> tuple[float, float, float]:
        """Restituisce (F1, F2, F3) in kWh/anno; usa profilo medio ARERA 33/31/36% se non noto."""
        if (
            self.kwh_f1 is not None
            and self.kwh_f2 is not None
            and self.kwh_f3 is not None
            and (self.kwh_f1 + self.kwh_f2 + self.kwh_f3) > 0
        ):
            tot = self.kwh_f1 + self.kwh_f2 + self.kwh_f3
            scala = self.kwh_annui_totali / tot
            return (
                round(self.kwh_f1 * scala, 2),
                round(self.kwh_f2 * scala, 2),
                round(self.kwh_f3 * scala, 2),
            )
        f1 = round(self.kwh_annui_totali * 0.33, 2)
        f2 = round(self.kwh_annui_totali * 0.31, 2)
        f3 = round(self.kwh_annui_totali - f1 - f2, 2)
        return (f1, f2, f3)


class DatiBolletta(BaseModel):
    """Dati strutturati estratti da una bolletta luce italiana (PDF ARERA 2.0 o YAML/JSON)."""

    fornitore: str = "Sconosciuto"
    nome_offerta: str = "Offerta attuale"
    codice_offerta: str | None = None
    pod: str | None = None
    residente: bool = True
    potenza_kw: float = Field(default=3.0, gt=0.0, le=15.0)
    periodo_inizio: date | None = None
    periodo_fine: date | None = None
    consumo_bolletta_kwh: float | None = Field(default=None, ge=0.0)
    consumo_annuo_kwh: float | None = Field(default=None, ge=0.0)
    kwh_f1: float | None = Field(default=None, ge=0.0)
    kwh_f2: float | None = Field(default=None, ge=0.0)
    kwh_f3: float | None = Field(default=None, ge=0.0)
    prezzo_energia_f1_kwh: float | None = Field(default=None, ge=0.0)
    prezzo_energia_f2_kwh: float | None = Field(default=None, ge=0.0)
    prezzo_energia_f3_kwh: float | None = Field(default=None, ge=0.0)
    pcv_annuo_eur: float | None = Field(default=None, ge=0.0)
    cdispd_kwh: float | None = Field(default=None, ge=0.0)
    totale_bolletta_eur: float | None = Field(default=None, ge=0.0)
    scadenza_offerta: str | None = None
    note: list[str] = Field(default_factory=list)


class ScontoOfferta(BaseModel):
    """Sconto una tantum o ricorrente (es. bonus SDD, bolletta web, sconto primo anno)."""

    nome: str = "Sconto commerciale"
    importo_annuo_eur: float = Field(default=0.0, ge=0.0)
    sconto_kwh_eur: float = Field(default=0.0, ge=0.0)
    mesi_durata: int | None = Field(
        default=12,
        ge=1,
        description="Numero di mesi di validità dello sconto (None = tutta la durata).",
    )
    cap_kwh_annui: float | None = Field(default=None, ge=0.0)
    solo_anno_1: bool = True


class OffertaLuce(BaseModel):
    """Definizione completa di un'offerta luce domestica italiana (ARERA o manuale)."""

    id: str
    fornitore: str
    nome: str
    codice_offerta: str | None = None
    tipo: TipoPrezzo = TipoPrezzo.FISSO
    fasce: StrutturaFasce = StrutturaFasce.MONORARIA
    fonte: str = "manuale"

    # Quota fissa di commercializzazione (PCV/CCV, €/anno IVA esclusa)
    pcv_annuo_eur: float = Field(default=0.0, ge=0.0)
    pcv_mese_eur: float | None = Field(default=None, ge=0.0)

    # Prezzi fissi materia energia (€/kWh al lordo perdite di rete, IVA esclusa)
    # oppure spread (€/kWh al lordo perdite) se tipo == INDICIZZATO_PUN
    prezzo_f1_kwh: float = Field(default=0.0, ge=0.0)
    prezzo_f2_kwh: float = Field(default=0.0, ge=0.0)
    prezzo_f3_kwh: float = Field(default=0.0, ge=0.0)
    spread_pun_kwh: float = Field(default=0.0, ge=0.0)

    # Condizioni contrattuali
    durata_mesi: int | None = None
    penale_recesso_eur: float = Field(default=0.0, ge=0.0)
    ha_vincolo_recesso: bool = False
    sconti: list[ScontoOfferta] = Field(default_factory=list)
    valida_fino: str | None = None
    url_offerta: str | None = None
    solo_domestico_residente: bool = False
    condizioni_testo: str = ""

    @model_validator(mode="after")
    def _normalizza(self) -> OffertaLuce:
        if self.pcv_mese_eur is not None and self.pcv_annuo_eur == 0.0:
            self.pcv_annuo_eur = round(self.pcv_mese_eur * 12.0, 2)
        if self.penale_recesso_eur > 0:
            self.ha_vincolo_recesso = True
        if (
            self.tipo == TipoPrezzo.FISSO
            and self.fasce == StrutturaFasce.MONORARIA
            and self.prezzo_f1_kwh > 0
            and self.prezzo_f2_kwh == 0
            and self.prezzo_f3_kwh == 0
        ):
            self.prezzo_f2_kwh = self.prezzo_f1_kwh
            self.prezzo_f3_kwh = self.prezzo_f1_kwh
        return self


class ParametriARERA(BaseModel):
    """Parametri regolati ARERA + PUN di riferimento (scaricabili da Portale Offerte Open Data)."""

    data_riferimento: str = "2026-12-15"
    # PUN Index GME al NETTO perdite di rete (€/kWh) — default basato su dic 2026
    pun_medio_netto_kwh: float = Field(default=0.220, ge=0.0)
    pun_f1_netto_kwh: float | None = Field(default=None, ge=0.0)
    pun_f2_netto_kwh: float | None = Field(default=None, ge=0.0)
    pun_f3_netto_kwh: float | None = Field(default=None, ge=0.0)
    perdite_rete: float = Field(default=0.10, ge=0.0, le=0.2)

    # Dispacciamento ARERA/Terna
    cdispd_kwh: float = Field(default=0.016776, ge=0.0)
    dispbt_annuo_eur: float = Field(default=1.1070, ge=0.0)

    # Trasporto e gestione contatore (ARERA)
    sigma1_annuo_eur: float = Field(default=23.04, ge=0.0)
    sigma2_kw_anno_eur: float = Field(default=23.52, ge=0.0)
    sigma3_kwh_eur: float = Field(default=0.011900, ge=0.0)
    uc3_kwh_eur: float = Field(default=0.002760, ge=0.0)
    uc6p_kwh_eur: float = Field(default=0.000070, ge=0.0)
    uc6s_kw_anno_eur: float = Field(default=0.198800, ge=0.0)

    # Oneri generali di sistema (ASOS + ARIM)
    asos_residente_kwh: float = Field(default=0.031515, ge=0.0)
    arim_residente_kwh: float = Field(default=0.001638, ge=0.0)
    asos_non_residente_fisso_anno: float = Field(default=95.0916, ge=0.0)
    asos_non_residente_kwh: float = Field(default=0.031515, ge=0.0)
    arim_non_residente_kwh: float = Field(default=0.001638, ge=0.0)

    # Imposte domestiche Italia
    accisa_kwh_eur: float = Field(default=0.022700, ge=0.0)
    soglia_esenzione_accisa_residente_3kw_kwh: float = Field(default=1800.0, ge=0.0)
    aliquota_iva: float = Field(default=0.10, ge=0.0, le=0.25)


class DettaglioAnnuo(BaseModel):
    """Dettaglio deterministico della spesa annua luce (IVA inclusa, Canone RAI escluso)."""

    spesa_materia_energia_eur: float
    pcv_annuo_eur: float
    dispacciamento_eur: float
    spesa_trasporto_rete_eur: float
    oneri_sistema_eur: float
    sconti_eur: float
    accise_eur: float
    imponibile_iva_eur: float
    iva_eur: float
    totale_annuo_eur: float
    media_mensile_eur: float


class RisultatoOfferta(BaseModel):
    """Valutazione completa Anno 1 e Anno 2 di un'offerta sul profilo utente."""

    offerta: OffertaLuce
    anno_1: DettaglioAnnuo
    anno_2: DettaglioAnnuo
    media_2_anni_eur: float
    differenza_vs_attuale_anno_1_eur: float | None = None
    differenza_vs_attuale_anno_2_eur: float | None = None
    risparmio_vs_riferimento_anno_1_eur: float | None = None
    risparmio_vs_riferimento_anno_2_eur: float | None = None
    note: list[str] = Field(default_factory=list)


class ImpattoRinnovo(BaseModel):
    """Confronto diretto tra l'offerta attuale in scadenza e la proposta di rinnovo/passaggio."""

    offerta_attuale: RisultatoOfferta
    offerta_rinnovo: RisultatoOfferta
    sovrapprezzo_annuo_eur: float
    sovrapprezzo_mensile_eur: float
    sovrapprezzo_percentuale: float
    migliore_alternativa: RisultatoOfferta | None = None
    risparmio_cambiando_vs_rinnovo_eur: float | None = None


class PuntoSensibilita(BaseModel):
    """Scenario di sensibilità (variazione consumi o PUN)."""

    etichetta: str
    fattore_consumo: float = 1.0
    pun_netto_kwh: float | None = None
    totali_per_offerta_eur: dict[str, float]


class RapportoComparativo(BaseModel):
    """Contenitore completo esportabile in JSON/Markdown e pronto per valutazione LLM."""

    generato_il: datetime
    profilo: ProfiloConsumo
    parametri_arera: ParametriARERA
    risultati: list[RisultatoOfferta]
    impatto_rinnovo: ImpattoRinnovo | None = None
    sensibilita: list[PuntoSensibilita] = Field(default_factory=list)
    avvisi: list[str] = Field(default_factory=list)
    valutazione_llm: str | None = None
    metadati: dict[str, Any] = Field(default_factory=dict)
