"""Test del parser XML Open Data ARERA e parametri CSV."""

import pytest

from bolletta_luce.modelli import ProfiloConsumo, StrutturaFasce, TipoPrezzo
from bolletta_luce.offerte.arera import (
    analizza_xml_offerte_arera,
    carica_parametri_arera_da_csv,
)

_XML_TEST = b"""<?xml version="1.0" encoding="UTF-8"?>
<ListaOfferteMercatoLibero xmlns="http://www.acquirenteunico.it/schemas/SII_AU/OffertaRetail/01">
  <offerta>
    <IdentificativiOfferta>
      <PIVA_UTENTE>01771990445</PIVA_UTENTE>
      <COD_OFFERTA>000129ESFML10XXXXOCTOFIXVIN24v10</COD_OFFERTA>
    </IdentificativiOfferta>
    <DettaglioOfferta>
      <TIPO_MERCATO>01</TIPO_MERCATO>
      <OFFERTA_SINGOLA>SI</OFFERTA_SINGOLA>
      <TIPO_CLIENTE>01</TIPO_CLIENTE>
      <TIPO_OFFERTA>01</TIPO_OFFERTA>
      <NOME_OFFERTA>Octopus Fissa 24M</NOME_OFFERTA>
      <DESCRIZIONE>Offerta fissa 24 mesi con penale di recesso anticipato 90 euro.</DESCRIZIONE>
      <DURATA>24</DURATA>
      <Contatti>
        <URL_SITO_VENDITORE>www.octopusenergy.it</URL_SITO_VENDITORE>
        <URL_OFFERTA>https://octopusenergy.it/le-nostre-tariffe</URL_OFFERTA>
      </Contatti>
    </DettaglioOfferta>
    <ValiditaOfferta>
      <DATA_INIZIO>11/12/2026_00:00:00</DATA_INIZIO>
      <DATA_FINE>17/12/2026_23:59:59</DATA_FINE>
    </ValiditaOfferta>
    <CaratteristicheOfferta>
      <CONSUMO_MIN>0</CONSUMO_MIN>
      <CONSUMO_MAX>10000</CONSUMO_MAX>
      <POTENZA_MIN>0</POTENZA_MIN>
      <POTENZA_MAX>10</POTENZA_MAX>
    </CaratteristicheOfferta>
    <TipoPrezzo><TIPOLOGIA_FASCE>01</TIPOLOGIA_FASCE></TipoPrezzo>
    <ComponenteImpresa>
      <NOME>PCV</NOME><TIPOLOGIA>02</TIPOLOGIA><MACROAREA>01</MACROAREA>
      <IntervalloPrezzi><PREZZO>72.0</PREZZO><UNITA_MISURA>01</UNITA_MISURA></IntervalloPrezzi>
    </ComponenteImpresa>
    <ComponenteImpresa>
      <NOME>Prezzo</NOME><TIPOLOGIA>01</TIPOLOGIA><MACROAREA>06</MACROAREA>
      <IntervalloPrezzi><FASCIA_COMPONENTE>01</FASCIA_COMPONENTE><PREZZO>0.1628</PREZZO><UNITA_MISURA>03</UNITA_MISURA></IntervalloPrezzi>
    </ComponenteImpresa>
  </offerta>
  <offerta>
    <IdentificativiOfferta>
      <PIVA_UTENTE>99999999999</PIVA_UTENTE>
      <COD_OFFERTA>CORROTTA_CAMPI_SCAMBIATI</COD_OFFERTA>
    </IdentificativiOfferta>
    <DettaglioOfferta>
      <TIPO_MERCATO>01</TIPO_MERCATO><OFFERTA_SINGOLA>SI</OFFERTA_SINGOLA>
      <TIPO_CLIENTE>01</TIPO_CLIENTE><TIPO_OFFERTA>01</TIPO_OFFERTA>
      <NOME_OFFERTA>Offerta Errata</NOME_OFFERTA>
    </DettaglioOfferta>
    <ComponenteImpresa>
      <NOME>Fisso</NOME><TIPOLOGIA>01</TIPOLOGIA><MACROAREA>01</MACROAREA>
      <IntervalloPrezzi><PREZZO>0.12</PREZZO><UNITA_MISURA>01</UNITA_MISURA></IntervalloPrezzi>
    </ComponenteImpresa>
    <ComponenteImpresa>
      <NOME>Energia</NOME><TIPOLOGIA>01</TIPOLOGIA><MACROAREA>04</MACROAREA>
      <IntervalloPrezzi><FASCIA_COMPONENTE>01</FASCIA_COMPONENTE><PREZZO>144.0</PREZZO><UNITA_MISURA>03</UNITA_MISURA></IntervalloPrezzi>
    </ComponenteImpresa>
  </offerta>
</ListaOfferteMercatoLibero>
"""


def test_analizza_xml_arera_e_scarta_righe_corrotte() -> None:
    profilo = ProfiloConsumo(kwh_annui_totali=1886.0, potenza_kw=3.0, residente=True)
    offerte, tot, scartate = analizza_xml_offerte_arera(_XML_TEST, profilo=profilo)
    assert tot == 2
    assert scartate == 1
    assert len(offerte) == 1
    o = offerte[0]
    assert o.fornitore == "Octopus Energy Italia"
    assert o.tipo == TipoPrezzo.FISSO
    assert o.fasce == StrutturaFasce.MONORARIA
    assert o.pcv_annuo_eur == 72.0
    assert o.prezzo_f1_kwh == pytest.approx(0.1628)
    assert o.ha_vincolo_recesso is True
    assert o.penale_recesso_eur == 90.0


def test_carica_parametri_arera_csv() -> None:
    csv_txt = (
        "nome_parametro,valore,descrizione\n"
        "sigma1,23.040000,Distribuzione\n"
        "sigma2,23.520000,Trasporto\n"
        "asos_dr,0.031515,ASOS\n"
        "cdispd,0.016776,CdispD\n"
    )
    par = carica_parametri_arera_da_csv(csv_txt, pun_netto_override=0.22)
    assert par.sigma1_annuo_eur == 23.04
    assert par.asos_residente_kwh == pytest.approx(0.031515)
    assert par.pun_medio_netto_kwh == 0.22
