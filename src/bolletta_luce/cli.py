"""Interfaccia a riga di comando (CLI) in italiano per `bolletta-luce`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv
from rich.console import Console

from bolletta_luce.bollette import (
    carica_bolletta,
    offerta_attuale_da_bolletta,
    profilo_da_bollette,
)
from bolletta_luce.calcolo import genera_rapporto_comparativo
from bolletta_luce.llm import (
    ConfigurazioneLLM,
    ErroreLLM,
    ValutatoreLLM,
    genera_file_prompt_chat,
)
from bolletta_luce.modelli import OffertaLuce, ParametriARERA, ProfiloConsumo, RapportoComparativo
from bolletta_luce.offerte import ClienteARERA, ErroreARERA, carica_scenario
from bolletta_luce.rapporti import (
    esporta_rapporto_json,
    esporta_rapporto_markdown,
    stampa_rapporto_console,
)

app = typer.Typer(
    name="bolletta-luce",
    help=(
        "Comparatore e simulatore deterministico di offerte luce domestiche in Italia "
        "(Open Data ufficiali ARERA Portale Offerte, bollette PDF, rinnovo e valutazione LLM)."
    ),
    no_args_is_help=True,
)
console = Console()


@app.command("leggi-bolletta")
def cmd_leggi_bolletta(
    percorso: Annotated[Path, typer.Argument(help="Percorso alla bolletta (.pdf, .yaml o .json).")],
) -> None:
    """Estrae e stampa i dati strutturati da una bolletta luce italiana."""
    try:
        bol = carica_bolletta(percorso)
    except Exception as exc:
        console.print(f"[red]Errore lettura bolletta:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    console.print_json(bol.model_dump_json(indent=2))


@app.command("confronta")
def cmd_confronta(
    bollette: Annotated[
        list[Path] | None,
        typer.Option("--bolletta", help="Una o più bollette (.pdf, .yaml, .json)."),
    ] = None,
    scenario: Annotated[
        Path | None,
        typer.Option("--scenario", help="File YAML/JSON con rinnovo e/o offerte personalizzate."),
    ] = None,
    kwh_annui: Annotated[
        float | None,
        typer.Option("--kwh", help="Consumo annuo in kWh (se non usi --bolletta)."),
    ] = None,
    potenza_kw: Annotated[
        float | None,
        typer.Option("--potenza", help="Potenza impegnata in kW (es. 3.0, 4.5, 6.0)."),
    ] = None,
    non_residente: Annotated[
        bool,
        typer.Option("--non-residente", help="Imposta tipologia Domestico Non Residente."),
    ] = False,
    usa_arera: Annotated[
        bool,
        typer.Option(
            "--arera/--senza-arera", help="Scarica tutte le offerte dagli Open Data ARERA."
        ),
    ] = True,
    solo_fisse: Annotated[
        bool,
        typer.Option("--solo-fisse", help="Considera solo offerte ARERA a prezzo fisso."),
    ] = False,
    solo_senza_vincolo: Annotated[
        bool,
        typer.Option("--senza-vincolo", help="Esclude offerte con penale di recesso anticipato."),
    ] = False,
    pun_netto: Annotated[
        float | None,
        typer.Option("--pun", help="Sovrascrive il PUN di riferimento (€/kWh netto perdite)."),
    ] = None,
    ordina_per: Annotated[
        str,
        typer.Option("--ordina-per", help="Criterio ordinamento: anno_1, anno_2 o media_2_anni."),
    ] = "anno_1",
    top: Annotated[int, typer.Option("--top", help="Numero di offerte da mostrare.")] = 15,
    usa_llm: Annotated[
        bool,
        typer.Option("--llm", help="Valuta i risultati tramite API LLM configurata in .env."),
    ] = False,
    esporta_prompt_llm: Annotated[
        Path | None,
        typer.Option(
            "--esporta-prompt-llm",
            help="Genera un file Markdown pronto da allegare/incollare in una chat LLM.",
        ),
    ] = None,
    uscita_md: Annotated[
        Path | None, typer.Option("--uscita-md", help="Salva rapporto Markdown.")
    ] = None,
    uscita_json: Annotated[
        Path | None, typer.Option("--uscita-json", help="Salva rapporto JSON.")
    ] = None,
) -> None:
    """Confronta la tua bolletta e proposta di rinnovo contro tutte le offerte ARERA Italia."""
    load_dotenv(override=False)
    avvisi: list[str] = []
    offerta_attuale: OffertaLuce | None = None
    offerta_rinnovo: OffertaLuce | None = None
    offerte_candidate: list[OffertaLuce] = []
    parametri: ParametriARERA | None = None
    note_utente = ""

    if scenario is not None:
        cfg = carica_scenario(scenario)
        offerta_attuale = cfg.offerta_attuale
        offerta_rinnovo = cfg.offerta_rinnovo
        offerte_candidate.extend(cfg.offerte_personalizzate)
        parametri = cfg.parametri_arera
        note_utente = cfg.note_utente

    bollette_caricate = [carica_bolletta(b) for b in (bollette or [])]
    if bollette_caricate and offerta_attuale is None:
        offerta_attuale = offerta_attuale_da_bolletta(bollette_caricate[-1])

    if bollette_caricate:
        profilo = profilo_da_bollette(bollette_caricate)
    elif kwh_annui is not None:
        profilo = ProfiloConsumo(
            fonte="manuale_cli",
            residente=not non_residente,
            potenza_kw=potenza_kw or 3.0,
            kwh_annui_totali=kwh_annui,
        )
    else:
        console.print("[red]Indica almeno --bolletta oppure --kwh.[/red]")
        raise typer.Exit(code=1)

    upd: dict[str, object] = {}
    if kwh_annui is not None:
        upd["kwh_annui_totali"] = kwh_annui
    if potenza_kw is not None:
        upd["potenza_kw"] = potenza_kw
    if non_residente:
        upd["residente"] = False
    if upd:
        profilo = profilo.model_copy(update=upd)

    if usa_arera:
        try:
            with ClienteARERA() as cli:
                res_arera = cli.scarica_offerte_e_parametri(
                    profilo=profilo,
                    solo_fisse=solo_fisse,
                    solo_senza_vincolo=solo_senza_vincolo,
                    pun_netto_override=pun_netto,
                )
            offerte_candidate.extend(res_arera.offerte)
            if parametri is None:
                parametri = res_arera.parametri
            avvisi.extend(res_arera.note)
        except ErroreARERA as exc:
            avvisi.append(f"Impossibile scaricare Open Data ARERA: {exc}")

    if parametri is None:
        parametri = ParametriARERA()
    if pun_netto is not None:
        parametri = parametri.model_copy(update={"pun_medio_netto_kwh": pun_netto})

    if not offerte_candidate and offerta_attuale is None and offerta_rinnovo is None:
        console.print("[red]Nessuna offerta da valutare.[/red]")
        raise typer.Exit(code=1)

    rapporto = genera_rapporto_comparativo(
        profilo,
        offerte_candidate,
        offerta_attuale=offerta_attuale,
        offerta_rinnovo=offerta_rinnovo,
        parametri=parametri,
        ordina_per=ordina_per,
        avvisi=avvisi,
    )

    if usa_llm:
        try:
            with ValutatoreLLM(ConfigurazioneLLM.da_ambiente()) as val:
                testo = val.valuta(rapporto, top_n=top, note_utente=note_utente)
            rapporto = rapporto.model_copy(update={"valutazione_llm": testo})
        except ErroreLLM as exc:
            console.print(f"[yellow]Avviso LLM:[/yellow] {exc}")

    stampa_rapporto_console(rapporto, top=top, console=console)

    if esporta_prompt_llm is not None:
        p_out = genera_file_prompt_chat(
            rapporto, esporta_prompt_llm, top_n=top, note_utente=note_utente
        )
        console.print(f"[green]File prompt per chat LLM salvato in:[/green] [bold]{p_out}[/bold]")
    if uscita_md is not None:
        p_md = esporta_rapporto_markdown(rapporto, uscita_md, top=top)
        console.print(f"[green]Rapporto Markdown salvato in:[/green] [bold]{p_md}[/bold]")
    if uscita_json is not None:
        p_js = esporta_rapporto_json(rapporto, uscita_json)
        console.print(f"[green]Rapporto JSON salvato in:[/green] [bold]{p_js}[/bold]")


@app.command("valuta-llm")
def cmd_valuta_llm(
    rapporto_json: Annotated[
        Path, typer.Argument(help="Percorso al JSON generato da `confronta --uscita-json`.")
    ],
    invoca_api: Annotated[
        bool, typer.Option("--api/--solo-file", help="Chiama l'API LLM in .env.")
    ] = True,
    uscita_prompt: Annotated[
        Path | None,
        typer.Option("--uscita-prompt", help="Genera il file Markdown pronto per chat LLM."),
    ] = Path("uscita/prompt_per_llm.md"),
    note: Annotated[str, typer.Option("--note", help="Contesto extra per il LLM.")] = "",
) -> None:
    """Valuta un rapporto deterministico esistente tramite API e/o file Markdown per chat."""
    load_dotenv(override=False)
    rapporto = RapportoComparativo.model_validate(
        json.loads(rapporto_json.read_text(encoding="utf-8"))
    )
    if uscita_prompt is not None:
        p = genera_file_prompt_chat(rapporto, uscita_prompt, note_utente=note)
        console.print(f"[green]Prompt chat LLM generato in:[/green] [bold]{p}[/bold]")
    if invoca_api:
        with ValutatoreLLM(ConfigurazioneLLM.da_ambiente()) as val:
            testo = val.valuta(rapporto, note_utente=note)
        rapporto = rapporto.model_copy(update={"valutazione_llm": testo})
        stampa_rapporto_console(rapporto, console=console)


if __name__ == "__main__":
    app()
