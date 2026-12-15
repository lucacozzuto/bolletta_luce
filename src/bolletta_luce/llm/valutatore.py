"""Valutatore qualitativo basato su LLM (via API e tramite file Markdown pronto per chat)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from bolletta_luce.modelli import RapportoComparativo

PROMPT_SISTEMA_ITALIANO = """Sei un consulente esperto e indipendente sulle tariffe luce domestiche in Italia (normativa ARERA).

REGOLE RIGIDE:
1. NON ricalcolare mai né inventare numeri: usa esclusivamente gli importi deterministici forniti nel JSON allegato.
2. Rispondi in italiano chiaro, pratico e strutturato in Markdown.
3. Distingui sempre tra spesa Anno 1 (con eventuali sconti/bonus) e spesa Anno 2 (a regime), oltre alla differenza `vs Attuale (€)` e al risparmio rispetto al rinnovo.
4. Segnala ogni potenziale trappola contrattuale: penali di recesso anticipato (calcolando se vale la pena vincolarsi), PCV elevato su consumi bassi, rischio volatilità PUN sulle offerte indicizzate, offerte riservate a specifici canali.

STRUTTURA OBBLIGATORIA:
1. **Verdetto rapido** (cosa conviene fare oggi in 3-4 righe).
2. **Impatto del rinnovo / passaggio all'indicizzata** (se presente).
3. **Top 3-5 offerte consigliate** (confrontando fisse vs indicizzate, Anno 1 vs Anno 2 e PCV).
4. **Red flag contrattuali** (penali di recesso, sconti temporanei, rischio PUN).
5. **Analisi di sensibilità** (cosa succede se il PUN scende o sale).
6. **Checklist pratica prima del cambio fornitore**.
"""


class ErroreLLM(RuntimeError):
    """Errore durante la chiamata all'API del provider LLM."""


@dataclass(frozen=True)
class ConfigurazioneLLM:
    provider: str = "openai_compatible"
    base_url: str = "https://api.openai.com/v1"
    modello: str = "gpt-4o-mini"
    api_key: str = ""
    temperatura: float = 0.2
    timeout: float = 90.0

    @classmethod
    def da_ambiente(cls) -> ConfigurazioneLLM:
        return cls(
            provider=os.getenv("LLM_PROVIDER", "openai_compatible").strip().lower(),
            base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
            modello=os.getenv("LLM_MODEL", "gpt-4o-mini").strip(),
            api_key=os.getenv("LLM_API_KEY", "").strip(),
        )


def costruisci_contesto_deterministico(
    rapporto: RapportoComparativo,
    *,
    top_n: int = 15,
    note_utente: str = "",
) -> dict[str, Any]:
    p = rapporto.profilo
    f1, f2, f3 = p.ripartizione_fasce
    ctx: dict[str, Any] = {
        "generato_il": rapporto.generato_il.isoformat(),
        "profilo_consumo": {
            "fonte": p.fonte,
            "residente": p.residente,
            "potenza_kw": p.potenza_kw,
            "kwh_annui_totali": p.kwh_annui_totali,
            "fasce_kwh": {"F1": f1, "F2": f2, "F3": f3},
        },
        "parametri_arera": rapporto.parametri_arera.model_dump(mode="json"),
        "classifica_offerte": [
            {
                "posizione": idx,
                "fornitore": r.offerta.fornitore,
                "nome": r.offerta.nome,
                "codice_offerta": r.offerta.codice_offerta,
                "tipo": str(r.offerta.tipo),
                "fasce": str(r.offerta.fasce),
                "pcv_annuo_eur": r.offerta.pcv_annuo_eur,
                "prezzo_f1_kwh": r.offerta.prezzo_f1_kwh,
                "spread_pun_kwh": r.offerta.spread_pun_kwh,
                "totale_anno_1_eur": r.anno_1.totale_annuo_eur,
                "media_mensile_eur": r.anno_1.media_mensile_eur,
                "totale_anno_2_eur": r.anno_2.totale_annuo_eur,
                "vs_attuale_anno_1_eur": r.differenza_vs_attuale_anno_1_eur,
                "risparmio_vs_ref_anno_1_eur": r.risparmio_vs_riferimento_anno_1_eur,
                "ha_vincolo_recesso": r.offerta.ha_vincolo_recesso,
                "penale_recesso_eur": r.offerta.penale_recesso_eur,
                "durata_mesi": r.offerta.durata_mesi,
                "valida_fino": r.offerta.valida_fino,
                "condizioni": r.offerta.condizioni_testo,
                "note": r.note,
            }
            for idx, r in enumerate(rapporto.risultati[:top_n], start=1)
        ],
        "avvisi": rapporto.avvisi,
        "metadati": rapporto.metadati,
    }
    if rapporto.impatto_rinnovo is not None:
        ir = rapporto.impatto_rinnovo
        ctx["impatto_rinnovo"] = {
            "offerta_attuale": f"{ir.offerta_attuale.offerta.fornitore} - {ir.offerta_attuale.offerta.nome}",
            "costo_attuale_eur": ir.offerta_attuale.anno_1.totale_annuo_eur,
            "offerta_rinnovo": f"{ir.offerta_rinnovo.offerta.fornitore} - {ir.offerta_rinnovo.offerta.nome}",
            "costo_rinnovo_eur": ir.offerta_rinnovo.anno_1.totale_annuo_eur,
            "sovrapprezzo_annuo_eur": ir.sovrapprezzo_annuo_eur,
            "sovrapprezzo_mensile_eur": ir.sovrapprezzo_mensile_eur,
            "sovrapprezzo_percentuale": ir.sovrapprezzo_percentuale,
            "migliore_alternativa": (
                f"{ir.migliore_alternativa.offerta.fornitore} - {ir.migliore_alternativa.offerta.nome}"
                if ir.migliore_alternativa
                else None
            ),
            "risparmio_cambiando_vs_rinnovo_eur": ir.risparmio_cambiando_vs_rinnovo_eur,
        }
    if rapporto.sensibilita:
        ctx["sensibilita"] = [s.model_dump(mode="json") for s in rapporto.sensibilita]
    if note_utente.strip():
        ctx["note_utente"] = note_utente.strip()
    return ctx


def costruisci_prompt_chat_markdown(
    rapporto: RapportoComparativo,
    *,
    top_n: int = 15,
    note_utente: str = "",
) -> str:
    """Genera un file Markdown pronto da allegare o incollare in ChatGPT, Claude o Gemini."""
    ctx = costruisci_contesto_deterministico(rapporto, top_n=top_n, note_utente=note_utente)
    p = rapporto.profilo
    f1, f2, f3 = p.ripartizione_fasce

    righe = [
        "# Prompt di valutazione offerte luce Italia (pronto per chat LLM)",
        "",
        "> **Come usarlo:** allega o copia-incolla l'intero file in ChatGPT, Claude o Gemini.",
        "> Tutti i calcoli ARERA sono già verificati in modo deterministico.",
        "",
        "---",
        "",
        "## Istruzioni per l'assistente",
        "",
        PROMPT_SISTEMA_ITALIANO.strip(),
        "",
        "---",
        "",
        "## Profilo utenza",
        "",
        f"- **Tipologia:** `{'Domestico Residente' if p.residente else 'Domestico Non Residente'}` | **Potenza:** `{p.potenza_kw:.2f} kW`",
        f"- **Consumo annuo:** `{p.kwh_annui_totali:.1f} kWh/anno` (F1: `{f1:.0f}`, F2: `{f2:.0f}`, F3: `{f3:.0f}`)",
        "",
        "### Classifica Top offerte",
        "",
        "| # | Fornitore | Offerta | Tipo | Anno 1 (€) | Anno 2 (€) | vs Attuale (€) | Vincolo |",
        "|---:|---|---|---|---:|---:|---:|---|",
    ]
    for idx, r in enumerate(rapporto.risultati[:top_n], start=1):
        vs_att = (
            f"{r.differenza_vs_attuale_anno_1_eur:+.2f}"
            if r.differenza_vs_attuale_anno_1_eur is not None
            else "-"
        )
        vin = (
            f"Sì ({r.offerta.penale_recesso_eur:.0f} €)"
            if r.offerta.penale_recesso_eur > 0
            else ("Sì" if r.offerta.ha_vincolo_recesso else "No")
        )
        righe.append(
            f"| {idx} | {r.offerta.fornitore} | {r.offerta.nome} | {r.offerta.tipo} | "
            f"{r.anno_1.totale_annuo_eur:.2f} | {r.anno_2.totale_annuo_eur:.2f} | {vs_att} | {vin} |"
        )

    righe.extend(
        [
            "",
            "---",
            "",
            "## Dati deterministici completi (JSON)",
            "",
            "```json",
            json.dumps(ctx, ensure_ascii=False, indent=2),
            "```",
            "",
        ]
    )
    return "\n".join(righe)


def genera_file_prompt_chat(
    rapporto: RapportoComparativo,
    percorso_uscita: Path | str,
    *,
    top_n: int = 15,
    note_utente: str = "",
) -> Path:
    dest = Path(percorso_uscita)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        costruisci_prompt_chat_markdown(rapporto, top_n=top_n, note_utente=note_utente),
        encoding="utf-8",
    )
    return dest


class ValutatoreLLM:
    """Client OpenAI-compatible + Anthropic per valutare i risultati deterministici via API."""

    def __init__(
        self,
        config: ConfigurazioneLLM | None = None,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self.config = config or ConfigurazioneLLM.da_ambiente()
        self._client_esterno = client is not None
        self._client = client or httpx.Client(timeout=self.config.timeout)

    def __enter__(self) -> ValutatoreLLM:
        return self

    def __exit__(self, *_: object) -> None:
        self.chiudi()

    def chiudi(self) -> None:
        if not self._client_esterno:
            self._client.close()

    def valuta(
        self,
        rapporto: RapportoComparativo,
        *,
        top_n: int = 15,
        note_utente: str = "",
    ) -> str:
        ctx = costruisci_contesto_deterministico(rapporto, top_n=top_n, note_utente=note_utente)
        prompt = (
            "Valuta i seguenti risultati deterministici sulle offerte luce domestiche italiane:\n\n"
            f"```json\n{json.dumps(ctx, ensure_ascii=False, indent=2)}\n```"
        )
        if self.config.provider == "anthropic":
            if not self.config.api_key:
                raise ErroreLLM("Manca LLM_API_KEY per il provider 'anthropic'.")
            base = (
                self.config.base_url
                if "anthropic.com" in self.config.base_url
                else "https://api.anthropic.com"
            )
            resp = self._client.post(
                f"{base.rstrip('/')}/v1/messages",
                headers={
                    "Content-Type": "application/json",
                    "x-api-key": self.config.api_key,
                    "anthropic-version": "2023-06-01",
                },
                json={
                    "model": self.config.modello,
                    "max_tokens": 2048,
                    "temperature": self.config.temperatura,
                    "system": PROMPT_SISTEMA_ITALIANO,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            if resp.status_code != 200:
                raise ErroreLLM(
                    f"Errore API Anthropic (HTTP {resp.status_code}): {resp.text[:300]}"
                )
            blocchi = resp.json().get("content", [])
            return "\n".join(
                b.get("text", "")
                for b in blocchi
                if isinstance(b, dict) and b.get("type") == "text"
            ).strip()

        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        resp = self._client.post(
            f"{self.config.base_url.rstrip('/')}/chat/completions",
            headers=headers,
            json={
                "model": self.config.modello,
                "temperature": self.config.temperatura,
                "messages": [
                    {"role": "system", "content": PROMPT_SISTEMA_ITALIANO},
                    {"role": "user", "content": prompt},
                ],
            },
        )
        if resp.status_code != 200:
            raise ErroreLLM(f"Errore API LLM (HTTP {resp.status_code}): {resp.text[:300]}")
        return str(resp.json()["choices"][0]["message"]["content"]).strip()
