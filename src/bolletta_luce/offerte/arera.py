"""Client per gli Open Data ufficiali del Portale Offerte ARERA (ilportaleofferte.it).

Scarica senza API key i file ufficiali giornalieri pubblicati da Acquirente Unico / ARERA:
- `PO_Offerte_E_MLIBERO_YYYYMMDD.xml`: tutte le offerte luce del Mercato Libero in Italia.
- `PO_Parametri_Mercato_Libero_E_YYYYMMDD.csv`: parametri regolati (trasporto, oneri ASOS/ARIM,
  dispacciamento CdispD/DispBT, perdite di rete, accise).
- CSV storico indici a pubblica diffusione (PUN Index GME).
"""

from __future__ import annotations

import csv
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import httpx

from bolletta_luce.modelli import (
    OffertaLuce,
    ParametriARERA,
    ProfiloConsumo,
    ScontoOfferta,
    StrutturaFasce,
    TipoPrezzo,
)

BASE_URL_PORTALE = "https://www.ilportaleofferte.it"
URL_PAGINA_OPENDATA = f"{BASE_URL_PORTALE}/portaleOfferte/it/open-data.page"

_RE_PENALE_RECESSO = re.compile(
    r"(?:onere\s+di\s+recesso|penale\s+di\s+recesso|recesso\s+anticipato)[^\d€]{0,80}(?:€\s*)?(\d+(?:[.,]\d{1,2})?)\s*€?",
    re.IGNORECASE,
)


class ErroreARERA(RuntimeError):
    """Errore nel download o nel parsing degli Open Data ufficiali ARERA."""


@dataclass
class RisultatoARERA:
    """Dataset ufficiale ARERA normalizzato e filtrato per il profilo domestico."""

    offerte: list[OffertaLuce]
    parametri: ParametriARERA
    data_dataset: str
    totale_xml_grezzo: int = 0
    scartate_per_sanity_check: int = 0
    note: list[str] = field(default_factory=list)


def _nome_tag(tag: str) -> str:
    return tag.rsplit("}", maxsplit=1)[-1]


def _figlio_testo(el: ET.Element, nome: str) -> str | None:
    for node in el:
        if _nome_tag(node.tag) == nome:
            return (node.text or "").strip()
    return None


def _trova_testo(el: ET.Element, nome: str) -> str | None:
    for node in el.iter():
        if _nome_tag(node.tag) == nome:
            return (node.text or "").strip()
    return None


def _nome_fornitore_da_url(url: str | None, piva: str | None) -> str:
    if url:
        testo = url.strip()
        if not testo.startswith(("http://", "https://")):
            testo = f"https://{testo}"
        host = (urlparse(testo).hostname or "").lower()
        for pref in ("www.", "energia.", "offerte.", "luce."):
            if host.startswith(pref):
                host = host[len(pref) :]
        radice = host.split(".")[0] if host else ""
        mappa = {
            "octopusenergy": "Octopus Energy Italia",
            "eniplenitude": "Eni Plenitude",
            "enel": "Enel Energia",
            "edisonenergia": "Edison Energia",
            "a2a": "A2A Energia",
            "sorgenia": "Sorgenia",
            "irenlucegas": "Iren Mercato",
            "gruppoiren": "Iren Mercato",
            "gruppohera": "Hera Comm",
            "heracomm": "Hera Comm",
            "acea": "Acea Energia",
            "pulsee": "Pulsee",
            "illumia": "Illumia",
            "eon-energia": "E.ON Energia",
            "nen": "NeN",
            "engie": "Engie Italia",
            "dolomitienergia": "Dolomiti Energia",
            "alperia": "Alperia",
            "wekiwi": "Wekiwi",
            "estra": "Estra Energie",
            "agsm": "AGSM AIM Energia",
            "axpo": "Axpo Italia",
            "dufercoenergia": "Duferco Energia",
            "voltiq": "Voltiq",
            "sinergas": "Sinergas",
            "acelenergie": "Acel Energie",
            "bluenergygroup": "Bluenergy",
            "tate": "Tate",
            "fastweb": "Fastweb Energia",
            "poste": "Poste Energia",
        }
        if radice in mappa:
            return mappa[radice]
        if radice:
            return radice.replace("-", " ").title()
    return f"Fornitore P.IVA {piva or 'n.d.'}"


def carica_parametri_arera_da_csv(
    contenuto_csv: str,
    *,
    data_riferimento: str | None = None,
    pun_netto_override: float | None = None,
) -> ParametriARERA:
    """Popola ParametriARERA dai valori ufficiali di `PO_Parametri_Mercato_Libero_E_*.csv`."""
    mappa: dict[str, float] = {}
    lettore = csv.DictReader(contenuto_csv.splitlines())
    for riga in lettore:
        chiave = (riga.get("nome_parametro") or "").strip().lower()
        val_str = (riga.get("valore") or "").strip().replace(",", ".")
        if chiave and val_str:
            try:
                mappa[chiave] = float(val_str)
            except ValueError:
                continue

    base = ParametriARERA(data_riferimento=data_riferimento or date.today().isoformat())
    updates: dict[str, float] = {}
    associazioni = {
        "lambda": "perdite_rete",
        "cdispd": "cdispd_kwh",
        "dispbt_d": "dispbt_annuo_eur",
        "sigma1": "sigma1_annuo_eur",
        "sigma2": "sigma2_kw_anno_eur",
        "sigma3": "sigma3_kwh_eur",
        "uc3": "uc3_kwh_eur",
        "uc6p_d": "uc6p_kwh_eur",
        "uc6s_d": "uc6s_kw_anno_eur",
        "asos_dr": "asos_residente_kwh",
        "arim_dr": "arim_residente_kwh",
        "asos_dnr_f": "asos_non_residente_fisso_anno",
        "asos_dnr_v": "asos_non_residente_kwh",
        "arim_dnr_v": "arim_non_residente_kwh",
        "acc_c_r_l": "accisa_kwh_eur",
    }
    for k_csv, campo in associazioni.items():
        if k_csv in mappa:
            updates[campo] = mappa[k_csv]
    if pun_netto_override is not None:
        updates["pun_medio_netto_kwh"] = pun_netto_override

    return base.model_copy(update=updates)


def _estrai_ultimo_pun_da_csv(contenuto_csv: str) -> float | None:
    """Legge l'ultimo valore mensile del PUN (€/kWh netto perdite) dal CSV storico ARERA."""
    righe = [r for r in contenuto_csv.splitlines() if r.strip()]
    for riga in reversed(righe[1:]):
        parti = riga.split(";")
        if len(parti) >= 2 and parti[1].strip():
            try:
                return float(parti[1].strip().replace(",", "."))
            except ValueError:
                continue
    return None


def analizza_xml_offerte_arera(
    xml_bytes: bytes,
    *,
    profilo: ProfiloConsumo | None = None,
    solo_fisse: bool = False,
    includi_variabili: bool = True,
    solo_senza_vincolo: bool = False,
    data_dataset: str | None = None,
) -> tuple[list[OffertaLuce], int, int]:
    """Analizza il dump XML ufficiale ARERA del Mercato Libero Elettrico.

    Restituisce `(offerte_valide, totale_offerte_xml, scartate_sanity_check)`.
    """
    root = ET.fromstring(xml_bytes)
    totale_xml = len(root)
    scartate = 0
    offerte: list[OffertaLuce] = []

    for idx, off in enumerate(root):
        tipo_cliente = _trova_testo(off, "TIPO_CLIENTE")
        offerta_singola = (_trova_testo(off, "OFFERTA_SINGOLA") or "SI").upper()
        tipo_mercato = _trova_testo(off, "TIPO_MERCATO")
        tipo_offerta = _trova_testo(off, "TIPO_OFFERTA")

        # Solo domestico (01), elettrico (01), offerta singola luce (SI), fissa (01) o variabile (02)
        if tipo_cliente != "01" or tipo_mercato != "01" or offerta_singola != "SI":
            continue
        if tipo_offerta not in ("01", "02"):
            continue
        if solo_fisse and tipo_offerta != "01":
            continue
        if not includi_variabili and tipo_offerta == "02":
            continue

        # Filtra per limiti di consumo e potenza dell'offerta se fornito un profilo
        if profilo is not None:
            c_min_s = _trova_testo(off, "CONSUMO_MIN")
            c_max_s = _trova_testo(off, "CONSUMO_MAX")
            p_min_s = _trova_testo(off, "POTENZA_MIN")
            p_max_s = _trova_testo(off, "POTENZA_MAX")
            try:
                if c_min_s and float(c_min_s) > profilo.kwh_annui_totali:
                    continue
                if c_max_s and float(c_max_s) > 0 and float(c_max_s) < profilo.kwh_annui_totali:
                    continue
                if p_min_s and float(p_min_s) > profilo.potenza_kw:
                    continue
                if p_max_s and float(p_max_s) > 0 and float(p_max_s) < profilo.potenza_kw:
                    continue
            except ValueError:
                pass

        # Escludi offerte ristrette geograficamente (es. solo un comune/provincia) se presente ZoneOfferta
        # (Manteniamo invece le offerte nazionali senza tag ZoneOfferta)
        ha_zone_ristrette = any(_nome_tag(n.tag) == "ZoneOfferta" for n in off)
        if ha_zone_ristrette:
            continue

        codice = _trova_testo(off, "COD_OFFERTA") or f"arera_{idx}"
        piva = _trova_testo(off, "PIVA_UTENTE")
        nome = _trova_testo(off, "NOME_OFFERTA") or codice
        descrizione = _trova_testo(off, "DESCRIZIONE") or ""
        url_vend = _trova_testo(off, "URL_SITO_VENDITORE")
        url_off = _trova_testo(off, "URL_OFFERTA") or url_vend
        fornitore = _nome_fornitore_da_url(url_vend, piva)

        durata_s = _trova_testo(off, "DURATA")
        durata_mesi = (
            int(durata_s)
            if durata_s and durata_s.lstrip("-").isdigit() and int(durata_s) > 0
            else None
        )
        valida_fino = _trova_testo(off, "DATA_FINE")
        if valida_fino and "_" in valida_fino:
            valida_fino = valida_fino.split("_", maxsplit=1)[0]

        tipologia_fasce = _trova_testo(off, "TIPOLOGIA_FASCE") or "01"

        pcv_annuo = 0.0
        prezzi_energia: dict[str, float] = {}
        valida_comp = True

        for comp in off:
            if _nome_tag(comp.tag) != "ComponenteImpresa":
                continue
            # Sia TIPOLOGIA='01' (standard) che '02' (specifica venditore) sono componenti obbligatorie
            tip_comp = _figlio_testo(comp, "TIPOLOGIA")
            if tip_comp not in ("01", "02", None):
                continue
            for iv in comp:
                if _nome_tag(iv.tag) != "IntervalloPrezzi":
                    continue
                um = _figlio_testo(iv, "UNITA_MISURA")
                pr_s = _figlio_testo(iv, "PREZZO")
                fc = _figlio_testo(iv, "FASCIA_COMPONENTE") or "01"
                if not pr_s:
                    continue
                try:
                    val = float(pr_s.replace(",", "."))
                except ValueError:
                    valida_comp = False
                    continue
                if um == "01":
                    # Quota fissa €/anno (somma se più componenti fisse obbligatorie)
                    pcv_annuo += val
                elif um == "03":
                    # Quota energia €/kWh (somma per fascia se ci sono più componenti obbligatorie)
                    prezzi_energia[fc] = prezzi_energia.get(fc, 0.0) + val

        if not valida_comp or not prezzi_energia:
            scartate += 1
            continue

        # Sanity check anti-righe corrotte nell'XML (es. campi scambiati tra €/anno e €/kWh)
        if not (0.0 <= pcv_annuo <= 600.0):
            scartate += 1
            continue

        if tipo_offerta == "01":
            # Prezzo fisso: €/kWh ragionevole tra 0,04 e 0,80
            if any(not (0.04 <= v <= 0.80) for v in prezzi_energia.values()):
                scartate += 1
                continue
            tipo = TipoPrezzo.FISSO
            p_f1 = prezzi_energia.get("01", next(iter(prezzi_energia.values())))
            if "91" in prezzi_energia:
                fasce = StrutturaFasce.BIORARIA
                p_f2 = prezzi_energia["91"]
                p_f3 = prezzi_energia["91"]
            elif "02" in prezzi_energia and "03" in prezzi_energia:
                fasce = StrutturaFasce.TRIORARIA
                p_f2 = prezzi_energia["02"]
                p_f3 = prezzi_energia["03"]
            else:
                fasce = StrutturaFasce.MONORARIA
                p_f2 = p_f1
                p_f3 = p_f1
            spread = 0.0
        else:
            # Variabile indicizzata PUN: spread ragionevole tra -0,05 e 0,30 €/kWh
            if any(not (-0.05 <= v <= 0.30) for v in prezzi_energia.values()):
                scartate += 1
                continue
            tipo = TipoPrezzo.INDICIZZATO_PUN
            fasce = (
                StrutturaFasce.TRIORARIA
                if tipologia_fasce == "03"
                else (
                    StrutturaFasce.BIORARIA if tipologia_fasce == "02" else StrutturaFasce.MONORARIA
                )
            )
            spread = round(sum(prezzi_energia.values()) / len(prezzi_energia), 6)
            p_f1 = p_f2 = p_f3 = 0.0

        # Sconti espliciti non vincolati a bundle esterni (solo CONDIZIONE_APPLICAZIONE 00/01/02/03)
        sconti: list[ScontoOfferta] = []
        for sc in off:
            if _nome_tag(sc.tag) != "Sconto":
                continue
            cond_cod = _trova_testo(sc, "CONDIZIONE_APPLICAZIONE") or "00"
            if cond_cod not in ("00", "01", "02", "03"):
                # Esclude sconti condizionati a Fibra / Gas Dual / convenzioni speciali (cod. 99/04)
                continue
            nome_sc = _figlio_testo(sc, "NOME") or "Sconto"
            desc_sc = (_figlio_testo(sc, "DESCRIZIONE") or "").lower()
            validita_sc = _figlio_testo(sc, "VALIDITA") or "01"
            dur_sc_s = _trova_testo(sc, "DURATA")
            mesi_sc: int | None = (
                int(dur_sc_s) if dur_sc_s and dur_sc_s.isdigit() and int(dur_sc_s) > 0 else None
            )
            if mesi_sc is None and (
                validita_sc == "02" or "primo anno" in desc_sc or "primi 12 mesi" in desc_sc
            ):
                mesi_sc = 12
            solo_a1 = mesi_sc is not None and mesi_sc <= 12

            for ps in sc:
                if _nome_tag(ps.tag) != "PrezziSconto":
                    continue
                um_sc = _figlio_testo(ps, "UNITA_MISURA")
                pr_sc = _figlio_testo(ps, "PREZZO")
                cap_s = _figlio_testo(ps, "VALIDO_FINO")
                cap_kwh = (
                    float(cap_s.replace(",", "."))
                    if cap_s and cap_s.replace(",", ".").replace(".", "", 1).isdigit()
                    else None
                )
                if not pr_sc:
                    continue
                try:
                    val_sc = abs(float(pr_sc.replace(",", ".")))
                except ValueError:
                    continue
                if um_sc in ("01", "05") and 0 < val_sc <= 300:
                    # 05 = bonus una tantum (applicato solo Anno 1 senza frazionamento mensile)
                    sconti.append(
                        ScontoOfferta(
                            nome=nome_sc,
                            importo_annuo_eur=val_sc,
                            mesi_durata=12 if um_sc == "05" else mesi_sc,
                            solo_anno_1=True if um_sc == "05" else solo_a1,
                        )
                    )
                elif um_sc == "03" and 0 < val_sc <= 0.15:
                    sconti.append(
                        ScontoOfferta(
                            nome=nome_sc,
                            sconto_kwh_eur=val_sc,
                            mesi_durata=mesi_sc or 12,
                            cap_kwh_annui=cap_kwh,
                            solo_anno_1=solo_a1,
                        )
                    )

        # Rilevazione penale di recesso anticipato / vincolo contrattuale
        testo_cond = " ".join(
            (_figlio_testo(c, "DESCRIZIONE") or "")
            for c in off
            if _nome_tag(c.tag) == "CondizioniContrattuali"
        )
        m_pen = _RE_PENALE_RECESSO.search(testo_cond + " " + descrizione)
        penale = 0.0
        ha_vincolo = False
        if m_pen:
            try:
                penale = float(m_pen.group(1).replace(",", "."))
                ha_vincolo = penale > 0
            except ValueError:
                pass
        if "VIN" in codice.upper() and not ha_vincolo:
            ha_vincolo = True

        if solo_senza_vincolo and ha_vincolo:
            continue

        note_cond: list[str] = []
        if durata_mesi:
            note_cond.append(f"Prezzo/condizioni {durata_mesi} mesi.")
        if ha_vincolo:
            note_cond.append(
                f"Previsto onere di recesso anticipato ({penale:.0f} €)."
                if penale > 0
                else "Offerta con vincolo/recesso anticipato (verificare scheda sintetica)."
            )
        if sconti:
            tot_sc = sum(s.importo_annuo_eur for s in sconti)
            if tot_sc > 0:
                note_cond.append(f"Include sconti Anno 1 per {tot_sc:.2f} €.")
        if data_dataset:
            note_cond.append(f"Fonte ARERA Open Data ({data_dataset}).")

        offerte.append(
            OffertaLuce(
                id=codice,
                fornitore=fornitore,
                nome=nome,
                codice_offerta=codice,
                tipo=tipo,
                fasce=fasce,
                fonte="arera_opendata",
                pcv_annuo_eur=round(pcv_annuo, 2),
                prezzo_f1_kwh=round(p_f1, 6),
                prezzo_f2_kwh=round(p_f2, 6),
                prezzo_f3_kwh=round(p_f3, 6),
                spread_pun_kwh=spread,
                durata_mesi=durata_mesi,
                penale_recesso_eur=penale,
                ha_vincolo_recesso=ha_vincolo,
                sconti=sconti,
                valida_fino=valida_fino,
                url_offerta=url_off,
                condizioni_testo=" ".join(note_cond),
            )
        )

    return offerte, totale_xml, scartate


class ClienteARERA:
    """Downloader con cache giornaliera locale per il Portale Offerte ARERA Open Data."""

    def __init__(
        self,
        *,
        cartella_cache: Path | None = None,
        timeout: float = 45.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.cartella_cache = cartella_cache or Path(".bolletta_cache/arera")
        self.timeout = timeout
        self._client_esterno = client is not None
        self._client = client or httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={
                "User-Agent": "bolletta-luce/0.1 (+https://github.com/lucacozzuto/bolletta_luce)"
            },
        )

    def __enter__(self) -> ClienteARERA:
        return self

    def __exit__(self, *_: object) -> None:
        self.chiudi()

    def chiudi(self) -> None:
        if not self._client_esterno:
            self._client.close()

    def scopri_url_odierni(self) -> dict[str, str]:
        """Legge la pagina Open Data ufficiale ARERA per ricavare i link più recenti."""
        resp = self._client.get(URL_PAGINA_OPENDATA)
        if resp.status_code != 200:
            raise ErroreARERA(f"Portale Offerte ARERA ha risposto HTTP {resp.status_code}.")
        html = resp.text

        def _trova(pattern: str) -> str | None:
            m = re.search(pattern, html, re.IGNORECASE)
            return f"{BASE_URL_PORTALE}{m.group(0)}" if m else None

        url_xml = _trova(
            r"/portaleOfferte/resources/opendata/csv/offerteML/[^\s\"'<>]*PO_Offerte_E_MLIBERO_\d{8}\.xml"
        )
        url_param = _trova(
            r"/portaleOfferte/resources/opendata/csv/parametriML/[^\s\"'<>]*PO_Parametri_Mercato_Libero_E_\d{8}\.csv"
        )
        url_pun = _trova(r"/portaleOfferte/resources/cms/documents/[a-f0-9]+\.csv")

        if not url_xml:
            raise ErroreARERA(
                "Impossibile individuare il link XML PO_Offerte_E_MLIBERO nella pagina Open Data ARERA."
            )

        out: dict[str, str] = {"xml_ml": url_xml}
        if url_param:
            out["parametri_ml"] = url_param
        if url_pun:
            out["pun_storico"] = url_pun
        return out

    def _scarica_con_cache(self, url: str, nome_file: str, *, usa_cache: bool = True) -> bytes:
        percorso = self.cartella_cache / nome_file
        if usa_cache and percorso.exists():
            return percorso.read_bytes()
        resp = self._client.get(url)
        if resp.status_code != 200:
            raise ErroreARERA(f"Errore download ARERA ({url}): HTTP {resp.status_code}")
        if usa_cache:
            self.cartella_cache.mkdir(parents=True, exist_ok=True)
            percorso.write_bytes(resp.content)
        return resp.content

    def scarica_offerte_e_parametri(
        self,
        *,
        profilo: ProfiloConsumo | None = None,
        solo_fisse: bool = False,
        includi_variabili: bool = True,
        solo_senza_vincolo: bool = False,
        pun_netto_override: float | None = None,
        usa_cache: bool = True,
    ) -> RisultatoARERA:
        """Scarica e normalizza tutte le offerte luce domestiche ARERA + parametri regolati."""
        urls = self.scopri_url_odierni()
        nome_xml = urls["xml_ml"].rsplit("/", maxsplit=1)[-1]
        m_data = re.search(r"(\d{4})(\d{2})(\d{2})", nome_xml)
        data_ds = (
            f"{m_data.group(1)}-{m_data.group(2)}-{m_data.group(3)}"
            if m_data
            else date.today().isoformat()
        )

        xml_bytes = self._scarica_con_cache(urls["xml_ml"], nome_xml, usa_cache=usa_cache)

        pun_rilevato: float | None = pun_netto_override
        if pun_rilevato is None and "pun_storico" in urls:
            try:
                pun_bytes = self._scarica_con_cache(
                    urls["pun_storico"],
                    f"pun_storico_{data_ds}.csv",
                    usa_cache=usa_cache,
                )
                pun_rilevato = _estrai_ultimo_pun_da_csv(
                    pun_bytes.decode("latin-1", errors="replace")
                )
            except ErroreARERA:
                pun_rilevato = None

        if "parametri_ml" in urls:
            nome_param = urls["parametri_ml"].rsplit("/", maxsplit=1)[-1]
            param_bytes = self._scarica_con_cache(
                urls["parametri_ml"], nome_param, usa_cache=usa_cache
            )
            parametri = carica_parametri_arera_da_csv(
                param_bytes.decode("utf-8", errors="replace"),
                data_riferimento=data_ds,
                pun_netto_override=pun_rilevato,
            )
        else:
            parametri = ParametriARERA(
                data_riferimento=data_ds,
                pun_medio_netto_kwh=pun_rilevato or 0.220,
            )

        offerte, totale_xml, scartate = analizza_xml_offerte_arera(
            xml_bytes,
            profilo=profilo,
            solo_fisse=solo_fisse,
            includi_variabili=includi_variabili,
            solo_senza_vincolo=solo_senza_vincolo,
            data_dataset=data_ds,
        )
        note = [
            f"Scaricate {len(offerte)} offerte domestiche valide da {totale_xml} totali nel dump ARERA ({data_ds})."
        ]
        if scartate > 0:
            note.append(f"Scartate {scartate} offerte con dati anomali o incompleti nell'XML.")
        note.append(
            f"PUN di riferimento usato per le offerte indicizzate: {parametri.pun_medio_netto_kwh:.4f} €/kWh netto perdite "
            f"({parametri.pun_medio_netto_kwh * (1 + parametri.perdite_rete):.4f} €/kWh lordo perdite)."
        )

        return RisultatoARERA(
            offerte=offerte,
            parametri=parametri,
            data_dataset=data_ds,
            totale_xml_grezzo=totale_xml,
            scartate_per_sanity_check=scartate,
            note=note,
        )
