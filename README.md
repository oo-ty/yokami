# Citation Graph Explorer

An AI-enhanced tool for analyzing academic papers, building citation graphs, and generating interactive research reports.

## Overview

```mermaid
flowchart LR
    subgraph Input
        PDF[PDF File]
        ArXiv[ArXiv ID]
        URL[Paper URL]
    end
    
    subgraph Processing
        Parse[Parse PDF]
        Resolve[Resolve to S2]
        Graph[Build Graph]
        Enrich[Enrich Data]
        AI[AI Analysis]
    end
    
    subgraph Output
        Report[HTML Report]
        DB[(SQLite Cache)]
    end
    
    PDF --> Parse --> Resolve
    ArXiv --> Resolve
    URL --> Parse
    Resolve --> Graph --> Enrich --> AI --> Report
    Graph --> DB
    Enrich --> DB
```

## Features

- **Multi-format Input**: PDFs, ArXiv IDs, URLs, or paper titles
- **Citation Graph Building**: Traverse references and citing papers via Semantic Scholar
- **PDF Analysis**: Extract sections, figures, tables using Docling + PyMuPDF
- **Author Affiliations**: Auto-detect organizations from email domains and team names
- **OpenReview Integration**: Check acceptance/rejection status
- **AI-Powered Analysis**: Summaries, key contributions, and paper recommendations
- **Interactive Reports**: Filterable tables, image galleries, data quality indicators

## Architecture

```mermaid
flowchart TB
    subgraph "main.py (CLI)"
        CLI[Command Parser]
    end
    
    subgraph "Core Modules"
        Parser[parser.py<br/>PDF Extraction]
        GraphMgr[graph_manager.py<br/>Citation Traversal]
        API[api_clients.py<br/>S2 & OpenReview]
        Enricher[affiliation_enricher.py<br/>Author Affiliations]
        Analyst[ai_analyst.py<br/>LLM Integration]
        Viz[visualizer.py<br/>HTML Generation]
    end
    
    subgraph "Data Layer"
        DB[db_manager.py]
        SQLite[(citations.db)]
        DomainDB[(domain_mappings)]
    end
    
    CLI --> Parser
    CLI --> GraphMgr
    GraphMgr --> API
    GraphMgr --> DB
    API --> DB
    CLI --> Enricher
    Enricher --> DomainDB
    CLI --> Analyst
    CLI --> Viz
    Viz --> DB
    DB --> SQLite
```

## Quick Start

### 1. Install

```bash
# Clone and install dependencies
git clone <repo-url>
cd citation-graph-explorer
uv sync
```

### 2. Configure

```bash
# Copy example environment file
cp .env.example .env

# Edit with your API keys
vim .env
```

Required/optional environment variables:

| Variable | Required | Description |
|----------|----------|-------------|
| `OPENAI_API_KEY` | For AI features | OpenAI or compatible API key |
| `OPENAI_BASE_URL` | No | Custom endpoint (default: OpenAI) |
| `OPENAI_MODEL` | No | Model name (default: gpt-4o) |
| `S2_API_KEY` | No | Semantic Scholar API key for higher rate limits |

### 3. Initialize Domain Mappings

```bash
# Fetch organization domain mappings (one-time setup)
uv run python main.py init
```

### 4. Analyze a Paper

```bash
# Quick analysis (no citation traversal)
uv run python main.py paper.pdf --depth 0

# Full analysis with all features
uv run python main.py paper.pdf --full

# Analyze by ArXiv ID
uv run python main.py 2401.12345 --depth 2 --affiliations
```

## Pipeline Details

```mermaid
sequenceDiagram
    participant User
    participant CLI as main.py
    participant Parser as PDF Parser
    participant S2 as Semantic Scholar
    participant DB as SQLite
    participant AI as LLM
    participant Viz as Visualizer
    
    User->>CLI: python main.py paper.pdf --full
    
    CLI->>Parser: Parse PDF
    Parser-->>CLI: Title, sections, figures, references
    
    CLI->>S2: Search by title
    S2-->>CLI: Paper ID
    
    loop Build Citation Graph
        CLI->>S2: Get paper details + citations
        S2-->>CLI: Paper metadata, authors, refs
        CLI->>DB: Cache paper data
    end
    
    CLI->>DB: Enrich affiliations
    CLI->>S2: Check OpenReview status
    
    CLI->>AI: Generate summary
    AI-->>CLI: Key points, contributions
    
    CLI->>AI: Rank recommendations
    AI-->>CLI: Top related papers
    
    CLI->>Viz: Generate report
    Viz->>DB: Fetch all paper data
    Viz-->>User: reports/paper_name/index.html
```

## CLI Reference

```
usage: main.py [-h] [--depth N] [--limit N] [--enrich] [--affiliations] [--full] input

positional arguments:
  input           ArXiv ID, URL, or PDF path

options:
  --depth N       Citation traversal depth (default: 1)
  --limit N       Max papers per level (default: 50)
  --enrich        Check OpenReview for acceptance status
  --affiliations  Enrich author affiliations from PDF
  --full          Enable all features (depth=1, limit=30, enrich, affiliations)
```

### Commands

| Command | Description |
|---------|-------------|
| `main.py init` | Initialize domain mappings database |
| `main.py init --offline` | Use fallback data only (no web fetch) |
| `main.py <input>` | Analyze a paper |

## Output

Reports are saved to `reports/<paper_name>/index.html`:

```mermaid
flowchart LR
    subgraph "HTML Report"
        Header[Navbar<br/>Title, Affiliations, Stats]
        Left[Left Panel<br/>AI Summary<br/>Figure Gallery]
        Right[Right Panel<br/>Related Papers Table<br/>Filters & Search]
    end
    
    Header --> Left
    Header --> Right
```

**Report Features:**
- Paper title with detected affiliations
- Data completeness indicator (% with abstracts)
- AI-generated summary and contributions
- Masonry gallery for figures/tables
- Sortable, filterable paper table
- Citation direction badges (📖 Reference / 📝 Cites)
- AI recommendations highlighted in green

## Project Structure

```
.
├── main.py                 # CLI entry point
├── src/
│   ├── parser.py           # PDF parsing (Docling + PyMuPDF)
│   ├── graph_manager.py    # Citation graph building
│   ├── api_clients.py      # Semantic Scholar client
│   ├── db_manager.py       # SQLite operations
│   ├── affiliation_enricher.py  # Author affiliation extraction
│   ├── domain_fetcher.py   # Organization domain mappings
│   ├── ai_analyst.py       # LLM-powered analysis
│   └── visualizer.py       # HTML report generation
├── tests/
│   └── test_affiliation_enricher.py
├── data/
│   ├── citations.db        # Paper cache & domain mappings
│   ├── papers/             # Downloaded PDFs
│   └── artifacts/          # Extracted figures
├── reports/                # Generated HTML reports
├── .env.example            # Environment template
└── pyproject.toml          # Project configuration
```

## Development

```bash
# Install dependencies
uv sync

# Run tests
uv run pytest -v

# Run specific test file
uv run pytest tests/test_affiliation_enricher.py -v
```

## API Rate Limits

Semantic Scholar has aggressive rate limits. To avoid issues:

1. **Get an API key**: https://www.semanticscholar.org/product/api
2. **Set in .env**: `S2_API_KEY=your-key-here`
3. **Use caching**: Results are cached in SQLite to avoid redundant calls
4. **Limit depth**: Use `--depth 0` or `--depth 1` for faster runs

## Supported LLM Providers

Any OpenAI-compatible API works:

| Provider | Base URL | Example Model |
|----------|----------|---------------|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o` |
| OpenRouter | `https://openrouter.ai/api/v1` | `anthropic/claude-3-haiku` |
| Ollama | `http://localhost:11434/v1` | `llama3.2` |
| vLLM | `http://localhost:8000/v1` | `meta-llama/Llama-3-8b` |
| Together AI | `https://api.together.xyz/v1` | `meta-llama/Llama-3-70b-chat-hf` |

## License

MIT
