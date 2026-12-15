"""Formattazione rapporti in console (Rich), Markdown e JSON."""

from __future__ import annotations

import json
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from bolletta_luce.modelli import RapportoComparativo


def stampa_rapporto_console(
    rapporto: RapportoComparativo,
    *,
    top: int = 15,
    console: Console | None = None,
) -> None:
    c = console or Console()
    p = rapporto.profilo
    f1, f2, f3 = p.ripartizione_fasce

    riepilogo = (
        f"[bold]Fonte:[/bold] {p.fonte}\n"
        f"[bold]Tipologia:[/bold] {'Domestico Residente' if p.residente else 'Domestico Non Residente'}  |  "
        f"[bold]Potenza impegnata:[/bold] {p.potenza_kw:.2f} kW\n"
        f"[bold]Consumo annuo:[/bold] {p.kwh_annui_totali:.1f} kWh "
        f"(F1: {f1:.0f} | F2: {f2:.0f} | F3: {f3:.0f})"
    )
    c.print(Panel(riepilogo, title="Profilo utenza luce Italia", border_style="cyan"))

    if rapporto.impatto_rinnovo is not None:
        ir = rapporto.impatto_rinnovo
        colore = "red" if ir.sovrapprezzo_annuo_eur > 0 else "green"
        segno = "+" if ir.sovrapprezzo_annuo_eur >= 0 else ""
        testo_r = (
            f"[bold]Offerta attuale:[/bold] {ir.offerta_attuale.offerta.fornitore} — {ir.offerta_attuale.offerta.nome} "
            f"([bold]{ir.offerta_attuale.anno_1.totale_annuo_eur:.2f} €/anno[/bold])\n"
            f"[bold]Rinnovo / passaggio:[/bold] {ir.offerta_rinnovo.offerta.fornitore} — {ir.offerta_rinnovo.offerta.nome} "
            f"([bold]{ir.offerta_rinnovo.anno_1.totale_annuo_eur:.2f} €/anno[/bold])\n"
            f"[bold]Impatto annuo:[/bold] [{colore}]{segno}{ir.sovrapprezzo_annuo_eur:.2f} €/anno "
            f"({segno}{ir.sovrapprezzo_mensile_eur:.2f} €/mese | {segno}{ir.sovrapprezzo_percentuale:.1f} %)[/{colore}]"
        )
        if (
            ir.migliore_alternativa is not None
            and ir.risparmio_cambiando_vs_rinnovo_eur is not None
        ):
            testo_r += (
                f"\n[bold]Migliore alternativa vs rinnovo:[/bold] {ir.migliore_alternativa.offerta.fornitore} — "
                f"{ir.migliore_alternativa.offerta.nome} ([green]risparmio Anno 1: {ir.risparmio_cambiando_vs_rinnovo_eur:.2f} €/anno[/green])"
            )
        c.print(Panel(testo_r, title="Simulazione rinnovo", border_style=colore))

    tab = Table(
        title=f"Classifica deterministica offerte luce (Top {min(top, len(rapporto.risultati))})"
    )
    tab.add_column("#", justify="right", style="dim")
    tab.add_column("Fornitore", style="bold")
    tab.add_column("Offerta")
    tab.add_column("Tipo")
    tab.add_column("€/kWh o Spr.", justify="right")
    tab.add_column("PCV €/a", justify="right")
    tab.add_column("Anno 1 (€)", justify="right", style="green")
    tab.add_column("Anno 2 (€)", justify="right")
    tab.add_column("vs Attuale (€)", justify="right")
    tab.add_column("Risp. Ref (€)", justify="right")
    tab.add_column("Vincolo", justify="center")

    for idx, r in enumerate(rapporto.risultati[:top], start=1):
        prezzo_str = (
            f"{r.offerta.prezzo_f1_kwh:.4f}"
            if r.offerta.tipo == "fisso"
            else f"PUN+{r.offerta.spread_pun_kwh:.4f}"
        )
        vs_att = (
            f"{r.differenza_vs_attuale_anno_1_eur:+.2f}"
            if r.differenza_vs_attuale_anno_1_eur is not None
            else "-"
        )
        risp = (
            f"{r.risparmio_vs_riferimento_anno_1_eur:+.2f}"
            if r.risparmio_vs_riferimento_anno_1_eur is not None
            else "-"
        )
        vin = (
            f"Sì ({r.offerta.penale_recesso_eur:.0f}€)"
            if r.offerta.penale_recesso_eur > 0
            else ("Sì" if r.offerta.ha_vincolo_recesso else "No")
        )
        tab.add_row(
            str(idx),
            r.offerta.fornitore[:22],
            r.offerta.nome[:28],
            "Fisso" if r.offerta.tipo == "fisso" else "PUN",
            prezzo_str,
            f"{r.offerta.pcv_annuo_eur:.0f}",
            f"{r.anno_1.totale_annuo_eur:.2f}",
            f"{r.anno_2.totale_annuo_eur:.2f}",
            vs_att,
            risp,
            vin,
        )
    c.print(tab)

    if rapporto.avvisi:
        c.print(
            Panel(
                "\n".join(f"• {a}" for a in rapporto.avvisi), title="Avvisi", border_style="magenta"
            )
        )

    if rapporto.valutazione_llm:
        c.print(
            Panel(
                Markdown(rapporto.valutazione_llm),
                title="Valutazione qualitativa (LLM)",
                border_style="blue",
            )
        )


def esporta_rapporto_json(rapporto: RapportoComparativo, percorso: Path | str) -> Path:
    dest = Path(percorso)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        json.dumps(rapporto.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return dest


def esporta_rapporto_markdown(
    rapporto: RapportoComparativo,
    percorso: Path | str,
    *,
    top: int = 20,
) -> Path:
    dest = Path(percorso)
    dest.parent.mkdir(parents=True, exist_ok=True)
    p = rapporto.profilo
    f1, f2, f3 = p.ripartizione_fasce

    righe = [
        "# Rapporto comparativo offerte luce Italia (ARERA)",
        "",
        f"_Generato il {rapporto.generato_il.strftime('%Y-%m-%d %H:%M UTC')}_",
        "",
        "## 1. Profilo di consumo",
        "",
        f"- **Fonte:** `{p.fonte}`",
        f"- **Tipologia:** `{'Domestico Residente' if p.residente else 'Domestico Non Residente'}`",
        f"- **Potenza impegnata:** `{p.potenza_kw:.2f} kW`",
        f"- **Consumo annuo:** `{p.kwh_annui_totali:.1f} kWh` (F1: `{f1:.0f}`, F2: `{f2:.0f}`, F3: `{f3:.0f}`)",
        "",
    ]

    if rapporto.impatto_rinnovo is not None:
        ir = rapporto.impatto_rinnovo
        segno = "+" if ir.sovrapprezzo_annuo_eur >= 0 else ""
        righe.extend(
            [
                "## 2. Impatto del rinnovo / passaggio",
                "",
                f"- **Offerta attuale:** {ir.offerta_attuale.offerta.fornitore} — {ir.offerta_attuale.offerta.nome} (`{ir.offerta_attuale.anno_1.totale_annuo_eur:.2f} €/anno`)",
                f"- **Rinnovo / passaggio:** {ir.offerta_rinnovo.offerta.fornitore} — {ir.offerta_rinnovo.offerta.nome} (`{ir.offerta_rinnovo.anno_1.totale_annuo_eur:.2f} €/anno`)",
                f"- **Differenza annua:** `{segno}{ir.sovrapprezzo_annuo_eur:.2f} €/anno` (`{segno}{ir.sovrapprezzo_mensile_eur:.2f} €/mese`, `{segno}{ir.sovrapprezzo_percentuale:.1f} %`)",
                "",
            ]
        )

    righe.extend(
        [
            "## 3. Classifica deterministica offerte (IVA 10% inclusa, Canone RAI escluso)",
            "",
            "| # | Fornitore | Offerta | Tipo | €/kWh o Spread | PCV (€/a) | Anno 1 (€) | €/mese | Anno 2 (€) | vs Attuale (€) | Risparmio Ref (€) | Vincolo |",
            "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for idx, r in enumerate(rapporto.risultati[:top], start=1):
        prezzo_str = (
            f"{r.offerta.prezzo_f1_kwh:.4f}"
            if r.offerta.tipo == "fisso"
            else f"PUN+{r.offerta.spread_pun_kwh:.4f}"
        )
        vs_att = (
            f"{r.differenza_vs_attuale_anno_1_eur:+.2f}"
            if r.differenza_vs_attuale_anno_1_eur is not None
            else "-"
        )
        risp = (
            f"{r.risparmio_vs_riferimento_anno_1_eur:+.2f}"
            if r.risparmio_vs_riferimento_anno_1_eur is not None
            else "-"
        )
        vin = (
            f"Sì ({r.offerta.penale_recesso_eur:.0f} €)"
            if r.offerta.penale_recesso_eur > 0
            else ("Sì" if r.offerta.ha_vincolo_recesso else "No")
        )
        righe.append(
            f"| {idx} | {r.offerta.fornitore} | {r.offerta.nome} | {r.offerta.tipo} | {prezzo_str} | "
            f"{r.offerta.pcv_annuo_eur:.0f} | {r.anno_1.totale_annuo_eur:.2f} | {r.anno_1.media_mensile_eur:.2f} | "
            f"{r.anno_2.totale_annuo_eur:.2f} | {vs_att} | {risp} | {vin} |"
        )

    if rapporto.sensibilita:
        chiavi = list(rapporto.sensibilita[0].totali_per_offerta_eur.keys())
        righe.extend(
            [
                "",
                "## 4. Analisi di sensibilità (Anno 1 in €)",
                "",
                "| Scenario | " + " | ".join(chiavi) + " |",
                "|---|" + "|".join(["---:"] * len(chiavi)) + "|",
            ]
        )
        for punto in rapporto.sensibilita:
            vals = " | ".join(f"{punto.totali_per_offerta_eur.get(k, 0.0):.2f}" for k in chiavi)
            righe.append(f"| {punto.etichetta} | {vals} |")

    if rapporto.avvisi:
        righe.extend(["", "## Avvisi", ""])
        for av in rapporto.avvisi:
            righe.append(f"- {av}")

    if rapporto.valutazione_llm:
        righe.extend(["", "## Valutazione qualitativa (LLM)", "", rapporto.valutazione_llm])

    dest.write_text("\n".join(righe) + "\n", encoding="utf-8")
    return dest
