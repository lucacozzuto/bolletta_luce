"""Simulatore deterministico di confronti ARERA, impatti di rinnovo e sensibilità."""

from __future__ import annotations

from datetime import UTC, datetime

from bolletta_luce.calcolo.motore import calcola_anno_offerta, valuta_offerta
from bolletta_luce.modelli import (
    ImpattoRinnovo,
    OffertaLuce,
    ParametriARERA,
    ProfiloConsumo,
    PuntoSensibilita,
    RapportoComparativo,
    RisultatoOfferta,
)


def confronta_offerte(
    offerte: list[OffertaLuce],
    profilo: ProfiloConsumo,
    parametri: ParametriARERA | None = None,
    *,
    riferimento: RisultatoOfferta | None = None,
    riferimento_attuale: RisultatoOfferta | None = None,
    ordina_per: str = "anno_1",
) -> list[RisultatoOfferta]:
    """Valuta, calcola `vs Attuale (€)` e `Risparmio vs Ref (€)`, e ordina tutte le offerte."""
    risultati = [valuta_offerta(o, profilo, parametri) for o in offerte]

    if riferimento is not None or riferimento_attuale is not None:
        ref_a1 = riferimento.anno_1.totale_annuo_eur if riferimento is not None else None
        ref_a2 = riferimento.anno_2.totale_annuo_eur if riferimento is not None else None
        att_a1 = (
            riferimento_attuale.anno_1.totale_annuo_eur if riferimento_attuale is not None else None
        )
        att_a2 = (
            riferimento_attuale.anno_2.totale_annuo_eur if riferimento_attuale is not None else None
        )

        arricchiti: list[RisultatoOfferta] = []
        for r in risultati:
            upd: dict[str, object] = {}
            if ref_a1 is not None and ref_a2 is not None:
                upd["risparmio_vs_riferimento_anno_1_eur"] = round(
                    ref_a1 - r.anno_1.totale_annuo_eur, 2
                )
                upd["risparmio_vs_riferimento_anno_2_eur"] = round(
                    ref_a2 - r.anno_2.totale_annuo_eur, 2
                )
            if att_a1 is not None and att_a2 is not None:
                upd["differenza_vs_attuale_anno_1_eur"] = round(
                    r.anno_1.totale_annuo_eur - att_a1, 2
                )
                upd["differenza_vs_attuale_anno_2_eur"] = round(
                    r.anno_2.totale_annuo_eur - att_a2, 2
                )
            arricchiti.append(r.model_copy(update=upd))
        risultati = arricchiti

    if ordina_per == "media_2_anni":
        risultati.sort(key=lambda r: (r.media_2_anni_eur, r.anno_1.totale_annuo_eur))
    elif ordina_per == "anno_2":
        risultati.sort(key=lambda r: (r.anno_2.totale_annuo_eur, r.anno_1.totale_annuo_eur))
    else:
        risultati.sort(key=lambda r: (r.anno_1.totale_annuo_eur, r.media_2_anni_eur))

    return risultati


def analizza_rinnovo(
    offerta_attuale: OffertaLuce,
    offerta_rinnovo: OffertaLuce,
    profilo: ProfiloConsumo,
    parametri: ParametriARERA | None = None,
    *,
    alternative: list[RisultatoOfferta] | None = None,
) -> ImpattoRinnovo:
    """Calcola l'impatto esatto del rinnovo / passaggio all'indicizzata rispetto all'attuale."""
    res_att = valuta_offerta(offerta_attuale, profilo, parametri)
    res_rin = valuta_offerta(offerta_rinnovo, profilo, parametri)

    sovrapprezzo = round(res_rin.anno_1.totale_annuo_eur - res_att.anno_1.totale_annuo_eur, 2)
    base = res_att.anno_1.totale_annuo_eur
    pct = round((sovrapprezzo / base) * 100.0, 2) if base > 0 else 0.0

    migliore_alt: RisultatoOfferta | None = None
    risp_cambio: float | None = None
    if alternative:
        cand = [
            r for r in alternative if r.offerta.id not in (offerta_attuale.id, offerta_rinnovo.id)
        ]
        if cand:
            migliore_alt = min(cand, key=lambda r: r.anno_1.totale_annuo_eur)
            risp_cambio = round(
                res_rin.anno_1.totale_annuo_eur - migliore_alt.anno_1.totale_annuo_eur, 2
            )

    return ImpattoRinnovo(
        offerta_attuale=res_att,
        offerta_rinnovo=res_rin,
        sovrapprezzo_annuo_eur=sovrapprezzo,
        sovrapprezzo_mensile_eur=round(sovrapprezzo / 12.0, 2),
        sovrapprezzo_percentuale=pct,
        migliore_alternativa=migliore_alt,
        risparmio_cambiando_vs_rinnovo_eur=risp_cambio,
    )


def analizza_sensibilita(
    offerte_chiave: list[OffertaLuce],
    profilo: ProfiloConsumo,
    parametri: ParametriARERA | None = None,
) -> list[PuntoSensibilita]:
    """Valuta la robustezza delle migliori offerte rispetto a consumi e PUN."""
    scenari: list[tuple[str, float, float | None]] = [
        ("Consumi -15 %", 0.85, None),
        ("Scenario base", 1.0, None),
        ("Consumi +15 %", 1.15, None),
        ("PUN scende a 0,13 €/kWh", 1.0, 0.13),
        ("PUN medio a 0,18 €/kWh", 1.0, 0.18),
        ("PUN alto a 0,25 €/kWh", 1.0, 0.25),
    ]
    punti: list[PuntoSensibilita] = []
    for etichetta, f_cons, pun_ov in scenari:
        totali: dict[str, float] = {}
        for o in offerte_chiave:
            det = calcola_anno_offerta(
                o,
                profilo,
                parametri,
                numero_anno=1,
                fattore_consumo=f_cons,
                pun_netto_override=pun_ov,
            )
            chiave = f"{o.fornitore} - {o.nome}"
            totali[chiave] = det.totale_annuo_eur
        punti.append(
            PuntoSensibilita(
                etichetta=etichetta,
                fattore_consumo=f_cons,
                pun_netto_kwh=pun_ov,
                totali_per_offerta_eur=totali,
            )
        )
    return punti


def genera_rapporto_comparativo(
    profilo: ProfiloConsumo,
    offerte_candidate: list[OffertaLuce],
    *,
    offerta_attuale: OffertaLuce | None = None,
    offerta_rinnovo: OffertaLuce | None = None,
    parametri: ParametriARERA | None = None,
    ordina_per: str = "anno_1",
    avvisi: list[str] | None = None,
) -> RapportoComparativo:
    """Genera il rapporto deterministico completo (pronto per console, Markdown, JSON e LLM)."""
    par = parametri or ParametriARERA()
    att_eval = (
        valuta_offerta(offerta_attuale, profilo, par) if offerta_attuale is not None else None
    )
    ref_off = offerta_rinnovo or offerta_attuale
    ref_eval = (
        att_eval
        if ref_off is offerta_attuale
        else (valuta_offerta(ref_off, profilo, par) if ref_off is not None else None)
    )

    per_id: dict[str, OffertaLuce] = {}
    for o in [
        *([offerta_attuale] if offerta_attuale else []),
        *([offerta_rinnovo] if offerta_rinnovo else []),
        *offerte_candidate,
    ]:
        per_id[o.id] = o

    risultati = confronta_offerte(
        list(per_id.values()),
        profilo,
        par,
        riferimento=ref_eval,
        riferimento_attuale=att_eval,
        ordina_per=ordina_per,
    )

    impatto = (
        analizza_rinnovo(offerta_attuale, offerta_rinnovo, profilo, par, alternative=risultati)
        if offerta_attuale is not None and offerta_rinnovo is not None
        else None
    )

    chiavi_ids: list[str] = []
    offerte_sens: list[OffertaLuce] = []
    for cand in [
        *([offerta_attuale] if offerta_attuale else []),
        *([offerta_rinnovo] if offerta_rinnovo else []),
        *[r.offerta for r in risultati[:4]],
    ]:
        if cand.id not in chiavi_ids:
            chiavi_ids.append(cand.id)
            offerte_sens.append(cand)

    sens = analizza_sensibilita(offerte_sens, profilo, par)

    return RapportoComparativo(
        generato_il=datetime.now(UTC),
        profilo=profilo,
        parametri_arera=par,
        risultati=risultati,
        impatto_rinnovo=impatto,
        sensibilita=sens,
        avvisi=list(avvisi or []),
        metadati={
            "ordinato_per": ordina_per,
            "totale_offerte_valutate": len(risultati),
        },
    )
