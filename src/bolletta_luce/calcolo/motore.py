"""Motore deterministico di calcolo della bolletta luce domestica italiana (ARERA).

Calcola al centesimo:
- Spesa per la materia energia (prezzo fisso 1/2/3 fasce o indicizzato PUN × (1 + perdite) + spread)
- Quota fissa di commercializzazione (PCV/CCV)
- Dispacciamento (CdispD + DispBT)
- Spesa trasporto e gestione contatore (sigma1, sigma2, sigma3, UC3, UC6)
- Oneri generali di sistema (ASOS + ARIM, con quota fissa extra per Non Residente)
- Accise (esenzione fino a 1.800 kWh/anno per Domestico Residente <= 3 kW)
- IVA 10 % (Canone RAI escluso)
"""

from __future__ import annotations

from bolletta_luce.modelli import (
    DettaglioAnnuo,
    OffertaLuce,
    ParametriARERA,
    ProfiloConsumo,
    RisultatoOfferta,
    TipoPrezzo,
)


def calcola_anno_offerta(
    offerta: OffertaLuce,
    profilo: ProfiloConsumo,
    parametri: ParametriARERA | None = None,
    *,
    numero_anno: int = 1,
    fattore_consumo: float = 1.0,
    pun_netto_override: float | None = None,
) -> DettaglioAnnuo:
    """Calcola la spesa annua completa (IVA inclusa) per un'offerta luce domestica."""
    par = parametri or ParametriARERA()
    f1, f2, f3 = profilo.ripartizione_fasce
    f1 *= fattore_consumo
    f2 *= fattore_consumo
    f3 *= fattore_consumo
    kwh_tot = f1 + f2 + f3

    if offerta.tipo == TipoPrezzo.INDICIZZATO_PUN:
        pun_base = pun_netto_override if pun_netto_override is not None else par.pun_medio_netto_kwh
        mult_perdite = 1.0 + par.perdite_rete
        p_f1 = (par.pun_f1_netto_kwh or pun_base) * mult_perdite + offerta.spread_pun_kwh
        p_f2 = (par.pun_f2_netto_kwh or pun_base) * mult_perdite + offerta.spread_pun_kwh
        p_f3 = (par.pun_f3_netto_kwh or pun_base) * mult_perdite + offerta.spread_pun_kwh
        if pun_netto_override is not None:
            p_f1 = p_f2 = p_f3 = pun_netto_override * mult_perdite + offerta.spread_pun_kwh
        spesa_energia = f1 * max(0.0, p_f1) + f2 * max(0.0, p_f2) + f3 * max(0.0, p_f3)
    else:
        spesa_energia = (
            f1 * offerta.prezzo_f1_kwh + f2 * offerta.prezzo_f2_kwh + f3 * offerta.prezzo_f3_kwh
        )

    pcv = offerta.pcv_annuo_eur
    dispacciamento = kwh_tot * par.cdispd_kwh + par.dispbt_annuo_eur

    # Trasporto e gestione contatore (ARERA)
    trasporto = (
        par.sigma1_annuo_eur
        + profilo.potenza_kw * (par.sigma2_kw_anno_eur + par.uc6s_kw_anno_eur)
        + kwh_tot * (par.sigma3_kwh_eur + par.uc3_kwh_eur + par.uc6p_kwh_eur)
    )

    # Oneri generali di sistema (Residente vs Non Residente)
    if profilo.residente:
        oneri = kwh_tot * (par.asos_residente_kwh + par.arim_residente_kwh)
    else:
        oneri = par.asos_non_residente_fisso_anno + kwh_tot * (
            par.asos_non_residente_kwh + par.arim_non_residente_kwh
        )

    # Sconti attivi nell'anno considerato (rispettando mesi_durata e cap_kwh_annui)
    sconti_tot = 0.0
    for sc in offerta.sconti:
        if sc.mesi_durata is not None:
            inizio_m = (numero_anno - 1) * 12
            fine_m = numero_anno * 12
            mesi_attivi = max(0, min(sc.mesi_durata, fine_m) - inizio_m)
            if mesi_attivi <= 0:
                continue
            frazione = mesi_attivi / 12.0
        else:
            if sc.solo_anno_1 and numero_anno > 1:
                continue
            frazione = 1.0

        kwh_scontati = kwh_tot * frazione
        if sc.cap_kwh_annui is not None:
            kwh_scontati = min(kwh_scontati, sc.cap_kwh_annui)
        sconti_tot += (sc.importo_annuo_eur * frazione) + (kwh_scontati * sc.sconto_kwh_eur)

    # Accisa erariale domestica:
    # - Residente con potenza <= 3 kW: esente fino a 1.800 kWh/anno (150 kWh/mese);
    #   per consumi oltre 2.640 kWh/anno la franchigia si riduce gradualmente (normativa D.Lgs 504/95).
    if profilo.residente and profilo.potenza_kw <= 3.0:
        if kwh_tot <= 2640.0:
            kwh_tassati = max(0.0, kwh_tot - par.soglia_esenzione_accisa_residente_3kw_kwh)
        else:
            franchigia = max(
                0.0, par.soglia_esenzione_accisa_residente_3kw_kwh - (kwh_tot - 2640.0)
            )
            kwh_tassati = max(0.0, kwh_tot - franchigia)
    else:
        kwh_tassati = kwh_tot
    accise = kwh_tassati * par.accisa_kwh_eur

    imponibile = max(
        0.0, spesa_energia + pcv + dispacciamento + trasporto + oneri - sconti_tot + accise
    )
    iva = imponibile * par.aliquota_iva
    totale = imponibile + iva

    return DettaglioAnnuo(
        spesa_materia_energia_eur=round(spesa_energia, 2),
        pcv_annuo_eur=round(pcv, 2),
        dispacciamento_eur=round(dispacciamento, 2),
        spesa_trasporto_rete_eur=round(trasporto, 2),
        oneri_sistema_eur=round(oneri, 2),
        sconti_eur=round(sconti_tot, 2),
        accise_eur=round(accise, 2),
        imponibile_iva_eur=round(imponibile, 2),
        iva_eur=round(iva, 2),
        totale_annuo_eur=round(totale, 2),
        media_mensile_eur=round(totale / 12.0, 2),
    )


def valuta_offerta(
    offerta: OffertaLuce,
    profilo: ProfiloConsumo,
    parametri: ParametriARERA | None = None,
) -> RisultatoOfferta:
    """Valuta un'offerta su Anno 1 e Anno 2 per evidenziare la fine di sconti/bonus."""
    a1 = calcola_anno_offerta(offerta, profilo, parametri, numero_anno=1)
    a2 = calcola_anno_offerta(offerta, profilo, parametri, numero_anno=2)
    media_2 = round((a1.totale_annuo_eur + a2.totale_annuo_eur) / 2.0, 2)

    note: list[str] = []
    salto = round(a2.totale_annuo_eur - a1.totale_annuo_eur, 2)
    if salto > 1.0:
        note.append(f"Aumenta di +{salto:.2f} €/anno nell'Anno 2 alla scadenza degli sconti.")
    if offerta.ha_vincolo_recesso:
        note.append(
            f"Penale di recesso anticipato: {offerta.penale_recesso_eur:.0f} €."
            if offerta.penale_recesso_eur > 0
            else "Prevede vincolo di recesso anticipato."
        )
    if offerta.tipo == TipoPrezzo.INDICIZZATO_PUN:
        note.append(
            "Tariffa indicizzata al PUN Index GME: varia ogni mese col mercato all'ingrosso."
        )

    return RisultatoOfferta(
        offerta=offerta,
        anno_1=a1,
        anno_2=a2,
        media_2_anni_eur=media_2,
        note=note,
    )
