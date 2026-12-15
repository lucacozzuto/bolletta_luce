# ⚡ bolletta_luce

Strumento in Python per **analizzare, confrontare e simulare tutte le offerte luce domestiche in Italia** basato su:

1. **Open Data ufficiali del Portale Offerte ARERA (`ilportaleofferte.it`)** — scarica gratuitamente (senza API key) il dump XML giornaliero di **tutte le offerte del Mercato Libero elettrico italiano** (oltre 3.000 offerte), i **parametri regolati ARERA** aggiornati (`sigma1/2/3`, `UC3`, `UC6`, `ASOS`, `ARIM`, `CdispD`, `DispBT`, perdite di rete `10%`, accise) e lo **storico PUN Index GME**.
2. **Lettura diretta delle bollette PDF italiane (formato ARERA 2.0 / Scontrino dell'energia + Box offerta)**: basta una bolletta per estrarre consumo annuo reale, potenza impegnata, residente/non residente, prezzo energia, PCV e data di scadenza.
3. **Motore di calcolo 100% deterministico**: calcola al centesimo la spesa annua IVA 10% inclusa (Canone RAI escluso), inclusa la franchigia accise fino a `1.800 kWh/anno` per domestico residente `≤ 3 kW`, sconti Anno 1 vs Anno 2, colonne **`vs Attuale (€)`** e **`Risparmio Ref (€)`**, simulazione rinnovo/passaggio a PUN e sensibilità a PUN e consumi.
4. **Valutazione qualitativa LLM (doppio modo)**:
   - **File pronto per chat** (`--esporta-prompt-llm uscita/prompt_per_llm.md`): da allegare o incollare direttamente in ChatGPT, Claude o Gemini (zero API key).
   - **Via API** (`--llm`): OpenAI, Gemini, Anthropic o Ollama locale tramite `.env`.

---

## Installazione

Richiede **Python >= 3.12** e [`uv`](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/lucacozzuto/bolletta_luce.git
cd bolletta_luce
uv sync
```

### Esecuzione con Apple `container` (macOS), Docker o Podman

```bash
container build -t bolletta-luce -f Containerfile .

mkdir -p dati_privati uscita
container run --rm \
  -v "$(pwd)/dati_privati:/dati:ro" \
  -v "$(pwd)/uscita:/uscita" \
  bolletta-luce confronta \
    --bolletta /dati/mia_bolletta.pdf \
    --scenario /dati/rinnovo.json \
    --arera --solo-fisse \
    --esporta-prompt-llm /uscita/prompt_per_llm.md \
    --uscita-md /uscita/rapporto.md
```

---

## Uso rapido

### 1. Confronto su tutte le offerte ufficiali ARERA a partire dalla tua bolletta PDF

```bash
uv run bolletta-luce confronta \
  --bolletta dati_privati/mia_bolletta.pdf \
  --scenario dati_privati/rinnovo.json \
  --arera \
  --top 20 \
  --esporta-prompt-llm uscita/prompt_per_llm.md \
  --uscita-md uscita/rapporto.md \
  --uscita-json uscita/rapporto.json
```

### 2. Solo offerte a prezzo fisso senza vincolo di recesso

```bash
uv run bolletta-luce confronta \
  --bolletta dati_privati/mia_bolletta.pdf \
  --arera --solo-fisse --senza-vincolo --top 15
```

### 3. Ispezionare cosa viene estratto da una bolletta PDF

```bash
uv run bolletta-luce leggi-bolletta dati_privati/mia_bolletta.pdf
```

### 4. Simulazione rapida da linea di comando (senza bolletta)

```bash
uv run bolletta-luce confronta --kwh 1900 --potenza 3.0 --arera --solo-fisse --top 15
```

---

## Privacy

`.gitignore` esclude `.env`, `dati_privati/`, `bollette/`, `.bolletta_cache/`, `uscita/` e tutti i `*.pdf` per evitare di pubblicare accidentalmente POD, indirizzi o dati personali.

## Sviluppo e test

```bash
uv sync --extra dev
uv run ruff check src tests
uv run pytest -v
```

## Licenza

[MIT](LICENSE)
