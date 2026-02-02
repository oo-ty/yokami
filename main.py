import argparse
import logging
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.parser import PDFParser
from src.graph_manager import GraphManager
from src.visualizer import GraphVisualizer
from src.ai_analyst import AIAnalyst
from src.affiliation_enricher import AffiliationEnricher
from src.domain_fetcher import DomainFetcher

# Load env variables
env_path = Path(__file__).parent / '.env'
load_dotenv(dotenv_path=env_path)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def is_pdf_input(input_str: str) -> bool:
    """Check if input is a PDF file or URL."""
    return (
        input_str.endswith('.pdf') or
        '/pdf/' in input_str or
        os.path.isfile(input_str) and input_str.lower().endswith('.pdf')
    )


def cmd_init(args):
    """Initialize database with domain mappings."""
    logger.info("🔧 Initializing domain mappings...")
    
    # Ensure data directory exists
    os.makedirs("data", exist_ok=True)
    
    fetcher = DomainFetcher(args.db)
    
    if args.offline:
        logger.info("Using offline mode (fallback data only)")
        companies, universities = fetcher.populate_from_fallback()
    else:
        logger.info("Fetching domain mappings from web sources...")
        try:
            companies, universities = fetcher.populate_from_web()
        except Exception as e:
            logger.warning(f"Web fetch failed: {e}")
            logger.info("Falling back to local data...")
            companies, universities = fetcher.populate_from_fallback()
    
    print(f"\n✅ Initialization complete!")
    print(f"   📦 {companies} AI companies")
    print(f"   🎓 {universities} universities")
    
    # Show stats
    stats = fetcher.get_stats()
    print(f"   📊 Total: {sum(stats.values())} domain mappings")


def cmd_analyze(args):
    """Analyze a paper (main workflow)."""
    
    # --full flag enables all features with sensible defaults
    if args.full:
        args.depth = 1           # Get direct citations/references
        args.limit = 30          # Reasonable limit to avoid rate limits
        args.enrich = True       # Check OpenReview
        args.affiliations = True # Enrich affiliations
        logger.info("🚀 Full mode enabled: depth=1, limit=30, enrich=True, affiliations=True")

    # Ensure data directories exist
    os.makedirs("data/papers", exist_ok=True)
    os.makedirs("data/artifacts", exist_ok=True)

    # =========================================================================
    # Step 0: Setup AI Analyst (optional)
    # =========================================================================
    api_key = os.getenv("OPENAI_API_KEY")
    base_url = os.getenv("OPENAI_BASE_URL")
    model = os.getenv("OPENAI_MODEL")

    analyst = None
    if api_key:
        analyst = AIAnalyst(api_key=api_key, base_url=base_url, model=model)
    else:
        logger.warning("No OPENAI_API_KEY found. AI features disabled.")

    # =========================================================================
    # Step 1: Parse PDF (if applicable)
    # =========================================================================
    pdf_data = None
    
    if is_pdf_input(args.input):
        logger.info(f"📄 Parsing PDF: {args.input}")
        pdf_parser = PDFParser()
        pdf_data = pdf_parser.parse_pdf(args.input)
        
        if pdf_data.get('title'):
            logger.info(f"   Title: {pdf_data['title']}")
            logger.info(f"   References: {len(pdf_data.get('references', []))} found")
            logger.info(f"   Figures: {len(pdf_data.get('images', []))} extracted")
        else:
            logger.warning("   Could not extract title from PDF")

    # =========================================================================
    # Step 2: Build Citation Graph
    # =========================================================================
    s2_api_key = os.getenv("S2_API_KEY")
    if s2_api_key:
        logger.info("🔑 Using Semantic Scholar API key for higher rate limits")
    manager = GraphManager(s2_api_key=s2_api_key)
    
    paper_id = None
    
    if pdf_data:
        paper_id = manager.resolve_pdf_to_id(pdf_data)
        
        if paper_id:
            logger.info(f"📊 Building graph from matched paper: {paper_id}")
            manager.build_graph(paper_id=paper_id, max_depth=args.depth, max_papers=args.limit)
        else:
            logger.info("📊 Building graph from extracted references...")
            manager.build_graph(
                pdf_data=pdf_data,
                source_url=args.input,
                max_depth=args.depth,
                max_papers=args.limit
            )
    else:
        paper_id = manager.resolve_paper_id(args.input)
        
        if paper_id:
            logger.info(f"📊 Building graph from paper: {paper_id}")
            manager.build_graph(paper_id=paper_id, max_depth=args.depth, max_papers=args.limit)
        else:
            logger.error("Could not resolve input to a paper")
            return

    # =========================================================================
    # Step 3: Enrich with OpenReview (optional)
    # =========================================================================
    if args.enrich:
        logger.info("🔍 Enriching with OpenReview data...")
        manager.enrich_with_openreview()

    # =========================================================================
    # Step 4: Enrich Author Affiliations (optional)
    # =========================================================================
    if args.affiliations:
        logger.info("🏛️ Enriching author affiliations...")
        enricher = AffiliationEnricher(db_manager=manager.db)
        
        root_id = paper_id or 'ROOT_PDF'
        root_paper = manager.db.get_paper(root_id)
        
        if root_paper and root_paper.get('authors'):
            pdf_text = pdf_data.get('full_text', '') if pdf_data else ''
            enriched_authors = enricher.enrich_paper_affiliations(
                root_id,
                root_paper['authors'],
                pdf_text
            )
            
            if enriched_authors:
                import json
                import sqlite3
                conn = sqlite3.connect(manager.db.db_path)
                cursor = conn.cursor()
                cursor.execute(
                    'UPDATE papers SET authors = ? WHERE id = ?',
                    (json.dumps(enriched_authors), root_id)
                )
                conn.commit()
                conn.close()
                
                with_affil = sum(1 for a in enriched_authors if a.get('affiliations'))
                logger.info(f"   {with_affil}/{len(enriched_authors)} authors have affiliations")

    # =========================================================================
    # Step 5: AI Analysis (optional)
    # =========================================================================
    ai_summary = None
    ai_recommendations = None
    sections = None
    
    if analyst:
        full_text = None
        title = None
        
        if pdf_data:
            full_text = pdf_data.get('full_text', '')
            title = pdf_data.get('title', 'Unknown Paper')
            sections = pdf_data.get('sections', [])
        elif paper_id:
            root_paper = manager.db.get_paper(paper_id)
            if root_paper:
                full_text = root_paper.get('abstract', '')
                title = root_paper.get('title', 'Unknown Paper')
        
        if full_text and title:
            logger.info("🤖 Generating AI Summary...")
            ai_summary = analyst.generate_summary(title, full_text, sections=sections)

            logger.info("🤖 Ranking recommendations...")
            root_id = paper_id or 'ROOT_PDF'
            candidates = manager.db.get_related_papers(root_id)
            candidates.sort(key=lambda x: -(x.get('citation_count') or 0))
            candidates_with_abstract = [c for c in candidates if c.get('abstract')]
            
            logger.info(f"   {len(candidates)} related papers, {len(candidates_with_abstract)} with abstracts")

            if candidates_with_abstract:
                ai_recommendations = analyst.rank_recommendations(
                    title,
                    full_text[:2000],
                    candidates_with_abstract
                )

    # =========================================================================
    # Step 6: Generate Report
    # =========================================================================
    if pdf_data and pdf_data.get('title'):
        safe_name = re.sub(r'[^a-zA-Z0-9]', '_', pdf_data['title'])[:50]
    elif args.input.startswith("http"):
        safe_name = args.input.split('/')[-1].replace('.pdf', '')
    else:
        safe_name = re.sub(r'[^a-zA-Z0-9]', '_', args.input)[:50]

    output_dir = os.path.join("reports", safe_name)
    os.makedirs(output_dir, exist_ok=True)
    report_file = os.path.join(output_dir, "index.html")

    artifacts = pdf_data.get('images', []) if pdf_data else []
    root_id = paper_id or 'ROOT_PDF'
    citation_stats = manager.db.get_citation_stats(root_id)
    recommended_ids = {r['id'] for r in (ai_recommendations or [])}
    data_completeness = manager.db.get_data_completeness()
    
    # Get root paper affiliations for header
    root_affiliations = []
    root_paper = manager.db.get_paper(root_id)
    if root_paper and root_paper.get('authors'):
        for author in root_paper['authors']:
            for affil in (author.get('affiliations') or []):
                if affil and affil not in root_affiliations:
                    root_affiliations.append(affil)

    viz = GraphVisualizer()
    report_path = viz.generate_dashboard(
        ai_summary=ai_summary,
        ai_recommendations=ai_recommendations,
        artifacts=artifacts,
        output_file=report_file,
        root_paper_id=root_id,
        citation_stats=citation_stats,
        recommended_ids=recommended_ids,
        root_affiliations=root_affiliations,
        data_completeness=data_completeness
    )

    print(f"\n✅ Analysis complete!")
    print(f"📄 Report: file://{report_path}")


def main():
    # Check for init command first (before argparse)
    if len(sys.argv) > 1 and sys.argv[1] == 'init':
        # Parse init-specific args
        parser = argparse.ArgumentParser(
            description="Initialize domain mappings database",
            prog="main.py init"
        )
        parser.add_argument('--db', default='data/citations.db', help='Database path')
        parser.add_argument('--offline', action='store_true', help='Use fallback data only')
        args = parser.parse_args(sys.argv[2:])
        cmd_init(args)
        return
    
    # Main analyze command
    parser = argparse.ArgumentParser(
        description="Citation Graph Explorer - AI-enhanced academic paper analysis",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # First time setup (fetches domain mappings)
  python main.py init
  
  # Quick analysis (no citation traversal)
  python main.py paper.pdf --depth 0
  
  # Full analysis with all features
  python main.py paper.pdf --full
  
  # Analyze by arXiv ID
  python main.py 2401.12345 --depth 2 --affiliations

Environment Variables:
  S2_API_KEY      - Semantic Scholar API key for higher rate limits
  OPENAI_API_KEY  - OpenAI API key for AI analysis features
  OPENAI_BASE_URL - Custom API endpoint (optional)
  OPENAI_MODEL    - Model name (optional)
        """
    )
    
    parser.add_argument("input", help="ArXiv ID, URL, or PDF Path")
    parser.add_argument("--depth", type=int, default=1, help="Search depth for citations (default: 1)")
    parser.add_argument("--limit", type=int, default=50, help="Max papers per level (default: 50)")
    parser.add_argument("--enrich", action="store_true", help="Check OpenReview for acceptance status")
    parser.add_argument("--affiliations", action="store_true", help="Enrich author affiliations")
    parser.add_argument("--full", action="store_true", help="Run full pipeline with all features")

    args = parser.parse_args()
    cmd_analyze(args)


if __name__ == "__main__":
    main()
