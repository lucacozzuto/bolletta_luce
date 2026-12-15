"""Test del motore deterministico ARERA Italia, accise, rinnovo e LLM."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from bolletta_luce.calcolo import calcola_anno_offerta, genera_rapporto_comparativo
from bolletta_luce.cli import app
from bolletta_luce.llm import genera_file_prompt_chat
from bolletta_luce.modelli import OffertaLuce, ParametriARERA, ProfiloConsumo, TipoPrezzo


def test_accise_residente_3kw_con_franchigia_1800_vs_non_residente() -> None:
    par = ParametriARERA()
    off = OffertaLuce(
        id="f1", fornitore="Test", nome="Fissa", pcv_mese_eur=6.0, prezzo_f1_kwh=0.1133
    )

    p_res = ProfiloConsumo(kwh_annui_totali=1886.0, potenza_kw=3.0, residente=True)
    d_res = calcola_anno_offerta(off, p_res, par)
    # Solo 86 kWh soggetti ad accisa: 86 * 0.0227 = 1.95 €
    assert d_res.accise_eur == pytest.approx(86.0 * 0.0227, abs=0.02)

    p_non_res = ProfiloConsumo(kwh_annui_totali=1886.0, potenza_kw=3.0, residente=False)
    d_non_res = calcola_anno_offerta(off, p_non_res, par)
    # Tutti 1886 kWh soggetti ad accisa + quota fissa ASOS non residente
    assert d_non_res.accise_eur == pytest.approx(1886.0 * 0.0227, abs=0.02)
    assert d_non_res.totale_annuo_eur > d_res.totale_annuo_eur + 140.0


def test_rinnovo_vs_attuale_e_prompt_llm(tmp_path: Path) -> None:
    profilo = ProfiloConsumo(kwh_annui_totali=1886.0, potenza_kw=3.0, residente=True)
    par = ParametriARERA(pun_medio_netto_kwh=0.226)
    att = OffertaLuce(
        id="att", fornitore="Octopus", nome="Fissa 12M v112", pcv_mese_eur=6.0, prezzo_f1_kwh=0.1133
    )
    rin = OffertaLuce(
        id="flex",
        fornitore="Octopus",
        nome="Octopus Flex",
        tipo=TipoPrezzo.INDICIZZATO_PUN,
        pcv_mese_eur=6.0,
        spread_pun_kwh=0.0088,
    )
    alt = OffertaLuce(
        id="f24",
        fornitore="Octopus",
        nome="Fissa 24M",
        pcv_mese_eur=6.0,
        prezzo_f1_kwh=0.1628,
        penale_recesso_eur=90.0,
    )

    rap = genera_rapporto_comparativo(
        profilo, [alt], offerta_attuale=att, offerta_rinnovo=rin, parametri=par
    )
    assert rap.impatto_rinnovo is not None
    assert rap.impatto_rinnovo.sovrapprezzo_annuo_eur > 250.0
    per_id = {r.offerta.id: r for r in rap.risultati}
    assert per_id["att"].differenza_vs_attuale_anno_1_eur == 0.0
    assert per_id["f24"].differenza_vs_attuale_anno_1_eur > 95.0

    p_md = genera_file_prompt_chat(rap, tmp_path / "prompt.md")
    assert "vs Attuale" in p_md.read_text(encoding="utf-8")


def test_cli_confronta_offline(tmp_path: Path) -> None:
    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "confronta",
            "--bolletta",
            "esempi/bolletta_esempio.yaml",
            "--scenario",
            "esempi/rinnovo_esempio.json",
            "--senza-arera",
            "--esporta-prompt-llm",
            str(tmp_path / "prompt.md"),
            "--uscita-md",
            str(tmp_path / "rapporto.md"),
        ],
    )
    assert res.exit_code == 0, res.output
    assert (tmp_path / "prompt.md").exists()
    assert (tmp_path / "rapporto.md").exists()
